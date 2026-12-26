"""
主控流水线（v7 · 高信噪比隔日精选 + 完全去标识化版）：
1. 读取 feeds.opml 订阅源 + 延伸专题书单外刊；
2. 并发提取网页完整正文，仅保留高分（>= 8.2 分）立论扎实的长文（每轮常规源最多精选 3 篇，宁缺毋滥，拒绝噪音）；
3. 生成结构化中文精读（事实与机制梳理、重点原段双语、保留意见、后续观察线索、独立新写例句与微论证造句段落）；
4. 输出 docs/feed.xml、docs/index.html、docs/expressions.html、docs/api/*.json，并自动同步 README.md 归档表。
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
from xiaoyuzhou_harvester import harvest_curated_foreign_articles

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
    """用于本地 --dry-run（免 API Key）验证本地抓取、正文清洗与 Capy Reader XML 结构。"""
    preview = (article.get("plain_text") or "")[:160].replace("\n", " ")
    return {
        "score": 8.8,
        "is_spam_or_ad": False,
        "category": "思考",
        "zh_title": "测试命题与正文抽取验证",
        "reading_minutes": max(3, len(article.get("plain_text") or "") // 1200),
        "lead_scene": f"成功抓取并清洗正文 {len(article.get('plain_text') or '')} 字符（网页穿透={article.get('fulltext_fetched')}）。开头片段：{preview}",
        "central_claim": "当信息抓取与高门槛筛选在云端自动完成，碎片阅读时间就能集中在真正值得推敲的论证与语言上。",
        "sections": [
            {
                "heading": "把筛选成本挡在打开阅读器之前",
                "body": "摘要源与专题外刊经过全文穿透补全后，不再需要频繁跳转外部浏览器。低于 8.2 分的普通文章直接在此阶段拦截。",
            }
        ],
        "bilingual_paragraphs": [],
        "reservation": "Dry-run 模式仅验证本地管线结构与深浅色排版，未调用线上大模型。",
        "what_to_watch": ["观察隔日精选推送节奏下阅读负担与完成度的变化。"],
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
            "paragraph_en": "Whether the new workflow saves time **hinges on** strict filtering rules.",
            "paragraph_zh": "新流程能否节省时间，取决于严格的筛选规则。",
            "logic_note": "**Hinges on** 直接点出决定流程成败的核心前提。",
        },
    }


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Personal Deep Reading Digest Builder (v7)")
    parser.add_argument("--opml", default=str(ROOT_DIR / "feeds.opml"), help="输入 OPML 路径")
    parser.add_argument("--config", default=str(ROOT_DIR / "config.json"), help="配置文件路径")
    parser.add_argument("--limit", type=int, default=0, help="限制常规 RSS 最多处理篇数（0=使用 config.json）")
    parser.add_argument("--lookback-hours", type=int, default=0, help="回溯小时数（0=使用 config.json）")
    parser.add_argument("--dry-run", action="store_true", help="免 API Key 本地全链路测试（不写入正式 state.json）")
    args = parser.parse_args()

    cfg = load_json(Path(args.config), {})
    lookback_hours = args.lookback_hours or int(cfg.get("lookback_hours", 96))
    max_new = args.limit or int(cfg.get("max_new_articles_per_run", 3))
    max_per_source = int(cfg.get("max_per_source_per_run", 1))
    min_score = float(cfg.get("min_score_to_publish", 8.2))
    max_archive = int(cfg.get("max_items_in_feed", 25))
    min_for_synthesis = int(cfg.get("min_articles_for_synthesis", 3))
    timeout = int(cfg.get("request_timeout_sec", 18))
    taste_profile = cfg.get("taste_profile", "")
    passthrough_keywords: list[str] = cfg.get("passthrough_sources", [])
    curated_show_ids: list[str] = cfg.get("curated_show_ids", [])
    seed_curated_episodes: list[dict[str, Any]] = cfg.get("seed_curated_episodes", [])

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

    now_ts = time.time()
    if archived_items:
        oldest_current = min(float(it.get("published_ts") or now_ts) for it in archived_items)
        anchor_after_ts = max(oldest_current - 3600.0, now_ts - 6 * 86400.0)
    else:
        anchor_after_ts = now_ts - 3600.0

    # 1. 抓取专题延伸书单中的未处理外刊
    curated_articles: list[dict[str, Any]] = []
    curated_skipped: list[dict[str, str]] = []
    if seed_curated_episodes or curated_show_ids:
        curated_articles, curated_skipped = harvest_curated_foreign_articles(
            seed_episodes=seed_curated_episodes,
            show_ids=curated_show_ids,
            seen_ids=seen_ids,
            lookback_hours=lookback_hours,
            anchor_after_ts=anchor_after_ts,
            timeout=timeout,
        )

    # 2. 并发抓取 OPML 常规订阅源新文章（多抓候选后按质量严选，单轮最多只留 max_new 篇精品！）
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

    curated_ids = {a["id"] for a in curated_articles}
    candidates = [c for c in candidates if c["id"] not in curated_ids]
    candidates.sort(key=lambda x: x["published_ts"], reverse=True)

    # 最多评估 max_new * 2 篇候选，最终严格只录取评分 >= min_score 的前 max_new 篇常规源精品（拒绝噪音堆积）
    eval_pool = candidates[: max_new * 2]
    to_process = curated_articles + eval_pool
    if args.dry_run and args.limit > 0:
        to_process = to_process[: args.limit]
    print(
        f"[INFO] 本轮候选评估 {len(to_process)} 篇（专题外刊 {len(curated_articles)} 篇，常规候选 {len(eval_pool)} 篇；常规源最多择优录取 {max_new} 篇 >= {min_score} 分精品）。"
    )

    newly_accepted_curated: list[dict[str, Any]] = []
    newly_accepted_regular: list[dict[str, Any]] = []
    error_samples: list[str] = []

    if args.dry_run:
        for art in to_process:
            seen_ids.add(art["id"])
            art["item_type"] = "close_reading"
            art["digest"] = make_mock_digest(art)
            newly_accepted_regular.append(art)
    else:
        valid_to_process: list[dict[str, Any]] = []
        for art in to_process:
            if passthrough_keywords and any(pk.lower() in art["source"].lower() for pk in passthrough_keywords):
                art["passthrough"] = True
                art["item_type"] = "passthrough"
                art["digest"] = {"score": 9.0, "category": "原文直达", "zh_title": art["original_title"]}
                seen_ids.add(art["id"])
                newly_accepted_regular.append(art)
                continue
            if len(art.get("plain_text") or "") < 200:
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
                    print(f"  [{idx}/{len(valid_to_process)}] [未达严选线 {score:.1f} < {min_score}] {art['original_title'][:45]}")
                    continue
                print(
                    f"  [{idx}/{len(valid_to_process)}] [入选 ⭐{score:.1f} | {art['source']}] "
                    f"{digest.get('zh_title')}"
                )
                art["item_type"] = "close_reading"
                art["digest"] = digest
                if is_curated:
                    newly_accepted_curated.append(art)
                else:
                    newly_accepted_regular.append(art)

        # 常规源按分数择优截断，单次最多只推 max_new 篇最高分精品
        newly_accepted_regular.sort(key=lambda x: float(x["digest"].get("score", 0.0)), reverse=True)
        newly_accepted_regular = newly_accepted_regular[:max_new]

    newly_accepted = newly_accepted_curated + newly_accepted_regular

    site_url = os.environ.get(
        "SITE_BASE_URL", "https://thomas002fu-gif.github.io/ai-capy-digest"
    ).rstrip("/")
    feed_url = f"{site_url}/feed.xml"

    non_passthrough_new = sorted(
        [it for it in newly_accepted if not it.get("passthrough")],
        key=lambda x: float(x.get("published_ts") or 0),
        reverse=True,
    )
    synthesis_created = False
    if not args.dry_run and llm_cfg and len(non_passthrough_new) >= min_for_synthesis:
        print(f"[INFO] 本期入选 {len(non_passthrough_new)} 篇高分文章，开始合成《跨篇主线综述》...")
        syn_digest = call_llm_cross_synthesis(non_passthrough_new, llm_cfg, error_samples)
        if syn_digest and syn_digest.get("zh_title"):
            syn_seed = "syn-" + "-".join(sorted(it["id"] for it in non_passthrough_new))
            syn_id = hashlib.sha1(syn_seed.encode("utf-8")).hexdigest()[:16]
            top_ts = max(float(it.get("published_ts") or 0) for it in non_passthrough_new) + 30.0
            members = [
                {
                    "id": it["id"],
                    "source": it["source"],
                    "original_title": it["original_title"],
                    "zh_title": it["digest"].get("zh_title") or it["original_title"],
                    "link": it["link"],
                    "central_claim": it["digest"].get("central_claim") or "",
                }
                for it in non_passthrough_new
            ]
            syn_item: dict[str, Any] = {
                "id": syn_id,
                "item_type": "synthesis",
                "passthrough": False,
                "source": "跨篇主线",
                "synthesis_scope_short": "跨篇主线",
                "synthesis_scope_label": "跨篇主线综述",
                "group": "00_跨篇主线综述",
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
            print(f"  [跨篇主线 ⭐] 《{syn_digest.get('zh_title')}》")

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
    feed_title = cfg.get("feed_title", "外刊与深度阅读内参")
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
        print(f"[DONE] Dry-run 验证成功！")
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
                "version": "v7-lean-deidentified",
                "provider": llm_cfg.get("provider_label", llm_cfg["provider"]) if llm_cfg else "dry_run",
                "primary_model": llm_cfg.get("model", "") if llm_cfg else "",
                "models_used": sorted({it["digest"].get("model_used", "") for it in newly_accepted if it.get("digest")}),
                "curated_foreign_found": len(curated_articles),
                "curated_skipped_restricted": curated_skipped,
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
            f"[DONE] 本次新增 {len(newly_accepted)} 条，当前精选归档共 {len(final_items)} 条，累计表达库 {total_expr_count} 条。"
        )


if __name__ == "__main__":
    main()
