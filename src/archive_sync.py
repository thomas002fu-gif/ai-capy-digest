"""
借鉴 evanbio/The_Economist (scripts/sync-issue-archive.mjs + Language Roundup) 的知识沉淀层：
1. 维护跨周期持久化的可迁移英文表达库 (docs/expressions_vault.json)，不受 RSS 60 篇滚动窗口限制；
2. 输出带 schemaVersion 的静态数据接口 (docs/api/archive.json 与 docs/api/expressions.json)；
3. 生成按『六大论证功能』组织并收录『把表达放回论证里』微论证范本的独立页面 (docs/expressions.html)；
4. 幂等同步仓库首页 README.md 中的 <!-- BEGIN:latest-digest --> 与 <!-- BEGIN:digest-archive --> 归档目录表。
"""
from __future__ import annotations

import html
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ai_reader import FUNC_CATEGORIES

LATEST_START = "<!-- BEGIN:latest-digest -->"
LATEST_END = "<!-- END:latest-digest -->"
ARCHIVE_START = "<!-- BEGIN:digest-archive -->"
ARCHIVE_END = "<!-- END:digest-archive -->"

FUNC_DESCRIPTIONS: dict[str, str] = {
    "条件与前提": "界定结果依赖的关键条件、门槛，或区分原则性同意与实际落地",
    "因果与推演": "总结曲折过程后的实际后果，或把同一推理延伸至反面情形",
    "代价与比例": "衡量成本转移、反应是否失衡，或描述限制跌幅的托底机制",
    "阻力与应对": "说明如何绕过限制、处于被动防守，或挺过阶段性逆境",
    "表象与实质": "区分暂时借用的外力、表面代理信号与事物自身的独立价值",
    "立场与分寸": "表达克制的质疑、程度调低或持续抵制外部压力",
}


def _esc(text: Any) -> str:
    return html.escape(str(text or ""), quote=True)


def _esc_with_bold(text: Any) -> str:
    escaped = _esc(text)
    return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)


def _esc_md_cell(value: str) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ").strip()


def normalize_func_category(raw_cat: str, func_desc: str = "") -> str:
    cleaned = (raw_cat or "").strip()
    if cleaned in FUNC_CATEGORIES:
        return cleaned
    probe = f"{cleaned} {func_desc}"
    if any(k in probe for k in ("条件", "前提", "取决于", "原则", "门槛")):
        return "条件与前提"
    if any(k in probe for k in ("因果", "后果", "结果", "延伸", "推理", "逻辑")):
        return "因果与推演"
    if any(k in probe for k in ("代价", "成本", "比例", "过度", "下限", "支撑")):
        return "代价与比例"
    if any(k in probe for k in ("阻力", "障碍", "绕过", "被动", "逆境", "危机", "渡过")):
        return "阻力与应对"
    if any(k in probe for k in ("借", "表面", "独立", "本身", "实质", "信号")):
        return "表象与实质"
    return "立场与分寸"


