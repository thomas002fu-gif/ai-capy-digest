"""
生成专为 Capy Reader 原生深浅色排版定制的 RSS 2.0 (docs/feed.xml) 与可视化订阅主页 (docs/index.html)
"""
from __future__ import annotations

import html
from datetime import datetime, timezone
from email.utils import format_datetime
from typing import Any


def _esc(text: Any) -> str:
    return html.escape(str(text or ""), quote=True)


def render_capy_item_html(item: dict[str, Any]) -> str:
    """
    使用纯语义 HTML（零硬编码背景色，完美兼容 Capy Reader 日间 / 夜间 / 纯黑 OLED 模式）
    将『AI 深度精读导读卡』与『纯净完整原文』拼接为一体。
    """
    digest = item["digest"]
    score = float(digest.get("score", 0.0))
    stars = "⭐⭐⭐⭐⭐" if score >= 8.8 else ("⭐⭐⭐⭐" if score >= 7.8 else "⭐⭐⭐")
    cat = _esc(digest.get("category") or "精选")
    mins = int(digest.get("reading_minutes") or 5)
    source = _esc(item.get("source") or "")
    orig_title = _esc(item.get("original_title") or "")
    link = _esc(item.get("link") or "")

    parts: list[str] = []
    parts.append(
        f"<p><strong>🧭 AI 精读导读卡</strong> ｜ {stars} <strong>{score:.1f}/10</strong> "
        f"｜ 📂 {cat} ｜ ⏱️ 原文约 {mins} 分钟 ｜ 📰 <em>{source}</em></p>"
    )

    one_liner = _esc(digest.get("one_liner") or "")
    if one_liner:
        parts.append(f"<blockquote><p><strong>💡 一句话反直觉洞察：</strong>{one_liner}</p></blockquote>")

    key_points = digest.get("key_points") or []
    if key_points:
        parts.append("<h3>🧠 核心机制与干货拆解</h3><ul>")
        for kp in key_points:
            kp_str = _esc(kp)
            # 若包含中文冒号，自动加粗小标题提升手机扫读速度
            if "：" in kp_str:
                head, rest = kp_str.split("：", 1)
                parts.append(f"<li><strong>{head}：</strong>{rest}</li>")
            elif ":" in kp_str and len(kp_str.split(":", 1)[0]) <= 24:
                head, rest = kp_str.split(":", 1)
                parts.append(f"<li><strong>{head}:</strong>{rest}</li>")
            else:
                parts.append(f"<li>{kp_str}</li>")
        parts.append("</ul>")

    quote = _esc(digest.get("golden_quote") or "")
    if quote:
        parts.append(f"<p><strong>✨ 原文金句：</strong><em>{quote}</em></p>")

    action = _esc(digest.get("action_takeaway") or "")
    if action:
        parts.append(f"<p><strong>🛠️ 今日微行动：</strong>{action}</p>")

    who = _esc(digest.get("who_should_read") or "")
    if who:
        parts.append(f"<p><strong>🎯 精读建议：</strong>{who}</p>")

    # 展示播客 Shownotes 或文章中附带的外部好文直达链接（如《另辟西径》的本期外刊）
    ext_links = item.get("ext_links") or []
    if ext_links and ("播客" in cat or item.get("audio_enclosure")):
        parts.append("<h4>🔗 本期提及外刊 / 延伸阅读直达</h4><ul>")
        for ext in ext_links[:6]:
            parts.append(f'<li><a href="{_esc(ext["url"])}">{_esc(ext["text"])}</a></li>')
        parts.append("</ul>")

    parts.append("<hr/>")
    parts.append(
        f'<p><em>👇 以下为原文正文：《{orig_title}》（若需双语对照，点右上角在浏览器打开：'
        f'<a href="{link}">直达原网页</a>）</em></p>'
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
    """构建标准 RSS 2.0 XML 文件，完美适配 Capy Reader。"""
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
        digest = item["digest"]
        score = float(digest.get("score", 0.0))
        cat = digest.get("category") or "精选"
        zh_title = digest.get("zh_title") or item["original_title"]
        display_title = f"【⭐{score:.1f}｜{cat}】{zh_title}（{item['source']}）"

        ts = float(item.get("published_ts") or datetime.now(timezone.utc).timestamp())
        pub_rfc = format_datetime(datetime.fromtimestamp(ts, tz=timezone.utc))
        body_html = render_capy_item_html(item)

        xml_lines.append("    <item>")
        xml_lines.append(f"      <title>{_esc(display_title)}</title>")
        xml_lines.append(f"      <link>{_esc(item['link'])}</link>")
        xml_lines.append(f'      <guid isPermaLink="false">ai-capy-{_esc(item["id"])}</guid>')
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
    """生成清爽的移动端预览页与一键复制 Capy Reader RSS 订阅地址按钮。"""
    updated_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    cards_html: list[str] = []

    for item in items[:25]:
        d = item["digest"]
        score = float(d.get("score", 0.0))
        kps = "".join(f"<li>{_esc(k)}</li>" for k in (d.get("key_points") or []))
        cards_html.append(f"""
        <article class="card">
          <div class="meta">⭐ {score:.1f}/10 · {_esc(d.get('category'))} · ⏱️ 约 {int(d.get('reading_minutes', 5))} 分钟 · {_esc(item['source'])}</div>
          <h2><a href="{_esc(item['link'])}" target="_blank" rel="noopener">{_esc(d.get('zh_title') or item['original_title'])}</a></h2>
          <p class="oneliner">💡 {_esc(d.get('one_liner'))}</p>
          <ul>{kps}</ul>
          <p class="who">🎯 <strong>精读建议：</strong>{_esc(d.get('who_should_read'))}</p>
        </article>
        """)

    cards_joined = "\n".join(cards_html) or "<p>暂无已生成的精读文章，等待首次运行。</p>"

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{_esc(feed_title)}</title>
  <link rel="alternate" type="application/rss+xml" title="{_esc(feed_title)}" href="./feed.xml" />
  <style>
    :root {{ color-scheme: light dark; --bg: #f6f7f5; --card: #ffffff; --fg: #1d2622; --muted: #5d6b64; --accent: #2f6f57; --border: #dfe5e1; }}
    @media (prefers-color-scheme: dark) {{
      :root {{ --bg: #121715; --card: #1b221f; --fg: #e8efe9; --muted: #9aa8a0; --accent: #6ec49f; --border: #2c3732; }}
    }}
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif; background: var(--bg); color: var(--fg); margin: 0; padding: 24px 16px 64px; line-height: 1.65; }}
    .wrap {{ max-width: 720px; margin: 0 auto; }}
    header {{ background: var(--card); border: 1px solid var(--border); border-radius: 16px; padding: 22px; margin-bottom: 20px; }}
    h1 {{ font-size: 1.35rem; margin: 0 0 8px; }}
    .desc {{ color: var(--muted); font-size: 0.92rem; margin: 0 0 16px; }}
    .btn-row {{ display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }}
    button, .rss-link {{ background: var(--accent); color: #fff; border: none; border-radius: 10px; padding: 10px 16px; font-size: 0.92rem; font-weight: 600; cursor: pointer; text-decoration: none; }}
    @media (prefers-color-scheme: dark) {{ button, .rss-link {{ color: #0e1713; }} }}
    .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 18px 20px; margin-bottom: 14px; }}
    .meta {{ font-size: 0.82rem; color: var(--accent); font-weight: 600; margin-bottom: 6px; }}
    .card h2 {{ font-size: 1.12rem; margin: 0 0 10px; }}
    .card h2 a {{ color: var(--fg); text-decoration: none; }}
    .oneliner {{ background: rgba(47,111,87,0.09); border-left: 3px solid var(--accent); padding: 8px 12px; border-radius: 6px; font-size: 0.93rem; margin: 10px 0; }}
    ul {{ padding-left: 20px; font-size: 0.91rem; margin: 10px 0; }}
    li {{ margin-bottom: 6px; }}
    .who {{ font-size: 0.86rem; color: var(--muted); margin: 10px 0 0; }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <h1>{_esc(feed_title)}</h1>
      <p class="desc">{_esc(feed_description)}<br/><small>最近更新：{updated_str}（共保留最近 {len(items)} 篇高分精读）</small></p>
      <div class="btn-row">
        <button onclick="copyRss(this)">📋 一键复制 Capy Reader 订阅链接</button>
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
        btn.textContent = '✅ 已复制！去 Capy Reader 粘贴添加即可';
        setTimeout(() => btn.textContent = old, 3000);
      }});
    }}
  </script>
</body>
</html>
"""
