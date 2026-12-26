"""
生成专为 Capy Reader 原生深浅色排版定制的 RSS 2.0 (docs/feed.xml) 与可视化主页 (docs/index.html)
排版与视觉完全对齐《TE Weekly》干净、克制、无花哨 Emoji 的编辑部风格：
1. 开篇场景切入 + 核心判断
2. 带编号的平实命题小标题展开（1. ... / 2. ... / 3. ...）
3. 重点原段双语对照（上英引用块 · 下平实短句汉译）
4. 保留意见（冷静审视论证前提与局限）
5. 值得带走的表达（功能 · 含义 · 例句双语 · 搭配分寸）
6. 分隔线下方附完整纯净原文
"""
from __future__ import annotations

import html
from datetime import datetime, timezone
from email.utils import format_datetime
from typing import Any


def _esc(text: Any) -> str:
    return html.escape(str(text or ""), quote=True)


def render_capy_item_html(item: dict[str, Any]) -> str:
    """使用纯语义 HTML 渲染 TE Weekly 同款精读排版（完美适配 Capy Reader 日间 / 夜间 / OLED 纯黑模式）。"""
    source = _esc(item.get("source") or "")
    orig_title = _esc(item.get("original_title") or "")
    link = _esc(item.get("link") or "")

    if item.get("passthrough"):
        return "\n".join([
            f'<p><em>{source} · 原文全文直达 ｜ <a href="{link}">打开原网页</a></em></p>',
            "<hr/>",
            item.get("clean_html") or f"<p>{_esc(item.get('plain_text') or '')}</p>",
        ])

    digest = item["digest"]
    score = float(digest.get("score", 0.0))
    cat = _esc(digest.get("category") or "精选")
    mins = int(digest.get("reading_minutes") or 5)

    parts: list[str] = []
    parts.append(
        f"<p><em>{source} · {cat} · 评分 {score:.1f} · 原文约 {mins} 分钟</em></p>"
    )

    # 1. 开篇具体场景 + 核心判断（同时兼容旧归档字段 one_liner / key_points）
    lead = _esc(digest.get("lead_scene") or "")
    claim = _esc(digest.get("central_claim") or digest.get("one_liner") or "")
    if lead:
        parts.append(f"<p>{lead}</p>")
    if claim:
        parts.append(f"<p><strong>{claim}</strong></p>")

    # 2. 编号命题章节展开
    sections = digest.get("sections") or []
    if sections:
        for idx, sec in enumerate(sections, 1):
            if not isinstance(sec, dict):
                continue
            heading = _esc(sec.get("heading") or "")
            body = _esc(sec.get("body") or "")
            if heading:
                parts.append(f"<h3>{idx}. {heading}</h3>")
            if body:
                for para in [p.strip() for p in body.split("\n") if p.strip()]:
                    parts.append(f"<p>{para}</p>")
    elif digest.get("key_points"):
        for idx, kp in enumerate(digest["key_points"], 1):
            parts.append(f"<p>{idx}. {_esc(kp)}</p>")

    # 3. 重点原段双语对照
    bi_paras = [
        bp for bp in (digest.get("bilingual_paragraphs") or [])
        if isinstance(bp, dict) and str(bp.get("en") or "").strip() and str(bp.get("zh") or "").strip()
    ]
    if bi_paras:
        parts.append("<h3>重点原段双语对照</h3>")
        for idx, bp in enumerate(bi_paras[:4], 1):
            tag_label = _esc(bp.get("tag") or f"段落 {idx}")
            en_txt = _esc(bp.get("en") or "")
            zh_txt = _esc(bp.get("zh") or "")
            parts.append(f"<p><strong>{idx}. {tag_label}</strong></p>")
            parts.append(f"<blockquote><p>{en_txt}</p></blockquote>")
            parts.append(f"<p>{zh_txt}</p>")

    # 4. 保留意见
    reservation = _esc(digest.get("reservation") or "")
    if reservation:
        parts.append("<h3>保留意见</h3>")
        parts.append(f"<p>{reservation}</p>")

    # 5. 值得带走的表达（TE Weekly 同款四维拆解：功能 / 含义 / 例句与译文 / 用法提示）
    exprs = [
        ex for ex in (digest.get("expressions") or [])
        if isinstance(ex, dict) and str(ex.get("phrase") or "").strip()
    ]
    if exprs:
        parts.append("<h3>值得带走的表达</h3>")
        for idx, ex in enumerate(exprs[:5], 1):
            phrase = _esc(ex.get("phrase") or "")
            func = _esc(ex.get("function") or "")
            meaning = _esc(ex.get("meaning") or "")
            ex_en = _esc(ex.get("example_en") or "")
            ex_zh = _esc(ex.get("example_zh") or "")
            usage = _esc(ex.get("usage_note") or "")

            parts.append(f"<h4>{idx}. {phrase}</h4>")
            meta_lines = []
            if func:
                meta_lines.append(f"<strong>功能</strong>：{func.removeprefix('功能：').removeprefix('功能:')}")
            if meaning:
                meta_lines.append(f"<strong>含义</strong>：{meaning.removeprefix('含义：').removeprefix('含义:')}")
            if meta_lines:
                parts.append("<p>" + "<br/>".join(meta_lines) + "</p>")
            if ex_en:
                quote_inner = f"<p><em>{ex_en}</em>"
                if ex_zh:
                    quote_inner += f"<br/>{ex_zh}"
                quote_inner += "</p>"
                parts.append(f"<blockquote>{quote_inner}</blockquote>")
            if usage:
                parts.append(f"<p>{usage.removeprefix('搭配与分寸：').removeprefix('用法提示：')}</p>")

    # 播客外部链接保留
    ext_links = item.get("ext_links") or []
    if ext_links and ("播客" in cat or item.get("audio_enclosure")):
        parts.append("<h3>本期提及延伸阅读</h3><ul>")
        for ext in ext_links[:6]:
            parts.append(f'<li><a href="{_esc(ext["url"])}">{_esc(ext["text"])}</a></li>')
        parts.append("</ul>")

    parts.append("<hr/>")
    parts.append(
        f'<p><em>以下为原文全文：《{orig_title}》（<a href="{link}">打开原网页</a>）</em></p>'
    )
    parts.append(item.get("clean_html") or f"<p>{_esc(item.get('plain_text') or '')}</p>")

    return "\n".join(parts)


