# 项目交接与架构设计文档：每日 AI 业界简报自动化系统 (AI Daily Brief)

> **文档用途**：本文档用于将“每日 AI 简报”项目的需求背景、核心架构设计、关键脚本逻辑及运行规范完整交接给 **Claude Code**，以便后续进行代码迭代、解析器维护、Bug 修复及功能扩展。

---

## 1. 项目背景与核心需求

### 1.1 业务目标

构建一套**无人值守的每日 AI 业界简报自动化流水线**。每天定时采集全球 AI 领域的重要动态（模型发布、开源工程、前沿论文、算力基建与商业投融资），经过去重、聚类与提炼后，生成结构化的 Markdown 简报并归档，实现高信噪比、低成本、零幻觉。

### 1.2 核心设计诉求

1. **高权威性与低信噪比过滤**：拒绝纯依赖通用搜索引擎导致的 SEO 营销号、二手水文与旧闻翻炒，优先直连一手官方实验室博客、GitHub 与高热度开发者社区。
2. **双模运行协同**：
   - **生产运行态**：由 **DeepSeek Harness (`dsh`)** 作为日常调度 Agent，按照 `AGENTS.md` 规范每天自动执行数据抓取、搜索补盲与简报撰写。
   - **开发维护态**：由 **Claude Code** 负责项目工程化维护（包括 `fetch_news.py` 抓取逻辑优化、`sources.yaml` 信源维护、HTML 解析器自愈/更新以及后续推送模块开发）。
3. **跨天去重与严格溯源**：确保同一新闻不跨天重复报道；简报中的每一条信息必须严格附带原始信源链接，杜绝大模型幻觉。
4. **轻量级与低成本**：采集层不依赖 Playwright/Selenium 等重型无头浏览器，采用纯异步 HTTP + 静态解析，控制上下文 Token 体积，最大化利用模型缓存机制。

---

## 2. 系统架构与工作流设计

系统采用 **“80% 本地确定性脚本主采 + 20% Agent 搜索补盲”** 的混合架构，兼顾信息精准度与突发事件召回率：

```text
[定时触发 (Cron / DSH Schedule)]
       │
       ▼
┌──────────────────────────────────────────────────────────┐
│ 阶段 1：脚本主采 (fetch_news.py + sources.yaml)           │
│  ├─ 并发请求 14 个核心信源 (RSS/Atom + JSON API + HTML)    │
│  ├─ 24 小时时间窗口过滤 + MD5 哈希跨天去重 (history.json) │
│  └─ 输出清洗后的结构化数据 -> raw_data/YYYY-MM-DD_raw.json │
└──────────────────────────────┬───────────────────────────┘
                               │
                               ▼
┌──────────────────────────────────────────────────────────┐
│ 阶段 2：Agent 补盲与加工 (DeepSeek Harness / AGENTS.md)   │
│  ├─ 读取当日 raw.json 与近 3 天历史简报 (语义防重)         │
│  ├─ 调用内置 web_search 补盲 (严格限制 <= 3 次调用)       │
│  ├─ 事件聚类、去重、按权重筛选 8~12 条核心动态             │
│  └─ 渲染最终简报 -> output/YYYY-MM-DD.md                  │
└──────────────────────────────────────────────────────────┘
```

---

## 3. 项目目录结构规划

建议 Claude Code 在维护时保持以下清晰的目录边界：

```text
ai-daily-brief/
├── specs.md                # 项目交接与架构说明文档（本文件）
├── AGENTS_src.md           # 最终交给DSH Agent 运行期的 SOP 提示词（避免和本项目AGENTS.md重名，最终生产改名为AGENTS.md）
├── CLAUDE.md               # （可选）供 Claude Code 读取的本地开发约定与代码规范
├── sources.yaml            # 信源配置中心（管理 RSS/JSON/HTML 源、权重、超时与代理）
├── fetch_news.py           # 核心异步并发抓取与清洗脚本
├── history.json            # [自动生成] 已抓取条目的 MD5 哈希库（保留最近 2500 条）
├── raw_data/               # [自动生成] 每日抓取的原始结构化 JSON 归档 (YYYY-MM-DD_raw.json)
└── output/                 # [自动生成] 最终生成的每日 Markdown 简报 (YYYY-MM-DD.md)
```

---

## 4. 核心模块技术实现细节

### 4.1 混合并发抓取引擎 (`fetch_news.py`)

