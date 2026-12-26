<div align="center">

# 另辟西径同频 · 外刊深度精读内参

**广泛阅读，跨越信源寻找共同论点，留下真正能带走的语言。**

[![阅读在线主页](https://img.shields.io/badge/在线精读主页-GitHub_Pages-2d5f4c?style=for-the-badge)](https://thomas002fu-gif.github.io/ai-capy-digest/)
[![可迁移表达库](https://img.shields.io/badge/可迁移表达功能库-Language_Roundup-1c221f?style=for-the-badge)](https://thomas002fu-gif.github.io/ai-capy-digest/expressions.html)
[![Capy Reader RSS](https://img.shields.io/badge/Capy_Reader_订阅-feed.xml-b3472a?style=for-the-badge)](https://thomas002fu-gif.github.io/ai-capy-digest/feed.xml)

</div>

---

<!-- BEGIN:latest-digest -->
> [!NOTE]
> **直达入口：** [在线精读主页](https://thomas002fu-gif.github.io/ai-capy-digest/) ｜ [可迁移表达功能库](https://thomas002fu-gif.github.io/ai-capy-digest/expressions.html) ｜ [Capy Reader RSS](https://thomas002fu-gif.github.io/ai-capy-digest/feed.xml)
> **状态：** 等待云端自动同步最新一期归档。
<!-- END:latest-digest -->

---

## 关于本项目

本项目是为 Android 端 **Capy Reader** 打造的免服务器云端外刊精读编辑部，选文品味对标小宇宙播客**《另辟西径》**（实证心理科学、突破好学生思维、职场主体性与跨学科独立判断），编辑方法论与语言习得闭环深度吸收自 [**TE Weekly (`evanbio/The_Economist`)**](https://github.com/evanbio/The_Economist)。

每天**北京时间 07:00 与 18:30**（早晚通勤前）由 GitHub Actions 自动运行：并发抓取 26 个严选订阅源（摘要源自动穿透提取完整正文），剔除低分营销软文，输出一条原生兼容 Capy Reader 日间 / 夜间 / OLED 纯黑模式的专属 RSS 订阅流。

---

## 三层内容体系

### 1. 跨刊主线综述（Synthesis Review）
当单次运行新入选 `>= 3` 篇深度文章时，系统不按目录逐篇罗列，而是像《TE Weekly》整期评论一样，**寻找贯穿心理、职场、技术与文化报道背后的同一个深层矛盾与核心论点**，将多篇文章作为相互印证的案例串联分析，置顶推送至 Capy Reader。

### 2. 单篇深度精读（Close Reading）+ 原文无缝直达
每篇入选文章均遵循克制平实的现代中文编辑文体（禁用生造黑话、口水俚语与 AI 戏剧化对比套路），包含：
- **具体场景切入与核心判断**：零“读书报告腔”，从事实或实验数据直达核心论点
- **事件 → 机制 → 现实约束**：三层递进拆解，不替原作者喊口号
- **重点原段双语对照**：核心英文原段搭配平实短句汉译
- **保留意见 + 值得继续观察的线索**：既追问原文样本边界与遗漏变量，也给出未来可检验的现实观察信号
- **值得带走的表达 + 把表达放回论证里**：按论证功能提炼地道表达，配**全新编写的脱敏通用例句**，再将全部表达编织进一段全新的完整英文微论证段落中展示逻辑衔接
- **纯净原文全文**：分隔线下方直接附带清洗后的完整原文，在 Capy Reader 内一滑到底

### 3. 可迁移表达功能库（Language Roundup）
每次精读提取的英文表达与微论证段落会自动去重沉淀至持久化表达库 [`expressions.html`](https://thomas002fu-gif.github.io/ai-capy-digest/expressions.html)（不受 RSS 滚动篇数限制），按**条件与前提、因果与推演、代价与比例、阻力与应对、表象与实质、立场与分寸**六大论证功能分类检索。同时原味保留 **TE Weekly** 原作者周刊全文直达。

---

## 往期精读归档

本目录表由 GitHub Actions 在每次生成新精读后通过锚点自动幂等同步。

<!-- BEGIN:digest-archive -->
_等待首次 v6 云端运行后自动生成归档总表。_
<!-- END:digest-archive -->

---

## 日常维护与微调

- **Capy Reader 订阅地址**：`https://thomas002fu-gif.github.io/ai-capy-digest/feed.xml`
- **增删订阅源**：编辑 [`feeds.opml`](./feeds.opml)
- **调整门槛、跨刊综述触发篇数或选文偏好**：编辑 [`config.json`](./config.json)
- **结构化静态数据接口**：[`docs/api/archive.json`](./docs/api/archive.json) 与 [`docs/api/expressions.json`](./docs/api/expressions.json)
