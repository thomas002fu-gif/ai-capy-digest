"""
AI 深度精读与反垃圾信息评分引擎（v3 · 说人话 & 零翻译腔重制版）
- 彻底去除大厂黑话、学术八股与“不是X而是Y”套路句，对标《另辟西径》主播跟老友喝咖啡聊天的自然白话语感
- 英文重点段落翻译采用“打碎英文从句、按中文口语语序重组”的意译规范，内置正反对比样本
- 模型策略：优先探测 Pro -> 标准 Flash -> 最后才用 Flash-Lite；单线程带呼吸间隔稳跑，避免 429 被迫降级到小模型
"""
from __future__ import annotations

import json
import os
import re
import time
from typing import Any

import requests


SYSTEM_PROMPT = """你是播客《另辟西径》的撰稿搭档——一个爱看外刊、懂心理学和职场，但说话特别实在、接地气的聪明朋友。
你的读者正在早上坐地铁或排队买咖啡，只有两三分钟碎片时间刷手机。你的任务是替他把长文章读完，用【一听就懂的自然大白话】把里面的干货和最精彩的几段原文讲给他听。

【第一铁律：必须说人话！严禁黑话与AI八股腔】
1. 禁用词黑名单（出现任何一个都算不合格）：
   严禁使用“底层逻辑、底层校准、认知耗竭、认知重构、具身认知、具身视界、可供性、客观映照、绩优主义陷阱、前置预算、赋能、抓手、场域、范式、心智模型、知识共同体、激励模型、系统运转的前置条件、欲望的客体”这类晦涩学术词或大厂周报黑话！
2. 遇到专业术语必须“化开说人话”：
   如果原文有心理学或哲学术语（比如 affordance），不要生造“环境可供性视界”，直接讲具体画面：“在滑板手眼里，广场上的台阶不只是台阶，还是能踩着跳起来的道具（心理学管这叫 affordance，也就是环境给你的顺手玩法）”。
3. 严禁滥用“不是 X，而是 Y” / “绝非 X，而是 Y”句式：
   不要每篇文章开头都搞故弄玄虚的对比铺垫，第一句话就直接把事情说清楚。
4. 语感标杆（请严格模仿《另辟西径》这种用家常大白话讲透道理的语感）：
   “读书的时候只要往前走就会不断升级，读完小学读中学，读完中学上大学；但工作以后并不是一条自动向上的传送带，待在一家公司本身不是一种成就，我们得自己时不时停下来看一眼方向，这段经历才能带你去真正想去的地方。”

【第二铁律：重点段落翻译必须彻底干掉“英文从句翻译腔”】
翻译重点英文段落时，必须先读懂整段画面，彻底打碎英文里的 which / when / where / passive voice 被动语态和长定语，按中国人平时说话的顺畅语序重新讲出来！
请看严格的正反示范：
- 原文：“Before the calendar fills, stop treating every open hour as available capacity... A calendar tells you what fits. Capacity tells you what’s sustainable.”
  × 错误机翻腔：“在日历被排满之前，别再把每一个空闲的小时都当成可用的精力容量。日历只能告诉你时间塞不塞得下，而容量才能决定你是否真的扛得住。”
  √ 正确人话译法：“趁日程表还没排满，千万别觉得‘这俩小时没安排，就能再塞点事’。日程表只管时间塞不塞得进去，你的精力才决定你撑不撑得住。”
- 原文：“Enchantment is not something you do; it’s something that happens to you. Its opposite is thus will and all its relations… or when you are the object of such desires—enchantment is absent.”
  × 错误机翻腔：“迷恋不是你主动去做的事，而是降临在你身上的事。它的对立面因此是意志及其所有相关形态……或者当你成为这些欲望的客体时——迷恋便不复存在了。”
  √ 正确人话译法：“心动这件事，光靠使劲是没用的，它只能自然而然发生在你身上。所以它最怕‘强求’：不管你是硬逼着某件事按剧本来，还是想控制别人、甚至控制自己（又或者别人正这么逼你），那种动人的感觉当场就没了。”

【第三铁律：评分与防垃圾信息（0.0 ~ 10.0 分）】
- 8.5 ~ 10.0：真有启发的好文章。有扎实的心理学实验、真实职场/人生洞察，读完让人心里一亮。
- 7.0 ~ 8.4：言之有物，视角新鲜，有能直接用得上的具体做法。
- 0.0 ~ 6.9（直接淘汰）：卖课软文、会议广告、播客无干货水预告、空洞鸡汤、党争口水仗，或正文残缺。

严格只输出合法的 JSON 对象，不要输出任何额外说明。"""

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
    """
    为中文写作与翻译语感排序：
    正式稳定版优先 -> Pro (文笔最好) -> 标准 Flash (速度快语感好) -> Flash-Lite (仅作最后兜底，防止干巴直译)。
    """
    m = model_id.lower()
    ver_match = re.search(r"gemini-(\d+(?:\.\d+)?)", m)
    ver = float(ver_match.group(1)) if ver_match else 1.0

    stability = 2
    if "exp" in m:
        stability = 0
    elif "preview" in m:
        stability = 1

    if "pro" in m and "vision" not in m:
        tier = 4
    elif "flash" in m and "lite" not in m and "8b" not in m:
        tier = 3
    elif "flash" in m:
        tier = 1
    else:
        tier = 0

    return (stability, tier, ver)