* **技术栈**：Python 3.10+、`aiohttp`（异步并发网络请求）、`feedparser`（RSS/Atom 解析）、`beautifulsoup4`（HTML 清洗与 DOM 提取）、`pyyaml`（配置解析）。
* **插件化解析架构 (`@register_parser`)**：
  * `type: rss`：走通用的 `parse_rss_content`，自动提取发布时间并与 `hours_lookback`（默认 24 小时）比对过滤。
  * `type: json_api` / `type: html`：通过装饰器注册自定义解析函数，目前内置 3 个无原生 RSS 的核心解析器：
    1. `hf_daily_papers`：调用 Hugging Face 官方 API，按社区点赞数（`upvotes`）降序提取热门论文。
    2. `github_trending`：解析 GitHub Python 每日趋势榜 DOM，提取仓库名、简介与今日新增 Star 数。
    3. `anthropic_news`：解析 Anthropic 官方新闻列表页（无精确发布时间，完全依赖全局 `history.json` 实现每日增量输出）。
* **数据清洗与去重机制**：
  * 使用 `BeautifulSoup` 剥离所有 HTML 标签，正文摘要截断至 400~450 字符，防止单条新闻撑爆后续 Agent 上下文。
  * 对 `title|link` 计算 MD5 写入 `history.json`（滚动保留最近 2500 条），实现跨天硬去重。
  * 最终结果按 `weight`（信源权重 1~10）降序排列，输出至 `raw_data/YYYY-MM-DD_raw.json`。

### 4.2 信源配置中心 (`sources.yaml`)

当前配置包含 14 个高信噪比信源，分为三层：
1. **一手官方实验室与基建（权重 8~10）**：OpenAI News、Google DeepMind、Google AI Blog、Anthropic News、Hugging Face Blog、NVIDIA Technical Blog。
2. **开发者社区与前沿研究（权重 8）**：Simon Willison's Weblog、Hacker News (`points=100` 过滤)、Hugging Face Daily Papers、GitHub Trending (Python)。
3. **国内外垂直媒体与快讯（权重 7）**：The Decoder、TechCrunch AI、量子位 (QbitAI)、机器之心 (Synced)。
* **网络代理兼容**：优先读取 `sources.yaml` 中的 `settings.proxy`，若为空则自动回退读取环境变量 `HTTPS_PROXY` / `HTTP_PROXY`。

### 4.3 运行期 Agent 规范 (`AGENTS.md`)
* 定义了 DSH Agent 的三阶段执行流程（脚本主采 -> 限次搜索补盲 -> 聚类与模板渲染）。
* **预算控制**：强制限制 `web_search` 最多调用 3 次（2 次中英文突发热点补盲 + 1 次重磅新闻细节深挖）。
* **自愈机制**：当某个自定义 HTML 解析器因目标网站前端改版返回 0 条或报错时，允许 Agent 备份 `fetch_news.py.bak` 后自动修复对应的 `@register_parser` 函数。

---

## 5. 给 Claude Code 的后续维护与迭代指引

接手本项目后，Claude Code 在日常维护和扩展时应遵循以下规范：

### 5.1 常规维护任务

1. **信源增删与解析器修复**：

   - 新增标准 RSS 源：直接编辑 `sources.yaml`，添加 `type: "rss"` 条目即可。
   - 新增非 RSS 网页/接口源：在 `fetch_news.py` 中使用 `@register_parser("parser_name")` 编写纯函数解析器（输入 `raw_text, source, cutoff_time, max_items`，输出统一字典列表），并在 `sources.yaml` 中注册。
   - 若 `github_trending` 或 `anthropic_news` 因前端改版失效，优先检查目标网页最新 HTML 结构并更新对应的 CSS Selector，保持函数签名不变。

2. **代码健壮性优化（推荐改进项）**：

   - **重试机制**：当前 `fetch_single_source` 为单次请求，可为网络抖动增加轻量级指数退避重试（如最多重试 2 次）。
   - **依赖管理**：最终生产环境使用uv run的内联依赖。
   - **单元测试**：可建立 `tests/` 目录，保存静态 HTML/XML 快照（Fixtures），确保修改解析器时不破坏既有字段格式。

### 5.2 潜在功能扩展方向

* **分发推送模块 (`notify.py`)**：在 `output/YYYY-MM-DD.md` 生成后，增加独立的推送脚本支持将简报摘要发送至邮件（SMTP）或 Webhook 机器人。
* **多语言/多榜单扩展**：在 `sources.yaml` 中扩展 GitHub Trending 的 TypeScript/Rust 榜单，或引入 arXiv `cs.AI` / `cs.CL` 过滤源。

### 5.3 开发约束红线

* **保持轻量化**：除非万不得已，不要在 `fetch_news.py` 中引入重型浏览器自动化框架（如 Playwright）。
* **保护数据契约**：`raw_data/YYYY-MM-DD_raw.json` 输出的每条 item 必须严格包含 `source`、`category`、`weight`、`title`、`link`、`published_utc`、`summary` 这 7 个字段，以确保与 `AGENTS.md` 的读取逻辑完全兼容。
