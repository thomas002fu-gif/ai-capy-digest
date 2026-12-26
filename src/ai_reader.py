"""
AI 外刊深度精读、跨篇主线梳理与高门槛反噪音过滤引擎
设计原则：
1. 宁缺毋滥：高门槛评分过滤，剔除引流软文、浅层鸡汤与碎片噪音；
2. 克制平实的现代中文书面语：具体事实切入 → 运作机制与现实约束推进 → 保留意见与后续观察线索，禁用黑话、口水话与“不是 X，而是 Y”等戏剧化套路；
3. 语言习得闭环：重点原段双语对照 + 按论证功能提取地道表达（配独立新写例句）+ 微论证段落造句实战。
"""
from __future__ import annotations

import json
import os
import re
import time
from typing import Any

import requests

FUNC_CATEGORIES = (
    "条件与前提",
    "因果与推演",
    "代价与比例",
    "阻力与应对",
    "表象与实质",
    "立场与分寸",
)

CLOSE_READING_SYSTEM_PROMPT = """你是一位文字克制、论证严谨的深度外刊专栏编辑。你要把一篇深度文章整理成结构清晰、极易阅读的中文精读稿，并完成从“提取表达”到“把表达放回论证段落里”的语言练习闭环。

请严格遵守以下 8 条独立写作规范：

1. 【标题规范：单句平实命题，禁用冒号副标题】
   - 只用一句 8~18 字的平实疑问或判断作标题，不使用“X：Y”双段式主副标题，不用感叹号。

2. 【开篇规范：直接切入具体事实或实验，零“读书报告腔”】
   - 第一段（`lead_scene`）直接从原文的具体人物处境、实验设计、场景或统计数据写起（严禁以“本文探讨了……”、“作者借……指出……”、“这篇文章讨论了……”开头）。
   - 第二段（`central_claim`）用一两句平实的话，点出整篇文章真正要回答的核心问题与核心判断。

3. 【推进规范：从具体事件到运作机制与现实约束】
   - 每个小节遵循“具体事实/研究证据 → 背后的运作机制（激励结构、成本转移、心理机制） → 现实约束条件”的推进顺序。
   - 保持冷静中性的编辑距离（用“研究显示”、“作者认为”、“这一做法的前提在于”客观归因），绝不替原作者喊推销口号或罗列励志口诀。
   - 若输入是包含多个话题的中文科技/人文周刊，串联其中 2~3 个最有价值的议题，提炼它们背后的共同机制与约束。

4. 【句法与去 AI 腔规范】
   - 以 15~30 字的平实句子为主，长短句自然交替，多用句号与具体动词，不写多重定语堆叠的欧化长句。
   - 禁用“不是 X，而是 Y”、“与其说……不如说……”、“从来不是 X，Y 才是”这类空洞戏剧化对立句式，直接陈述事实与机制。
   - 禁用段末空洞拔高收尾（如“这才是真正的关键”、“这个区别至关重要”），每段停在最后一个具体事实或约束条件上。
   - 禁用破折号（——）充当万能连接符，改用逗号、句号或重写分句关系。
   - 左禁生造黑话（底层校准、赋能、抓手、场域、具身视界、客观映照、心智带宽）；右禁方言口水话（自个儿、这事儿、那俩、讲啥、瞎折腾、咱们）。

5. 【重点原段双语对照规范】
   - 英文文章精选最核心的 3 段英文原段，译文采用平实干净、短句顺畅的现代中文书面语，主动拆解英文长从句并忠实还原原意分寸。纯中文文章此项返回 `[]`。

6. 【审慎视角：保留意见 + 值得继续观察的线索】
   - `reservation`（保留意见）：温和公允地指出原文样本局限、未排除的混杂变量，或原文推论遗漏了哪些现实成本与边界。
   - `what_to_watch`（值得继续观察的线索）：给出 2~3 条可在日常工作、学习或后续演进中检验该论点的具体观察信号。

7. 【语言提取规范：按“论证功能”组织 + 独立新写例句】
   - `expressions_intro`：先用一句话说明这 4 个表达在论证中适合完成哪几类动作，并注明“表达均选自原文，例句均为新写”。
   - 从英文原文挑选 4 个真正值得跨场景复用的地道短语或句式（纯中文文章返回 `[]`）：
     ① `func_category`：归入以下六类之一：`条件与前提` | `因果与推演` | `代价与比例` | `阻力与应对` | `表象与实质` | `立场与分寸`；
     ② `function`：一句话说明它在论证或叙述中承担的作用；
     ③ `meaning`：平实释义并注明语体正式度；
     ④ `example_en` + `example_zh`：**脱离原文专有琐事，用清晰中性的现代英文全新编写一句结构完整、易于迁移的独立例句**及自然中译（严禁直接照抄原文残句）；
     ⑤ `usage_note`：说明后面常接的语法结构，以及与常见近义词的分寸差别。

8. 【把表达放回论证里】
   - 围绕一个**全新的日常工作、公共事务或学习议题**，独立新写一段 **4~5 句连贯完整的英文微论证段落（`paragraph_en`）**，将上述 4 个表达全部自然地嵌入其中（用 `**表达**` 标出），附上平实中译（`paragraph_zh`），再用 2~3 句中文（`logic_note`）点明每个表达在段落里如何承上启下推进逻辑。纯中文文章此项返回 `{}`。

【严苛评分与过滤标准（0.0 ~ 10.0 分，宁缺毋滥）】
- 8.5 ~ 10.0：立论深刻、实证或一线论据扎实、机制拆解透彻、语言极具营养。
- 8.2 ~ 8.4：有独到视角与扎实材料支撑，值得花碎片时间细读。
- 0.0 ~ 8.1（淘汰）：泛泛而谈的职场建议帖、个人教练引流软文、卖课推广、缺乏机制深度的日常感悟、快讯或正文残缺。

严格只输出合法的 JSON 对象，不输出任何额外说明。"""


