# AI Infra Digest ⚡

面向 AI Infra / K8s / SysML 专家工程师的每日情报 Agent。每天北京时间 **06:00** 由 GitHub Actions 自动触发，抓取 GitHub、arXiv 与各大厂商官方技术博客的最新动态，用 LLM 做**两阶段过滤与提炼**，生成硬核技术简报邮件，并把当天精选内容全文按日期归档到本地 `artifacts/` 形成长期知识库。除当日新内容外，还会从 `data/catalog/` 的经典旧文中由 LLM 结合当日简报选出 2 篇「考古回顾」推荐。

## 工作流

```
抓取(GitHub/arXiv/RSS) → 去重(history.json) → Jina 全文提取(带降级)
  → LLM 相关性初筛(1-10, 丢<7) → LLM 结构化提炼
  → 考古选文(catalog 采样 → LLM 选旧文 → Jina 提取)
  → 本地归档(digest.md / raw_data.json / blogs / papers)
  → Resend 邮件推送 → 提交去重历史 / 更新 catalog
```

- **全程异步**（`httpx.AsyncClient`）；阻塞库 `feedparser` / `PyGithub` 通过 `asyncio.to_thread` 调用。
- **错误隔离**：单个源或单条内容失败只记录日志、不影响整体；Jina 失败自动降级到 RSS/arXiv 原生摘要；考古板块任何失败只降级跳过，不影响主流程。
- **归档即定稿、可重入**：当日归档（`artifacts/<today>/raw_data.json`）存在且可完整加载时，重跑只会从归档重建邮件补发（不抓取、不调 Jina/LLM），邮件失败后重试即可自动补发；写入中途崩溃留下的半成品归档会被识别为未定稿，自动落回完整流程重建；改了代码逻辑要真重跑用 `--force`，跨日补发用 `python main.py resend --date`（见 `docs/plan-0801-email-resend.md`）。

## 运行时数据

项目不依赖数据库，所有状态与产出都是仓库内的文件，随 Git 一起提交（唯一例外是本地预览用的 `artifacts/_email_preview.html`）。

### 每日归档 `artifacts/YYYY-MM-DD/`（长期知识库）

每次成功运行为当天生成一个归档目录，只包含**通过 LLM 初筛（≥7 分）并进入邮件**的条目，不是全量抓取：

| 文件 / 目录 | 保存什么 | 用途 |
| --- | --- | --- |
| `digest.md` | 当日简报全文，按板块（开源项目 / 论文 / 博客 / 考古）分组，含 score、关键创新、Infra 影响 | **人类可读**：当天选了什么、为什么 |
| `raw_data.json` | 当日全量结构化数据：每条含 `item`（原文信息 + `full_content` 全文）、`relevance_score`、`analysis`（LLM 提炼）、`section` | **机器可读**：当日内容的「定稿单源」，邮件补发（`resend`）和 RAG 语料都从这里读 |
| `blogs/*.md` | 精选博客 / 项目条目单篇全文存档（标题、来源、链接、内容类型、全文） | 单篇全文留存，便于检索与追溯 |
| `papers/*.md` | 精选 arXiv 论文存档（标题 / 作者 / arXiv 链接 / 摘要 + LLM 分析） | 论文纯文本留存（不下载 PDF） |

- 文件名由「来源名 + 内容 hash」构成，内容不变则文件名稳定，避免重复归档。
- 归档大小约 2MB/天，均为文本，可直接入库做 RAG。

### 状态与元数据 `data/`（跨日状态）

| 文件 / 目录 | 保存什么 | 用途 |
| --- | --- | --- |
| `history.json` | 去重历史 `{"seen": [...]}`，每条含 `url` / `title` / `status` / `seen_at` | 防止重复推送：`pushed`（已推送）永久过滤；`rejected`（LLM 打分过低）14 天内不重试、过期允许改判；上限 2000 条自动裁剪 |
| `catalog/*.json` | 「考古回顾」文章池：每个订阅一个文件，记录该源全部文章元数据（`url` / `title` / 摘要 / `published_at` / `added_at` / `recommended_at`），**只存元数据不存正文** | 低频大牛博客的全量文章索引：考古板块从这里随机采样候选（排除 14 天内已推荐的）；由 `backfill-catalog` 一次性补全 + 每日抓取被动积累 |