def _cdata(content: str) -> str:
    safe = content.replace("]]>", "]]]]><![CDATA[>")
    return f"<![CDATA[{safe}]]>"


def build_rss_xml(
    items: list[dict[str, Any]],
    feed_title: str,
    feed_description: str,
    site_url: str = "https://github.com",
    feed_url: str = "",
) -> str:
    now_rfc = format_datetime(datetime.now(timezone.utc))
    atom_self = (
        f'    <atom:link href="{_esc(feed_url)}" rel="self" type="application/rss+xml" />\n'
        if feed_url
        else ""
    )

    xml_lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/" xmlns:atom="http://www.w3.org/2005/Atom">',
        "  <channel>",
        f"    <title>{_esc(feed_title)}</title>",
        f"    <link>{_esc(site_url)}</link>",
        f"    <description>{_esc(feed_description)}</description>",
        "    <language>zh-CN</language>",
        f"    <lastBuildDate>{now_rfc}</lastBuildDate>",
    ]
    if atom_self:
        xml_lines.append(atom_self.rstrip("\n"))

    for item in items:
        if item.get("passthrough"):
            cat = "原味专栏"
            display_title = f"【TE Weekly】{item['original_title']}"
        else:
            digest = item["digest"]
            score = float(digest.get("score", 0.0))
            cat = digest.get("category") or "精选"
            zh_title = digest.get("zh_title") or item["original_title"]
            display_title = f"【{item['source']} · {score:.1f}】{zh_title}"

        ts = float(item.get("published_ts") or datetime.now(timezone.utc).timestamp())
        pub_rfc = format_datetime(datetime.fromtimestamp(ts, tz=timezone.utc))
        body_html = render_capy_item_html(item)

        xml_lines.append("    <item>")
        xml_lines.append(f"      <title>{_esc(display_title)}</title>")
        xml_lines.append(f"      <link>{_esc(item['link'])}</link>")
        xml_lines.append(f'      <guid isPermaLink="false">ai-capy-v5-{_esc(item["id"])}</guid>')
        xml_lines.append(f"      <pubDate>{pub_rfc}</pubDate>")
        xml_lines.append(f"      <category>{_esc(cat)}</category>")
        if item.get("audio_enclosure"):
            enc = item["audio_enclosure"]
            xml_lines.append(
                f'      <enclosure url="{_esc(enc["url"])}" '
                f'length="{_esc(enc["length"])}" type="{_esc(enc["type"])}" />'
            )
        xml_lines.append(f"      <description>{_cdata(body_html)}</description>")
        xml_lines.append(f"      <content:encoded>{_cdata(body_html)}</content:encoded>")
        xml_lines.append("    </item>")

    xml_lines.extend(["  </channel>", "</rss>", ""])
    return "\n".join(xml_lines)


