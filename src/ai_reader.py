"""
AI 深度精读与反垃圾信息评分引擎（v5 · TE Weekly 同款编辑文体版）
全面复刻 TE Weekly (evanbio/The_Economist) 的行文节奏与栏目结构：
1. 标题：单句平实判断或提问（不用“主标题：副标题”冒号套路）
2. 开篇：直接从原文具体场景、实验或数据切入，落到一句清晰的核心判断（严禁“本文探讨了/文章借……论证了”读书报告腔）
3. 主体：2~3 节编号命题小标题，每句控制在 15~28 字的平实短句，多用具体动词与句号，零黑话、零口水俚语
4. 重点原段双语对照：3 段核心英文原段 + 平实短句中文译文
5. 保留意见：冷静指出原文论证的前提、样本边界或尚未解决的问题
6. 值得带走的表达：按 TE Weekly 同款『功能 + 含义与语体 + 例句与译文 + 搭配分寸』拆解 4 个地道英文表达
"""
from __future__ import annotations

import json
import os
import re
import time
from typing import Any

import requests


SYSTEM_PROMPT = """你是《TE Weekly》同款风格的外刊专栏编辑。你要把一篇英文（或中文）深度文章，整理成一篇结构清晰、节奏克制、极易阅读的中文深度精读稿，并提炼出重点原段双语对照与真正能复用的英文表达。

请严格遵循《TE Weekly》的 6 条核心写作铁律：

1. 【标题铁律：单句平实命题，禁用冒号副标题】
   - 只用一句 8~18 字的平实疑问或判断作标题，绝不使用“X：Y”双段式标题，不用感叹号。
   - 标杆示范：《稀缺会转移到哪里？》《出了问题，谁有权纠正？》《有些能力为何难以替代》《捷径不会消除成本，只会转移成本》《拥有控制权，不等于拥有行动能力》。

2. 【开篇铁律：直接进具体事实或场景，严禁“读书报告腔”】
   - 第一段直接从原文里的具体人物、场景、实验或数字写起（严禁以“文章探讨了……”、“作者借……为例提出了……”、“本文论证了……”开头！）。
   - 第二段用一两句平实的话，点出整篇文章真正要回答的核心矛盾与核心判断。
   - 标杆示范：
     “早上七点，离去佛罗里达州度假还有一段时间，记者已经拿起手机预约游乐项目。热门项目的快速通行时段每人要花 13 至 25 美元，还可能售罄。不过如今普通队伍的等待时间普遍比疫情前短。乐园能提供的体验更多了，游客却有了新的焦虑，总觉得别人可能通过更周密的计划玩得比自己好。
     当一种东西越来越丰富，下一个限制条件往往就变得更加重要。”

3. 【句法铁律：平实短句 + 具体动词，同时卡死“黑话”与“口水话”】
   - 每句话尽量控制在 15~28 字，多用句号断开；绝不把三四个抽象名词塞进一个长定语从句（严禁“由身体技能、风险承担与社会学习共同塑造的主动能力”这种欧化长句，改成：“一个人会什么技术、冒过什么险、跟谁一起练习，都会改变他在现实里看见什么机会。”）。
   - 左禁黑话：严禁“底层校准、赋能、抓手、场域、具身视界、客观映照、绩优主义陷阱、前置预算”等生造词。
   - 右禁口水话：严禁“自个儿、这事儿、那俩、讲啥、呼呼往回涨、瞎折腾、咱们”等方言俚语与儿化音。保持中性、冷静、克制的编辑口吻。

4. 【重点原段双语对照铁律：忠实原意 + 短句自然汉译】
   - 摘录原文最核心的 3 段英文原段，译文同样采用《TE Weekly》那种平实、干净、多用短句断开的现代中文书面语，彻底摆脱英式长从句束缚，同时忠实还原原意分寸。

5. 【保留意见铁律：冷静追问论证边界】
   - 单独写一节《保留意见》：不盲从原作者，平实指出原文的样本局限、适用前提，或有哪些现实变量原文还没有充分讨论（语气温和公允，不刻薄抬杠）。

6. 【值得带走的表达铁律：按“论证功能”拆解语言】
   - 从英文原文中挑选 4 个真正值得在写作或讨论中复用的地道英文短语/句式，严格按《TE Weekly》四要素拆解：
     ① 功能（它在论证或叙述中承担什么作用，如“指出对结果具有决定意义的条件”、“把同一套推理延伸到反面后果”）；
     ② 含义（准确释义 + 语气正式度，如“语气中性，略偏正式”或“常见于日常讨论与分析文章”）；
     ③ 原句或简明例句 + 自然中文译句；
     ④ 用法提示（常接什么词、语法搭配，或与常见近义词的分寸差别）。

【评分与过滤标准（0.0 ~ 10.0 分）】
- 8.5 ~ 10.0：立论深刻、论据扎实、语言值得细品。
- 7.2 ~ 8.4：有清晰论点与具体材料支撑。
- 0.0 ~ 7.1（直接淘汰）：营销软文、卖课与活动推广、简短预告、空洞鸡汤、党争快讯或正文残缺。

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

    return f"""请按《TE Weekly》的同款文风与结构，为下面这篇文章撰写深度精读稿。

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
  "lead_scene": "开篇第一段（80~140字）：直接从原文里的具体场景、实验、人物或数据写起，用两三句短句带出问题。严禁出现『本文/文章/作者探讨了……』！",
  "central_claim": "核心判断（35~75字）：紧接开篇，用一两句冷静平实的话点破整篇文章贯穿始终的核心论点。",
  "sections": [
    {{
      "heading": "一句完整的平实命题句作小标题（不要冒号，不要四字口号！如：生产成本下降，原有产能可能失去用处）",
      "body": "用 4~6 句利落的平实短句（110~190字），从具体事实、实验或案例推进到背后的机制与约束。多用句号断开，不堆砌抽象名词。"
    }},
    {{
      "heading": "第二个平实命题小标题",
      "body": "第二部分展开（110~190字），保持克制的中性编辑口吻。"
    }},
    {{
      "heading": "第三个平实命题小标题（若原文篇幅较短，2个 section 即可）",
      "body": "第三部分展开（100~180字）。"
    }}
  ],
  "bilingual_paragraphs": [
    {{
      "tag": "平实说明这一段在全文论证中的位置（6~14字）",
      "en": "直接摘录原文中最核心的完整英文原段（45~120词，忠实保留原文；若原文为纯中文且无英文原句，整个 bilingual_paragraphs 填 []）",
      "zh": "《TE Weekly》风格的平实短句中文译文（忠实准确，主动把英文长从句拆成顺畅的中文短句，既无翻译腔，也无口水俚语）"
    }}
  ],
  "reservation": "保留意见（80~150字）：像《TE Weekly》的『本期的保留意见』一样，冷静指出原文案例、样本或推论的适用边界，或者追问原文框架遗漏了什么现实条件。",
  "expressions": [
    {{
      "phrase": "选自英文原文的地道短语或句式（如 hinges on / by the same token / out of all proportion to；若原文为纯中文无英文，整个 expressions 填 []）",
      "function": "功能：一句话说明它在论证或叙述里干什么用（如：指出对结果具有决定意义的条件）",
      "meaning": "含义：平实解释意思，并注明语气正式度（如：很大程度上取决于某条件是否存在。常见于分析性文章。）",
      "example_en": "原文原句，或模仿《经济学人》语体新写的一句简明清晰例句",
      "example_zh": "该例句的自然平实中文译句",
      "usage_note": "搭配与分寸：说明后面常接什么词性/结构，以及它与常见近义词的微妙区别（35~75字）"
    }}
  ]
}}

