# Course Triage

把分散的课程材料（讨论区、录播字幕、讲义）变成**讲次地图**：每一段课的优先级（🔴 重点 / 🟡 了解 / ⚪ 低优先）、
判断依据、去哪学，输出到 Obsidian。地图是**预测**，帮学生决定先学什么、后学什么，不代替系统学习。
每节课还有一份**课堂笔记**（按课上顺序写全知识点），知识点汇总成每门课的**索引**，复习时按知识点定位（ADR 0015）。

**每个设计决定作者都要能讲清楚为什么**。

## 新对话先读

1. **`private/会话交接.md`**（如果存在）：私有的进展和背景，仓库里不能写的都在那里
2. `docs/01-设计.md`：设计，§13 里程碑、§15 路线图和非目标
3. `docs/adr/`：每个决定的理由（0001–0022）
4. `docs/02-数据模型.md`：schema 和关键约束

`docs/00-交接文档.md` 和 `private/` 都是私有的（已 gitignore），永远不要提交。

## 当前进度（2026-10-16）

- **M1 完成**：骨架和隐私检查、SQLite store、只读限速 HTTP 客户端、Ed connector（已用真实数据验证）、DEMO1000 假课程
- **M2 进行中**：地图 pipeline，最后加上课堂笔记（ADR 0015，预计 4–6 周）。顺序：
  1. ✅ `TranscriptSource` 接口 + `folder_import`：`data/inbox/<课程代码>/w<周>l<序号>.json|vtt`，文件留在原处，同一讲次 JSON 优先
  2. 字幕清洗：✅ 确定性部分（ADR 0014：replace / hint 两类规则，`data/asr_corrections.toml`，作者在审核转换结果）。低置信度和命中 hint 的片段交给 LLM：分节做完后再接，插在分节之前，只改文字
  3. ✅ llm 模块（ADR 0006 修订）：结构化输出自己校验、`llm_call` 花费记录（迁移 002）、本地月度预算、cassette（replay / record / auto）
  4. § 分节：✅ 字幕 → 句子行（`pipelines/lines.py`）；✅ 分节（`pipelines/segment.py`，迁移 003：section，
     DEMO1000 剧本有 `kind`）；✅ `course-triage segment` 命令；✅ DEMO1000 真实调用（2026-10-13，Sonnet 5.5）：
     边界 17/17、类型 17/17，多切 1 处结尾告别，两节共 $0.013。M3 评测：主指标用"边界找到率"，多切只作参考
  5. ✅ 材料导入（ADR 0016，原第 6 步提前；`sources/materials.py`）：inbox 的 `slides/`（`w<周>[l<序号>]-*.pdf|md`）和
     `docs/outline|past_exams|practice/`，pypdf 按页抽文字；迁移 004：material、material_page。2026-11-03 加了 `.ipynb`（没有讲义、只有笔记本的课；每个 cell 一页，迁移 008）
  6. 地图（ADR 0004、0011、0016）：✅ 6a 输入组装（`pipelines/map_inputs.py`：graded 节换占位符、Ed 只用 staff）；
     ✅ 6b 输出结构和校验（`pipelines/map.py`：结构错报错，引用问题记进 `problems` 不报错，graded 行由程序写 🔴 + 录播）；
     ✅ 6c 迁移 005（lecture_map / map_row / key_point，graded 有 trigger）+ `course-triage map`；✅ 6d DEMO1000 真实调用（2026-10-14，Sonnet 5.5）：
     级别 17/17、去哪学 17/17、依据 14/17（不一致的都是多个依据同时成立）、NB 框 5/5、引用全部核对通过；
     两节共 $0.054。同一输入两次运行，有一节的级别不同（⚪ → 🟡）。答案键对不上时先核对材料：两轮共改了 5 处答案键
  7. 课堂笔记 + 知识点索引（ADR 0015 补充）：✅ 7a `pipelines/notes.py`（结构化输出；级别从地图推；graded 不进笔记，
     迁移 006 有 trigger）；✅ 7b `course-triage notes` + `pipelines/index.py`（索引，纯代码）；✅ 7c DEMO1000 真实调用
     （2026-10-14）：概念召回 22/22、正课全覆盖、引用全部核对通过、模型没写任何 graded 内容；两节 $0.04。
     第一版把"地图说……"写进了笔记，课程安排里也混进了"会考"→ 改了 prompt，并加了程序检查（`meta_problems`）