def discover_gemini_models(api_key: str, preferred: str = "") -> list[str]:
    """动态查询当前 API Key 可用的最新 Gemini 模型列表，优先选文笔最好的 Pro / 标准 Flash。"""
    fallback_defaults = [
        "gemini-3.5-flash",
        "gemini-3-flash",
        "gemini-3.5-flash-lite",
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
                non_lites = [c for c in chain if c not in verified and "lite" not in c.lower()]
                lites = [c for c in chain if c not in verified and "lite" in c.lower()]
                top_chain = (verified + non_lites)[:3]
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

    return f"""请帮我读完下面这篇文章，按【像聪明老友面对面聊天一样的清爽大白话】输出精读卡片和重点双语段落。

【读者口味偏好】：{taste_profile}

【文章信息】：
- 来源：{article['source']}（分组：{article['group']}）
- 原标题：{article['original_title']}
- 链接：{article['link']}
- 预估读完原文时间：约 {est_min} 分钟
{ext_links_hint}
【文章正文】：
{text_excerpt}

请严格返回如下 JSON 结构（写完每一句都默念一遍：平时跟朋友喝咖啡会这么说话吗？如果像论文或大厂周报，立刻改写成大白话！）：
{{
  "score": 8.6,
  "is_spam_or_ad": false,
  "category": "心理与情绪 | 职场少走弯路 | 换个脑子想问题 | 学习与习惯 | 生活怎么过 | 全球视野 | 播客书单（七选一）",
  "zh_title": "一下子就能看懂在聊什么的中文白话标题（22字以内，别用冒号套黑话，别写『底层校准/具身认知』！）",
  "reading_minutes": {est_min},
  "one_liner": "这篇到底在讲啥：用两三句大白话直接把作者最核心的意思讲明白。别用『不是X而是Y』，就像朋友问你『这篇讲啥的？』你随口告诉他那样（50~100字）",
  "key_points": [
    "看点1（用『一句大白话小标题：具体怎么回事』，把文章里最有意思的实验、例子或道理讲清楚，多用短句和生活画面，80~140字）",
    "看点2（80~140字）",
    "看点3（80~140字）"
  ],
  "bilingual_paragraphs": [
    {{
      "tag": "这段在讲啥（4~10字大白话，如：别把空档当成精力）",
      "en": "直接摘抄原文里最打动人、写得最漂亮的完整英文原段（40~110词，保持原文不删改；若为 TE Weekly 这类带英文例句的中文长文，摘录其中最实用的英文例句；若为纯中文无英文原句，则整个 bilingual_paragraphs 填 []）",
      "zh": "地道自然的中文白话译文（彻底打碎英文长定语和被动句，按中国人说话习惯重讲，读起来必须像原生中文一样顺口！）",
      "note": "顺手学个地道表达：挑出这段里 1~2 个老外常用、我们平时容易写不出来的英文词组，用大白话讲讲它妙在哪、平时怎么用（35~75字）"
    }}
  ],
  "golden_quote": "挑一句全篇最戳心的话（英文文章写『“英文原句” —— 顺口的中文译句』；没有特别出彩的就留空字符串）",
  "action_takeaway": "今天就能顺手试一下的一件具体小事（说具体动作，别喊口号，35~75字）",
  "who_should_read": "大实话省时建议：直说『如果你最近正遇到……建议往下滑看原文；如果只是想了解结论，看完上面就够了』（40~80字）"
}}

【再次检查】：
1. 英文文章必须挑出 **3 到 4 段** 最精彩的英文原段做 `bilingual_paragraphs`；TE Weekly 挑 **3 到 4 组** 地道英文例句；纯中文且无英文句子的文章填 `[]`。
2. 检查你的标题、`one_liner`、`key_points` 和 `zh` 译文：有没有“认知、底层、场域、赋能、具身、客体、前置条件、绩优主义”？有就全部换成日常白话！"""


def detect_llm_provider() -> dict[str, Any]:
    """按优先级检测可用的大模型 API 配置（若同时配置了 DEEPSEEK_API_KEY 且设了 PREFER_DEEPSEEK=1 可优先用 DeepSeek）。"""
    prefer_ds = os.environ.get("PREFER_DEEPSEEK", "").strip() in ("1", "true", "yes")
    if prefer_ds and os.environ.get("DEEPSEEK_API_KEY", "").strip():
        return {
            "provider": "openai_compat",
            "api_key": os.environ["DEEPSEEK_API_KEY"].strip(),
            "base_url": os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1").rstrip("/"),
            "model": os.environ.get("DEEPSEEK_MODEL", "deepseek-chat").strip(),
            "models": [],
        }

    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if gemini_key:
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
    """调用大模型生成单篇文章的结构化精读 JSON；遇到 429 先原地等待以尽量保住高文笔主力模型，避免轻易降级到 lite。"""
    user_prompt = build_user_prompt(article, taste_profile)

    if llm_cfg["provider"] == "gemini":
        model_chain = llm_cfg.get("models") or [llm_cfg["model"]]
        for m_idx, model_name in enumerate(model_chain[:4]):
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
            payload = {
                "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                "generationConfig": {
                    "temperature": 0.45,
                    "responseMimeType": "application/json",
                },
            }
            # 对排名第 1 的高文笔主力模型，若遇短暂 429 先多给一次 15 秒等待重试机会，尽量不滑落到 lite 小模型
            attempts_for_model = 2 if m_idx == 0 else 1
            for sub_try in range(attempts_for_model):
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
                    if resp.status_code == 429:
                        msg = scrub_secrets(f"[{model_name}] HTTP 429 (try {sub_try+1}): {resp.text[:160]}")
                        print(f"    [WARN] {msg}")
                        if sub_try + 1 < attempts_for_model:
                            time.sleep(15)
                            continue
                        if error_log is not None and len(error_log) < 5:
                            error_log.append(msg)
                        time.sleep(6)
                        break
                    if resp.status_code in (404, 400, 503):
                        msg = scrub_secrets(f"[{model_name}] HTTP {resp.status_code}: {resp.text[:180]}")
                        print(f"    [WARN] {msg}")
                        if error_log is not None and len(error_log) < 5:
                            error_log.append(msg)
                        time.sleep(3)
                        break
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
                    time.sleep(2)
                    break
        return None

    # OpenAI 兼容分支 (DeepSeek / OpenAI)
    for attempt in range(1, 4):
        try:
            url = f"{llm_cfg['base_url']}/chat/completions"
            payload = {
                "model": llm_cfg["model"],
                "temperature": 0.45,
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
                msg = scrub_secrets(f"[{llm_cfg['model']}] HTTP {resp.status_code}: {resp.text[:200]}")
                print(f"    [WARN] {msg}")
                if error_log is not None and len(error_log) < 5:
                    error_log.append(msg)
                if resp.status_code == 429 and attempt < 3:
                    time.sleep(6 * attempt)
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
