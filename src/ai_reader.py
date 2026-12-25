"""
AI 深度精读与反垃圾信息评分引擎
自动识别环境变量：
1. GEMINI_API_KEY   -> Google Gemini (默认 gemini-2.5-flash，Google AI Studio 提供免费额度！)
2. DEEPSEEK_API_KEY -> DeepSeek (默认 deepseek-chat，极高性价比)
3. OPENAI_API_KEY   -> 任意 OpenAI 兼容接口 (配合 OPENAI_BASE_URL 与 OPENAI_MODEL)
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

请严格返回如下 JSON 结构（所有说明文字一律用自然、犀利、有温度的简体中文，严禁翻译腔和“本文探讨了”之类的废话开头）：
{{
  "score": 8.6,
  "is_spam_or_ad": false,
  "category": "心理觉察 | 职场校准 | 独立思考 | 认知学习 | 生活哲学 | 播客外刊单（六选一）",
  "zh_title": "精准有张力但不标题党的中文重拟标题（22字以内）",
  "reading_minutes": {est_min},
  "one_liner": "一句话反直觉核心洞察：直接点破这篇文章推翻了什么直觉误区、给出了什么底层答案（45~90字）",
  "key_points": [
    "核心机制/论点1（用『小标题：具体展开』格式，保留原文里的关键心理学实验、概念或具体方法，80~140字）",
    "核心机制/论点2（80~140字）",
    "核心机制/论点3（80~140字）"
  ],
  "golden_quote": "挑出原文最有洞察力的一句原话（若原文为英文，写成『“英文原句” —— 中文信达雅译文』；若无合适原句可留空字符串）",
  "action_takeaway": "1条今天就能在工作或生活中试一下的微小校准动作（40~80字）",
  "who_should_read": "直白告诉读者什么情况下值得继续往下滑精读原文，什么情况下看完这张精读卡就可以直接划走（45~85字）"
}}"""


def detect_llm_provider() -> dict[str, str]:
    """按优先级检测可用的大模型 API 配置。"""
    if os.environ.get("GEMINI_API_KEY"):
        return {
            "provider": "gemini",
            "api_key": os.environ["GEMINI_API_KEY"].strip(),
            "model": os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip(),
        }
    if os.environ.get("DEEPSEEK_API_KEY"):
        return {
            "provider": "openai_compat",
            "api_key": os.environ["DEEPSEEK_API_KEY"].strip(),
            "base_url": os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1").rstrip("/"),
            "model": os.environ.get("DEEPSEEK_MODEL", "deepseek-chat").strip(),
        }
    if os.environ.get("OPENAI_API_KEY"):
        return {
            "provider": "openai_compat",
            "api_key": os.environ["OPENAI_API_KEY"].strip(),
            "base_url": os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
            "model": os.environ.get("OPENAI_MODEL", "gpt-4o-mini").strip(),
        }
    raise RuntimeError(
        "未检测到 AI API Key！请在环境变量或 GitHub Secrets 中配置以下任意一项：\n"
        "  - GEMINI_API_KEY (推荐，Google AI Studio 可免费申请)\n"
        "  - DEEPSEEK_API_KEY (DeepSeek 开放平台)\n"
        "  - OPENAI_API_KEY (+ 可选 OPENAI_BASE_URL / OPENAI_MODEL)"
    )


def _extract_json(raw_text: str) -> dict[str, Any]:
    cleaned = raw_text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.I)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def call_llm_digest(
    article: dict[str, Any],
    taste_profile: str,
    llm_cfg: dict[str, str],
    max_retries: int = 3,
) -> dict[str, Any] | None:
    """调用大模型生成单篇文章的结构化精读 JSON。"""
    user_prompt = build_user_prompt(article, taste_profile)

    for attempt in range(1, max_retries + 1):
        try:
            if llm_cfg["provider"] == "gemini":
                url = (
                    f"https://generativelanguage.googleapis.com/v1beta/models/"
                    f"{llm_cfg['model']}:generateContent?key={llm_cfg['api_key']}"
                )
                payload = {
                    "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                    "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                    "generationConfig": {
                        "temperature": 0.3,
                        "responseMimeType": "application/json",
                    },
                }
                resp = requests.post(url, json=payload, timeout=60)
                if resp.status_code == 429 and attempt < max_retries:
                    time.sleep(6 * attempt)
                    continue
                resp.raise_for_status()
                data = resp.json()
                raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
            else:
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
                    timeout=60,
                )
                if resp.status_code == 429 and attempt < max_retries:
                    time.sleep(5 * attempt)
                    continue
                resp.raise_for_status()
                data = resp.json()
                raw_text = data["choices"][0]["message"]["content"]

            parsed = _extract_json(raw_text)
            parsed["score"] = float(parsed.get("score", 0.0))
            return parsed
        except Exception as exc:
            print(f"    [WARN] AI 精读第 {attempt} 次调用异常 ({article['original_title'][:35]}): {exc}")
            if attempt < max_retries:
                time.sleep(3 * attempt)

    return None