### 配置与模板（非运行时数据，改动即生效）

| 文件 | 用途 |
| --- | --- |
| `config/sources.yaml` | 抓取源：arXiv 分类/关键词、GitHub topics/repos、RSS 列表（`catalog: true` 标记考古源）+ 考古 / LLM 配置 |
| `config/prompts.yaml` | 各阶段提示词（初筛打分 `score_system`、提炼 `extract_system`、考古选文 `archaeology_system`） |
| `templates/email_template.html.j2` | GitHub 风格浅色主题 HTML 邮件模板（`scripts/test_email.py` 可渲染预览） |

## 本地运行

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # 填入真实密钥
python main.py            # 等价于 python main.py run
```

无密钥时 LLM / 邮件阶段会被跳过或降级，可用于验证抓取 + Jina + 归档路径。

子命令：

- `run`：跑完整流水线（默认；当日归档已存在时自动只补发邮件）
- `resend [--date YYYY-MM-DD]`：从归档重建邮件补发，不抓取、不调 Jina/LLM
- `backfill-catalog [--gc]`：一次性补全考古目录（Substack 系 feed 仅暴露最近 ~20 篇，补全深度受限；`--gc` 清理已退订源）
- `test-email` / `test-llm`：用示例内容单独验证邮件渲染发送 / LLM 打分提炼

## 配置

- **抓取源**：`config/sources.yaml`（arXiv 分类/关键词、GitHub topics/repos、RSS 列表、并发上限；`catalog: true` 的 RSS 源进入考古文章池）。
- **考古回顾**：`config/sources.yaml` 的 `archaeology` 段（`enabled`、`daily_count` 每天推荐条数、`sample_size` 采样候选数、`repeat_cooldown_days` 同篇 2 周内不重复推送）。
- **提示词**：`config/prompts.yaml`（`score_system` 初筛、`extract_system` 提炼、`archaeology_system` 选文）。
- **LLM provider**：环境变量 `LLM_PROVIDER` ∈ `deepseek`(默认) / `openai` / `claude`；对应 `LLM_API_KEY` / `LLM_MODEL` / `LLM_BASE_URL`，Claude 用 `ANTHROPIC_API_KEY`。
  - DeepSeek：`json_object` 模式 + prompt 内嵌 schema。
  - OpenAI：`json_schema` strict 模式。
  - Claude：强制 tool-use（不传 temperature/budget_tokens）。默认模型 `claude-opus-4-8`。

## GitHub Actions 部署

在仓库 Settings 配置：

- **Secrets**：`LLM_API_KEY`、`RESEND_API_KEY`、`JINA_API_KEY`(可选)、`ANTHROPIC_API_KEY`/`OPENAI_API_KEY`(按 provider)、`GH_PAT`(可选，用于跨仓库更高速率；否则用内置 `github.token`)。
- **Variables**：`LLM_PROVIDER`、`LLM_MODEL`、`LLM_BASE_URL`、`EMAIL_FROM`、`EMAIL_TO`。

工作流每天北京时间 06:00（UTC 22:00）触发，也可在 Actions 页面手动 `workflow_dispatch`。`python main.py` 失败自动重试最多 3 次（间隔 60s）：若上次已生成当日归档（如仅邮件失败），重跑自动走"只补发邮件"快捷路径，不重复抓取/调 Jina/LLM。运行结束自动把 `artifacts/`、`data/history.json` 与 `data/catalog/` 提交回仓库（`permissions: contents: write`；空日不产生提交；重试耗尽失败时已生成的归档也会提交，便于事后 `resend` 补发）。

> `docs/prototype_test.py` 为早期原型（RSS + Jina 单文件验证），保留作参考，不参与主流程。
