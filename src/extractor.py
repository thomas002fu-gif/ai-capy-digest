"""
RSS 解析 + 网页完整正文智能抓取 + Capy Reader 原生纯净 HTML 清洗器
"""
from __future__ import annotations

import calendar
import hashlib
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urljoin

import feedparser
import requests
from bs4 import BeautifulSoup, Comment

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

ALLOWED_TAGS = {
    "p", "h2", "h3", "h4", "ul", "ol", "li",
    "blockquote", "pre", "code", "em", "strong", "b", "i", "a", "img", "br", "hr",
}

NOISE_SELECTORS = [
    "script", "style", "noscript", "iframe", "svg", "form", "button",
    "nav", "footer", "header", "aside",
    "[class*='newsletter']", "[class*='subscribe']", "[class*='cookie']",
    "[class*='popup']", "[class*='sidebar']", "[class*='share']",
    "[class*='related']", "[class*='promo']", "[class*='advert']",
    "[id*='newsletter']", "[id*='subscribe']", "[id*='cookie']",
]


def load_opml_feeds(opml_path: str) -> list[dict[str, str]]:
    """从 OPML 文件读取所有启用的订阅源及其分组。"""
    tree = ET.parse(opml_path)
    root = tree.getroot()
    feeds: list[dict[str, str]] = []
    for folder in root.findall("./body/outline"):
        if folder.get("xmlUrl"):
            feeds.append({
                "group": "默认分组",
                "source": folder.get("title") or folder.get("text") or "未命名源",
                "xml_url": folder.get("xmlUrl", "").strip(),
                "html_url": folder.get("htmlUrl", "").strip(),
            })
            continue
        group_name = folder.get("title") or folder.get("text") or "精选"
        for item in folder.findall("./outline[@xmlUrl]"):
            feeds.append({
                "group": group_name,
                "source": item.get("title") or item.get("text") or "未命名源",
                "xml_url": item.get("xmlUrl", "").strip(),
                "html_url": item.get("htmlUrl", "").strip(),
            })
    return feeds


def make_article_id(url: str, guid: str = "") -> str:
    basis = (url or guid).strip()
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:16]


def parse_entry_timestamp(entry: Any) -> float | None:
    """将 feedparser entry 的时间转为 UTC 时间戳；若无时间字段则返回 None。"""
    for field in ("published_parsed", "updated_parsed", "created_parsed"):
        st = getattr(entry, field, None) or entry.get(field)
        if st:
            try:
                return float(calendar.timegm(st))
            except Exception:
                continue
    return None


def clean_html_for_capy(raw_html: str, base_url: str = "") -> tuple[str, str]:
    """
    清洗 HTML，仅保留 Capy Reader 原生排版最美观的语义标签，返回 (clean_html, plain_text)。
    """
    if not raw_html:
        return "", ""

    soup = BeautifulSoup(raw_html, "lxml")

    for c in soup.find_all(string=lambda t: isinstance(t, Comment)):
        c.extract()

    for sel in NOISE_SELECTORS:
        for tag in soup.select(sel):
            tag.decompose()

    body = soup.body or soup

    # 清理属性并修复相对链接
    for tag in list(body.find_all(True)):
        if tag.name not in ALLOWED_TAGS:
            tag.unwrap()
            continue

        if tag.name == "a":
            href = (tag.get("href") or "").strip()
            if href and base_url:
                href = urljoin(base_url, href)
            tag.attrs = {"href": href} if href.startswith(("http://", "https://")) else {}
        elif tag.name == "img":
            src = (tag.get("src") or tag.get("data-src") or "").strip()
            if src and base_url:
                src = urljoin(base_url, src)
            # 过滤 1x1 追踪像素图
            w = str(tag.get("width") or "")
            h = str(tag.get("height") or "")
            if w == "1" or h == "1" or not src.startswith(("http://", "https://")):
                tag.decompose()
                continue
            alt = (tag.get("alt") or "").strip()
            tag.attrs = {"src": src, "alt": alt}
        else:
            tag.attrs = {}

    clean_html = "".join(str(child) for child in body.contents).strip()
    clean_html = re.sub(r"(\s*<br\s*/?>\s*){3,}", "<br/><br/>", clean_html)
    plain_text = BeautifulSoup(clean_html, "lxml").get_text("\n", strip=True)
    return clean_html, plain_text


