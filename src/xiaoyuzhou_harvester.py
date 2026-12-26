"""
小宇宙播客（如《另辟西径》）『本期外刊』原生追踪与来源标记提取器：
1. 直接解析 www.xiaoyuzhoufm.com 节目页与播客主页的 __NEXT_DATA__（无需依赖易 403 的第三方 RSS 代理）；
2. 支持指定历史单集种子（如 VOL72、VOL75）与后续新单集自动发现；
3. 自动从 Shownotes 的『本期外刊』区块提取每篇外刊链接、原刊名称与标题，穿透抓取完整英文正文，并注入完整的来源溯源标签（provenance）。
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import requests
from bs4 import BeautifulSoup

from extractor import USER_AGENT, fetch_webpage_article, make_article_id

DOMAIN_PUB_MAP: dict[str, str] = {
    "linkedin.com": "LinkedIn",
    "brainzmagazine.com": "Brainz Magazine",
    "welcometothejungle.com": "Welcome to the Jungle",
    "walayance.com": "Cecile Hemery's Blog",
    "simplypsychology.org": "Simply Psychology",
    "apa.org": "APA",
    "psyche.co": "Psyche",
    "aeon.co": "Aeon",
    "hbr.org": "Harvard Business Review",
    "psychologytoday.com": "Psychology Today",
    "greatergood.berkeley.edu": "Greater Good Magazine",
    "themarginalian.org": "The Marginalian",
    "theatlantic.com": "The Atlantic",
    "newyorker.com": "The New Yorker",
    "nytimes.com": "The New York Times",
    "economist.com": "The Economist",
    "ft.com": "Financial Times",
    "bbc.com": "BBC",
    "theguardian.com": "The Guardian",
    "medium.com": "Medium",
    "substack.com": "Substack",
}

PUB_TYPO_FIXES: dict[str, str] = {
    "simply psycology": "Simply Psychology",
    "simply psychology": "Simply Psychology",
}

SKIP_LINK_PATTERNS = re.compile(
    r"(xiaoyuzhoufm\.com|apple\.com|ximalaya\.com|bilibili\.com|weibo\.com|music\.163\.com|xiaohongshu\.com|weixin\.qq\.com)",
    re.I,
)

TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "s", "fbclid", "gclid", "mc_cid", "mc_eid",
}


def clean_article_url(raw_url: str) -> str:
    url = (raw_url or "").strip()
    if not url.startswith(("http://", "https://")):
        return ""
    parsed = urlparse(url)
    kept_qs = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True) if k.lower() not in TRACKING_PARAMS]
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path, parsed.params, urlencode(kept_qs), ""))


def infer_pub_from_domain(url: str) -> str:
    host = urlparse(url).netloc.lower().removeprefix("www.")
    for dom, name in DOMAIN_PUB_MAP.items():
        if host == dom or host.endswith("." + dom):
            return name
    parts = host.split(".")
    return parts[0].capitalize() if parts else "外刊精选"


def normalize_pub_label(raw_label: str, url: str) -> str:
    txt = re.sub(r"（.*?）|\(.*?\)", "", raw_label or "").strip()
    txt = txt.strip("—-–:：|｜ \t\n")
    if not txt or len(txt) > 36 or txt.startswith("http") or "www." in txt.lower():
        return infer_pub_from_domain(url)
    fixed = PUB_TYPO_FIXES.get(txt.lower())
    return fixed or txt


def parse_iso_ts(iso_str: str) -> float:
    if not iso_str:
        return time.time()
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return dt.timestamp()
    except Exception:
        return time.time()


def extract_vol_tag(ep_title: str) -> str:
    m = re.search(r"(VOL\.?\s*\d+|EP\.?\s*\d+|#\d+)", ep_title or "", re.I)
    if m:
        return re.sub(r"\s+", "", m.group(1)).upper()
    return (ep_title or "精选")[:10].strip()


def _parse_shownotes_foreign_links(shownotes_html: str) -> list[dict[str, str]]:
    """从节目 Shownotes HTML 段落结构中精准提取『本期外刊』区块内的所有外部文章链接与来源刊名。"""
    if not shownotes_html:
        return []

    soup = BeautifulSoup(shownotes_html, "lxml")
    blocks = soup.find_all(["p", "li"])

    in_foreign_section = False
    candidate_blocks: list[Any] = []
    for blk in blocks:
        txt = re.sub(r"\s+", " ", blk.get_text(" ", strip=True))
        if not txt:
            continue
        if re.search(r"本期外刊|外刊推荐|外刊清单", txt) and not blk.find("a", class_="timestamp"):
            in_foreign_section = True
            if blk.find("a", href=True):
                candidate_blocks.append(blk)
            continue
        if in_foreign_section:
            if re.search(r"^(?:📝|🎵|🎬|📕|🙋|⏳|✨|本期提及|BGM|海报图源|小红书|听友群|感谢大家)", txt):
                break
            candidate_blocks.append(blk)

    if not candidate_blocks:
        candidate_blocks = blocks

    extracted: list[dict[str, str]] = []
    seen_urls: set[str] = set()

    for blk in candidate_blocks:
        blk_txt = re.sub(r"\s+", " ", blk.get_text(" ", strip=True))
        for a_tag in blk.find_all("a", href=True):
            if "timestamp" in (a_tag.get("class") or []):
                continue
            clean_u = clean_article_url(a_tag["href"])
            if not clean_u or SKIP_LINK_PATTERNS.search(clean_u) or clean_u in seen_urls:
                continue
            seen_urls.add(clean_u)

            anchor_txt = re.sub(r"\s+", " ", a_tag.get_text(" ", strip=True))
            idx = blk_txt.find(anchor_txt) if anchor_txt else -1
            prev_label = blk_txt[:idx] if idx > 0 else ""
            prev_label = re.sub(r"^.*?本期外刊[：:\s]*", "", prev_label).strip()

            origin_pub = normalize_pub_label(prev_label, clean_u)
            is_domain_anchor = bool(re.match(r"^(https?://)?(www\.)?[a-z0-9.-]+\.[a-z]{2,}/?$", anchor_txt, re.I))
            hint_title = "" if is_domain_anchor else anchor_txt

            extracted.append({
                "url": clean_u,
                "origin_pub": origin_pub,
                "hint_title": hint_title,
            })

    return extracted


def discover_podcast_recent_eids(podcast_id: str, lookback_hours: int = 192, timeout: int = 18) -> list[str]:
    """直接从小宇宙播客主页发现最近 lookback_hours 小时内更新的单集 eid，用于未来新节目自动追踪。"""
    if not podcast_id:
        return []
    url = f"https://www.xiaoyuzhoufm.com/podcast/{podcast_id}"
    cutoff_ts = time.time() - lookback_hours * 3600
    try:
        resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
        if resp.status_code >= 400:
            print(f"  [WARN] 小宇宙播客页 HTTP {resp.status_code}: {url}")
            return []
        soup = BeautifulSoup(resp.text, "lxml")
        nd = soup.find("script", id="__NEXT_DATA__")
        if not nd or not nd.string:
            return []
        data = json.loads(nd.string)
        episodes = (data.get("props", {}).get("pageProps", {}).get("podcast") or {}).get("episodes") or []
        recent_eids: list[str] = []
        for ep in episodes:
            eid = (ep.get("eid") or "").strip()
            pub_ts = parse_iso_ts(ep.get("pubDate") or "")
            if eid and pub_ts >= cutoff_ts:
                recent_eids.append(eid)
        return recent_eids
    except Exception as exc:
        print(f"  [WARN] 小宇宙播客新单集探测异常: {exc}")
        return []


def harvest_xiaoyuzhou_episodes(
    seed_episodes: list[dict[str, Any]],
    podcast_ids: list[str],
    seen_ids: set[str],
    lookback_hours: int = 192,
    anchor_after_ts: float | None = None,
    timeout: int = 18,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """
    抓取指定种子单集 + 自动发现的最新单集中的全部『本期外刊』。
    返回: (待精读外刊条目列表, 被站点反爬拦截的外刊诊断记录列表)
    """
    episode_queue: list[dict[str, Any]] = []
    queued_eids: set[str] = set()

    # 1. 先加入用户指定的种子期数（不受 lookback_hours 时间窗限制）
    for seed in seed_episodes:
        eid = (seed.get("eid") or "").strip()
        if eid and eid not in queued_eids:
            queued_eids.add(eid)
            episode_queue.append({"eid": eid, "is_seed": True, "extra_links": seed.get("extra_links") or []})

    # 2. 自动发现播客主页最近更新的新期数（后续更新自动推送！）
    for pid in podcast_ids:
        for eid in discover_podcast_recent_eids(pid, lookback_hours=lookback_hours, timeout=timeout):
            if eid not in queued_eids:
                queued_eids.add(eid)
                episode_queue.append({"eid": eid, "is_seed": False, "extra_links": []})

    articles: list[dict[str, Any]] = []
    skipped_records: list[dict[str, str]] = []
    seed_offset_idx = 0

    for ep_task in episode_queue:
        eid = ep_task["eid"]
        ep_url = f"https://www.xiaoyuzhoufm.com/episode/{eid}"
        try:
            resp = requests.get(ep_url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
            if resp.status_code >= 400:
                print(f"  [WARN] 小宇宙单集页 HTTP {resp.status_code}: {ep_url}")
                continue
            soup = BeautifulSoup(resp.text, "lxml")
            nd = soup.find("script", id="__NEXT_DATA__")
            if not nd or not nd.string:
                continue
            ep_data = (json.loads(nd.string).get("props", {}).get("pageProps") or {}).get("episode") or {}
        except Exception as exc:
            print(f"  [WARN] 小宇宙单集解析失败 ({eid}): {exc}")
            continue

        ep_title = re.sub(r"\s+", " ", (ep_data.get("title") or eid).strip())
        podcast_name = ((ep_data.get("podcast") or {}).get("title") or "另辟西径").strip()
        vol_tag = extract_vol_tag(ep_title)
        ep_pub_iso = ep_data.get("pubDate") or ""
        ep_pub_ts = parse_iso_ts(ep_pub_iso)
        ep_date_str = datetime.fromtimestamp(ep_pub_ts, tz=timezone.utc).strftime("%Y-%m-%d")

        shownotes_html = ep_data.get("shownotes") or ep_data.get("description") or ""
        link_specs = _parse_shownotes_foreign_links(shownotes_html)

        # 合并种子配置的补充链接（若有）
        existing_urls = {x["url"] for x in link_specs}
        for extra in ep_task["extra_links"]:
            cu = clean_article_url(extra.get("url") or "")
            if cu and cu not in existing_urls:
                existing_urls.add(cu)
                link_specs.append({
                    "url": cu,
                    "origin_pub": extra.get("origin_pub") or infer_pub_from_domain(cu),
                    "hint_title": extra.get("title") or "",
                })

        if not link_specs:
            continue

        print(f"  [小宇宙外刊追踪] 《{podcast_name}》{ep_title} -> 发现 {len(link_specs)} 篇本期外刊")

        for spec in link_specs:
            art_url = spec["url"]
            aid = make_article_id(art_url, f"xyz-{eid}-{art_url}")
            if aid in seen_ids:
                continue

            fetched = fetch_webpage_article(art_url, timeout=timeout)
            plain_text = fetched["plain_text"]
            if fetched["blocked_reason"] or len(plain_text) < 250:
                reason = fetched["blocked_reason"] or f"too_short({len(plain_text)})"
                print(f"    [跳过受限外刊] [{spec['origin_pub']}] {art_url} ({reason})")
                skipped_records.append({
                    "episode": f"{podcast_name} {vol_tag}",
                    "episode_title": ep_title,
                    "episode_url": ep_url,
                    "origin_pub": spec["origin_pub"],
                    "url": art_url,
                    "reason": reason,
                })
                continue

            orig_title = spec["hint_title"] or fetched["page_title"] or art_url
            origin_pub = spec["origin_pub"]
            source_badge = f"{podcast_name} {vol_tag} 外刊 · {origin_pub}"

            # 历史种子单集排在当前列表紧后方（距今约 5 天内，确保 Capy Reader 100% 识别为未读新条目且紧随现有列表之后）；未来新单集直接用真实发布时间
            if ep_task["is_seed"] and anchor_after_ts is not None:
                seed_offset_idx += 1
                item_ts = anchor_after_ts - seed_offset_idx * 120.0
            else:
                item_ts = ep_pub_ts

            articles.append({
                "id": aid,
                "source": source_badge,
                "group": f"04_{podcast_name}本期外刊精选",
                "original_title": orig_title,
                "link": art_url,
                "published_ts": item_ts,
                "published_iso": datetime.fromtimestamp(item_ts, tz=timezone.utc).isoformat(),
                "clean_html": fetched["clean_html"],
                "plain_text": plain_text,
                "fulltext_fetched": True,
                "audio_enclosure": None,
                "ext_links": [],
                "curated_by_podcast": True,
                "provenance": {
                    "podcast_name": podcast_name,
                    "episode_eid": eid,
                    "episode_vol": vol_tag,
                    "episode_title": ep_title,
                    "episode_url": ep_url,
                    "episode_date": ep_date_str,
                    "origin_pub": origin_pub,
                },
            })
            print(f"    [成功抓取外刊] [{source_badge}] {orig_title[:52]} ({len(plain_text)} 字符)")

    return articles, skipped_records
