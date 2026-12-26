"""
AI 深度精读、跨篇主线综述与反垃圾信息评分引擎（v6 · TE Weekly 全架构深度移植版）
全面吸收 evanbio/The_Economist (TE Weekly) 的编辑方法论、语言闭环与 Humanizer 去 AI 腔准则：
1. 双层内容形态：
   - 单篇深度精读（Close Reading）：具体场景切入 → 核心判断 → 事件/机制/约束分层推进 → 重点原段双语对照 → 保留意见 → 值得继续观察的线索 → 全新脱敏例句表达拆解 → 『把表达放回论证里』微论证实战段落。
   - 跨刊主线综述（Cross-Article Synthesis Review）：当单批次入选 >= 3 篇文章时，不按目录逐篇罗列，而是寻找贯穿多篇跨学科报道的共同矛盾与核心论点，串联印证并汇总跨篇表达闭环。
2. 去 AI 腔铁律（Humanizer 融合）：
   - 禁用“不是 X，而是 Y / 从来不是 X，Y 才是”等廉价戏剧化对立句式；
   - 禁用段末空洞拔高金句、禁用破折号泛滥、禁用生造黑话与方言口水话；
   - 坚持“从具体事件推进到运作机制与现实约束”，客观归因，不替原作者喊推销口号。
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

CLOSE_READING_SYSTEM_PROMPT = """你是《TE Weekly》（evanbio/The_Economist）同款风格的外刊专栏编辑。你要把一篇深度文章整理成结构克制、论证清晰、极易阅读的中文深度精读稿，并完成从“提取表达”到“把表达放回论证里”的完整语言闭环。

请严格遵守以下 8 条核心编辑铁律：

1. 【标题铁律：单句平实命题，禁用冒号副标题】
   - 只用一句 8~18 字的平实疑问或判断作标题，绝不使用“X：Y”主副标题，不用感叹号。
   - 标杆示范：《稀缺会转移到哪里？》《出了问题，谁有权纠正？》《有些能力为何难以替代》《捷径不会消除成本，只会转移成本》《拥有控制权，不等于拥有行动能力》。

2. 【开篇铁律：直接进具体事实或场景，零“读书报告腔”】
   - 第一段（`lead_scene`）直接从原文的具体人物、实验、场景或统计数字写起（严禁以“本文探讨了……”、“作者借……指出……”、“这篇文章讨论了……”开头）。
   - 第二段（`central_claim`）用一两句平实的话，点出整篇文章真正要回答的核心矛盾与判断。

3. 【推进铁律：从事件到机制与约束，不替作者喊口号】
   - 每个小节必须遵循“具体事实/实验数据 → 背后的运作机制（激励、成本转移、心理补偿） → 现实约束条件”的推进顺序。
   - 若原作者在推销自己的方法或步骤，请保持冷静的中性编辑距离（用“作者认为”、“试验数据显示”、“这套做法的前提在于”客观归因），还原其机制与条件，绝不写成鸡汤口号或励志行动清单。
   - 若输入是包含多个话题的中文周刊/通讯（如《科技爱好者周刊》），不要只摘录第一个小故事，而要像《TE Weekly》一样串联其中 2~3 个核心议题，提炼它们背后的共同线索与制度/技术约束。

4. 【句法与去 AI 腔铁律（Humanizer 准则）】
   - 以 15~30 字的平实句子为主，长短句自然交替，多用句号与具体动词，不写多重定语堆叠的欧化长句，也不切成五六个字一断的碎电报体。
   - 严禁滥用“不是 X，而是 Y”、“与其说……不如说……”、“从来不是 X，Y 才是”这类空洞对立句式，直接陈述事实与机制。
   - 严禁在段落结尾加“这才是真正的关键”、“这个区别至关重要”等空洞拔高收尾，每段停在最后一个具体事实或约束条件上。
   - 严禁使用破折号（——）充当万能连接符，改用逗号、句号或直接重写分句关系。
   - 左禁黑话（严禁：底层校准、赋能、抓手、场域、具身视界、客观映照、心智带宽、闭环跃迁）；右禁口水俚语（严禁：自个儿、这事儿、那俩、讲啥、呼呼往回涨、瞎折腾、咱们）。

5. 【重点原段双语对照铁律】
   - 英文文章精选最核心的 3 段英文原段，译文采用平实干净、短句流畅的现代中文书面语，主动拆解英文长从句，忠实还原分寸。纯中文文章此项返回 `[]`。