def fetch_webpage_fulltext(url: str, timeout: int = 15) -> tuple[str, str]:
    """
    当 RSS 只提供简短摘要时，自动请求原网页并抽取主体文章 HTML 与纯文本。
    """
    if not url.startswith(("http://", "https://")):
        return "", ""
    try:
        resp = requests.get(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8",
            },
            timeout=timeout,
        )
        if resp.status_code >= 400:
            return "", ""
        resp.encoding = resp.apparent_encoding or "utf-8"
        soup = BeautifulSoup(resp.text, "lxml")

        for sel in NOISE_SELECTORS:
            for tag in soup.select(sel):
                tag.decompose()

        # 按常见文章正文容器优先级匹配
        candidates = []
        for selector in (
            "article",
            "[itemprop='articleBody']",
            "main article",
            ".post-content",
            ".article-content",
            ".article-body",
            ".entry-content",
            "main",
            "[role='main']",
        ):
            for node in soup.select(selector):
                p_text = " ".join(p.get_text(" ", strip=True) for p in node.find_all("p"))
                if len(p_text) >= 400:
                    candidates.append((len(p_text), node))
            if candidates:
                break

        # 兜底：计算包含 <p> 最密集的父节点
        if not candidates:
            parent_scores: dict[Any, int] = {}
            for p in soup.find_all("p"):
                txt = p.get_text(" ", strip=True)
                if len(txt) >= 50 and p.parent:
                    parent_scores[p.parent] = parent_scores.get(p.parent, 0) + len(txt)
            if parent_scores:
                best_parent = max(parent_scores.items(), key=lambda kv: kv[1])[0]
                candidates.append((parent_scores[best_parent], best_parent))

        if not candidates:
            return "", ""

        best_node = max(candidates, key=lambda x: x[0])[1]
        return clean_html_for_capy(str(best_node), base_url=url)
    except Exception:
        return "", ""


def fetch_feed_entries(
    feed_meta: dict[str, str],
    seen_ids: set[str],
    lookback_hours: int = 72,
    max_per_source: int = 2,
    timeout: int = 15,
) -> list[dict[str, Any]]:
    """拉取单个 RSS 源的最新未处理文章，并在需要时自动补全网页全文。"""
    xml_url = feed_meta["xml_url"]
    now_ts = time.time()
    cutoff_ts = now_ts - lookback_hours * 3600

    try:
        resp = requests.get(
            xml_url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
            },
            timeout=timeout,
        )
        if resp.status_code >= 400:
            print(f"  [WARN] {feed_meta['source']} HTTP {resp.status_code}: {xml_url}")
            return []
        parsed = feedparser.parse(resp.content)
    except Exception as exc:
        print(f"  [WARN] {feed_meta['source']} 拉取失败: {exc}")
        return []

    results: list[dict[str, Any]] = []
    # 对没有 pubDate 的源（如 Greater Good），只看最顶部 2 篇防历史灌水
    for idx, entry in enumerate(parsed.entries[:10]):
        if len(results) >= max_per_source:
            break

        link = (entry.get("link") or "").strip()
        guid = (entry.get("id") or link).strip()
        if not link and not guid:
            continue

        aid = make_article_id(link, guid)
        if aid in seen_ids:
            continue

        ts = parse_entry_timestamp(entry)
        if ts is not None:
            if ts < cutoff_ts:
                continue
        else:
            if idx >= 2:
                continue
            ts = now_ts

        title = re.sub(r"\s+", " ", (entry.get("title") or "Untitled").strip())

        raw_html = ""
        if entry.get("content"):
            for c in entry.content:
                val = c.get("value") or ""
                if len(val) > len(raw_html):
                    raw_html = val
        if len(raw_html) < 200:
            raw_html = entry.get("summary") or entry.get("description") or raw_html

        clean_html, plain_text = clean_html_for_capy(raw_html, base_url=link)
        fulltext_fetched = False

        # 如果 RSS 里正文不足 900 字符且不是播客音频源，则自动去原网页抽取全文
        enclosures = entry.get("enclosures") or []
        has_audio = any("audio" in (enc.get("type") or "") for enc in enclosures)
        if len(plain_text) < 900 and link and not has_audio:
            web_html, web_text = fetch_webpage_fulltext(link, timeout=timeout)
            if len(web_text) > len(plain_text) + 250:
                clean_html, plain_text = web_html, web_text
                fulltext_fetched = True

        # 提取播客音频附件（如果有，Capy Reader 可直接播放）
        audio_enclosure = None
        for enc in enclosures:
            if "audio" in (enc.get("type") or "") and enc.get("href"):
                audio_enclosure = {
                    "url": enc.get("href"),
                    "type": enc.get("type", "audio/mpeg"),
                    "length": str(enc.get("length") or "0"),
                }
                break

        # 提取文中外部链接（尤其方便播客 Shownotes 的「本期外刊」直接展示在导读卡里）
        ext_links: list[dict[str, str]] = []
        if clean_html:
            s2 = BeautifulSoup(clean_html, "lxml")
            for a_tag in s2.find_all("a", href=True):
                href = a_tag["href"]
                anchor_txt = a_tag.get_text(" ", strip=True)
                if (
                    anchor_txt
                    and len(anchor_txt) >= 4
                    and not re.search(
                        r"(xiaoyuzhoufm|apple\.com|ximalaya|bilibili|weibo|music\.163|xiaohongshu)",
                        href,
                        re.I,
                    )
                ):
                    ext_links.append({"text": anchor_txt[:90], "url": href})

        pub_iso = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
        results.append({
            "id": aid,
            "source": feed_meta["source"],
            "group": feed_meta["group"],
            "original_title": title,
            "link": link or feed_meta["html_url"],
            "published_ts": ts,
            "published_iso": pub_iso,
            "clean_html": clean_html,
            "plain_text": plain_text,
            "fulltext_fetched": fulltext_fetched,
            "audio_enclosure": audio_enclosure,
            "ext_links": ext_links[:8],
        })

    return results