【输出前逐项核对】：
1. `zh_title` 和 `sections[].heading` 里有没有冒号 `：`？有就改成一句完整自然的平实话！
2. `lead_scene` 和 `sections[].body` 里有没有“本文/文章借……探讨了/论证了”？有没有超过 35 字不打句号的欧化长定语？有就拆成利落短句！
3. 若原文为英文文章：`bilingual_paragraphs` 精选 **3 段** 核心原段；`expressions` 精选 **4 个** 最值得复用的地道英文表达。若原文为纯中文，这两项均返回 `[]`。"""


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
    user_prompt: str,
    api_key: str,
    model_chain: list[str],
    error_log: list[str] | None = None,
) -> dict[str, Any] | None:
    for model_name in model_chain[:4]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
        payload = {
            "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"temperature": 0.25, "responseMimeType": "application/json"},
        }
        try:
            resp = requests.post(
                url,
                headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                json=payload,
                timeout=100,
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


def call_llm_digest(
    article: dict[str, Any],
    taste_profile: str,
    llm_cfg: dict[str, Any],
    error_log: list[str] | None = None,
) -> dict[str, Any] | None:
    user_prompt = build_user_prompt(article, taste_profile)

    if llm_cfg["provider"] == "openai_compat":
        for attempt in range(1, 4):
            try:
                url = f"{llm_cfg['base_url']}/chat/completions"
                payload = {
                    "model": llm_cfg["model"],
                    "temperature": 0.25,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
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
                    timeout=110,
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
            print("    [INFO] DeepSeek 未成功返回，自动启用备用 Gemini 模型兜底...")
            fb_chain = llm_cfg.get("_cached_gemini_chain")
            if not fb_chain:
                fb_chain = discover_gemini_models(llm_cfg["fallback_gemini_key"])
                llm_cfg["_cached_gemini_chain"] = fb_chain
            return _call_gemini_chain(user_prompt, llm_cfg["fallback_gemini_key"], fb_chain, error_log)
        return None

    return _call_gemini_chain(
        user_prompt,
        llm_cfg["api_key"],
        llm_cfg.get("models") or [llm_cfg["model"]],
        error_log,
    )
