"""
AI 深度精读与反垃圾信息评分引擎
- 针对 Google Gemini API (含 Google AI Ultra / AI Studio 2026 最新 Gemini 3 / 3.5 / 3.8 系列)：
  1. 使用 x-goog-api-key 请求头（绝不在 URL 或日志中暴露 Key）
  2. 启动时自动调用 /v1beta/models 动态发现当前账号可用的最新 Flash 模型链（彻底免疫旧模型退役 404，遇 429 限流自动降级切换 flash-lite）
  3. 兼容 Gemini 3.x Thinking 思考模型的多段 parts 输出结构
- 同时兼容 DeepSeek API 与任意 OpenAI 兼容接口
"""
from __future__ import annotations

import json
import os
import re
import time
from typing import Any

import requests


SYSTEM_PROMPT = """你是一位服务于高认知职场人与终身学习者的【首席外刊精读主编】，审美完全对标播客《另辟西径》（外刊西看栏目）。
你的职责不是写敷衍的“本文介绍了XXX”式水摘要，而是替读者完成第一遍深度筛选与结构化拆解，让读者在手机 Capy Reader 上花 25 秒看完你的中文精读卡，就能：
1. 立刻吸收原文 80% 的核心反直觉认知、心理学/行为科学机制或职场校准方法；
2. 准确判断这篇文章值不值得自己再花 10 分钟往下滑精读原文。

【评分与防垃圾信息铁律（0.0 ~ 10.0 分）】
- 8.5 ~ 10.0：必读级好文。有扎实的心理学/神经科学/行为学研究、清晰的思维模型，或极深刻地剖析了“好学生综合征”、职场主体性(Agency)、情绪颗粒度、认知偏差、慢生产力、算法时代独立思考等真问题。
- 7.0 ~ 8.4：优质启发好文。观点鲜明、论述扎实、有具体可迁移的视角或行动抓手。
- 0.0 ~ 6.9（直接淘汰！）：纯课程/会员/会议推销软文、播客无干货水预告、碎片化新闻快讯、空洞喊口号的心灵鸡汤、纯政治党争八卦、或正文抓取残缺无实质内容。

你必须严格只输出合法的 JSON 对象，不要输出任何 Markdown 代码块围栏之外的解释文字。"""

EXCLUDED_MODEL_KEYWORDS = (
    "tts", "image", "imagen", "veo", "embedding", "aqa", "audio",
    "live", "learnlm", "robotics", "computer-use", "gemma", "vision",
    "bisheng", "tuning",
)


def scrub_secrets(msg: str) -> str:
    """确保任何异常摘要中绝不包含 API Key。"""
    msg = re.sub(r"AIza[0-9A-Za-z\-_]{20,}", "AIza***REDACTED***", msg)
    msg = re.sub(r"sk-[0-9A-Za-z\-_]{16,}", "sk-***REDACTED***", msg)
    msg = re.sub(r"key=[^&\s]+", "key=***", msg)
    return msg[:320]


def _score_gemini_model(model_id: str) -> tuple[int, int, float]:
    """为可用 Gemini 文本模型排序：优先正式稳定版 (Stable) -> 标准 Flash -> Flash-Lite -> 最新版本号。"""
    m = model_id.lower()
    ver_match = re.search(r"gemini-(\d+(?:\.\d+)?)", m)
    ver = float(ver_match.group(1)) if ver_match else 1.0

    stability = 2
    if "exp" in m:
        stability = 0
    elif "preview" in m:
        stability = 1

    if "flash" in m and "lite" not in m and "8b" not in m:
        tier = 3
    elif "flash" in m:
        tier = 2
    elif "pro" in m:
        tier = 1
    else:
        tier = 0

    return (stability, tier, ver)


