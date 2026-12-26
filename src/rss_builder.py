"""
生成专为 Capy Reader 原生深浅色排版定制的 RSS 2.0 (docs/feed.xml) 与可视化主页 (docs/index.html)
深度应用 evanbio/The_Economist (TE Weekly) 全套编辑与语言闭环设计，并支持《另辟西径》『本期外刊』双层来源标记：
1. 支持三种内容层级：
   - 【跨刊主线】：串联当批多篇跨学科文章的共同论点综述（TE Weekly Review 同款）
   - 【TE Weekly】：原作者全文无损直达
   - 【单篇精读】（含《另辟西径》本期外刊专属溯源标记）：来源标记 + 开篇具体场景 + 核心判断 + 机制/约束分节 + 重点原段双语对照 + 保留意见 + 值得继续观察的线索 + 全新例句表达拆解 + 『把表达放回论证里』微论证实战段落 + 分隔线下方纯净原文
2. 主页顶部无缝联动『可迁移表达功能库（expressions.html）』与 RSS 一键订阅。
"""
from __future__ import annotations

import html
import re
from datetime import datetime, timezone
from email.utils import format_datetime
from typing import Any


def _esc(text: Any) -> str:
    return html.escape(str(text or ""), quote=True)


def _esc_with_bold(text: Any) -> str:
    """先做严格 HTML 转义，再把 **phrase** 安全转为 <strong>phrase</strong>。"""
    escaped = _esc(text)
    return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)


def _render_language_loop_html(digest: dict[str, Any], is_synthesis: bool = False) -> list[str]:
    """渲染 TE Weekly 同款『值得带走的表达 + 把表达放回论证里』完整语言闭环。"""
    parts: list[str] = []
    exprs = [
        ex for ex in (digest.get("expressions") or [])
        if isinstance(ex, dict) and str(ex.get("phrase") or "").strip()
    ]
    if not exprs:
        return parts

    heading_title = "本期值得带走的表达" if is_synthesis else "值得带走的表达"
    parts.append(f"<h3>{heading_title}</h3>")

    intro = _esc(digest.get("expressions_intro") or "")
    if intro:
        parts.append(f"<p><em>{intro}</em></p>")

    max_expr = 8 if is_synthesis else 5
    for idx, ex in enumerate(exprs[:max_expr], 1):
        phrase = _esc(ex.get("phrase") or "")
        fcat = _esc(ex.get("func_category") or "")
        func = _esc(ex.get("function") or "").removeprefix("功能：").removeprefix("功能:")
        meaning = _esc(ex.get("meaning") or "").removeprefix("含义：").removeprefix("含义:")
        ex_en = _esc(ex.get("example_en") or "")
        ex_zh = _esc(ex.get("example_zh") or "")
        usage = _esc(ex.get("usage_note") or "").removeprefix("搭配与分寸：").removeprefix("用法提示：")

        cat_badge = f" · {fcat}" if fcat else ""
        parts.append(f"<h4>{idx}. {phrase}</h4>")
        meta_lines = []
        if func:
            meta_lines.append(f"<strong>功能{cat_badge}</strong>：{func}")
        if meaning:
            meta_lines.append(f"<strong>含义</strong>：{meaning}")
        if meta_lines:
            parts.append("<p>" + "<br/>".join(meta_lines) + "</p>")
        if ex_en:
            quote_inner = f"<p><em>{ex_en}</em>"
            if ex_zh:
                quote_inner += f"<br/>{ex_zh}"
            quote_inner += "</p>"
            parts.append(f"<blockquote>{quote_inner}</blockquote>")
        if usage:
            parts.append(f"<p>{usage}</p>")

    syn = digest.get("expression_synthesis")
    if isinstance(syn, dict) and str(syn.get("paragraph_en") or "").strip():
        para_en = _esc_with_bold(syn.get("paragraph_en") or "")
        para_zh = _esc(syn.get("paragraph_zh") or "")
        logic_note = _esc_with_bold(syn.get("logic_note") or "")
        parts.append("<h3>把表达放回论证里</h3>")
        quote_block = f"<blockquote><p>{para_en}</p>"
        if para_zh:
            quote_block += f"<p>{para_zh}</p>"
        quote_block += "</blockquote>"
        parts.append(quote_block)
        if logic_note:
            parts.append(f"<p>{logic_note}</p>")

    return parts


