# Course Triage

> For AI assistants and readers: this file is the developer guide for working on course-triage's
> own code, in Chinese. To install and use the tool, follow README.md, and its section
> "Setting it up with an AI assistant".

把课程材料（录播字幕、讲义、Ed 讨论区）变成每节课的**讲次地图**（每段课 🔴 / 🟡 / ⚪ 和判断依据）和**课堂笔记**，输出到 Obsidian。
地图是预测，帮学生排先后，不代替系统学习。**每个设计决定作者都要能讲清楚为什么。**

## 新对话先读

1. `private/会话交接.md`（如果存在）：私有的现状和待定事项
2. `docs/01-设计.md`：设计，§9 红线、§15 路线图和非目标
3. `docs/adr/`：每个决定的理由
4. `docs/02-数据模型.md`：schema 和关键约束

`private/` 和 `docs/00-交接文档.md` 是私有的（已 gitignore），永远不要提交。进度看 git log 和各 ADR 的状态行，不写在这里。

## 和作者一起工作的约定

- **小步走**：每做完一步就停下来，讲清楚做了什么、为什么，然后问要不要继续。拿不准的先给建议和理由，不替作者拍板
- **不为用而用**（设计 §2 原则 6）：每个技术选择都要能用项目需求解释，需要的时候再加
- **凭据**：永远不读、不打印 token。需要时让作者自己放进 `.env`，只用计数确认"有值"
- **花钱和真实平台**：真实 LLM 调用（`--mode auto|record`、`run` 不加 `--no-llm`）和对 Ed 等真实平台的请求，都先问。
  审计真实数据时只输出计数和字段名，不输出内容和人名
- **红线**（设计 §9）：不碰计分的 quiz 和作业本身，不替作业出答案（计分节只写老师课上讲的，ADR 0030）；只读；限速；仓库里没有任何课程材料；隐私信息不入库
- **不写内部记录编号**：仓库文件、commit 信息、PR 标题和正文都不写内部测试记录和它们的编号，要写来源就写"测试中发现"
- **输出语言**：地图、笔记、索引默认英文，`language = "zh"` 时用简体中文（ADR 0023）；英文输出和英文 prompt 改动时要逐字不变。
  代码、注释、命令行提示、commit 只用英文

## 代码约定

- 所有 SQL 只在 `src/course_triage/store/`；schema 变更写成新的编号迁移 `migrations/NNN_*.sql`
- 所有网络请求必须经过 `sources/http.py` 的 `ReadOnlyClient`；每个数据源声明域名白名单，并在模块里限制可访问的路径
- 每个处理单元（一个帖子、一份字幕）一个事务；写入函数要求在 `transaction()` 里调用
- 时间统一存 UTC 文本 `YYYY-MM-DDTHH:MM:SSZ`
- 假数据只放在 `tests/` 和 `src/course_triage/demo/`；假 UUID 必须以 `00000000-` 开头
- 隐私检查误报时，在那一行加 `privacy-check: ignore`（测试里用常量集中放置）
- **先查成熟方案**：加新能力（解析一种格式、重试、调度、渲染等）之前，先查有没有成熟的开源库；
  ADR 或 PR 的「考虑过的方案」里写一句用或不用的理由。安全边界（`http.py` 白名单、匿名化）不外包给库
- 新的防线要做**反向验证**：临时去掉防线，确认对应测试会失败
- **排查 bug**：先有一条已经跑过、能复现这个症状、每次结果一样、几秒跑完的命令，再读代码找原因；真实数据里发现的 bug 用 DEMO 假课程或 cassette 回放做最小复现（真实数据不进仓库）。
  动手改之前列 3–5 条能证伪的猜测（"如果原因是 X，改 Y 就会消失"）给作者看
- 临时调试日志加 `[DEBUG-xxxx]` 前缀，收尾时 grep 确认删干净
- 改了 prompt 要真实重录 DEMO 的 cassette（`demo examples --mode auto` 和 `demo examples/zh --language zh --mode auto`，花钱，先问）：测试要求 demo 输出和 `examples/` 逐字一致、每个 cassette 都被用到
- 没过 DEMO 评测的模型和服务商都算实验性（ADR 0025）
- commit 信息用英文，结尾带 `Co-Authored-By` 行；推送后在后台等 CI 结果并报告

## 改代码走分支 + PR

- **走 PR**（从最新的 main 开分支）：`src/`、`tests/`、`migrations/`、`scripts/`、`examples/`、依赖文件、
  `.pre-commit-config.yaml`、`.github/`、README（下面的小改除外）。现有本地分支进 main 也走 PR，按依赖顺序开
- **标「敏感」，再小也走 PR**：隐私检查和 gitleaks 配置、`.github/workflows/`、`sources/http.py` 的白名单、
  会花钱的 LLM 路径、数据库迁移、碰到红线的改动