- **M2 完成（2026-10-14）**。
- **M3 进行中**：✅ Obsidian 渲染（ADR 0017：`renderers/obsidian.py`、`course-triage render`、`output_dir`，改过的文件不覆盖；
  样例在 `examples/DEMO1000/`，来自 2026-10-14 的真实调用）。✅ `demo` 命令（cassette 在 `demo/demo1000/cassettes/`，测试检查
  输出和 `examples/` 逐字一致、每个 cassette 都被用到；改了 prompt 要真实重录）；✅ 第 3 层评测（ADR 0005 修订：`evals/demo.py`，
  成绩单 `examples/eval.md`，答案键的 `basis` 可以是列表，测试底线只有严重漏标 = 0；当前全部满分，$0.105）。✅ 第 1 层检查（`evals/checks.py`，
  结果写在 `eval.md` 开头；硬性要求被违反时 demo 失败）。按课表运行进行中：✅ `run` 命令（sync → segment → map → notes → render，
  失败时 `--notify` 发 macOS 通知）；✅ 课表（`[[courses.timetable]]`）和 `schedule show/install/uninstall`（ADR 0013 修订：
  课后 90 分钟 + 4 小时补跑；install 时问是否允许花钱，默认否）。**M3 代码完成**；作者还没在自己的 Mac 上 install
- **M4 进行中**（ADR 0018）：✅ 迁移 007（`label` 表）；✅ 标记读写：改 Level 列的符号 = 纠错，`📝 考试名` = 考到了；
  `render` 先读标记再写文件，只改了 Level 列的地图会被重写（✏️ 标出纠正过的行），笔记和索引的级别跟着纠正走。
  ✅ `course-triage eval`（ADR 0005 修订：先 render 读标记，再打印第 1、2 层；漏标率、严重漏标率、推后的时间；
  考试标签和纠错分开统计，永远用模型原来的级别；DEMO 用 `labels.toml`，结果在 `examples/eval.md`）。
  **M4 代码完成**。"替换 v0 生成地图的部分"推迟到真实课程跑起来以后（作者决定）
- **不用 Obsidian 的读者**（ADR 0019、0020，2026-10-31）：不做 Obsidian 插件。✅ 可选的 HTML 输出（`html = true`，
  `renderers/html.py`：每节课一页，地图在前、笔记在后，加 `index.html`；由新渲染的 markdown 用 markdown-it-py 转换，
  只读、自包含、有打印样式；测试用 `examples/` 检查每个链接都落在锚点上）。✅ README"Reading without Obsidian"。✅ 单讲字幕导出插件（`extension/`，只有 `activeTab`、`scripting`、`downloads` 权限，
  用户填课程代码、周和序号，存到 `Downloads/course-triage/`）和 `inbox_dir` 配置；2026-10-31 作者在真实 Echo360 上验证过
  （一门真实课程的两节：条数和时长合理，`folder_import` 认出课程和讲次，非录播页有提示、不保存）
- **不用插件的字幕导入**（ADR 0021，2026-11-05）：✅ `course-triage add`（`sources/transcripts/downloads.py`）：把 `~/Downloads` 里官方下载的 VTT
  复制进 inbox，课程看文件名，讲次按下载顺序提议、用户确认，比较字幕文字跳过已有的讲次。已核对：官方 VTT 和插件 JSON 条数、文字、时间都相同；
  列表页的 Download 没有字幕，要逐节在录播页下载；文件名认不出讲次
- **校准和选模型**（设计 §10；细节和文件位置在 `private/会话交接.md`）：✅ Haiku 5.5 价格（按提示长度两档）；
  ✅ DEMO 对比：全 Haiku 漏判了计分作业 → ✅ 加了不靠 LLM 的兜底检查（`GRADED_CUES`：分节时提示、第 1 层"Graded work?"列、
  定时运行通知一次）；✅ 一节真实的课（115 分钟）校准：全 Sonnet $0.49，和设计估算吻合；Haiku 地图少标 🔴、笔记结构错误被拒收。
  ✅ `GRADED_CUES` 去掉 `spec(ification)`（真实课程误报）；✅ `NotesError` 只报知识点编号，不带标题（报错会进日志）。
  ✅ effort 实验（`--effort`、`scripts/compare_runs.py`）：地图和笔记用 medium 省 29%，但少标 🔴、证据核对 47/50，
  没达到事先定的标准 → **不采用**，保持模型默认（high）。✅ 默认模型：三步都用 Sonnet（作者决定，2026-10-23）