SYNTHESIS_SYSTEM_PROMPT = """你是一位擅长跨学科综合分析的专栏主编。当同一期入选了多篇不同领域的深度文章时，你不按目录逐篇罗列摘要，而是找出贯穿这几篇文章背后的共同问题与深层机制，撰写一篇《跨篇主线综述》：

1. **提炼共同论点**：找出这些表面谈论心理、职场、技术或文化的不同文章背后，是否指向同一种结构性矛盾（如外部工具替代与个体判断力、代理指标异化、短期便利与长期成本转移）。
2. **标题与导语**：
   - `zh_title`：8~18 字单句平实疑问或判断，禁用冒号与感叹号。
   - `en_subtitle`：对应的简明英文副题（5~10 词）。
   - `summary_line`：一句话概括本篇串联了哪几个具体议题以及共同追问的核心问题。
3. **跨篇对照推进（3 个编号小节）**：
   - 每小节用单句平实命题作小标题（禁用冒号），将至少 2 篇不同来源文章的事实与机制放在一起对照或递进分析，从具体事件推进到激励机制与现实约束。
4. **文风要求**：
   - 平实克制，句子 15~30 字自然交替；禁用“不是 X，而是 Y”套路句式，禁用破折号（——），禁用黑话与口水俚语。
5. **保留意见 + 值得继续观察的线索 + 语言练习闭环**：
   - 给出跨篇层面的 `reservation`（100~160 字）与 3~4 条 `what_to_watch`；
   - 从候选英文表达中精选 6 个高价值表达（配独立新写例句），并编写一段串起其中 4~5 个表达的连贯英文微论证（`expression_synthesis`）。

严格只输出合法的 JSON 对象，不输出任何额外说明。"""