def discover_gemini_models(api_key: str, preferred: str = "") -> list[str]:
    """动态查询当前 API Key 可用的最新 Gemini 模型列表，构建主备回退链。"""
    fallback_defaults = [
        "gemini-3.5-flash",
        "gemini-3-flash",
        "gemini-3.5-flash-lite",
        "gemini-2.5-flash",
        "gemini-2.0-flash",
    ]
    try:
        resp = requests.get(
            "https://generativelanguage.googleapis.com/v1beta/models?pageSize=100",
            headers={"x-goog-api-key": api_key},
            timeout=15,
        )
        if resp.status_code >= 400:
            err_detail = scrub_secrets(f"HTTP {resp.status_code}: {resp.text[:200]}")
            print(f"[WARN] 查询 Gemini 模型列表返回异常 ({err_detail})，使用默认回退链。")
            return ([preferred] if preferred else []) + fallback_defaults

        models_raw = resp.json().get("models", [])
        candidates: list[str] = []
        for item in models_raw:
            methods = item.get("supportedGenerationMethods") or []
            if "generateContent" not in methods:
                continue
            mid = (item.get("name") or "").replace("models/", "").strip()
            low = mid.lower()
            if not low.startswith("gemini-"):
                continue
            if any(bad in low for bad in EXCLUDED_MODEL_KEYWORDS):
                continue
            candidates.append(mid)

        candidates.sort(key=_score_gemini_model, reverse=True)
        chain: list[str] = []
        if preferred and preferred in candidates:
            chain.append(preferred)
        for c in candidates:
            if c not in chain:
                chain.append(c)
        if chain:
            print(f"[INFO] 动态发现候选 Gemini 模型 (前8个): {chain[:8]}")
            # 启动探针：用极小请求实测哪个模型在当前账号配额下最快响应 HTTP 200
            verified: list[str] = []
            probe_errors: list[str] = []
            for cand in chain[:8]:
                try:
                    t0 = time.time()
                    pr = requests.post(
                        f"https://generativelanguage.googleapis.com/v1beta/models/{cand}:generateContent",
                        headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                        json={
                            "contents": [{"role": "user", "parts": [{"text": "Reply {\"ok\":true}"}]}],
                            "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": 32},
                        },
                        timeout=15,
                    )
                    dt = time.time() - t0
                    if pr.status_code == 200:
                        print(f"  [PROBE OK] {cand} ({dt:.1f}s)")
                        verified.append(cand)
                        if len(verified) >= 2:
                            break
                    else:
                        msg = scrub_secrets(f"{cand} -> HTTP {pr.status_code}: {pr.text[:140]}")
                        print(f"  [PROBE SKIP] {msg}")
                        probe_errors.append(msg)
                except Exception as p_exc:
                    msg = scrub_secrets(f"{cand} -> {type(p_exc).__name__}: {p_exc}")
                    print(f"  [PROBE SKIP] {msg}")
                    probe_errors.append(msg)
            if verified:
                rest = [c for c in chain if c not in verified and "lite" not in c.lower()]
                lites = [c for c in chain if c not in verified and "lite" in c.lower()]
                # 保底在回退链末尾放一个高并发零拥堵的 flash-lite 模型，彻底免疫高峰期 503/429
                top_chain = (verified + rest)[:3]
                if lites:
                    top_chain.append(lites[0])
                return top_chain
            print(f"[WARN] 所有探针均未通过: {probe_errors}")
            return chain[:4]
    except Exception as exc:
        print(f"[WARN] 动态发现 Gemini 模型异常: {scrub_secrets(str(exc))}")

    return ([preferred] if preferred else []) + fallback_defaults


