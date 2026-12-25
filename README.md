# 另辟西径同频 · AI 外刊深度精读内参（Capy Reader 直推版）

专为 Android 端 **Capy Reader** 打造的免服务器云端「AI 预审编辑部」：
每天**早 07:00** 与 **晚 18:30**（早晚通勤前）由 GitHub Actions 免费定时运行，自动抓取 `feeds.opml` 中的严选心理、反好学生思维、职场主体性与独立思考外刊，**穿透提取完整网页正文 → AI 打分剔除水文广告 → 生成 25 秒中文深度精读导读卡 → 下方无缝拼接纯净英文/中文原文**，最终发布为**唯一一条专属 RSS 链接**推回你的 Capy Reader。

---

## 📱 在 Capy Reader 里的实际阅读体验

你在手机 Capy Reader 里**只需要订阅这一条新生成的专属 `feed.xml` 链接**：
1. **看列表就能筛第一遍**：标题自动显示为 `【⭐9.1｜职场校准】为什么越努力越像职场乖学生？（Welcome to the Jungle）`，低于 `7.0` 分的水文和广告已被 AI 提前拦截。
2. **点开先看 25 秒中文精读卡**：顶部直接展示 **💡一句话反直觉洞察 + 🧠3 条核心机制拆解 + ✨金句双语 + 🛠️今日微行动 + 🎯精读建议**（完全采用纯语义标签，完美兼容 Capy Reader 的夜间/OLED 纯黑模式）。
3. **心动直接往下滑读原文**：导读卡下方 `<hr/>` 分隔线后**直接内置了已清洗干净的完整原文**（哪怕是 *Psyche*、*Welcome to the Jungle* 这类原本只给摘要的源，脚本也已经在云端提前帮你把完整正文抓进来了！）。

---

## 🚀 3 分钟免费上线步骤（0 服务器费用，电脑关机照常每天推送）

### 第 1 步：准备一个大模型 API Key（二选一即可）
* **免费首选（0 元/月）**：去 [Google AI Studio](https://aistudio.google.com/apikey) 点一下 `Create API key`，复制生成的 `GEMINI_API_KEY`。
* **国内备选（约 0.5 元/月）**：去 [DeepSeek 开放平台](https://platform.deepseek.com/api_keys) 创建一个 `DEEPSEEK_API_KEY`。

### 第 2 步：上传到你的 GitHub 仓库（注意选 Public 公开仓库以免费使用 GitHub Pages）
在 GitHub 新建一个公开仓库（例如命名为 `ai-capy-digest`），然后在本目录打开终端执行：
```powershell
cd "d:\Antigravity\self improvement\ai-capy-digest"
git init
git add .
git commit -m "feat: init AI Capy Reader digest"
git branch -M main
git remote add origin https://github.com/<你的GitHub用户名>/ai-capy-digest.git
git push -u origin main
```

### 第 3 步：填入 API Key 并开启 GitHub Pages（只需点 2 下）
1. 打开你的 GitHub 仓库 → **`Settings`** → 左侧 **`Secrets and variables` → `Actions`** → 点击 **`New repository secret`**：
   * `Name` 填 `GEMINI_API_KEY`（或 `DEEPSEEK_API_KEY`），`Secret` 粘贴你的 Key，保存。
2. 左侧点击 **`Pages`** → 在 **`Build and deployment` -> `Source`** 下拉框中选择 **`GitHub Actions`**：
3. 顶部切到 **`Actions`** 标签页 → 点左侧 **`Daily AI Capy Reader Digest`** → 点右侧 **`Run workflow`** 手动触发第一次运行！

等待约 1 分钟变绿勾后，打开：
`https://<你的GitHub用户名>.github.io/ai-capy-digest/`
点击页面上的**「📋 一键复制 Capy Reader 订阅链接」**（即 `https://<你的GitHub用户名>.github.io/ai-capy-digest/feed.xml`），粘贴进手机 **Capy Reader** 即可！

---

## 🛠️ 日常微调怎么改？

* **增删订阅源**：直接编辑仓库里的 `feeds.opml`（或把你在 Capy Reader 导出的 OPML 覆盖进去）。
* **调整严选门槛或口味**：编辑 `config.json` 中的 `"min_score_to_publish": 7.0`（想更严苛只看神作可调到 `7.8`）以及 `"taste_profile"`。