EXCLUDED_MODEL_KEYWORDS = (
    "tts", "image", "imagen", "veo", "embedding", "aqa", "audio",
    "live", "learnlm", "robotics", "computer-use", "gemma", "vision",
    "bisheng", "tuning",
)


def scrub_secrets(msg: str) -> str:
    msg = re.sub(r"AIza[0-9A-Za-z\-_]{20,}", "AIza***REDACTED***", msg)
    msg = re.sub(r"sk-[0-9A-Za-z\-_]{16,}", "sk-***REDACTED***", msg)
    msg = re.sub(r"key=[^&\s]+", "key=***", msg)
    return msg[:320]


def _score_gemini_model(model_id: str) -> tuple[int, int, float]:
    m = model_id.lower()
    ver_match = re.search(r"gemini-(\d+(?:\.\d+)?)", m)
    ver = float(ver_match.group(1)) if ver_match else 0.0
    if ver in (1.0, 1.5, 2.5):
        return (-1, 0, ver)
    stability = 2 if ("exp" not in m and "preview" not in m) else (1 if "preview" in m else 0)
    if "pro" in m and ver >= 3.0:
        tier = 4
    elif "flash" in m and "lite" not in m and "8b" not in m and ver >= 3.0:
        tier = 4
    elif "flash" in m and ver >= 3.0:
        tier = 3
    elif "flash" in m:
        tier = 2
    else:
        tier = 1
    return (stability, tier, ver)


def discover_gemini_models(api_key: str, preferred: str = "") -> list[str]:
    fallback_defaults = ["gemini-3.5-flash", "gemini-3-flash", "gemini-3.5-flash-lite", "gemini-2.0-flash"]
    try:
        resp = requests.get(
            "https://generativelanguage.googleapis.com/v1beta/models?pageSize=100",
            headers={"x-goog-api-key": api_key},
            timeout=15,
        )
        if resp.status_code >= 400:
            return ([preferred] if preferred else []) + fallback_defaults

        models_raw = resp.json().get("models", [])
        candidates: list[str] = []
        for item in models_raw:
            if "generateContent" not in (item.get("supportedGenerationMethods") or []):
                continue
            mid = (item.get("name") or "").replace("models/", "").strip()
            low = mid.lower()
            if low.startswith("gemini-") and not any(bad in low for bad in EXCLUDED_MODEL_KEYWORDS):
                candidates.append(mid)

        candidates.sort(key=_score_gemini_model, reverse=True)
        chain = ([preferred] if preferred and preferred in candidates else []) + [
            c for c in candidates if c != preferred
        ]
        if chain:
            verified: list[str] = []
            for cand in chain[:12]:
                try:
                    pr = requests.post(
                        f"https://generativelanguage.googleapis.com/v1beta/models/{cand}:generateContent",
                        headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                        json={
                            "contents": [{"role": "user", "parts": [{"text": "Reply {\"ok\":true}"}]}],
                            "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": 32},
                        },
                        timeout=15,
                    )
                    if pr.status_code == 200:
                        verified.append(cand)
                        if len(verified) >= 3:
                            break
                except Exception:
                    continue
            if verified:
                return verified[:4]
    except Exception:
        pass
    return ([preferred] if preferred else []) + fallback_defaults