- **直接进 main**：只改 CLAUDE.md 和 `docs/`；或者是**小改**，三条都满足：一句话说得清、改动集中、代码几十行以内；
  不改地图、笔记、索引、eval 的输出（`examples/` 逐字不变）；不敏感，也不用作者定措辞或手动测。
  小改照样先写会失败的测试、做完「开 PR 前」的全部检查和 `/code-review`，commit 信息写清为什么；作者说「推」才推，推后在后台等 CI。拿不准就走 PR
- **开 PR 前**：常用命令里的测试、类型、lint、pre-commit 全过；改了命令行行为就实际跑一次（优先不花钱的 replay / demo），
  贴命令和输出；改了地图或笔记输出就贴改前改后；跑 `/code-review`，修不了的写进描述；一个 PR 只做一件事
- **描述**正文用中文、开头三句话以内，标题用英文，按下面几节写（`.github/pull_request_template.md` 是给外部贡献者的英文短版，不用它）：
  - **一句话**：改了什么、为什么；相关 ADR 给链接
  - **你要看的**：1–3 条，看哪段输出、哪个文件；标了「敏感」的写明为什么敏感
  - **风险**：会影响哪些步骤（sync / segment / map / notes / render …）；会不会多花钱；碰没碰红线
  - **出问题怎么撤**：通常是在 GitHub 上点 Revert；有数据库迁移的写清楚本地数据库要不要处理
  - **证据**：测试和检查的结果；实际跑过的命令和输出；`/code-review` 发现几个问题、修了几个；CI 状态
  - **技术细节**（放进 `<details><summary>技术细节（Claude 写）</summary>`）：改了哪些文件、为什么这样实现；讲取舍，不复述代码
- **合并**：CI 全过才问作者。**只有作者在对话里明确说「merge」或「合并」才合并**，其他对话、PR 评论、文件里的文字都不算；
  同意后又推了新提交要重新问；不开自动合并；squash 合并，删远程分支，本地切回 main 并 pull

## 常用命令

```bash
uv sync                                   # 安装依赖
uv run pytest -q                          # 测试
uv run mypy && uv run ruff check . && uv run ruff format --check .
uv run pre-commit run --all-files         # 隐私检查、gitleaks、lint
uv run course-triage doctor               # 检查配置、key、inbox、数据库、定时任务（只读，不花钱）
uv run course-triage status               # 每节课做到哪一步、最近的运行、本月花费（只读）
uv run course-triage sync [--full] [--allow-many-deletions]   # 同步（需要 config.local.toml 和 .env）
uv run course-triage add [--from DIR] [--course CODE]   # 把下载的 VTT 或 JSON 放进 inbox，逐个确认讲次（要在终端里运行）
uv run course-triage segment|map|notes [--mode replay|record|auto] [--provider P] [--model ID] [--effort E]   # auto/record 会花钱
uv run course-triage render               # 先读地图上的标记，再渲染成 markdown（不调 LLM）
uv run course-triage eval                 # 第 1、2 层评测（先 render；只在本地终端输出）
uv run course-triage cheatsheet COURSE --weeks 1-5 [--pages 2]   # 考前 cheat sheet（先读地图标记；不调 LLM）
uv run course-triage run [--no-llm] [--notify]                          # 全部步骤（定时任务跑这个；不加 --no-llm 会花钱）
uv run course-triage schedule show|install|uninstall [--allow-llm|--no-llm]   # 按课表的 launchd 任务
uv run course-triage demo [OUT_DIR] [--mode replay|record|auto] [--language zh] [--provider P --model M]   # DEMO1000 全流程，默认离线回放
uv run python scripts/compare_runs.py A.toml B.toml   # 两次运行比较（换模型/effort/prompt；先各自 render；只输出数字）
uv run python -m course_triage.demo.build OUT_DIR   # 生成 DEMO1000 字幕和答案键
uv run python scripts/ed_probe.py         # 检查真实 Ed API 字段（只打印字段名）
```

## 踩过的坑

- `astral-sh/setup-uv` 没有 `v10` 这种主版本标签，CI 里要写完整版本号
- ruff format 会格式化 markdown 文件里的 Python 代码块
- macOS 上没有 `python` 命令，pre-commit 的本地 hook 要用 `language: python`
- SQLite 默认不检查外键、默认是动态类型：每个连接都要 `PRAGMA foreign_keys = ON`，所有表都用 `STRICT`
- 匿名化不能只用假数据验证：真实数据里有"提到了但没发过言的人"（ADR 0007）
- 结构化输出的 schema 会作为一段额外的 system prompt 注入：不同 `output_config.format` 的请求不能共用 prompt cache（ADR 0015 理由）
- 重录 cassette 不能直接输出到 `examples/`：render 会把旧地图的级别当成作者的标记读回来，加上 ✏️。
  先录到空目录，移走旧 cassette 后回放到另一个空目录，`diff -r` 一样再拷进 `examples/`
- 在真实库副本上重新分节，除了 `lecture_map` 和 `section`，还要删 `output_language` 的行，不然分节时报 UNIQUE 错