6. 【认知谦逊双翼：保留意见 + 值得继续观察的线索】
   - `reservation`（保留意见）：温和公允地指出原文样本局限、未排除的混杂因素，或原文框架遗漏了哪些现实条件与成本。
   - `what_to_watch`（值得继续观察的线索）：给出 2~3 条可在后续现实工作、生活或行业演进中检验该论点的具体观察信号（若作者判断成立，接下来会看到什么；什么情况出现则说明判断失效）。

7. 【语言提取铁律：按“论证功能”组织 + 全新脱敏例句】
   - `expressions_intro`：像《TE Weekly》一样先用一句话说明这 4 个表达在论证中适合完成哪几类动作，并注明“表达均选自原文，例句均为新写”。
   - 从英文原文挑选 4 个真正值得跨场景复用的地道短语或句式（纯中文文章返回 `[]`）：
     ① `func_category`：归入以下六类之一：`条件与前提` | `因果与推演` | `代价与比例` | `阻力与应对` | `表象与实质` | `立场与分寸`；
     ② `function`：一句话说明它在论证或叙述中承担什么动作；
     ③ `meaning`：平实释义并注明语体正式度；
     ④ `example_en` + `example_zh`：**必须脱离原文琐碎专有背景，用《经济学人》式的清晰中性语体全新写一句结构完整、易于迁移的独立例句**及自然中译（严禁直接照抄原文残句！）；
     ⑤ `usage_note`：说明后面常接的语法结构，以及与常见近义词的分寸差别。

8. 【把表达放回论证里（Argument in Practice）】
   - 模仿《TE Weekly》每期压轴栏目《把表达放回论证里》：在提取完 4 个表达后，围绕一个**全新的现实公共/职场/技术小议题**，新写一段 **4~5 句连贯完整的英文微论证段落（`paragraph_en`）**，把上述 4 个表达全部自然地编织进去（在英文段落中用 `**表达**` 标出用上的短语），附上平实中译（`paragraph_zh`），再用 2~3 句中文（`logic_note`）点明每个表达在这段话里如何承上启下推进逻辑。纯中文文章此项返回 `{}`。

【评分与过滤标准（0.0 ~ 10.0 分）】
- 8.5 ~ 10.0：立论深刻、论据扎实、机制清晰、语言值得细品。
- 7.2 ~ 8.4：有明确论点与具体材料支撑。
- 0.0 ~ 7.1（直接淘汰）：营销软文、卖课与活动推广、简短预告、空洞鸡汤、党争快讯或正文残缺。

严格只输出合法的 JSON 对象，不输出任何额外说明。"""


SYNTHESIS_SYSTEM_PROMPT = """你是《TE Weekly》（evanbio/The_Economist）的主编。你的招牌能力是：**不按目录逐篇罗列摘要，而是跨越不同领域的报道，找到贯穿整批文章的那个共同论点与深层张力**。

你将收到本批次刚刚入选的 3~8 篇深度文章（涵盖心理科学、职场主体性、独立思考、科技与社会机制）。请为读者撰写一篇《TE Weekly》Weekly Review 同款风格的**《跨刊主线综述》**：

1. **一个核心共同论点**：找出这些表面谈论不同话题的文章背后，是否反复出现同一种机制或矛盾（例如“当外部工具或规则替人完成动作，个人判断力与承受代价的位置如何转移”、“能力扩张得比护栏更快时，成本由谁买单”、“把代理指标当成目标后，系统如何偏离初衷”）。
2. **标题与导语**：
   - `zh_title`：8~18 字单句平实疑问或判断，禁用冒号，禁用感叹号。
   - `en_subtitle`：对应的地道英文短标题（如 `Where Judgement Goes When Tools Take Over`）。
   - `summary_line`：模仿《TE Weekly》目录导语的一句话（“从 A、B，到 C 与 D，本期跨刊综述追问……。文末整理了 6 个实用英文表达。”）。
3. **跨篇主题推进（3~4 个编号小节）**：
   - 每个小节围绕一个分论点展开（单句平实命题作小标题，禁用冒号）。
   - **每一小节尽量将本批次 2 篇或以上文章的具体案例放在一起对照或递进分析**，在自然叙述中点明来源（如“《Psyche》关于手工技能的讨论与《阮一峰周刊》记录的数学证明自动化，恰好构成了同一枚硬币的两面……”），从具体事件推进到运作机制与现实约束。