def build_user_prompt(article: dict[str, Any], taste_profile: str) -> str:
    text_excerpt = (article.get("plain_text") or "")[:15000]
    word_count = len(re.findall(r"[A-Za-z]+|[\u4e00-\u9fff]", article.get("plain_text") or ""))
    est_min = max(2, round(word_count / 230))

    ext_links_hint = ""
    if article.get("ext_links"):
        formatted = "\n".join(f"- {x['text']}: {x['url']}" for x in article["ext_links"][:6])
        ext_links_hint = f"\n【文中附带的延伸阅读链接】：\n{formatted}\n"

    return f"""请为下面这篇文章撰写深度精读稿，并严格评估其信息质量（平庸引流帖请打 8.0 分以下）。

【严选偏好】：{taste_profile}

【文章信息】：
- 来源：{article['source']}（分组：{article['group']}）
- 原标题：{article['original_title']}
- 链接：{article['link']}
- 原文阅读时长：约 {est_min} 分钟
{ext_links_hint}
【文章正文】：
{text_excerpt}

请严格返回如下 JSON 对象：
{{
  "score": 8.6,
  "is_spam_or_ad": false,
  "category": "心理 | 职场 | 思考 | 学习 | 生活（五选一）",
  "zh_title": "单句平实判断或提问（8~18字，严禁用冒号拆成主副标题！）",
  "reading_minutes": {est_min},
  "lead_scene": "开篇第一段（80~145字）：直接从原文的具体人物、实验、数据或现实场景写起，带出背后的矛盾。严禁出现『本文/文章/作者探讨了……』，严禁使用破折号（——）！",
  "central_claim": "核心判断（35~80字）：紧接开篇，用一两句冷静平实的话点破贯穿全文的核心论点（禁用『不是X，而是Y』句式）。",
  "sections": [
    {{
      "heading": "一句完整的平实命题句作小标题（禁用冒号，禁用四字口号）",
      "body": "用 4~6 句平实流畅的句子（120~200字），从具体事实或数据推进到运作机制与现实约束条件。客观归因，不喊口号，不用破折号。"
    }},
    {{
      "heading": "第二个平实命题小标题",
      "body": "第二部分展开（120~200字），继续推进机制或对照案例。"
    }},
    {{
      "heading": "第三个平实命题小标题（若原文较短，2 个 section 即可）",
      "body": "第三部分展开（110~190字）。"
    }}
  ],
  "bilingual_paragraphs": [
    {{
      "tag": "平实说明这一段在全文论证中的作用（6~14字）",
      "en": "直接摘录原文中最核心的完整英文原段（45~120词；若原文为纯中文且无英文原句，整个 bilingual_paragraphs 填 []）",
      "zh": "平实顺畅的现代中文书面译文（主动把英文长从句拆成自然中文短句，准确克制，无翻译腔）"
    }}
  ],
  "reservation": "保留意见（85~155字）：冷静指出原文案例、样本或推论的适用边界，或者追问原文框架遗漏了什么现实条件与成本。",
  "what_to_watch": [
    "值得继续观察的现实线索 1（35~70字：如果原文的机制判断成立，接下来在现实工作、生活或后续研究里应能观察到什么具体现象或边界信号）",
    "值得继续观察的现实线索 2（35~70字）"
  ],
  "expressions_intro": "一句话说明这 4 个表达在论证中适合完成哪几类动作，并注明『表达均选自原文，例句均为新写。』（纯中文文章填 \"\"）",
  "expressions": [
    {{
      "phrase": "选自英文原文的地道短语或句式（纯中文文章整个 expressions 填 []）",
      "func_category": "条件与前提 | 因果与推演 | 代价与比例 | 阻力与应对 | 表象与实质 | 立场与分寸（六选一）",
      "function": "一句话说明它在论证中承担什么具体功能",
      "meaning": "平实解释含义，并注明语体正式度",
      "example_en": "脱离原文专有琐事、全新编写的一句完整通用英文例句（14~26词，严禁直接照抄原文残句！）",
      "example_zh": "该新写例句的自然平实中文译句",
      "usage_note": "搭配与分寸：说明常接的词性/从句结构，以及与常见近义词的微妙区别（35~75字）"
    }}
  ],
  "expression_synthesis": {{
    "paragraph_en": "围绕一个全新的日常工作、公共事务或学习小议题，写一段 4~5 句连贯完整的英文微论证段落，自然嵌入上面全部 4 个表达，并用 **phrase** 加粗标出每个嵌入的表达（纯中文文章整个 expression_synthesis 填 {{}}）",
    "paragraph_zh": "上述英文微论证段落的平实中文译文",
    "logic_note": "用 2~3 句中文简明拆解这 4 个表达在上面这段话里各自承担了哪一步逻辑推进"
  }}
}}"""


