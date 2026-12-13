# Changelog

记录每日 AI 简报项目的开发、评审与测试历程。格式按时间倒序，"评审/测试"条目为 Claude Code 协助完成的工作。

---

## 2026-12-13

### 维护者变更（sources.yaml / AGENTS_src.md）

- **`AGENTS_src.md` 重写为真正的 DSH 运行期 SOP**：三阶段执行流程（脚本主采 → `web_search` ≤ 3 次补盲 → 聚类去重渲染）、简报 Markdown 模板、零幻觉/溯源/文件权限红线。此前该文件是 `specs.md` 的旧版副本。
- **`sources.yaml` 信源调整**：
  - 修正 OpenAI、Google DeepMind、Hugging Face Blog、Simon Willison 四个 RSS 地址
  - NVIDIA 改用新闻室源 `nvidianews.nvidia.com/releases.xml`
  - 机器之心官网 `/rss` 已停更，改用 WeChat2RSS 公众号镜像
  - 新增 Ahead of AI (Sebastian Raschka) `rss_feed.xml`
  - The Decoder / TechCrunch 短暂移除后加回，合并归入"商业与融资"分类（weight 8）；TechCrunch 使用全站 feed 而非 AI 分类目录
  - Hacker News 保持 `https://hnrss.org/newest`（**决定不加 AI 关键词 / points 过滤**，见遗留事项）
- **部署决策**：生产环境部署在境外（本机网络的 Cloudflare 指纹干扰与 HF 被墙问题在生产上不存在）。

### 回归测试（Claude Code，全链路 4 轮实测）

测试方法：在临时副本上仅修复"启动崩溃"一个 bug 后运行真实流水线，原始 `fetch_news.py` 保持未改以便观察真实行为。测试产物 `raw_data/2026-12-13_raw.json` 与 `history.json` 为当日 4 轮运行的自然结果。

| 轮次 | 去重后新增 | 关键观察 |
|---|---|---|
| 1 | 10 条 | Anthropic 2（首页仅出栏目页+常青文）、HN 8（未过滤噪音 >75%，含 SEO 垃圾帖） |
| 2 | 6 条 | 跨轮去重生效 ✓；**raw.json 被整体覆盖，第 1 轮 10 条丢失**（同日重跑丢数据实证） |
| 3 | 8 条 | The Decoder 4 条 ✓；TechCrunch 0 条 → **当场抓获 mktime bug 误杀 16.8~21.5h 的 6 条真实 AI 新闻** |
| 4 | 3 条 | 去重持续生效 ✓（四轮哈希零重复） |

**验证通过**：
- 7 字段数据契约（`source/category/weight/title/link/published_utc/summary`）各轮抽查完整
- 新 URL 全部有效：NVIDIA releases.xml、wechat2rss 镜像、sebastianraschka rss_feed.xml（该站对客户端指纹敏感，需完整 Chrome 请求头，否则 406/超时）
- `hf_daily_papers` 解析器合成数据冒烟通过（id→link、upvotes→标题装饰、publishedAt 格式化、summary 截断 450）；本机无法直连 HF，真实网络行为待境外部署验证
- GitHub/Anthropic 解析器选择器在正确目标页面上有效（上轮已验证）

**诊断结论**：
- 5 个源间歇性 `TimeoutError` 且错误消息为空（`str(TimeoutError) == ""`）。经 TCP 连通性 / URL / 请求头同刻三方对比定位：URL 全部正确、TCP 握手正常，根因是本网络对 Cloudflare 站点的**指纹级间歇干扰**，非代码 bug。境外部署后消失；生产仍建议加轻量重试（spec §5.1）
- `parse_entry_time` 使用 `mktime` 解析 UTC 结构体导致条目时间偏移 ±8h（随部署时区方向变化）。实测确认：UTC+8 机器上 16~24h 区间内容 100% 被 24h 窗口误杀（TechCrunch 6 条为直接证据）；UTC/UTC− 机器上反向泄漏旧闻。与部署时区无关，必须改 `calendar.timegm`

---

## 2026-12-03

### 首轮评审（Claude Code，对照 specs.md 审查全部实现）

**致命问题（3 项，均实测证实）**：
1. **`fetch_news.py` 启动即崩溃**：末尾三行（`save_history` / `print` / 入口守卫）缩进脱离 `main()`，且 `name` 应为 `__name__`。实测 `uv run fetch_news.py` → `NameError: name 'seen_hashes' is not defined`，网络请求根本不会发生
2. **`sources.yaml` 全部 14 个 URL 为站点首页**而非 Feed/目标页。实测 feedparser 解析首页 HTML 静默返回 `entries=0, bozo=1`（不报错），JSON API 源收到 HTML 必然 `JSONDecodeError` 且被吞掉——整条流水线每天输出空 JSON 且无告警
3. **时区 bug**：`parse_entry_time` 用 `time.mktime`（按本地时区解释）处理 feedparser 给出的 UTC 结构体。本机实测偏差 −28800 秒（−8h）

**次要问题**：
- HF 论文标题带 `[👍N]` 装饰参与 MD5 哈希，点赞数逐日变化 → 同一论文跨天哈希不同 → 跨天去重失效（违背 spec §1.2.3 核心诉求）
- `history.json` 对无序 `set` 做 `[-2500:]` 截断，丢弃的是任意子集而非"最近 2500 条"
- `anthropic_news` 解析器会混入 `/news/announcements` 等栏目索引页
- 全源失败时退出码仍为 0、`[OK] ... 获取 0 条`，自愈机制难以感知
- `TCPConnector(ssl=False)` 全局关闭证书校验

**验证通过**：14 信源数量、7 字段数据契约、400~450 字符截断、weight 降序排序、proxy 回退逻辑（yaml → 环境变量）、PEP 723 内联依赖 + uv shebang、`@register_parser` 插件架构均符合 spec；`github_trending` / `anthropic_news` 选择器用真实页面 DOM 验证有效

**产出**：14 个信源的正确 Feed URL 对照表（12 个本机实测 200，2 个为官方地址但本机网络不可达）

---

## 遗留待办（截至 2026-12-13）

**P0（不修则流水线不可用 / 丢数据）**
1. `fetch_news.py:322-326` 末尾缩进 + `__name__` 守卫修复
2. `fetch_news.py:80` `mktime` → `calendar.timegm`
3. `sources.yaml` 剩余 4 个首页 URL：Google AI Blog → `https://blog.google/rss/`；HF Daily Papers → `https://huggingface.co/api/daily_papers`；GitHub Trending → `https://github.com/trending/python`；Anthropic News → `https://www.anthropic.com/news`

**P1**
4. `[ERR]` 打印改用 `repr(e)` 或异常类名（TimeoutError 空消息已实际妨碍排障）
5. raw.json 同日重跑改为按哈希合并写入（当前覆盖写会丢失当日已采数据）
6. 网络请求增加轻量指数退避重试（spec §5.1 推荐项，本机实测已证明必要性）
7. `AGENTS_src.md` 中 `python fetch_news.py` → `uv run fetch_news.py`

**备注**
- Hacker News 信源名为 "AI Hot > 100pts" 但实际是未过滤全站 firehose（实测噪音占比 >75%），建议改名或重新考虑过滤策略，避免 DSH 对该源产生错误预期
- TechCrunch 全站 feed 混入大量非 AI 内容，依赖 Agent 阶段语义过滤兜底
- `history.json` 当前含测试期间写入的当日哈希（约 27 条），属正常运行数据，无需清理
