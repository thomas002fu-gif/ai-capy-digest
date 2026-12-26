"""
外部延伸外刊书单提取器（完全去标识化版）：
1. 自动从配置的延伸书单页面中提取推荐的英文外刊原文链接与原刊名称；
2. 仅保留英文原刊出处（如 Welcome to the Jungle / Brainz Magazine / Simply Psychology）与期次编号（如 VOL75），不在公开页面、RSS 或归档数据中展示或引用任何第三方播客名称。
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
    return "专题"


def _parse_shownotes_foreign_links(shownotes_html: str) -> list[dict[str, str]]:
    """从页面段落结构中提取『本期外刊』区块内的外部文章链接与原刊名称。"""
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


def discover_recent_episode_eids(show_id: str, lookback_hours: int = 96, timeout: int = 18) -> list[str]:
    if not show_id:
        return []
    url = f"https://www.xiaoyuzhoufm.com/podcast/{show_id}"
    cutoff_ts = time.time() - lookback_hours * 3600
    try:
        resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
        if resp.status_code >= 400:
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
    except Exception:
        return []


def harvest_curated_foreign_articles(
    seed_episodes: list[dict[str, Any]],
    show_ids: list[str],
    seen_ids: set[str],
    lookback_hours: int = 96,
    anchor_after_ts: float | None = None,
    timeout: int = 18,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """抓取专题书单中的外刊原文，仅保留中性期次标签（如 VOL75）与原刊名称，零第三方播客命名引用。"""
    episode_queue: list[dict[str, Any]] = []
    queued_eids: set[str] = set()

    for seed in seed_episodes:
        eid = (seed.get("eid") or "").strip()
        if eid and eid not in queued_eids:
            queued_eids.add(eid)
            episode_queue.append({"eid": eid, "is_seed": True, "tag": seed.get("tag") or "", "extra_links": seed.get("extra_links") or []})

    for sid in show_ids:
        for eid in discover_recent_episode_eids(sid, lookback_hours=lookback_hours, timeout=timeout):
            if eid not in queued_eids:
                queued_eids.add(eid)
                episode_queue.append({"eid": eid, "is_seed": False, "tag": "", "extra_links": []})

    articles: list[dict[str, Any]] = []
    skipped_records: list[dict[str, str]] = []
    seed_offset_idx = 0

    for ep_task in episode_queue:
        eid = ep_task["eid"]
        ep_url = f"https://www.xiaoyuzhoufm.com/episode/{eid}"
        try:
            resp = requests.get(ep_url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
            if resp.status_code >= 400:
                continue
            soup = BeautifulSoup(resp.text, "lxml")
            nd = soup.find("script", id="__NEXT_DATA__")
            if not nd or not nd.string:
                continue
            ep_data = (json.loads(nd.string).get("props", {}).get("pageProps") or {}).get("episode") or {}
        except Exception:
            continue

        ep_title = re.sub(r"\s+", " ", (ep_data.get("title") or "").strip())
        vol_tag = ep_task["tag"] or extract_vol_tag(ep_title)
        ep_pub_ts = parse_iso_ts(ep_data.get("pubDate") or "")
        ep_date_str = datetime.fromtimestamp(ep_pub_ts, tz=timezone.utc).strftime("%Y-%m-%d")

        shownotes_html = ep_data.get("shownotes") or ep_data.get("description") or ""
        link_specs = _parse_shownotes_foreign_links(shownotes_html)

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

        for spec in link_specs:
            art_url = spec["url"]
            aid = make_article_id(art_url, f"xyz-{eid}-{art_url}")
            if aid in seen_ids:
                continue

            fetched = fetch_webpage_article(art_url, timeout=timeout)
            plain_text = fetched["plain_text"]
            if fetched["blocked_reason"] or len(plain_text) < 250:
                reason = fetched["blocked_reason"] or f"too_short({len(plain_text)})"
                skipped_records.append({
                    "issue_tag": vol_tag,
                    "origin_pub": spec["origin_pub"],
                    "url": art_url,
                    "reason": reason,
                })
                continue

            orig_title = spec["hint_title"] or fetched["page_title"] or art_url
            origin_pub = spec["origin_pub"]
            source_badge = f"专题外刊 {vol_tag} · {origin_pub}"

            if ep_task["is_seed"] and anchor_after_ts is not None:
                seed_offset_idx += 1
                item_ts = anchor_after_ts - seed_offset_idx * 120.0
            else:
                item_ts = ep_pub_ts

            articles.append({
                "id": aid,
                "source": source_badge,
                "group": "02_现代职场与个人主体性",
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
                    "issue_tag": vol_tag,
                    "issue_date": ep_date_str,
                    "origin_pub": origin_pub,
                },
            })
            print(f"    [成功抓取专题外刊] [{source_badge}] {orig_title[:52]} ({len(plain_text)} 字符)")

    return articles, skipped_records