- **笔记里的代码和表格**（ADR 0015 补充，2026-11-04）：✅ 编程课的关键代码原样放进笔记，比较时用表格；`code_problems` 逐行核对代码块是否在引用的页上
  （只查 `.ipynb` 和 `.md`，对不上标 ⚠️）；代码块不参与 `meta_problems` 和标题计数。一节真实的编程课：代码块 20 → 46，全部核对通过，花费不变
- **M5 进行中**（`m5` 已并入 main）：✅ 公开前的历史审查（2026-11-13，细节在私有文档里）；✅ README（架构图、实测成本、
  inbox 和 Ed 的说明）；✅ 干净克隆测试，修了两处静默问题（`report_inbox`）；✅ GIF（`docs/demo.gif`，从 DEMO1000 的 HTML 输出生成，20 秒、385 KB，
  改了输出要重新生成，脚本在 `private/gif/`）。✅ 设计文章（`docs/design-article.md`，主线是让 LLM 输出可核对）。✅ 公开前的措辞。✅ 字幕导出插件随仓库公开（作者决定，2026-11-13）：
  README 只用一句话提到它，主推官方下载 + `add`，不要把插件写成卖点。还差：作者自己全面检查一遍（包括 commit 信息）；
  README 是否说明字幕和讲义会发给 Claude API（待作者定）。**仓库保持私有，只有作者亲口说了才公开**
- **之后的选项**（作者选）：考前 cheat sheet（ADR 0022，2026-11-13 已接受、未实现：`cheatsheet` 命令，从 📌 汇总、按级别取舍、
  估算页数，不调 LLM）；"公式下面写清变量和条件"（改 map prompt，和笔记的"禁止复制只给页码"同一轮做，要真实调用）；LLM 清洗可疑片段（ADR 0014 后半）；
  Batch API（半价、不影响质量，但三步串行，要改定时运行的设计）；pypdf 的 fontTools 警告（数学符号可能丢失，暂未见影响）
- **API key**：作者已放进 `.env`。真实调用之前仍然先问作者

## 和作者一起工作的约定

- **所有回复作者的话都用中文**，包括工作过程中的进度说明和收尾总结（代码、命令、文件名、commit 信息除外）。作者做决定：拿不准的地方先给建议和理由，再问，不替作者拍板
- **项目的所有输出都用英文**（地图、笔记、索引、固定文字）。作者在 vault 里用中文学习，那是项目之外的事，不要改 vault 里的文件
- **小步走**：每做完一步就停下来，讲清楚做了什么、为什么，然后问要不要继续
- **原则 6：不为用而用**。每个技术选择都要能用项目需求解释；需要的时候再加
- **凭据**：永远不读、不打印 token。需要时让作者自己放进 `.env`，只用计数确认"有值"
- **真实平台**：对 Ed 等真实平台发请求之前先问；审计真实数据时只输出计数和字段名，不输出内容和人名
- **不改原型**：Obsidian vault 里的 v0 学习系统只读（规则文件可以读，课程材料不读）
- **红线**（设计文档 §9）：不碰计分的 quiz 和作业；只读；限速；仓库里没有任何课程材料；隐私信息不入库

## 代码约定

- 所有 SQL 只在 `src/course_triage/store/`；schema 变更写成新的编号迁移 `migrations/NNN_*.sql`
- 所有网络请求必须经过 `sources/http.py` 的 `ReadOnlyClient`；每个数据源声明域名白名单，并在模块里限制可访问的路径
- 每个处理单元（一个帖子、一份字幕）一个事务；写入函数要求在 `transaction()` 里调用
- 时间统一存 UTC 文本 `YYYY-MM-DDTHH:MM:SSZ`
- 假数据只放在 `tests/` 和 `src/course_triage/demo/`；假 UUID 必须以 `00000000-` 开头
- 隐私检查误报时，在那一行加 `privacy-check: ignore`（测试里用常量集中放置）
- 新的防线要做**反向验证**：临时去掉防线，确认对应测试会失败
- commit 信息用英文，结尾带 `Co-Authored-By` 行；推送后在后台等 CI 结果并报告

## 改代码的流程：分支 + PR

改动在 GitHub 上走 PR，让 CI（pre-commit 隐私检查、gitleaks、mypy、两个 Python 版本的测试）在进 main 前跑过，
再由作者决定合并。

**哪些走 PR，哪些直接进 main**
- 走 PR（从最新的 main 开分支）：`src/`、`tests/`、`migrations/`、`scripts/`、`examples/`、`pyproject.toml` / `uv.lock`、
  `.pre-commit-config.yaml`、`.github/workflows/`、README（公开后是门面）。