def update_expression_vault(
    existing_vault: dict[str, Any],
    items: list[dict[str, Any]],
    site_url: str,
) -> dict[str, Any]:
    """从归档条目中增量吸收英文表达与『把表达放回论证里』实战段落，按短语去重持久化。"""
    expr_map: dict[str, dict[str, Any]] = {}
    for old_ex in existing_vault.get("expressions") or []:
        key = str(old_ex.get("phrase") or "").strip().lower()
        if key:
            expr_map[key] = old_ex

    practice_map: dict[str, dict[str, Any]] = {}
    for old_pr in existing_vault.get("practices") or []:
        pid = str(old_pr.get("item_id") or "").strip()
        if pid:
            practice_map[pid] = old_pr

    # 按时间正序吸收，让更新的精读覆盖同短语旧记录
    chronological = sorted(items, key=lambda x: float(x.get("published_ts") or 0))
    for item in chronological:
        if item.get("passthrough"):
            continue
        digest = item.get("digest") or {}
        item_id = str(item.get("id") or "")
        item_type = item.get("item_type") or "close_reading"
        ts = float(item.get("published_ts") or 0)
        dt_str = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d") if ts else ""
        zh_title = str(digest.get("zh_title") or item.get("original_title") or "")
        src_name = str(item.get("source") or "")
        target_link = f"{site_url}/#item-{item_id}" if item_type == "synthesis" else str(item.get("link") or "")

        for ex in digest.get("expressions") or []:
            if not isinstance(ex, dict):
                continue
            phrase = str(ex.get("phrase") or "").strip()
            if not phrase:
                continue
            key = phrase.lower()
            func_txt = str(ex.get("function") or "").removeprefix("功能：").removeprefix("功能:").strip()
            fcat = normalize_func_category(str(ex.get("func_category") or ""), func_txt)
            expr_map[key] = {
                "phrase": phrase,
                "func_category": fcat,
                "function": func_txt,
                "meaning": str(ex.get("meaning") or "").removeprefix("含义：").removeprefix("含义:").strip(),
                "example_en": str(ex.get("example_en") or "").strip(),
                "example_zh": str(ex.get("example_zh") or "").strip(),
                "usage_note": str(ex.get("usage_note") or "").removeprefix("搭配与分寸：").removeprefix("用法提示：").strip(),
                "source": src_name,
                "article_title": zh_title,
                "article_link": target_link,
                "date": dt_str,
                "ts": ts,
            }

        syn = digest.get("expression_synthesis")
        if isinstance(syn, dict) and str(syn.get("paragraph_en") or "").strip():
            practice_map[item_id] = {
                "item_id": item_id,
                "item_type": item_type,
                "source": src_name,
                "article_title": zh_title,
                "article_link": target_link,
                "date": dt_str,
                "ts": ts,
                "paragraph_en": str(syn.get("paragraph_en") or "").strip(),
                "paragraph_zh": str(syn.get("paragraph_zh") or "").strip(),
                "logic_note": str(syn.get("logic_note") or "").strip(),
            }

    sorted_exprs = sorted(expr_map.values(), key=lambda x: float(x.get("ts") or 0), reverse=True)[:500]
    sorted_practices = sorted(practice_map.values(), key=lambda x: float(x.get("ts") or 0), reverse=True)[:80]

    return {
        "schemaVersion": 1,
        "id": "ai-capy-language-roundup",
        "updatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "totalExpressions": len(sorted_exprs),
        "totalPractices": len(sorted_practices),
        "categories": [
            {"name": c, "description": FUNC_DESCRIPTIONS.get(c, "")}
            for c in FUNC_CATEGORIES
        ],
        "expressions": sorted_exprs,
        "practices": sorted_practices,
    }


def build_archive_api_payload(
    items: list[dict[str, Any]],
    total_expressions: int,
    site_url: str,
    feed_url: str,
) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    for it in items:
        ts = float(it.get("published_ts") or 0)
        iso_date = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d") if ts else ""
        itype = it.get("item_type") or ("passthrough" if it.get("passthrough") else "close_reading")
        d = it.get("digest") or {}
        expr_cnt = len([e for e in (d.get("expressions") or []) if isinstance(e, dict) and e.get("phrase")])
        entries.append({
            "id": it.get("id"),
            "date": iso_date,
            "type": itype,
            "source": it.get("source"),
            "category": d.get("category") or ("原味专栏" if itype == "passthrough" else "精选"),
            "score": round(float(d.get("score", 0.0)), 1),
            "zhTitle": d.get("zh_title") or it.get("original_title"),
            "enSubtitle": d.get("en_subtitle") or (it.get("original_title") if itype != "passthrough" else ""),
            "summary": d.get("summary_line") or d.get("central_claim") or "",
            "link": it.get("link"),
            "portalAnchor": f"{site_url}/#item-{it.get('id')}",
            "expressionCount": expr_cnt,
        })

    return {
        "schemaVersion": 1,
        "id": "ai-capy-digest",
        "updatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "siteUrl": site_url,
        "feedUrl": feed_url,
        "expressionsUrl": f"{site_url}/expressions.html",
        "totalItems": len(entries),
        "totalExpressions": total_expressions,
        "items": entries,
    }