def build_synthesis_prompt(accepted_items: list[dict[str, Any]]) -> str:
    cards: list[str] = []
    for idx, it in enumerate(accepted_items, 1):
        d = it["digest"]
        expr_lines = []
        for ex in (d.get("expressions") or [])[:4]:
            if isinstance(ex, dict) and ex.get("phrase"):
                expr_lines.append(f"  * {ex['phrase']} ({ex.get('function', '')})")
        sec_lines = [
            f"  - {s.get('heading')}: {s.get('body')}"
            for s in (d.get("sections") or [])
            if isinstance(s, dict)
        ]
        cards.append(
            f"【文章 {idx}】来源：{it['source']} ｜ 分类：{d.get('category', '')}\n"
            f"- 原标题：{it['original_title']}\n"
            f"- 单篇命题：{d.get('zh_title', '')}\n"
            f"- 开篇事实：{d.get('lead_scene', '')}\n"
            f"- 核心论点：{d.get('central_claim', '')}\n"
            f"- 分节机制：\n" + "\n".join(sec_lines) + "\n"
            f"- 单篇保留意见：{d.get('reservation', '')}\n"
            + (f"- 候选英文表达：\n" + "\n".join(expr_lines) if expr_lines else "- 候选英文表达：（中文源无）")
        )

    joined_cards = "\n\n".join(cards)
    return f"""以下是本期入选的 {len(accepted_items)} 篇跨领域深度文章素材。请找出贯穿它们的**同一个深层矛盾或核心论点**，撰写一篇《跨篇主线综述》。

{joined_cards}

请严格返回如下 JSON 对象：
{{
  "score": 9.2,
  "category": "跨篇主线",
  "zh_title": "贯穿本批多篇文章的单句平实判断或提问（8~18字，严禁用冒号！）",
  "en_subtitle": "对应的简明英文副题（5~10词）",
  "reading_minutes": 4,
  "summary_line": "一句话导览（60~110字）：说明本期串联了哪几类具体案例，共同追问什么核心问题，并整理了 6 个实用英文表达。",
  "lead_scene": "开篇第一段（90~155字）：从本批文章中 1~2 个最具体鲜活的事实或数据切入，引出跨领域的共同难题。禁用破折号（——）。",
  "central_claim": "核心共同论点（45~90字）：用两句冷静平实的话点破背后的共同机制与约束（禁用『不是X，而是Y』套路）。",
  "sections": [
    {{
      "heading": "跨篇分论点 1（单句平实命题，禁用冒号）",
      "body": "把本批次至少 2 篇不同来源文章的事实与机制放在一起对照推进（140~220字），自然点明原刊名称，说明事件背后的激励与约束条件。"
    }},
    {{
      "heading": "跨篇分论点 2（单句平实命题，禁用冒号）",
      "body": "串联另外的文章深入一层（140~220字）。"
    }},
    {{
      "heading": "跨篇分论点 3（单句平实命题，禁用冒号）",
      "body": "落到个体选择、评价规则或长期代价的分配上（140~220字）。"
    }}
  ],
  "reservation": "本期的保留意见（100~165字）：冷静审视这几篇文章合在一起时，共同的推理前提遗漏了哪些现实群体、制度摩擦或反例。",
  "what_to_watch": [
    "值得继续观察的事 1（35~75字）",
    "值得继续观察的事 2（35~75字）",
    "值得继续观察的事 3（35~75字）"
  ],
  "expressions_intro": "一句话说明这 6 个精选表达适合在论证中完成哪些动作，并注明『表达均选自本期外刊，例句均为新写。』（若无英文表达填 \"\"）",
  "expressions": [
    {{
      "phrase": "从候选英文表达中精选出的高价值短语（共选 6 个；全中文批次填 []）",
      "func_category": "条件与前提 | 因果与推演 | 代价与比例 | 阻力与应对 | 表象与实质 | 立场与分寸（六选一）",
      "function": "一句话说明论证功能",
      "meaning": "平实释义与语体正式度",
      "example_en": "全新编写的一句通用完整英文例句（14~26词）",
      "example_zh": "该例句的自然平实中文译句",
      "usage_note": "语法搭配与近义词分寸差别（35~75字）"
    }}
  ],
  "expression_synthesis": {{
    "paragraph_en": "围绕一个全新的公共或职场议题，写一段 4~6 句连贯完整的英文微论证，自然串起上面精选表达中的 4~5 个，并用 **phrase** 加粗标出（若无英文表达填 {{}}）",
    "paragraph_zh": "这段微论证的平实中文译文",
    "logic_note": "用 2~4 句中文说明这几个表达在段落里各自承担了哪一步逻辑推进"
  }}
}}"""