def build_index_html(
    items: list[dict[str, Any]],
    feed_title: str,
    feed_description: str,
) -> str:
    updated_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    cards_html: list[str] = []

    for item in items[:25]:
        if item.get("passthrough"):
            excerpt = _esc((item.get("plain_text") or "")[:200])
            cards_html.append(f"""
            <article class="card">
              <div class="meta">TE Weekly · 原文全文直达</div>
              <h2><a href="{_esc(item['link'])}" target="_blank" rel="noopener">{_esc(item['original_title'])}</a></h2>
              <p class="lead">{excerpt}……</p>
            </article>
            """)
            continue

        d = item["digest"]
        score = float(d.get("score", 0.0))
        lead = _esc(d.get("lead_scene") or "")
        claim = _esc(d.get("central_claim") or d.get("one_liner") or "")
        secs_html = "".join(
            f'<div class="sec"><strong>{i}. {_esc(s.get("heading"))}</strong><p>{_esc(s.get("body"))}</p></div>'
            for i, s in enumerate(d.get("sections") or [], 1)
            if isinstance(s, dict)
        )
        res_html = f'<div class="res"><strong>保留意见：</strong>{_esc(d.get("reservation"))}</div>' if d.get("reservation") else ""

        cards_html.append(f"""
        <article class="card">
          <div class="meta">{_esc(item['source'])} · {_esc(d.get('category'))} · {score:.1f} 分 · 原文约 {int(d.get('reading_minutes', 5))} 分钟</div>
          <h2><a href="{_esc(item['link'])}" target="_blank" rel="noopener">{_esc(d.get('zh_title') or item['original_title'])}</a></h2>
          <p class="lead">{lead}</p>
          <p class="claim">{claim}</p>
          {secs_html}
          {res_html}
        </article>
        """)

    cards_joined = "\n".join(cards_html) or "<p>暂无已生成的精读文章，等待运行。</p>"

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{_esc(feed_title)}</title>
  <link rel="alternate" type="application/rss+xml" title="{_esc(feed_title)}" href="./feed.xml" />
  <style>
    :root {{ color-scheme: light dark; --bg: #f7f7f5; --card: #ffffff; --fg: #1c221f; --muted: #5e6963; --accent: #2d5f4c; --border: #e2e6e3; }}
    @media (prefers-color-scheme: dark) {{
      :root {{ --bg: #121614; --card: #1a201d; --fg: #e7ede9; --muted: #99a69f; --accent: #78c2a3; --border: #2b3530; }}
    }}
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif; background: var(--bg); color: var(--fg); margin: 0; padding: 24px 16px 64px; line-height: 1.72; }}
    .wrap {{ max-width: 700px; margin: 0 auto; }}
    header {{ background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 22px; margin-bottom: 20px; }}
    h1 {{ font-size: 1.3rem; margin: 0 0 8px; }}
    .desc {{ color: var(--muted); font-size: 0.91rem; margin: 0 0 16px; }}
    .btn-row {{ display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }}
    button, .rss-link {{ background: var(--accent); color: #fff; border: none; border-radius: 8px; padding: 9px 15px; font-size: 0.9rem; font-weight: 600; cursor: pointer; text-decoration: none; }}
    @media (prefers-color-scheme: dark) {{ button, .rss-link {{ color: #0e1613; }} }}
    .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 20px 22px; margin-bottom: 16px; }}
    .meta {{ font-size: 0.81rem; color: var(--muted); margin-bottom: 6px; }}
    .card h2 {{ font-size: 1.15rem; margin: 0 0 12px; }}
    .card h2 a {{ color: var(--fg); text-decoration: none; }}
    .lead {{ font-size: 0.94rem; margin: 0 0 10px; }}
    .claim {{ font-weight: 600; border-left: 3px solid var(--accent); padding-left: 12px; margin: 10px 0 14px; font-size: 0.95rem; }}
    .sec {{ margin-top: 12px; font-size: 0.92rem; }}
    .sec p {{ margin: 4px 0 0; }}
    .res {{ margin-top: 14px; padding-top: 10px; border-top: 1px solid var(--border); font-size: 0.88rem; color: var(--muted); }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <h1>{_esc(feed_title)}</h1>
      <p class="desc">{_esc(feed_description)}<br/><small>最近更新：{updated_str}（保留最近 {len(items)} 篇精读）</small></p>
      <div class="btn-row">
        <button onclick="copyRss(this)">复制 Capy Reader 订阅链接</button>
        <a class="rss-link" href="./feed.xml">打开 feed.xml</a>
      </div>
    </header>
    {cards_joined}
  </div>
  <script>
    function copyRss(btn) {{
      const url = new URL('./feed.xml', window.location.href).href;
      navigator.clipboard.writeText(url).then(() => {{
        const old = btn.textContent;
        btn.textContent = '已复制，去 Capy Reader 粘贴即可';
        setTimeout(() => btn.textContent = old, 3000);
      }});
    }}
  </script>
</body>
</html>
"""