def render_capy_item_html(item: dict[str, Any]) -> str:
    """使用纯语义 HTML 渲染 TE Weekly 同款排版（完美适配 Capy Reader 日间 / 夜间 / OLED 纯黑模式）。"""
    source = _esc(item.get("source") or "")
    orig_title = _esc(item.get("original_title") or "")
    link = _esc(item.get("link") or "")
    item_type = item.get("item_type") or ("passthrough" if item.get("passthrough") else "close_reading")

    if item_type == "passthrough":
        return "\n".join([
            f'<p><em>{source} · 原文全文直达 ｜ <a href="{link}">打开原网页</a></em></p>',
            "<hr/>",
            item.get("clean_html") or f"<p>{_esc(item.get('plain_text') or '')}</p>",
        ])

    digest = item["digest"]
    is_syn = item_type == "synthesis"
    score = float(digest.get("score", 0.0))
    cat = _esc(digest.get("category") or ("跨刊主线" if is_syn else "精选"))
    mins = int(digest.get("reading_minutes") or (4 if is_syn else 5))
    prov = item.get("provenance") if isinstance(item.get("provenance"), dict) else None

    parts: list[str] = []
    if is_syn:
        sub_en = _esc(digest.get("en_subtitle") or "")
        sub_str = f" · {sub_en}" if sub_en else ""
        ref_count = len(item.get("member_articles") or [])
        syn_tag = _esc(item.get("synthesis_scope_label") or "跨刊主线综述")
        parts.append(
            f"<p><em>{syn_tag} · 串联本期 {ref_count} 篇深度文章{sub_str} · 预计阅读 {mins} 分钟</em></p>"
        )
        if digest.get("summary_line"):
            parts.append(f"<p><em>{_esc(digest['summary_line'])}</em></p>")
    else:
        parts.append(
            f"<p><em>{source} · {cat} · 评分 {score:.1f} · 原文约 {mins} 分钟</em></p>"
        )
        if prov:
            p_pod = _esc(prov.get("podcast_name") or "另辟西径")
            p_title = _esc(prov.get("episode_title") or "")
            p_url = _esc(prov.get("episode_url") or "")
            p_pub = _esc(prov.get("origin_pub") or "")
            p_date = _esc(prov.get("episode_date") or "")
            date_note = f"（{p_date}）" if p_date else ""
            parts.append(
                f'<blockquote><p><strong>来源标记</strong>：选自小宇宙播客《{p_pod}》'
                f'<a href="{p_url}">{p_title}</a>{date_note}「本期外刊」<br/>'
                f'<strong>原刊出处</strong>：{p_pub} · <a href="{link}"><em>{orig_title}</em></a></p></blockquote>'
            )

    # 1. 开篇具体场景 + 核心判断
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

    # 3. 重点原段双语对照（单篇精读专属）
    if not is_syn:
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
        parts.append(f"<h3>{'本期的保留意见' if is_syn else '保留意见'}</h3>")
        parts.append(f"<p>{reservation}</p>")

    # 5. 值得继续观察的事 / 观察线索
    watch_list = [
        str(w).strip() for w in (digest.get("what_to_watch") or [])
        if str(w or "").strip()
    ]
    if watch_list:
        watch_heading = f"值得继续观察的 {len(watch_list)} 件事" if is_syn else "值得继续观察的线索"
        parts.append(f"<h3>{watch_heading}</h3>")
        parts.append("<ul>")
        for w in watch_list[:5]:
            parts.append(f"<li>{_esc(w)}</li>")
        parts.append("</ul>")

    # 6. 值得带走的表达 + 把表达放回论证里
    parts.extend(_render_language_loop_html(digest, is_synthesis=is_syn))

    # 播客外部链接保留
    ext_links = item.get("ext_links") or []
    if ext_links and ("播客" in cat or item.get("audio_enclosure")):
        parts.append("<h3>本期提及延伸阅读</h3><ul>")
        for ext in ext_links[:6]:
            parts.append(f'<li><a href="{_esc(ext["url"])}">{_esc(ext["text"])}</a></li>')
        parts.append("</ul>")

    parts.append("<hr/>")
    if is_syn:
        members = item.get("member_articles") or []
        if members:
            parts.append("<h3>本期串联的原文清单</h3><ul>")
            for m in members:
                m_src = _esc(m.get("source") or "")
                m_zh = _esc(m.get("zh_title") or m.get("original_title") or "")
                m_orig = _esc(m.get("original_title") or "")
                m_link = _esc(m.get("link") or "")
                m_claim = _esc(m.get("central_claim") or "")
                ep_note = ""
                if m.get("episode_url") and m.get("episode_title"):
                    ep_note = f' ｜ <a href="{_esc(m["episode_url"])}">播客原集：{_esc(m["episode_title"])}</a>'
                parts.append(
                    f'<li><strong>[{m_src}]</strong> <a href="{m_link}">{m_zh}</a>'
                    f'（<em>{m_orig}</em>）{ep_note}<br/>{m_claim}</li>'
                )
            parts.append("</ul>")
    else:
        prov_tail = ""
        if prov and prov.get("episode_url"):
            prov_tail = f' ｜ <a href="{_esc(prov["episode_url"])}">收听《{_esc(prov.get("podcast_name","另辟西径"))}》{_esc(prov.get("episode_vol",""))} 原节目</a>'
        parts.append(
            f'<p><em>以下为原文全文：《{orig_title}》（<a href="{link}">打开原网页</a>{prov_tail}）</em></p>'
        )
        parts.append(item.get("clean_html") or f"<p>{_esc(item.get('plain_text') or '')}</p>")

    return "\n".join(parts)