def build_user_prompt(article: dict[str, Any], taste_profile: str) -> str:
    text_excerpt = (article.get("plain_text") or "")[:14000]
    word_count = len(re.findall(r"[A-Za-z]+|[\u4e00-\u9fff]", article.get("plain_text") or ""))
    est_min = max(2, round(word_count / 230))

    ext_links_hint = ""
    if article.get("ext_links"):
        formatted = "\n".join(f"- {x['text']}: {x['url']}" for x in article["ext_links"][:6])
        ext_links_hint = f"\n【文中附带的外部延伸阅读链接】：\n{formatted}\n"

    return f"""请按以下口味标准评估并精读这篇文章：
【读者口味偏好】：{taste_profile}

【文章元信息】：
- 来源：{article['source']}（分组：{article['group']}）
- 原标题：{article['original_title']}
- 链接：{article['link']}
- 预估阅读时长：约 {est_min} 分钟
{ext_links_hint}
【文章正文】：
{text_excerpt}

请严格返回如下 JSON 结构（所有分析与译文一律用自然、犀利、信达雅的简体中文，严禁翻译腔和“本文探讨了”之类的废话开头）：
{{
  "score": 8.6,
  "is_spam_or_ad": false,
  "category": "心理觉察 | 职场校准 | 独立思考 | 认知学习 | 生活哲学 | 宏观串讲 | 播客外刊单（七选一）",
  "zh_title": "精准有张力但不标题党的中文重拟标题（22字以内）",
  "reading_minutes": {est_min},
  "one_liner": "一句话反直觉核心洞察：直接点破这篇文章推翻了什么直觉误区、给出了什么底层答案（45~90字）",
  "key_points": [
    "核心机制/论点1（用『小标题：具体展开』格式，保留原文里的关键心理学实验、概念或具体方法，80~140字）",
    "核心机制/论点2（80~140字）",
    "核心机制/论点3（80~140字）"
  ],
  "bilingual_paragraphs": [
    {{
      "tag": "4~10字段落定位小标题（如：风险级别vs风险深度 / 好学生陷阱的根源）",
      "en": "直接摘录原文中最核心、论证最精彩或表达最地道的英文原段（40~110词，保持英文原文原貌；若原文是 TE Weekly 这类带英文表达精讲的中文长文，则摘录其中最值得学习的英文原句/段落；若原文为纯中文且不含任何英文原句，则将整个 bilingual_paragraphs 设为空数组 []）",
      "zh": "信、达、雅的中文精译（自然流畅、准确还原英文语感与逻辑张力）",
      "note": "1句地道表达或逻辑点拨：拆解该段中 1~2 个值得复用的高阶英文短语/核心概念，或点明其论证妙处（35~75字）"
    }}
  ],
  "golden_quote": "挑出原文最有洞察力的一句原话（若原文为英文，写成『“英文原句” —— 中文信达雅译文』；若无合适原句可留空字符串）",
  "action_takeaway": "1条今天就能在工作或生活中试一下的微小校准动作（40~80字）",
  "who_should_read": "直白告诉读者什么情况下值得继续往下滑精读完整原文，什么情况下看完导读与重点双语段落即可划走（45~85字）"
}}

【关于 bilingual_paragraphs 的硬性要求】：
- 若原文为英文文章：必须精选 **3 到 4 段** 全篇最精华、最有思想密度与语言美感的英文原段，逐段给出精准中文译文与表达点拨，让读者无需借助外部翻译器即可在 2 分钟内完成重点段落双语精读。
- 若原文为 TE Weekly（含文末地道英文表达的中文深度串讲）：精选其中 **3 到 4 组** 最值得复用的地道英文原句/短语段落做中英对照与用法拆解。
- 若原文为纯中文文章且无英文例句：返回 `"bilingual_paragraphs": []`，绝不要把中文硬翻成英文充数。"""


def detect_llm_provider() -> dict[str, Any]:
    """按优先级检测可用的大模型 API 配置。"""
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if gemini_key:
        # 兼容部分第三方中转将 sk- 开头的 OpenAI 兼容 Key 误填入 GEMINI_API_KEY 的情况
        if gemini_key.startswith("sk-") and os.environ.get("OPENAI_BASE_URL"):
            return {
                "provider": "openai_compat",
                "api_key": gemini_key,
                "base_url": os.environ["OPENAI_BASE_URL"].strip().rstrip("/"),
                "model": os.environ.get("GEMINI_MODEL", "gemini-3.5-flash").strip() or "gemini-3.5-flash",
                "models": [],
            }
        preferred = os.environ.get("GEMINI_MODEL", "").strip()
        if preferred == "gemini-2.5-flash":
            preferred = ""
        model_chain = discover_gemini_models(gemini_key, preferred=preferred)
        return {
            "provider": "gemini",
            "api_key": gemini_key,
            "model": model_chain[0],
            "models": model_chain,
        }
    if os.environ.get("DEEPSEEK_API_KEY", "").strip():
        return {
            "provider": "openai_compat",
            "api_key": os.environ["DEEPSEEK_API_KEY"].strip(),
            "base_url": os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1").rstrip("/"),
            "model": os.environ.get("DEEPSEEK_MODEL", "deepseek-chat").strip(),
            "models": [],
        }
    if os.environ.get("OPENAI_API_KEY", "").strip():
        return {
            "provider": "openai_compat",
            "api_key": os.environ["OPENAI_API_KEY"].strip(),
            "base_url": os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
            "model": os.environ.get("OPENAI_MODEL", "gpt-4o-mini").strip(),
            "models": [],
        }
    raise RuntimeError("未检测到 GEMINI_API_KEY / DEEPSEEK_API_KEY / OPENAI_API_KEY！")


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
        raise ValueError(f"Gemini 未返回 candidates: {json.dumps(data, ensure_ascii=False)[:220]}")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    if not parts:
        finish_reason = candidates[0].get("finishReason")
        raise ValueError(f"Gemini parts 为空 (finishReason={finish_reason})")
    # 过滤掉 Gemini 3 / 3.5 Thinking 模型的内部思考块 (thought: true)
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
    raise ValueError("Gemini 返回结果中未找到有效文本段")