def detect_llm_provider() -> dict[str, Any]:
    ds_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()

    if ds_key and os.environ.get("PREFER_GEMINI", "").strip() not in ("1", "true", "yes"):
        cfg: dict[str, Any] = {
            "provider": "openai_compat",
            "provider_label": "deepseek",
            "api_key": ds_key,
            "base_url": os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1").rstrip("/"),
            "model": os.environ.get("DEEPSEEK_MODEL", "deepseek-chat").strip() or "deepseek-chat",
            "models": [],
        }
        if gemini_key:
            cfg["fallback_gemini_key"] = gemini_key
        return cfg

    if gemini_key:
        preferred = os.environ.get("GEMINI_MODEL", "").strip()
        if preferred == "gemini-2.5-flash":
            preferred = ""
        model_chain = discover_gemini_models(gemini_key, preferred=preferred)
        return {
            "provider": "gemini",
            "provider_label": "gemini",
            "api_key": gemini_key,
            "model": model_chain[0],
            "models": model_chain,
        }

    if os.environ.get("OPENAI_API_KEY", "").strip():
        return {
            "provider": "openai_compat",
            "provider_label": "openai",
            "api_key": os.environ["OPENAI_API_KEY"].strip(),
            "base_url": os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
            "model": os.environ.get("OPENAI_MODEL", "gpt-4o-mini").strip(),
            "models": [],
        }
    raise RuntimeError("未检测到 DEEPSEEK_API_KEY / GEMINI_API_KEY / OPENAI_API_KEY！")


def _extract_json(raw_text: str) -> dict[str, Any]:
    cleaned = raw_text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.I)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def _extract_gemini_text(data: dict[str, Any]) -> str:
    candidates = data.get("candidates") or []
    if not candidates:
        raise ValueError("Gemini 未返回 candidates")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    non_thought = [
        p["text"]
        for p in parts
        if isinstance(p, dict) and not p.get("thought") and isinstance(p.get("text"), str) and p["text"].strip()
    ]
    if non_thought:
        return non_thought[-1]
    for p in reversed(parts):
        if isinstance(p, dict) and isinstance(p.get("text"), str) and p["text"].strip():
            return p["text"]
    raise ValueError("Gemini 未返回有效文本")


def _call_gemini_chain(
    system_prompt: str,
    user_prompt: str,
    api_key: str,
    model_chain: list[str],
    error_log: list[str] | None = None,
    timeout_sec: int = 120,
) -> dict[str, Any] | None:
    for model_name in model_chain[:4]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"temperature": 0.25, "responseMimeType": "application/json"},
        }
        try:
            resp = requests.post(
                url,
                headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                json=payload,
                timeout=timeout_sec,
            )
            if resp.status_code >= 400:
                msg = scrub_secrets(f"[{model_name}] HTTP {resp.status_code}: {resp.text[:160]}")
                print(f"    [WARN] {msg}")
                if error_log is not None and len(error_log) < 5:
                    error_log.append(msg)
                time.sleep(3)
                continue
            raw_text = _extract_gemini_text(resp.json())
            parsed = _extract_json(raw_text)
            parsed["score"] = float(parsed.get("score", 0.0))
            parsed["model_used"] = model_name
            return parsed
        except Exception as exc:
            msg = scrub_secrets(f"[{model_name}] {type(exc).__name__}: {exc}")
            print(f"    [WARN] {msg}")
            if error_log is not None and len(error_log) < 5:
                error_log.append(msg)
    return None