def build_expressions_html(vault: dict[str, Any], feed_title: str) -> str:
    """生成 TE Weekly『Language Roundup』同款可迁移表达功能库页面。"""
    exprs: list[dict[str, Any]] = vault.get("expressions") or []
    practices: list[dict[str, Any]] = vault.get("practices") or []
    updated_str = vault.get("updatedAt") or ""

    cat_counts: dict[str, int] = {c: 0 for c in FUNC_CATEGORIES}
    for ex in exprs:
        c = ex.get("func_category") or "立场与分寸"
        cat_counts[c] = cat_counts.get(c, 0) + 1

    filter_btns = [
        f'<button class="fbtn active" data-cat="all" onclick="filterCat(\'all\', this)">全部（{len(exprs)}）</button>'
    ]
    for c in FUNC_CATEGORIES:
        cnt = cat_counts.get(c, 0)
        if cnt > 0:
            filter_btns.append(
                f'<button class="fbtn" data-cat="{_esc(c)}" onclick="filterCat(\'{_esc(c)}\', this)">{_esc(c)}（{cnt}）</button>'
            )

    expr_cards: list[str] = []
    for ex in exprs:
        phrase = _esc(ex.get("phrase"))
        fcat = _esc(ex.get("func_category"))
        func = _esc(ex.get("function"))
        meaning = _esc(ex.get("meaning"))
        ex_en = _esc(ex.get("example_en"))
        ex_zh = _esc(ex.get("example_zh"))
        usage = _esc(ex.get("usage_note"))
        src = _esc(ex.get("source"))
        art_title = _esc(ex.get("article_title"))
        art_link = _esc(ex.get("article_link"))
        dt = _esc(ex.get("date"))
        search_blob = _esc(f"{ex.get('phrase','')} {ex.get('func_category','')} {ex.get('function','')} {ex.get('meaning','')} {ex.get('example_en','')} {ex.get('example_zh','')}".lower())

        expr_cards.append(f"""
        <article class="ecard" data-cat="{fcat}" data-search="{search_blob}">
          <div class="etop">
            <span class="phrase">{phrase}</span>
            <span class="pill">{fcat}</span>
          </div>
          <p class="row"><strong>功能：</strong>{func}</p>
          <p class="row"><strong>含义：</strong>{meaning}</p>
          <blockquote>
            <p class="en"><em>{ex_en}</em></p>
            <p class="zh">{ex_zh}</p>
          </blockquote>
          <p class="usage">{usage}</p>
          <div class="emeta">{dt} · 选自 {src}《<a href="{art_link}" target="_blank" rel="noopener">{art_title}</a>》</div>
        </article>
        """)

    practice_cards: list[str] = []
    for pr in practices[:20]:
        p_en = _esc_with_bold(pr.get("paragraph_en"))
        p_zh = _esc(pr.get("paragraph_zh"))
        p_note = _esc_with_bold(pr.get("logic_note"))
        p_title = _esc(pr.get("article_title"))
        p_link = _esc(pr.get("article_link"))
        p_src = _esc(pr.get("source"))
        p_dt = _esc(pr.get("date"))
        practice_cards.append(f"""
        <article class="pcard">
          <div class="emeta">{p_dt} · {p_src} · <a href="{p_link}" target="_blank" rel="noopener">{p_title}</a></div>
          <blockquote>
            <p class="en">{p_en}</p>
            <p class="zh">{p_zh}</p>
          </blockquote>
          <p class="usage">{p_note}</p>
        </article>
        """)

    expr_joined = "\n".join(expr_cards) or "<p>暂无收录的英文表达，等待首次云端精读运行。</p>"
    practice_joined = "\n".join(practice_cards) or "<p>暂无微论证段落记录。</p>"

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>可迁移表达功能库 · {_esc(feed_title)}</title>
  <style>
    :root {{ color-scheme: light dark; --bg: #f7f7f5; --card: #ffffff; --fg: #1c221f; --muted: #5e6963; --accent: #2d5f4c; --accent-soft: #eaf2ee; --border: #e2e6e3; }}
    @media (prefers-color-scheme: dark) {{
      :root {{ --bg: #121614; --card: #1a201d; --fg: #e7ede9; --muted: #99a69f; --accent: #78c2a3; --accent-soft: #1f2e28; --border: #2b3530; }}
    }}
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif; background: var(--bg); color: var(--fg); margin: 0; padding: 24px 16px 64px; line-height: 1.72; }}
    .wrap {{ max-width: 740px; margin: 0 auto; }}
    header {{ background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 22px; margin-bottom: 18px; }}
    h1 {{ font-size: 1.28rem; margin: 0 0 6px; }}
    .desc {{ color: var(--muted); font-size: 0.9rem; margin: 0 0 14px; }}
    .nav-row {{ display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 14px; }}
    .nav-link {{ background: var(--accent-soft); color: var(--accent); border: 1px solid var(--border); border-radius: 8px; padding: 7px 13px; font-size: 0.87rem; font-weight: 600; text-decoration: none; }}
    .search-box {{ width: 100%; box-sizing: border-box; padding: 9px 12px; border-radius: 8px; border: 1px solid var(--border); background: var(--bg); color: var(--fg); font-size: 0.92rem; margin-bottom: 12px; }}
    .filters {{ display: flex; flex-wrap: wrap; gap: 7px; }}
    .fbtn {{ background: var(--bg); color: var(--muted); border: 1px solid var(--border); border-radius: 999px; padding: 5px 12px; font-size: 0.81rem; cursor: pointer; }}
    .fbtn.active {{ background: var(--accent); color: #fff; border-color: var(--accent); font-weight: 600; }}
    @media (prefers-color-scheme: dark) {{ .fbtn.active {{ color: #0e1613; }} }}
    h2.sec-title {{ font-size: 1.08rem; margin: 24px 0 12px; }}
    .ecard, .pcard {{ background: var(--card); border: 1px solid var(--border); border-radius: 13px; padding: 17px 20px; margin-bottom: 13px; }}
    .etop {{ display: flex; justify-content: space-between; align-items: baseline; gap: 10px; margin-bottom: 8px; }}
    .phrase {{ font-size: 1.08rem; font-weight: 700; }}
    .pill {{ background: var(--accent-soft); color: var(--accent); border-radius: 999px; padding: 2px 10px; font-size: 0.76rem; font-weight: 600; white-space: nowrap; }}
    .row {{ margin: 4px 0; font-size: 0.91rem; }}
    blockquote {{ margin: 10px 0; padding: 10px 14px; background: var(--accent-soft); border-left: 3px solid var(--accent); border-radius: 6px; }}
    blockquote p {{ margin: 0 0 5px; font-size: 0.92rem; }}
    blockquote p.zh {{ margin: 0; color: var(--muted); font-size: 0.87rem; }}
    .usage {{ margin: 8px 0; font-size: 0.88rem; color: var(--fg); }}
    .emeta {{ font-size: 0.79rem; color: var(--muted); margin-top: 8px; }}
    .emeta a {{ color: var(--accent); text-decoration: none; }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <h1>可迁移表达功能库（Language Roundup）</h1>
      <p class="desc">借鉴《TE Weekly》语言汇总方法：不按孤立词典释义堆砌，而按表达在论证中承担的六类功能归档。所有例句均为脱敏新写，便于直接迁移到写作与讨论中。<br/><small>最近同步：{_esc(updated_str)} · 累计沉淀 {len(exprs)} 条表达、{len(practices)} 段微论证实战</small></p>
      <div class="nav-row">
        <a class="nav-link" href="./index.html">← 返回精读主页</a>
        <a class="nav-link" href="#practices">跳转『把表达放回论证里』实战库</a>
        <a class="nav-link" href="./feed.xml">RSS 订阅 (feed.xml)</a>
      </div>
      <input class="search-box" id="q" type="search" placeholder="搜索英文短语、论证功能、中文释义或例句…" oninput="applyFilter()" />
      <div class="filters">{"".join(filter_btns)}</div>
    </header>

    <section id="expr-list">
      {expr_joined}
    </section>

    <h2 class="sec-title" id="practices">把表达放回论证里 · 近期微论证段落库</h2>
    <section>
      {practice_joined}
    </section>
  </div>
  <script>
    let currentCat = 'all';
    function filterCat(cat, btn) {{
      currentCat = cat;
      document.querySelectorAll('.fbtn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      applyFilter();
    }}
    function applyFilter() {{
      const q = (document.getElementById('q').value || '').trim().toLowerCase();
      document.querySelectorAll('.ecard').forEach(card => {{
        const matchCat = currentCat === 'all' || card.dataset.cat === currentCat;
        const matchQ = !q || (card.dataset.search || '').includes(q);
        card.style.display = (matchCat && matchQ) ? '' : 'none';
      }});
    }}
  </script>
</body>
</html>
"""


def _replace_marker_block(text: str, start_marker: str, end_marker: str, replacement_inner: str) -> str:
    start = text.find(start_marker)
    end = text.find(end_marker)
    if start == -1 or end == -1 or end < start:
        return text
    block = f"{start_marker}\n{replacement_inner}\n{end_marker}"
    return text[:start] + block + text[end + len(end_marker) :]


def sync_readme_archive(
    readme_path: Path,
    archive_payload: dict[str, Any],
) -> bool:
    """幂等刷新 README.md 的最新一期导览块与往期归档目录表（借鉴 sync-issue-archive.mjs）。"""
    if not readme_path.exists():
        return False

    items: list[dict[str, Any]] = archive_payload.get("items") or []
    site_url = archive_payload.get("siteUrl") or ""
    feed_url = archive_payload.get("feedUrl") or f"{site_url}/feed.xml"
    expr_url = archive_payload.get("expressionsUrl") or f"{site_url}/expressions.html"
    total_exprs = int(archive_payload.get("totalExpressions") or 0)
    today_cn = datetime.now(timezone.utc).strftime("%Y 年 %m 月 %d 日")

    # 1. 构造顶部最新导览块
    featured = next((x for x in items if x.get("type") == "synthesis"), items[0] if items else None)
    if featured:
        f_title = featured.get("zhTitle") or ""
        f_en = f" (*{featured['enSubtitle']}*)" if featured.get("type") == "synthesis" and featured.get("enSubtitle") else ""
        f_link = featured.get("portalAnchor") if featured.get("type") == "synthesis" else (featured.get("link") or site_url)
        f_summary = featured.get("summary") or ""
        f_label = "最新跨刊主线综述" if featured.get("type") == "synthesis" else f"最新精读（{featured.get('source','')}）"
        latest_md = "\n".join([
            "> [!NOTE]",
            f"> **{f_label}：** [{_esc_md_cell(f_title)}]({f_link}){f_en}",
            ">",
            f"> {f_summary}",
            ">",
            f"> **直达入口：** [在线精读主页]({site_url}/) ｜ [可迁移表达功能库（已沉淀 {total_exprs} 条）]({expr_url}) ｜ [Capy Reader RSS]({feed_url})  ",
            f"> **最近更新：** {today_cn}",
        ])
    else:
        latest_md = "\n".join([
            "> [!NOTE]",
            f"> **直达入口：** [在线精读主页]({site_url}/) ｜ [可迁移表达功能库]({expr_url}) ｜ [Capy Reader RSS]({feed_url})",
            f"> **状态：** 等待云端首次生成归档。",
        ])

    # 2. 构造按年份分组的往期归档表
    by_year: dict[str, list[dict[str, Any]]] = {}
    for it in items:
        d_str = str(it.get("date") or "")
        year = d_str[:4] if len(d_str) >= 4 else datetime.now(timezone.utc).strftime("%Y")
        by_year.setdefault(year, []).append(it)

    year_sections: list[str] = []
    for year in sorted(by_year.keys(), reverse=True):
        rows = [
            f"### {year}",
            "",
            "| 日期 | 栏目 / 来源 | 命题标题 | 分类 · 评分 | 表达 |",
            "| --- | --- | --- | --- | ---: |",
        ]
        for it in by_year[year][:45]:
            d_str = str(it.get("date") or "")
            mm_dd = d_str[5:] if len(d_str) >= 10 else d_str
            itype = it.get("type")
            title_cell = _esc_md_cell(it.get("zhTitle") or "")
            if itype == "synthesis":
                src_cell = "**跨刊主线**"
                link_target = it.get("portalAnchor") or site_url
                title_md = f"[**{title_cell}**]({link_target})"
                cat_cell = "跨刊合参"
            elif itype == "passthrough":
                src_cell = "TE Weekly"
                title_md = f"[{title_cell}]({it.get('link')})"
                cat_cell = "原味直达"
            else:
                src_cell = _esc_md_cell(it.get("source") or "")
                portal_link = it.get("portalAnchor") or site_url
                orig_link = it.get("link") or portal_link
                title_md = f"[{title_cell}]({portal_link}) · [原文]({orig_link})"
                cat_cell = f"{_esc_md_cell(it.get('category') or '')} · {it.get('score', 0):.1f}"
            ecnt = int(it.get("expressionCount") or 0)
            expr_cell = f"{ecnt} 条" if ecnt > 0 else "—"
            rows.append(f"| {mm_dd} | {src_cell} | {title_md} | {cat_cell} | {expr_cell} |")
        year_sections.append("\n".join(rows))

    if year_sections:
        archive_md = "\n\n".join(year_sections) + f"\n\n### [浏览完整精读与可迁移表达功能库 →]({expr_url})"
    else:
        archive_md = "_暂无归档记录，首次运行后自动生成。_"

    current_text = readme_path.read_text(encoding="utf-8")
    updated_text = _replace_marker_block(current_text, LATEST_START, LATEST_END, latest_md)
    updated_text = _replace_marker_block(updated_text, ARCHIVE_START, ARCHIVE_END, archive_md)

    if updated_text != current_text:
        readme_path.write_text(updated_text, encoding="utf-8")
        return True
    return False