def call_llm_digest(
    article: dict[str, Any],
    taste_profile: str,
    llm_cfg: dict[str, Any],
    error_log: list[str] | None = None,
) -> dict[str, Any] | None:
    """调用大模型生成单篇文章的结构化精读 JSON；支持 Gemini 多模型自动降级重试。"""
    user_prompt = build_user_prompt(article, taste_profile)

    if llm_cfg["provider"] == "gemini":
        model_chain = llm_cfg.get("models") or [llm_cfg["model"]]
        for m_idx, model_name in enumerate(model_chain[:4]):
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
            payload = {
                "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                "generationConfig": {
                    "temperature": 0.3,
                    "responseMimeType": "application/json",
                },
            }
            try:
                resp = requests.post(
                    url,
                    headers={
                        "x-goog-api-key": llm_cfg["api_key"],
                        "Content-Type": "application/json",
                    },
                    json=payload,
                    timeout=95,
                )
                if resp.status_code in (404, 400, 429, 503):
                    msg = scrub_secrets(f"[{model_name}] HTTP {resp.status_code}: {resp.text[:200]}")
                    print(f"    [WARN] {msg}")
                    if error_log is not None and len(error_log) < 5:
                        error_log.append(msg)
                    if resp.status_code == 429:
                        time.sleep(8)
                    # 自动尝试链条中的下一个可用模型
                    continue
                resp.raise_for_status()
                raw_text = _extract_gemini_text(resp.json())
                parsed = _extract_json(raw_text)
                parsed["score"] = float(parsed.get("score", 0.0))
                parsed["model_used"] = model_name
                return parsed
            except Exception as exc:
                msg = scrub_secrets(f"[{model_name}] {type(exc).__name__}: {exc}")
                print(f"    [WARN] Gemini 精读异常: {msg}")
                if error_log is not None and len(error_log) < 5:
                    error_log.append(msg)
                if m_idx < len(model_chain) - 1:
                    time.sleep(2)
        return None

    # OpenAI 兼容分支 (DeepSeek / OpenAI)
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
                timeout=75,
            )
            if resp.status_code >= 400:
                msg = scrub_secrets(f"[{llm_cfg['model']}] HTTP {resp.status_code}: {resp.text[:200]}")
                print(f"    [WARN] {msg}")
                if error_log is not None and len(error_log) < 5:
                    error_log.append(msg)
                if resp.status_code == 429 and attempt < 3:
                    time.sleep(5 * attempt)
                    continue
                return None
            raw_text = resp.json()["choices"][0]["message"]["content"]
            parsed = _extract_json(raw_text)
            parsed["score"] = float(parsed.get("score", 0.0))
            parsed["model_used"] = llm_cfg["model"]
            return parsed
        except Exception as exc:
            msg = scrub_secrets(f"{type(exc).__name__}: {exc}")
            print(f"    [WARN] AI 第 {attempt} 次调用异常: {msg}")
            if error_log is not None and len(error_log) < 5:
                error_log.append(msg)
            if attempt < 3:
                time.sleep(3 * attempt)
    return None