def format_item_display_title(item: dict[str, Any]) -> str:
    item_type = item.get("item_type") or ("passthrough" if item.get("passthrough") else "close_reading")
    if item_type == "passthrough":
        return f"【TE Weekly】{item['original_title']}"
    digest = item["digest"]
    zh_title = digest.get("zh_title") or item["original_title"]
    if item_type == "synthesis":
        n_ref = len(item.get("member_articles") or [])
        scope = item.get("synthesis_scope_short") or "跨刊主线"
        suffix = f" · {n_ref}篇合参" if n_ref else ""
        return f"【{scope}{suffix}】{zh_title}"
    score = float(digest.get("score", 0.0))
    prov = item.get("provenance") if isinstance(item.get("provenance"), dict) else None
    if prov:
        pod = prov.get("podcast_name") or "另辟西径"
        vol = prov.get("episode_vol") or ""
        pub = prov.get("origin_pub") or item["source"]
        return f"【{pod}{vol}外刊｜{pub} · {score:.1f}】{zh_title}"
    return f"【{item['source']} · {score:.1f}】{zh_title}"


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
        item_type = item.get("item_type") or ("passthrough" if item.get("passthrough") else "close_reading")
        if item_type == "passthrough":
            cat = "原味专栏"
        elif item_type == "synthesis":
            cat = "跨刊主线"
        elif item.get("provenance"):
            cat = f"另辟西径外刊"
        else:
            cat = item["digest"].get("category") or "精选"

        display_title = format_item_display_title(item)
        ts = float(item.get("published_ts") or datetime.now(timezone.utc).timestamp())
        pub_rfc = format_datetime(datetime.fromtimestamp(ts, tz=timezone.utc))
        body_html = render_capy_item_html(item)

        xml_lines.append("    <item>")
        xml_lines.append(f"      <title>{_esc(display_title)}</title>")
        xml_lines.append(f"      <link>{_esc(item['link'])}</link>")
        xml_lines.append(f'      <guid isPermaLink="false">ai-capy-v6-{_esc(item["id"])}</guid>')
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
    total_expressions: int = 0,
) -> str:
    updated_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    cards_html: list[str] = []

    for item in items[:35]:
        item_type = item.get("item_type") or ("passthrough" if item.get("passthrough") else "close_reading")
        anchor_id = f"item-{_esc(item['id'])}"

        if item_type == "passthrough":
            excerpt = _esc((item.get("plain_text") or "")[:210])
            cards_html.append(f"""
            <article class="card" id="{anchor_id}">
              <div class="meta"><span class="pill pill-te">TE Weekly 原味直达</span></div>
              <h2><a href="{_esc(item['link'])}" target="_blank" rel="noopener">{_esc(item['original_title'])}</a></h2>
              <p class="lead">{excerpt}……</p>
            </article>
            """)
            continue

        d = item["digest"]
        is_syn = item_type == "synthesis"
        score = float(d.get("score", 0.0))
        lead = _esc(d.get("lead_scene") or "")
        claim = _esc(d.get("central_claim") or d.get("one_liner") or "")
        prov = item.get("provenance") if isinstance(item.get("provenance"), dict) else None

        secs_html = "".join(
            f'<div class="sec"><strong>{i}. {_esc(s.get("heading"))}</strong><p>{_esc(s.get("body"))}</p></div>'
            for i, s in enumerate(d.get("sections") or [], 1)
            if isinstance(s, dict)
        )
        res_html = (
            f'<div class="res"><strong>{"本期的保留意见" if is_syn else "保留意见"}：</strong>{_esc(d.get("reservation"))}</div>'
            if d.get("reservation")
            else ""
        )
        watch_items = [str(w).strip() for w in (d.get("what_to_watch") or []) if str(w or "").strip()]
        watch_html = (
            '<div class="res"><strong>值得继续观察：</strong><ul>'
            + "".join(f"<li>{_esc(w)}</li>" for w in watch_items[:4])
            + "</ul></div>"
            if watch_items
            else ""
        )

        syn_block = d.get("expression_synthesis")
        practice_html = ""
        if isinstance(syn_block, dict) and str(syn_block.get("paragraph_en") or "").strip():
            p_en = _esc_with_bold(syn_block.get("paragraph_en") or "")
            p_zh = _esc(syn_block.get("paragraph_zh") or "")
            p_note = _esc_with_bold(syn_block.get("logic_note") or "")
            practice_html = (
                f'<div class="practice"><strong>把表达放回论证里：</strong>'
                f'<blockquote><p>{p_en}</p><p class="zh">{p_zh}</p></blockquote>'
                f'<p class="note">{p_note}</p></div>'
            )

        prov_banner = ""
        if is_syn:
            en_sub = f" · {_esc(d.get('en_subtitle'))}" if d.get("en_subtitle") else ""
            n_ref = len(item.get("member_articles") or [])
            scope_lbl = _esc(item.get("synthesis_scope_label") or "跨刊主线综述")
            badge_html = f'<span class="pill pill-syn">{scope_lbl} · {n_ref} 篇合参</span>{en_sub}'
            title_inner = _esc(d.get("zh_title") or item["original_title"])
        elif prov:
            p_pod = _esc(prov.get("podcast_name") or "另辟西径")
            p_vol = _esc(prov.get("episode_vol") or "")
            p_pub = _esc(prov.get("origin_pub") or "")
            p_ep_title = _esc(prov.get("episode_title") or "")
            p_ep_url = _esc(prov.get("episode_url") or "")
            badge_html = (
                f'<span class="pill pill-syn">{p_pod} {p_vol} 本期外刊</span> · '
                f'原刊：{p_pub} · {score:.1f} 分 · 原文约 {int(d.get("reading_minutes", 5))} 分钟'
            )
            prov_banner = (
                f'<div class="prov">来源节目：<a href="{p_ep_url}" target="_blank" rel="noopener">《{p_pod}》{p_ep_title}</a>'
                f' ｜ 英文原题：<a href="{_esc(item["link"])}" target="_blank" rel="noopener"><em>{_esc(item["original_title"])}</em></a></div>'
            )
            title_inner = f'<a href="{_esc(item["link"])}" target="_blank" rel="noopener">{_esc(d.get("zh_title") or item["original_title"])}</a>'
        else:
            badge_html = (
                f"{_esc(item['source'])} · {_esc(d.get('category'))} · {score:.1f} 分 · "
                f"原文约 {int(d.get('reading_minutes', 5))} 分钟"
            )
            title_inner = f'<a href="{_esc(item["link"])}" target="_blank" rel="noopener">{_esc(d.get("zh_title") or item["original_title"])}</a>'

        card_cls = "card card-syn" if is_syn else "card"
        cards_html.append(f"""
        <article class="{card_cls}" id="{anchor_id}">
          <div class="meta">{badge_html}</div>
          <h2>{title_inner}</h2>
          {prov_banner}
          <p class="lead">{lead}</p>
          <p class="claim">{claim}</p>
          {secs_html}
          {res_html}
          {watch_html}
          {practice_html}
        </article>
        """)

    cards_joined = "\n".join(cards_html) or "<p>暂无已生成的精读文章，等待运行。</p>"
    expr_label = f"可迁移表达功能库（{total_expressions} 条）" if total_expressions else "可迁移表达功能库"

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{_esc(feed_title)}</title>
  <link rel="alternate" type="application/rss+xml" title="{_esc(feed_title)}" href="./feed.xml" />
  <style>
    :root {{ color-scheme: light dark; --bg: #f7f7f5; --card: #ffffff; --fg: #1c221f; --muted: #5e6963; --accent: #2d5f4c; --accent-soft: #eaf2ee; --border: #e2e6e3; }}
    @media (prefers-color-scheme: dark) {{
      :root {{ --bg: #121614; --card: #1a201d; --fg: #e7ede9; --muted: #99a69f; --accent: #78c2a3; --accent-soft: #1f2e28; --border: #2b3530; }}
    }}
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif; background: var(--bg); color: var(--fg); margin: 0; padding: 24px 16px 64px; line-height: 1.74; }}
    .wrap {{ max-width: 720px; margin: 0 auto; }}
    header {{ background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 22px; margin-bottom: 20px; }}
    h1 {{ font-size: 1.32rem; margin: 0 0 8px; }}
    .desc {{ color: var(--muted); font-size: 0.91rem; margin: 0 0 16px; }}
    .btn-row {{ display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }}
    button, .rss-link, .sec-link {{ background: var(--accent); color: #fff; border: none; border-radius: 8px; padding: 9px 15px; font-size: 0.89rem; font-weight: 600; cursor: pointer; text-decoration: none; }}
    .sec-link {{ background: var(--accent-soft); color: var(--accent); border: 1px solid var(--border); }}
    @media (prefers-color-scheme: dark) {{ button, .rss-link {{ color: #0e1613; }} }}
    .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 20px 22px; margin-bottom: 16px; }}
    .card-syn {{ border-color: var(--accent); border-width: 1.5px; }}
    .meta {{ font-size: 0.81rem; color: var(--muted); margin-bottom: 8px; }}
    .pill {{ display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 0.76rem; font-weight: 600; }}
    .pill-syn {{ background: var(--accent-soft); color: var(--accent); }}
    .pill-te {{ background: var(--accent-soft); color: var(--muted); }}
    .card h2 {{ font-size: 1.16rem; margin: 0 0 10px; }}
    .card h2 a {{ color: var(--fg); text-decoration: none; }}
    .prov {{ font-size: 0.83rem; color: var(--muted); background: var(--accent-soft); padding: 7px 11px; border-radius: 7px; margin: 0 0 12px; }}
    .prov a {{ color: var(--accent); text-decoration: none; }}
    .lead {{ font-size: 0.94rem; margin: 0 0 10px; }}
    .claim {{ font-weight: 600; border-left: 3px solid var(--accent); padding-left: 12px; margin: 10px 0 14px; font-size: 0.95rem; }}
    .sec {{ margin-top: 12px; font-size: 0.92rem; }}
    .sec p {{ margin: 4px 0 0; }}
    .res {{ margin-top: 14px; padding-top: 10px; border-top: 1px solid var(--border); font-size: 0.88rem; color: var(--muted); }}
    .res ul {{ margin: 6px 0 0; padding-left: 18px; }}
    .practice {{ margin-top: 14px; padding-top: 12px; border-top: 1px solid var(--border); font-size: 0.89rem; }}
    .practice blockquote {{ margin: 8px 0; padding: 10px 14px; background: var(--accent-soft); border-left: 3px solid var(--accent); border-radius: 6px; }}
    .practice blockquote p {{ margin: 0 0 6px; }}
    .practice blockquote p.zh {{ margin: 0; color: var(--muted); font-size: 0.87rem; }}
    .practice .note {{ margin: 6px 0 0; color: var(--muted); font-size: 0.85rem; }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <h1>{_esc(feed_title)}</h1>
      <p class="desc">{_esc(feed_description)}<br/><small>最近更新：{updated_str}（当前归档 {len(items)} 篇跨刊综述与单篇精读）</small></p>
      <div class="btn-row">
        <button onclick="copyRss(this)">复制 Capy Reader 订阅链接</button>
        <a class="rss-link" href="./feed.xml">打开 feed.xml</a>
        <a class="sec-link" href="./expressions.html">{_esc(expr_label)}</a>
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