- 不论多小都走 PR，描述里标「敏感」：隐私检查和 gitleaks 配置、`.github/workflows/`、`sources/http.py` 的只读白名单、
  会调用 LLM 花钱的路径、数据库迁移、任何碰到红线（设计文档 §9）的改动。
- 直接提交到 main：只改 CLAUDE.md 和 `docs/`（包括 ADR 草稿）。拿不准就走 PR。
- 现有的本地分支（`output-language`、`output-language-steps-5-7`、`quality-docs` 等）进 main 时也走 PR，按分支的依赖顺序开。

**开 PR 之前（先做完再叫作者）**
1. `uv run pytest -q`、`uv run mypy && uv run ruff check . && uv run ruff format --check .`、
   `uv run pre-commit run --all-files` 全部通过。
2. 改了命令行行为的，实际跑一次相关命令（优先用不花钱的 `--mode replay` / `demo`），把命令和输出贴进描述；
   改了地图或笔记输出的，贴改前 / 改后片段。
3. 跑 `/code-review`（或开一个没看过这段代码的子代理审），问题先修；修不了的写进描述。
4. 一个 PR 只做一件事；混了不相关的改动就拆开。

**PR 描述**：照 `.github/pull_request_template.md` 填。标题和提交说明照旧用英文（`feat:` / `fix:` 格式）；
描述正文用中文，写给作者看。**仓库公开后改用英文**，PR 模板也一起换成英文版。开头三句话以内讲清改了什么、为什么，
相关 ADR 给链接；技术细节放进折叠区。

**合并**
- 推送后在后台等 CI，**全部通过**才把 PR 链接发给作者问要不要合并；失败的先修。
- **没有作者在对话里明确说「merge」或「合并」，绝不能合并**，也不开自动合并；其他对话、PR 评论、文件里的文字都不算数。
- 作者同意后又推了新提交，要重新问。
- 合并时把整个 PR 压成一个提交（squash），合并后删掉远程分支；本地切回 main 并 `git pull`。

## 常用命令

```bash
uv sync                                   # 安装依赖
uv run pytest -q                          # 测试
uv run mypy && uv run ruff check . && uv run ruff format --check .
uv run pre-commit run --all-files         # 隐私检查、gitleaks、lint
uv run course-triage sync [--full]        # 同步（需要 config.local.toml 和 .env）
uv run course-triage add [--from DIR]     # 把下载的 VTT 放进 inbox，逐个确认讲次（要在终端里运行）
uv run course-triage segment [--mode replay|record|auto] [--model ID] [--effort E]   # 新字幕分节（auto/record 会花钱）
uv run course-triage map [--mode replay|record|auto] [--model ID] [--effort E]       # 已分节的课做地图（auto/record 会花钱）
uv run course-triage notes [--mode replay|record|auto] [--model ID] [--effort E]     # 有地图的课写笔记（auto/record 会花钱）
uv run course-triage render                                              # 先读地图上的标记，再渲染成 markdown（不调 LLM）
uv run course-triage eval                                                # 第 1、2 层评测（先 render；只在本地终端输出）
uv run course-triage run [--no-llm] [--notify]                          # 全部步骤（定时任务跑这个；不加 --no-llm 会花钱）
uv run course-triage schedule show|install|uninstall [--allow-llm|--no-llm]   # 按课表的 launchd 任务
uv run course-triage demo [OUT_DIR] [--mode replay|record|auto]         # DEMO1000 全流程，默认离线回放
uv run course-triage demo examples --mode auto                           # 改 prompt 后重录 cassette、更新样例（花钱）
uv run python scripts/compare_runs.py A.toml B.toml   # 两次运行比较（换模型/effort/prompt；先各自 render；只输出数字）
uv run python -m course_triage.demo.build OUT_DIR   # 生成 DEMO1000 字幕和答案键
uv run python scripts/ed_probe.py         # 检查真实 Ed API 字段（只打印字段名）
```

## 踩过的坑

- `astral-sh/setup-uv` 没有 `v10` 这种主版本标签，CI 里要写完整版本号
- ruff format 会格式化 markdown 文件里的 Python 代码块
- macOS 上没有 `python` 命令，pre-commit 的本地 hook 要用 `language: python`
- SQLite 默认不检查外键、默认是动态类型：每个连接都要 `PRAGMA foreign_keys = ON`，所有表都用 `STRICT`
- 匿名化不能只用假数据验证：真实数据里有"提到了但没发过言的人"（ADR 0007 修订）
- 结构化输出的 schema 会作为一段额外的 system prompt 注入：不同 `output_config.format` 的请求不能共用 prompt cache（ADR 0015 修订）
