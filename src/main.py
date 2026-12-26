"""
主控流水线（v6.1 · TE Weekly 架构 + 小宇宙《另辟西径》本期外刊原生追踪与来源标记版）：
1. 读取 feeds.opml 严选订阅源 + 原生抓取小宇宙《另辟西径》（指定种子单集 + 自动发现最新更新单集）Shownotes 中的全部『本期外刊』；
2. 并发提取网页完整正文，注入双层来源标记（例如：另辟西径 VOL75 外刊 · Welcome to the Jungle）；
3. 调用 AI 按《TE Weekly》文体生成单篇深度精读（含重点双语、保留意见、观察线索、新写例句与『把表达放回论证里』）；
4. 当本批新入选深度文章 >= 3 篇时，自动合成一篇《跨刊主线综述》；
5. 输出 docs/feed.xml、docs/index.html、docs/expressions.html、docs/api/*.json，并自动同步 README.md 往期归档表。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ai_reader import call_llm_cross_synthesis, call_llm_digest, detect_llm_provider
from archive_sync import (
    build_archive_api_payload,
    build_expressions_html,
    sync_readme_archive,
    update_expression_vault,
)
from extractor import fetch_feed_entries, load_opml_feeds
from rss_builder import build_index_html, build_rss_xml
from xiaoyuzhou_harvester import harvest_xiaoyuzhou_episodes

ROOT_DIR = Path(__file__).resolve().parent.parent
DOCS_DIR = ROOT_DIR / "docs"
API_DIR = DOCS_DIR / "api"
STATE_PATH = DOCS_DIR / "state.json"
ARCHIVE_PATH = DOCS_DIR / "items_archive.json"
EXPR_VAULT_PATH = DOCS_DIR / "expressions_vault.json"
FEED_XML_PATH = DOCS_DIR / "feed.xml"
INDEX_HTML_PATH = DOCS_DIR / "index.html"
EXPRESSIONS_HTML_PATH = DOCS_DIR / "expressions.html"
README_PATH = ROOT_DIR / "README.md"


def load_json(path: Path, default: Any) -> Any:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default
    return default


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def make_mock_digest(article: dict[str, Any]) -> dict[str, Any]:
    """用于本地 --dry-run（免 API Key）全链路验证 v6.1 字段、来源标记与 Capy Reader XML 结构。"""
    preview = (article.get("plain_text") or "")[:160].replace("\n", " ")
    return {
        "score": 8.8,
        "is_spam_or_ad": False,
        "category": "职场",
        "zh_title": "测试命题与正文抽取验证",
        "reading_minutes": max(3, len(article.get("plain_text") or "") // 1200),
        "lead_scene": f"成功抓取并清洗正文 {len(article.get('plain_text') or '')} 字符（网页穿透={article.get('fulltext_fetched')}）。开头片段：{preview}",
        "central_claim": "当信息抓取与结构化筛选在云端自动完成，阅读时间就能集中在真正值得推敲的论证与语言上。",
        "sections": [
            {
                "heading": "把筛选成本挡在打开阅读器之前",
                "body": "摘要源与播客本期外刊经过全文穿透补全后，不再需要频繁跳转外部浏览器。",
            }
        ],
        "bilingual_paragraphs": [],
        "reservation": "Dry-run 模式仅验证本地管线结构与深浅色排版，未调用线上大模型。",
        "what_to_watch": ["部署后观察另辟西径外刊来源标记与跨刊主线综述在 Capy Reader 里的展示。"],
        "expressions_intro": "以下为 Dry-run 结构验证示例表达，例句均为新写。",
        "expressions": [
            {
                "phrase": "hinges on",
                "func_category": "条件与前提",
                "function": "指出对结果具有决定意义的条件",
                "meaning": "很大程度上取决于某个条件是否成立。常见于分析性文章。",
                "example_en": "The schedule hinges on whether the team can secure reliable data before Friday.",
                "example_zh": "进度取决于团队能否在周五前拿到可靠的数据。",
                "usage_note": "常接名词短语或 whether 从句，强调该单一变量对全局成败的决定性作用。",
            }
        ],
        "expression_synthesis": {
            "paragraph_en": "Whether the new workflow saves time **hinges on** clear filtering rules.",
            "paragraph_zh": "新流程能否节省时间，取决于清晰的筛选规则。",
            "logic_note": "**Hinges on** 直接点出决定流程成败的核心前提。",
        },
    }


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="AI Capy Reader Daily Digest Builder (v6.1)")
    parser.add_argument("--opml", default=str(ROOT_DIR / "feeds.opml"), help="输入 OPML 路径")
    parser.add_argument("--config", default=str(ROOT_DIR / "config.json"), help="配置文件路径")
    parser.add_argument("--limit", type=int, default=0, help="限制常规 RSS 最多处理篇数（0=使用 config.json）")
    parser.add_argument("--lookback-hours", type=int, default=0, help="回溯小时数（0=使用 config.json）")
    parser.add_argument("--dry-run", action="store_true", help="免 API Key 本地全链路测试（不写入正式 state.json）")
    args = parser.parse_args()

    cfg = load_json(Path(args.config), {})
    lookback_hours = args.lookback_hours or int(cfg.get("lookback_hours", 192))
    max_new = args.limit or int(cfg.get("max_new_articles_per_run", 8))
    max_per_source = int(cfg.get("max_per_source_per_run", 1))
    min_score = float(cfg.get("min_score_to_publish", 7.2))
    max_archive = int(cfg.get("max_items_in_feed", 60))
    min_for_synthesis = int(cfg.get("min_articles_for_synthesis", 3))
    timeout = int(cfg.get("request_timeout_sec", 18))
    taste_profile = cfg.get("taste_profile", "")
    passthrough_keywords: list[str] = cfg.get("passthrough_sources", ["TE Weekly"])
    xyz_podcast_ids: list[str] = cfg.get("xiaoyuzhou_podcast_ids", [])
    seed_xyz_episodes: list[dict[str, Any]] = cfg.get("seed_xiaoyuzhou_episodes", [])

    llm_cfg = None
    if not args.dry_run:
        llm_cfg = detect_llm_provider()
        print(f"[INFO] 已启用 AI 引擎: provider={llm_cfg['provider']}, model={llm_cfg['model']}")
    else:
        print("[INFO] 运行于 --dry-run 免 Key 验证模式")

    state = load_json(STATE_PATH, {"seen_ids": []})
    seen_ids: set[str] = set() if args.dry_run else set(state.get("seen_ids", []))
    archived_items: list[dict[str, Any]] = [] if args.dry_run else load_json(ARCHIVE_PATH, [])
    existing_vault: dict[str, Any] = {} if args.dry_run else load_json(EXPR_VAULT_PATH, {})

    # 计算历史种子外刊的排序锚点：排在当前已归档条目的紧后方（同时保持距今 < 7 天，避免任何 RSS 阅读器当作陈旧条目隐藏）
    now_ts = time.time()
    if archived_items:
        oldest_current = min(float(it.get("published_ts") or now_ts) for it in archived_items)
        anchor_after_ts = max(oldest_current - 3600.0, now_ts - 6 * 86400.0)
    else:
        anchor_after_ts = now_ts - 3600.0

    # 1. 原生抓取小宇宙《另辟西径》种子单集与最新单集中的『本期外刊』
    xyz_articles: list[dict[str, Any]] = []
    xyz_skipped: list[dict[str, str]] = []
    if seed_xyz_episodes or xyz_podcast_ids:
        print("[INFO] 开始追踪小宇宙播客『本期外刊』清单...")
        xyz_articles, xyz_skipped = harvest_xiaoyuzhou_episodes(
            seed_episodes=seed_xyz_episodes,
            podcast_ids=xyz_podcast_ids,
            seen_ids=seen_ids,
            lookback_hours=lookback_hours,
            anchor_after_ts=anchor_after_ts,
            timeout=timeout,
        )

    # 2. 并发抓取 OPML 常规订阅源新文章
    feeds = load_opml_feeds(args.opml)
    print(f"[INFO] 从 OPML 加载了 {len(feeds)} 个订阅源，开始并发抓取最近 {lookback_hours} 小时新文章...")

    candidates: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        fut_map = {
            pool.submit(
                fetch_feed_entries,
                fm,
                seen_ids,
                lookback_hours,
                max_per_source,
                timeout,
            ): fm
            for fm in feeds
        }
        for fut in as_completed(fut_map):
            entries = fut.result()
            if entries:
                candidates.extend(entries)

    # 去除与播客外刊 URL ID 重复的候选
    xyz_ids = {a["id"] for a in xyz_articles}
    candidates = [c for c in candidates if c["id"] not in xyz_ids]
    candidates.sort(
        key=lambda x: (
            1 if any(k in x["source"] for k in ("TE Weekly", "另辟西径")) else 0,
            x["published_ts"],
        ),
        reverse=True,
    )
    to_process = xyz_articles + candidates[:max_new]
    if args.dry_run and args.limit > 0:
        to_process = to_process[: args.limit]
    print(
        f"[INFO] 本轮待精读队列共 {len(to_process)} 篇（其中《另辟西径》本期外刊 {len(xyz_articles)} 篇，常规 RSS {len(to_process) - len(xyz_articles)} 篇）。"
    )

    newly_accepted: list[dict[str, Any]] = []
    error_samples: list[str] = []

    if args.dry_run:
        for art in to_process:
            seen_ids.add(art["id"])
            art["item_type"] = "close_reading"
            art["digest"] = make_mock_digest(art)
            newly_accepted.append(art)
    else:
        valid_to_process: list[dict[str, Any]] = []
        for art in to_process:
            if any(pk.lower() in art["source"].lower() for pk in passthrough_keywords):
                print(
                    f"  [原味直达] [{art['source']}] {art['original_title']} "
                    f"(保留原作者完整正文 {len(art.get('plain_text') or '')} 字)"
                )
                art["passthrough"] = True
                art["item_type"] = "passthrough"
                art["digest"] = {"score": 9.5, "category": "原味专栏", "zh_title": art["original_title"]}
                seen_ids.add(art["id"])
                newly_accepted.append(art)
                continue
            if len(art.get("plain_text") or "") < 120:
                print(f"  [跳过短文] [{art['source']}] {art['original_title'][:45]}")
                seen_ids.add(art["id"])
            else:
                valid_to_process.append(art)

        workers = 3 if (llm_cfg and llm_cfg.get("provider_label") == "deepseek") else 1
        with ThreadPoolExecutor(max_workers=workers) as ai_pool:
            fut_to_art = {}
            for idx_s, art in enumerate(valid_to_process):
                if workers == 1 and idx_s > 0:
                    time.sleep(6)
                fut_to_art[ai_pool.submit(call_llm_digest, art, taste_profile, llm_cfg, error_samples)] = art  # type: ignore[arg-type]

            for idx, fut in enumerate(as_completed(fut_to_art), 1):
                art = fut_to_art[fut]
                digest = fut.result()
                if not digest:
                    print(f"  [{idx}/{len(valid_to_process)}] [稍后重试] [{art['source']}] {art['original_title'][:45]}")
                    continue
                seen_ids.add(art["id"])
                score = float(digest.get("score", 0.0))
                is_spam = bool(digest.get("is_spam_or_ad", False))
                is_curated = bool(art.get("curated_by_podcast"))
                if is_spam or (not is_curated and score < min_score):
                    print(f"  [{idx}/{len(valid_to_process)}] [淘汰 {score:.1f}] {art['original_title'][:45]}")
                    continue
                print(
                    f"  [{idx}/{len(valid_to_process)}] [入选 ⭐{score:.1f} | {art['source']}] "
                    f"{digest.get('zh_title')}"
                )
                art["item_type"] = "close_reading"
                art["digest"] = digest
                newly_accepted.append(art)

    site_url = os.environ.get(
        "SITE_BASE_URL", "https://thomas002fu-gif.github.io/ai-capy-digest"
    ).rstrip("/")
    feed_url = f"{site_url}/feed.xml"

    # 当单次新入选深度文章 >= min_for_synthesis 时，自动合成《跨刊主线综述》
    non_passthrough_new = sorted(
        [it for it in newly_accepted if not it.get("passthrough")],
        key=lambda x: float(x.get("published_ts") or 0),
        reverse=True,
    )
    synthesis_created = False
    if not args.dry_run and llm_cfg and len(non_passthrough_new) >= min_for_synthesis:
        all_podcast_curated = all(bool(it.get("curated_by_podcast")) for it in non_passthrough_new)
        if all_podcast_curated:
            vols = sorted({(it.get("provenance") or {}).get("episode_vol", "") for it in non_passthrough_new if (it.get("provenance") or {}).get("episode_vol")})
            vol_str = "/".join(vols)
            scope_short = f"另辟西径{vol_str}外刊主线" if vol_str else "另辟西径外刊主线"
            scope_label = f"《另辟西径》{vol_str} 本期外刊跨篇综述" if vol_str else "《另辟西径》本期外刊跨篇综述"
        else:
            scope_short = "跨刊主线"
            scope_label = "跨刊主线综述"

        print(f"[INFO] 本批新入选 {len(non_passthrough_new)} 篇深度文章，开始合成《{scope_label}》...")
        syn_digest = call_llm_cross_synthesis(non_passthrough_new, llm_cfg, error_samples)
        if syn_digest and syn_digest.get("zh_title"):
            syn_seed = "syn-" + "-".join(sorted(it["id"] for it in non_passthrough_new))
            syn_id = hashlib.sha1(syn_seed.encode("utf-8")).hexdigest()[:16]
            top_ts = max(float(it.get("published_ts") or 0) for it in non_passthrough_new) + 30.0
            members = []
            for it in non_passthrough_new:
                prov = it.get("provenance") or {}
                members.append({
                    "id": it["id"],
                    "source": it["source"],
                    "original_title": it["original_title"],
                    "zh_title": it["digest"].get("zh_title") or it["original_title"],
                    "link": it["link"],
                    "central_claim": it["digest"].get("central_claim") or "",
                    "episode_title": prov.get("episode_title") or "",
                    "episode_url": prov.get("episode_url") or "",
                })
            syn_item: dict[str, Any] = {
                "id": syn_id,
                "item_type": "synthesis",
                "passthrough": False,
                "source": scope_short,
                "synthesis_scope_short": scope_short,
                "synthesis_scope_label": scope_label,
                "group": "00_跨刊主线综述",
                "original_title": syn_digest.get("en_subtitle") or syn_digest.get("zh_title"),
                "link": f"{site_url}/#item-{syn_id}",
                "published_ts": top_ts,
                "published_iso": datetime.fromtimestamp(top_ts, tz=timezone.utc).isoformat(),
                "clean_html": "",
                "plain_text": syn_digest.get("summary_line") or syn_digest.get("central_claim") or "",
                "fulltext_fetched": False,
                "audio_enclosure": None,
                "ext_links": [],
                "member_articles": members,
                "digest": syn_digest,
            }
            newly_accepted.insert(0, syn_item)
            synthesis_created = True
            print(f"  [{scope_short} ⭐] 《{syn_digest.get('zh_title')}》 ({syn_digest.get('en_subtitle', '')})")

    merged_map: dict[str, dict[str, Any]] = {}
    for it in newly_accepted + archived_items:
        if it["id"] not in merged_map:
            merged_map[it["id"]] = it
    final_items = sorted(
        merged_map.values(),
        key=lambda x: float(x.get("published_ts", 0)),
        reverse=True,
    )[:max_archive]

    updated_vault = update_expression_vault(existing_vault, final_items, site_url=site_url)
    total_expr_count = int(updated_vault.get("totalExpressions") or 0)
    archive_api = build_archive_api_payload(
        final_items,
        total_expressions=total_expr_count,
        site_url=site_url,
        feed_url=feed_url,
    )

    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    feed_title = cfg.get("feed_title", "另辟西径同频 · 外刊深度精读内参")
    feed_desc = cfg.get("feed_description", "")

    rss_xml = build_rss_xml(
        final_items,
        feed_title=feed_title,
        feed_description=feed_desc,
        site_url=site_url,
        feed_url=feed_url,
    )
    index_html = build_index_html(
        final_items,
        feed_title=feed_title,
        feed_description=feed_desc,
        total_expressions=total_expr_count,
    )
    expressions_html = build_expressions_html(updated_vault, feed_title=feed_title)

    if args.dry_run:
        dry_xml = DOCS_DIR / "feed_preview_dryrun.xml"
        dry_html = DOCS_DIR / "index_preview_dryrun.html"
        dry_expr = DOCS_DIR / "expressions_preview_dryrun.html"
        dry_xml.write_text(rss_xml, encoding="utf-8")
        dry_html.write_text(index_html, encoding="utf-8")
        dry_expr.write_text(expressions_html, encoding="utf-8")
        print(
            f"[DONE] Dry-run 验证成功！已生成预览文件：\n"
            f"  - {dry_xml}\n  - {dry_html}\n  - {dry_expr}"
        )
    else:
        FEED_XML_PATH.write_text(rss_xml, encoding="utf-8")
        INDEX_HTML_PATH.write_text(index_html, encoding="utf-8")
        EXPRESSIONS_HTML_PATH.write_text(expressions_html, encoding="utf-8")
        save_json(STATE_PATH, {"seen_ids": list(seen_ids)[-2000:]})
        save_json(ARCHIVE_PATH, final_items)
        save_json(EXPR_VAULT_PATH, updated_vault)
        API_DIR.mkdir(parents=True, exist_ok=True)
        save_json(API_DIR / "archive.json", archive_api)
        save_json(API_DIR / "expressions.json", updated_vault)

        readme_updated = sync_readme_archive(README_PATH, archive_api)
        save_json(
            DOCS_DIR / "run_report.json",
            {
                "version": "v6.1-xiaoyuzhou-foreign-articles",
                "provider": llm_cfg.get("provider_label", llm_cfg["provider"]) if llm_cfg else "dry_run",
                "primary_model": llm_cfg.get("model", "") if llm_cfg else "",
                "models_used": sorted({it["digest"].get("model_used", "passthrough") for it in newly_accepted}),
                "xiaoyuzhou_foreign_found": len(xyz_articles),
                "xiaoyuzhou_skipped_restricted": xyz_skipped,
                "candidates_found": len(candidates),
                "attempted": len(to_process),
                "newly_accepted": len(newly_accepted),
                "synthesis_created": synthesis_created,
                "total_in_feed": len(final_items),
                "total_expressions_in_vault": total_expr_count,
                "readme_synced": readme_updated,
                "error_samples": error_samples,
            },
        )
        print(
            f"[DONE] 本次新增 {len(newly_accepted)} 条（含跨刊主线={synthesis_created}），"
            f"当前 RSS 共 {len(final_items)} 条，累计表达库 {total_expr_count} 条，README 同步={readme_updated}。\n"
            f"  - RSS 输出: {FEED_XML_PATH}\n"
            f"  - 网页主页: {INDEX_HTML_PATH}\n"
            f"  - 表达功能库: {EXPRESSIONS_HTML_PATH}"
        )


if __name__ == "__main__":
    main()
