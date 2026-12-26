"""
主控流水线：
1. 读取 feeds.opml 中的严选订阅源
2. 增量并发抓取新文章（摘要源自动穿透抓取网页完整正文）
3. 调用 AI 按《另辟西径》审美打分过滤（淘汰 < 7.0 分的水文/广告）并生成中文精读导读卡
4. 输出 Capy Reader 专属的 docs/feed.xml 与 docs/index.html，并持久化去重状态 docs/state.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from ai_reader import call_llm_digest, detect_llm_provider
from extractor import fetch_feed_entries, load_opml_feeds
from rss_builder import build_index_html, build_rss_xml

ROOT_DIR = Path(__file__).resolve().parent.parent
DOCS_DIR = ROOT_DIR / "docs"
STATE_PATH = DOCS_DIR / "state.json"
ARCHIVE_PATH = DOCS_DIR / "items_archive.json"
FEED_XML_PATH = DOCS_DIR / "feed.xml"
INDEX_HTML_PATH = DOCS_DIR / "index.html"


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
    """用于本地 --dry-run（免 API Key）验证抓取、正文清洗与 Capy Reader XML 结构。"""
    preview = (article.get("plain_text") or "")[:180].replace("\n", " ")
    return {
        "score": 8.8,
        "is_spam_or_ad": False,
        "category": "职场校准",
        "zh_title": f"[测试预览] {article['original_title'][:20]}",
        "reading_minutes": max(3, len(article.get("plain_text") or "") // 1200),
        "one_liner": "（Dry-Run 模拟导读）配置 API Key 后，这里会显示 AI 提炼的一句话反直觉核心洞察。",
        "key_points": [
            f"正文抓取验证：成功提取纯净文本 {len(article.get('plain_text') or '')} 字符（网页穿透补全={article.get('fulltext_fetched')}）。",
            f"原文开头预览：{preview}...",
            "Capy Reader 体验：上方看 25 秒中文精读导读卡，感兴趣直接往下滑即可无缝阅读完整原文。",
        ],
        "golden_quote": "",
        "action_takeaway": "在 GitHub Secrets 中填入免费的 GEMINI_API_KEY 或 DEEPSEEK_API_KEY 即可开启每日自动真 AI 精读。",
        "who_should_read": "适合用于测试 Capy Reader 导入 feed.xml 后的原生深浅色排版效果。",
    }


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="AI Capy Reader Daily Digest Builder")
    parser.add_argument("--opml", default=str(ROOT_DIR / "feeds.opml"), help="输入 OPML 路径")
    parser.add_argument("--config", default=str(ROOT_DIR / "config.json"), help="配置文件路径")
    parser.add_argument("--limit", type=int, default=0, help="限制本次最多处理篇数（0=使用 config.json）")
    parser.add_argument("--lookback-hours", type=int, default=0, help="回溯小时数（0=使用 config.json）")
    parser.add_argument("--dry-run", action="store_true", help="免 API Key 本地全链路测试（不写入正式 state.json）")
    args = parser.parse_args()

    cfg = load_json(Path(args.config), {})
    lookback_hours = args.lookback_hours or int(cfg.get("lookback_hours", 72))
    max_new = args.limit or int(cfg.get("max_new_articles_per_run", 12))
    max_per_source = int(cfg.get("max_per_source_per_run", 2))
    min_score = float(cfg.get("min_score_to_publish", 7.0))
    max_archive = int(cfg.get("max_items_in_feed", 60))
    timeout = int(cfg.get("request_timeout_sec", 15))
    taste_profile = cfg.get("taste_profile", "")
    passthrough_keywords: list[str] = cfg.get("passthrough_sources", ["TE Weekly"])

    llm_cfg = None
    if not args.dry_run:
        llm_cfg = detect_llm_provider()
        print(f"[INFO] 已启用 AI 引擎: provider={llm_cfg['provider']}, model={llm_cfg['model']}")
    else:
        print("[INFO] 运行于 --dry-run 免 Key 验证模式")

    state = load_json(STATE_PATH, {"seen_ids": []})
    seen_ids: set[str] = set() if args.dry_run else set(state.get("seen_ids", []))
    archived_items: list[dict[str, Any]] = [] if args.dry_run else load_json(ARCHIVE_PATH, [])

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

    # 优先确保低频王牌周刊（TE Weekly / 另辟西径）一旦更新必进本轮队列，其余按发布时间倒序
    candidates.sort(
        key=lambda x: (
            1 if any(k in x["source"] for k in ("TE Weekly", "另辟西径")) else 0,
            x["published_ts"],
        ),
        reverse=True,
    )
    to_process = candidates[:max_new]
    print(f"[INFO] 共发现 {len(candidates)} 篇未处理新文章，本次将精读前 {len(to_process)} 篇。")

    newly_accepted: list[dict[str, Any]] = []
    error_samples: list[str] = []

    if args.dry_run:
        for art in to_process:
            seen_ids.add(art["id"])
            art["digest"] = make_mock_digest(art)
            newly_accepted.append(art)
    else:
        valid_to_process: list[dict[str, Any]] = []
        for art in to_process:
            if any(pk.lower() in art["source"].lower() for pk in passthrough_keywords):
                print(f"  [原味直达] [{art['source']}] {art['original_title']} (保留原作者完整正文 {len(art.get('plain_text') or '')} 字)")
                art["passthrough"] = True
                art["digest"] = {"score": 9.5, "category": "原味专栏", "zh_title": art["original_title"]}
                seen_ids.add(art["id"])
                newly_accepted.append(art)
                continue
            if len(art.get("plain_text") or "") < 120:
                print(f"  [跳过短文] [{art['source']}] {art['original_title'][:45]}")
                seen_ids.add(art["id"])
            else:
                valid_to_process.append(art)

        # DeepSeek 支持高并发 (3线程极速完成)；Gemini 免费层采用单线程带间隔防 429
        workers = 3 if (llm_cfg and llm_cfg.get("provider_label") == "deepseek") else 1
        with ThreadPoolExecutor(max_workers=workers) as ai_pool:
            fut_to_art = {}
            for idx_s, art in enumerate(valid_to_process):
                if workers == 1 and idx_s > 0:
                    import time as _time
                    _time.sleep(6)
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
                if is_spam or score < min_score:
                    print(f"  [{idx}/{len(valid_to_process)}] [淘汰 {score:.1f}] {art['original_title'][:45]}")
                    continue
                print(
                    f"  [{idx}/{len(valid_to_process)}] [入选 ⭐{score:.1f} | {digest.get('model_used','')}] "
                    f"{digest.get('zh_title')}"
                )
                art["digest"] = digest
                newly_accepted.append(art)

    # 合并新入选文章与历史归档，去重并保留最近 max_archive 篇
    merged_map: dict[str, dict[str, Any]] = {}
    for it in newly_accepted + archived_items:
        if it["id"] not in merged_map:
            merged_map[it["id"]] = it
    final_items = sorted(
        merged_map.values(),
        key=lambda x: float(x.get("published_ts", 0)),
        reverse=True,
    )[:max_archive]

    site_url = os.environ.get("SITE_BASE_URL", "https://github.com").rstrip("/")
    feed_url = f"{site_url}/feed.xml" if site_url != "https://github.com" else ""

    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    rss_xml = build_rss_xml(
        final_items,
        feed_title=cfg.get("feed_title", "另辟西径同频 · AI 外刊深度精读内参"),
        feed_description=cfg.get("feed_description", ""),
        site_url=site_url,
        feed_url=feed_url,
    )
    index_html = build_index_html(
        final_items,
        feed_title=cfg.get("feed_title", "另辟西径同频 · AI 外刊深度精读内参"),
        feed_description=cfg.get("feed_description", ""),
    )

    if args.dry_run:
        dry_xml = DOCS_DIR / "feed_preview_dryrun.xml"
        dry_html = DOCS_DIR / "index_preview_dryrun.html"
        dry_xml.write_text(rss_xml, encoding="utf-8")
        dry_html.write_text(index_html, encoding="utf-8")
        print(f"[DONE] Dry-run 验证成功！已生成预览文件：\n  - {dry_xml}\n  - {dry_html}")
    else:
        FEED_XML_PATH.write_text(rss_xml, encoding="utf-8")
        INDEX_HTML_PATH.write_text(index_html, encoding="utf-8")
        # 仅保留最近 2000 条 seen_ids 防止无限膨胀
        save_json(STATE_PATH, {"seen_ids": list(seen_ids)[-2000:]})
        save_json(ARCHIVE_PATH, final_items)
        save_json(
            DOCS_DIR / "run_report.json",
            {
                "provider": llm_cfg.get("provider_label", llm_cfg["provider"]) if llm_cfg else "dry_run",
                "primary_model": llm_cfg.get("model", "") if llm_cfg else "",
                "models_used": sorted({it["digest"].get("model_used", "passthrough") for it in newly_accepted}),
                "candidates_found": len(candidates),
                "attempted": len(to_process),
                "newly_accepted": len(newly_accepted),
                "total_in_feed": len(final_items),
                "error_samples": error_samples,
            },
        )
        print(
            f"[DONE] 本次新增入选 {len(newly_accepted)} 篇，当前 RSS 共 {len(final_items)} 篇。\n"
            f"  - RSS 输出: {FEED_XML_PATH}\n  - 网页预览: {INDEX_HTML_PATH}"
        )


if __name__ == "__main__":
    main()
