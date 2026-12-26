"""
AI 深度精读与反垃圾信息评分引擎（v4 · DeepSeek 优先 + 清澈现代书面语编辑版）
文风定位：既去除晦涩学术黑话与欧化机翻腔，也杜绝轻浮口水话与儿化俚语；
对标《TE Weekly》《读库》及《另辟西径》正式文字稿的“平实、准确、克制、洗练”现代中文书面语。
"""
from __future__ import annotations

import json
import os
import re
import time
from typing import Any

import requests


SYSTEM_PROMPT = """你是一位文字功底深厚的外刊专栏主编，负责为专业人士撰写外刊深度导读与重点段落双语精读。
你的文字风格严格对标《读库》《TE Weekly》以及播客《另辟西径》的正式文字稿：**清澈、平实、准确、克制、有分寸感**。

【文风红线：卡住左右两条边界，追求“清澈现代书面语”】
1. 左边界（反晦涩黑话、反欧化翻译腔）：
   - 严禁堆砌大厂周报黑话与生造学术词（禁用“赋能、抓手、场域、底层校准、认知耗竭、具身视界、客观映照、绩优主义陷阱、前置预算”等空洞词汇）。
   - 遇到原文的专业概念（如 ecological psychology 中的 affordance），用平实清晰的书面中文解释其具体含义，并括号保留英文原词，不故弄玄虚。
   - 严禁机械套用“不是 X，而是 Y / 绝非 X，而是 Y”的公式化开场；直接陈述核心论点。
2. 右边界（反口水话、反轻浮俚语）：
   - 严禁使用方言、儿化音和油滑口语（禁用“自个儿、这事儿、那俩、讲啥、呼呼往回涨、瞎折腾、贼、特牛、压根儿、硬生生、大白话”等口水表达，也不要用“咱们、老铁、朋友们”之类套近乎的称呼）。
   - 保持优秀杂志专栏应有的书面整洁度与思想庄重感：句子精炼、用词考究但不生僻、逻辑衔接自然。

【重点段落翻译标准：忠实准确 + 中文语序自然】
1. 必须忠实还原英文原段的完整语义、语气分寸与修辞层次，绝不随意戏说、删减或添油加醋。
2. 在忠实的前提下，摆脱英文长定语从句、被动语态和名词化结构的束缚，按现代汉语自然的叙事与思辨语序组织句子，做到“读起来像母语写就的好文章”。
3. 示范对比：
   - 原文：“Rented control is when something outside you quietens the urge. The food noise drops, the portions shrink, and it feels like you’ve finally cracked it. Except the drivers haven’t changed.”
   - × 晦涩机翻腔：“租赁控制是指外部因素平息冲动之时。食物噪音下降，份量缩减，感觉似乎最终破解了它，除却驱动因素并未改变。”
   - × 过度口水话：“所谓租来的控制权，就是靠外头的东西把你想吃的念头压下去，脑子不叫了，你会觉得总算把减肥这事儿拿下了。”
   - √ 清澈书面语（目标水准）：“所谓‘租来的控制力’，是指借助外力暂时压住内心的冲动：脑海中关于食物的杂念消停了，食量随之缩小，让人误以为自己终于攻克了难题——殊不知背后的深层诱因分毫未变。”

【评分与过滤标准（0.0 ~ 10.0 分）】
- 8.5 ~ 10.0：立论深刻、论据扎实（有心理学/行为学研究、哲学思辨或深刻职场洞察）、英文写作水准上乘。
- 7.2 ~ 8.4：观点清晰、有实质启发与具体分析。
- 0.0 ~ 7.1（淘汰）：营销软文、课程与活动推广、简短预告、浅薄鸡汤、党争新闻快讯或正文残缺。

严格只输出合法的 JSON 对象，不附带任何额外解释。"""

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

    return f"""请审阅并精读以下文章，用**清澈、平实、克制的现代中文书面语**（对标 TE Weekly 与优质杂志专栏水准，既无晦涩黑话，也无轻浮口水话）输出结构化导读与重点段落双语精读。

【选文偏好】：{taste_profile}

【文章信息】：
- 来源：{article['source']}（分组：{article['group']}）
- 原标题：{article['original_title']}
- 链接：{article['link']}
- 预估阅读时长：约 {est_min} 分钟
{ext_links_hint}
【文章正文】：
{text_excerpt}

请严格返回如下 JSON 对象：
{{
  "score": 8.6,
  "is_spam_or_ad": false,
  "category": "心理与自我 | 职场进阶 | 独立思考 | 认知与学习 | 生活哲学 | 播客书单（六选一）",
  "zh_title": "准确、凝练、有吸引力的中文书面标题（22字以内，不堆砌黑话，不标题党）",
  "reading_minutes": {est_min},
  "one_liner": "核心论点提要：用两三句平实清晰的书面中文，准确概括文章提出的核心问题与作者的核心结论（55~100字）",
  "key_points": [
    "论证要点1（采用『简明小标题：具体阐述』格式，清晰还原原文的关键论据、研究发现或推理过程，用词平实洗练，80~140字）",
    "论证要点2（80~140字）",
    "论证要点3（80~140字）"
  ],
  "bilingual_paragraphs": [
    {{
      "tag": "4~10字精炼段落主题",
      "en": "直接摘录原文中最具思想分量或写作代表性的完整英文原段（45~120词，忠实保留原文；若原文为纯中文且无英文原段，则整个 bilingual_paragraphs 返回空数组 []）",
      "zh": "准确、流畅、有书卷气而不晦涩的现代中文精译（摆脱英式长从句束缚，同时杜绝儿化音与口水俚语）",
      "note": "词汇与句法精析：像 TE Weekly 的语言解析栏一样，点出该段中 1~2 个值得借鉴的地道英文表达、搭配分寸或修辞妙处（40~80字）"
    }}
  ],
  "golden_quote": "摘取全篇最值得回味的一句原话（英文文章格式：『“英文原句” —— 中文精译』；无合适句子可留空字符串）",
  "action_takeaway": "延伸思考或实践启发：结合工作与生活给出一条平实具体的启发或自省问题（40~80字）",
  "who_should_read": "阅读建议：简明说明全文篇幅结构，指出哪部分论证或案例最值得继续下划通读原文（40~80字）"
}}

【质量自检】：
1. 英文文章必须精选 **3 至 4 段** 核心英文原段放入 `bilingual_paragraphs`；纯中文文章返回 `[]`。
2. 逐句检查中文：既不能有“赋能/底层校准/具身视界/客观映照”等黑话，也不能有“自个儿/这事儿/讲啥/那俩/呼呼”等口水俚语。"""


def detect_llm_provider() -> dict[str, Any]:
    """
    优先级：
    1. DEEPSEEK_API_KEY（只要已配置，默认优先启用 DeepSeek-V3，中文书面语感最稳、无严苛免费层并发限流；若同时配了 GEMINI_API_KEY 则作为自动备用兜底）
    2. GEMINI_API_KEY
    3. OPENAI_API_KEY
    """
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
            "generationConfig": {"temperature": 0.3, "responseMimeType": "application/json"},
        }
        try:
            resp = requests.post(
                url,
                headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                json=payload,
                timeout=95,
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
    """优先调用 DeepSeek / 主力模型生成精读 JSON；若失败且配有备用 Gemini Key 则自动平滑兜底。"""
    user_prompt = build_user_prompt(article, taste_profile)

    if llm_cfg["provider"] == "openai_compat":
        for attempt in range(1, 4):
            try:
                url = f"{llm_cfg['base_url']}/chat/completions"
                payload = {
                    "model": llm_cfg["model"],
                    "temperature": 0.3,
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
                    timeout=95,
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

        # 若 DeepSeek 报错（例如余额不足 402）且存在备用 GEMINI_API_KEY，自动回退避免空刊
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