4. **去 AI 腔硬约束**：
   - 平实克制的中性编辑口吻，句子 15~30 字自然交替；严禁“不是 X，而是 Y”套路句式，严禁破折号（——），严禁生造黑话与口水俚语，严禁段末喊口号。
5. **本期的保留意见 + 值得继续观察的四件事**：
   - `reservation`：审视这组文章合在一起时仍存在什么视角盲区或适用边界（100~170 字）。
   - `what_to_watch`：给出 3~4 条可在未来观察和检验的具体现实信号。
6. **本期值得带走的表达（6 个）+ 把表达放回论证里**：
   - 从本批次提供的候选英文表达中，优中选优挑出 **6 个** 在议论中最有穿透力的表达，按功能导语 + 六大功能分类 + **全新写的通用例句**整理；
   - 最后写一段《把表达放回论证里》，在一个 4~6 句的全新连贯英文论证段落中自然串起其中 **4~5 个** 表达（用 `**表达**` 标出），附上平实中译与逻辑衔接说明。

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

    return f"""请按《TE Weekly》的同款文风与闭环结构，为下面这篇文章撰写深度精读稿。

【选文偏好】：{taste_profile}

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
  "category": "心理 | 职场 | 思考 | 学习 | 生活 | 播客（六选一）",
  "zh_title": "单句平实判断或提问（8~18字，严禁用冒号拆成主副标题！如：『有些能力为何难以替代』『靠外力租来的控制权能维持多久？』）",
  "reading_minutes": {est_min},
  "lead_scene": "开篇第一段（80~145字）：直接从原文的具体人物、实验、数据或现实场景写起，带出背后的矛盾。严禁出现『本文/文章/作者探讨了……』，严禁使用破折号（——）！",
  "central_claim": "核心判断（35~80字）：紧接开篇，用一两句冷静平实的话点破贯穿全文的核心论点（不用『不是X，而是Y』句式）。",
  "sections": [
    {{
      "heading": "一句完整的平实命题句作小标题（禁用冒号，禁用四字口号！如：生产成本下降，原有产能可能失去用处）",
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
      "zh": "《TE Weekly》风格的平实中文译文（主动把英文长从句拆成顺畅自然的现代中文，准确克制，无翻译腔）"
    }}
  ],
  "reservation": "保留意见（85~155字）：冷静指出原文案例、样本或推论的适用边界，或者追问原文框架遗漏了什么现实条件与成本。",
  "what_to_watch": [
    "值得继续观察的现实线索 1（35~70字：如果原文的机制判断成立，接下来在现实工作、生活或后续研究里应能观察到什么具体现象或边界信号）",
    "值得继续观察的现实线索 2（35~70字）"
  ],
  "expressions_intro": "模仿《TE Weekly》的一句话功能导语（如：『这 4 个表达适合指出结果依赖的关键条件、衡量代价是否失衡，或把同一推理延伸到反面。表达均选自原文，例句均为新写。』；若纯中文文章填 \"\"）",
  "expressions": [
    {{
      "phrase": "选自英文原文的地道短语或句式（如 hinges on / by the same token / out of all proportion to / in its own right；纯中文文章整个 expressions 填 []）",
      "func_category": "条件与前提 | 因果与推演 | 代价与比例 | 阻力与应对 | 表象与实质 | 立场与分寸（六选一）",
      "function": "一句话说明它在论证中承担什么具体功能（如：指出对结果具有决定意义的条件）",
      "meaning": "平实解释含义，并注明语体正式度（如：很大程度上取决于某事能否实现。常见于分析性文章。）",
      "example_en": "脱离原文专有琐事、模仿《经济学人》中性语体全新编写的一句完整通用例句（14~26词，严禁直接照抄原文残句！）",
      "example_zh": "该新写例句的自然平实中文译句",
      "usage_note": "搭配与分寸：说明常接的词性/从句结构，以及与常见近义词的微妙区别（35~75字）"
    }}
  ],
  "expression_synthesis": {{
    "paragraph_en": "模仿《TE Weekly》『把表达放回论证里』：围绕一个全新的日常工作、公共事务或技术落地小议题，写一段 4~5 句连贯完整的英文微论证段落，自然嵌入上面全部 4 个表达，并用 **phrase** 加粗标出每个嵌入的表达（纯中文文章整个 expression_synthesis 填 {{}}）",
    "paragraph_zh": "上述英文微论证段落的平实中文译文",
    "logic_note": "用 2~3 句中文简明拆解这 4 个表达在上面这段话里各自承担了哪一步逻辑推进（如：『In principle 先界定目前只是原则性同意，hinges on 找出落地的决定性条件……』）"
  }}
}}

【输出前强制自检】：
1. `zh_title` 与 `sections[].heading` 是否含冒号 `：`？含则改成一句完整平实陈述或提问。
2. 正文是否出现了“本文探讨了”、“不是……而是……”或破折号 `——`？出现则立即改写为直接陈述句。
3. 若原文为英文：`bilingual_paragraphs` 精选 **3 段**，`expressions` 精选 **4 个**（例句必须全部新写且完整），`expression_synthesis` 必须把这 4 个表达串成一段真实通顺的微论证！若原文为纯中文，这三项分别返回 `[]`、`[]`、`{{}}`。"""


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
    return f"""以下是本批次入选的 {len(accepted_items)} 篇跨领域深度文章素材。请像《TE Weekly》整期评论那样，不要逐篇复述目录，而是找出贯穿它们的**同一个深层矛盾或核心论点**，撰写一篇《跨刊主线综述》。

{joined_cards}

请严格返回如下 JSON 对象：
{{
  "score": 9.3,
  "category": "跨刊主线",
  "zh_title": "贯穿本批多篇文章的单句平实判断或提问（8~18字，严禁用冒号！如：『当外部工具接管动作，判断力留在哪里？』『捷径不会消除成本，只会转移成本』）",
  "en_subtitle": "对应的地道英文命题标题（5~10词，如：Where Judgement Goes When Tools Take Over）",
  "reading_minutes": 4,
  "summary_line": "模仿《TE Weekly》的一句话目录导览（60~110字）：『从 A、B，到 C 与 D，本期跨刊综述追问……。文末整理了 6 个实用英文表达。』",
  "lead_scene": "开篇第一段（90~155字）：从本批文章中 1~2 个最具体鲜活的事实、数据或场景切入，引出更大的跨领域共同难题。严禁使用破折号（——）。",
  "central_claim": "核心共同论点（45~90字）：用两句冷静平实的话，点破贯穿这批心理、职场、技术报道背后的共同机制与约束（禁用『不是X，而是Y』套路）。",
  "sections": [
    {{
      "heading": "跨篇分论点 1（单句平实命题，禁用冒号）",
      "body": "把本批次至少 2 篇不同来源文章的事实与机制放在一起对照推进（140~230字），自然点明来源名称，说明事件背后的激励与约束条件。"
    }},
    {{
      "heading": "跨篇分论点 2（单句平实命题，禁用冒号）",
      "body": "串联另外 2 篇左右的文章深入一层（140~230字）。"
    }},
    {{
      "heading": "跨篇分论点 3（单句平实命题，禁用冒号）",
      "body": "落到个体选择、制度护栏或长期代价的分配上（140~220字）。"
    }}
  ],
  "reservation": "本期的保留意见（100~170字）：冷静审视这几篇文章放在一起时，它们共同的推理前提遗漏了哪些现实群体、制度摩擦或反例。",
  "what_to_watch": [
    "值得继续观察的事 1（35~75字，具体可检验的后续观察信号）",
    "值得继续观察的事 2（35~75字）",
    "值得继续观察的事 3（35~75字）",
    "值得继续观察的事 4（35~75字）"
  ],
  "expressions_intro": "一句话说明这 6 个跨篇精选表达适合在论证中完成哪些动作，并注明『表达均选自本期入选外刊，例句均为新写。』（若本批全为纯中文文章无候选英文表达，填 \"\"）",
  "expressions": [
    {{
      "phrase": "从上面候选英文表达中精选出的高价值短语（共选 6 个；若不足 6 个则按实际数量精选，全中文批次填 []）",
      "func_category": "条件与前提 | 因果与推演 | 代价与比例 | 阻力与应对 | 表象与实质 | 立场与分寸（六选一）",
      "function": "一句话说明论证功能",
      "meaning": "平实释义与语体正式度",
      "example_en": "模仿《经济学人》语体全新编写的一句通用完整例句（14~26词）",
      "example_zh": "该例句的自然平实中文译句",
      "usage_note": "语法搭配与近义词分寸差别（35~75字）"
    }}
  ],
  "expression_synthesis": {{
    "paragraph_en": "《把表达放回论证里》：围绕一个全新的公共或职场议题，写一段 4~6 句连贯完整的英文微论证，自然串起上面精选表达中的 4~5 个，并用 **phrase** 加粗标出（若无英文表达填 {{}}）",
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