def _invoke_json_llm(
    system_prompt: str,
    user_prompt: str,
    llm_cfg: dict[str, Any],
    error_log: list[str] | None = None,
    timeout_sec: int = 130,
) -> dict[str, Any] | None:
    if llm_cfg["provider"] == "openai_compat":
        for attempt in range(1, 4):
            try:
                url = f"{llm_cfg['base_url']}/chat/completions"
                payload = {
                    "model": llm_cfg["model"],
                    "temperature": 0.25,
                    "max_tokens": 4096,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                }
                resp = requests.post(
                    url,
                    headers={
                        "Authorization": f"Bearer {llm_cfg['api_key']}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                    timeout=timeout_sec,
                )
                if resp.status_code >= 400:
                    msg = scrub_secrets(f"[{llm_cfg['model']}] HTTP {resp.status_code}: {resp.text[:180]}")
                    print(f"    [WARN] {msg}")
                    if error_log is not None and len(error_log) < 5:
                        error_log.append(msg)
                    if resp.status_code in (429, 500, 502, 503) and attempt < 3:
                        time.sleep(4 * attempt)
                        continue
                    break
                raw_text = resp.json()["choices"][0]["message"]["content"]
                parsed = _extract_json(raw_text)
                parsed["score"] = float(parsed.get("score", 0.0))
                parsed["model_used"] = llm_cfg["model"]
                return parsed
            except Exception as exc:
                msg = scrub_secrets(f"[{llm_cfg['model']}] {type(exc).__name__}: {exc}")
                print(f"    [WARN] 第 {attempt} 次调用异常: {msg}")
                if error_log is not None and len(error_log) < 5:
                    error_log.append(msg)
                if attempt < 3:
                    time.sleep(3 * attempt)

        if llm_cfg.get("fallback_gemini_key"):
            print("    [INFO] 主模型未成功返回，自动启用备用 Gemini 模型兜底...")
            fb_chain = llm_cfg.get("_cached_gemini_chain")
            if not fb_chain:
                fb_chain = discover_gemini_models(llm_cfg["fallback_gemini_key"])
                llm_cfg["_cached_gemini_chain"] = fb_chain
            return _call_gemini_chain(
                system_prompt, user_prompt, llm_cfg["fallback_gemini_key"], fb_chain, error_log, timeout_sec
            )
        return None

    return _call_gemini_chain(
        system_prompt,
        user_prompt,
        llm_cfg["api_key"],
        llm_cfg.get("models") or [llm_cfg["model"]],
        error_log,
        timeout_sec,
    )


def call_llm_digest(
    article: dict[str, Any],
    taste_profile: str,
    llm_cfg: dict[str, Any],
    error_log: list[str] | None = None,
) -> dict[str, Any] | None:
    user_prompt = build_user_prompt(article, taste_profile)
    return _invoke_json_llm(CLOSE_READING_SYSTEM_PROMPT, user_prompt, llm_cfg, error_log, timeout_sec=130)


def call_llm_cross_synthesis(
    accepted_items: list[dict[str, Any]],
    llm_cfg: dict[str, Any],
    error_log: list[str] | None = None,
) -> dict[str, Any] | None:
    if len(accepted_items) < 3:
        return None
    user_prompt = build_synthesis_prompt(accepted_items[:8])
    return _invoke_json_llm(SYNTHESIS_SYSTEM_PROMPT, user_prompt, llm_cfg, error_log, timeout_sec=150)
