# ADR 0028：订阅模式：用户的 AI 调程序，程序从不调 AI

- 状态：已采纳（2026-11-25 作者定了支持范围，见决定第 6 条；2026-12-15 作者定了 skill 怎么交到用户手里、红线那次怎么记、哪些候选这次做；2026-12-17 计分作业的说法随 ADR 0030 改；2026-12-19 作者定 Claude Code 推荐 Opus 5.5）；「没定的事」另议
- 日期：2026-11-25
- 补充：ADR 0006（LLM）、ADR 0025（OpenAI 兼容服务）；设计 §15 v1.1「手动模式」

## 背景

现在 course-triage 用用户自己的 API key 按量付费。不少学生手里只有聊天订阅（Claude Pro/Max、ChatGPT Plus、Google AI），
作者想让他们"不用 API，而是用自己的订阅"。设计 §15 早就计划过「手动模式」：程序把请求写成文件，用户贴进聊天订阅，把 JSON 存回来当 cassette。
现在三家都有能跑本机命令的官方命令行（Claude Code、Codex、Antigravity CLI），可以让用户的 AI 代替人去粘贴。

限制在条款里（2026-11-25 读的条款原文）：

1. **Anthropic** 不许第三方程序提供 Claude 账号登录，也不许代用户用订阅凭据发请求；但写明"不阻止终端用户用自己的订阅登录未修改的 Claude Code"。
2. **OpenAI** 的文档支持用 ChatGPT 登录跑 Codex 和 `codex exec`；第三方程序要用订阅就得接「Sign in with ChatGPT」，并禁止转用 token。
   ChatGPT 条款有一句"不得程序化提取输出"，没有官方解释。
3. **Google** 明确禁止第三方程序用 Antigravity 的 OAuth，FAQ 说把 `agy` 包进第三方程序在消费者方案下不支持，又说 `agy -p` 本来就用于脚本和 CI；
   条款 §6 有一句很宽的"in connection with products not provided by us"。论坛有人说用了官方 agy 也被停用。

三家共同的禁区是"程序拿用户的订阅去调模型"，没有一家正面讲"官方命令行运行第三方程序"，允许是推出来的。

## 决定

1. **路线 A：用户的 AI 调程序，程序不调 AI。** 用户在自己的终端里开官方命令行，按说明调用 course-triage。
   程序从不读订阅登录信息，也从不拉起 `claude`、`codex`、`agy`、`gemini`（含 `run` 和定时任务）；`tests/test_no_ai_cli_spawn.py` 扫描 `src/` 守住这一条。
2. **两个新命令** `prepare STEP` 和 `ingest STEP`（STEP 是 segment、map、notes）：
   - `prepare` 先回放已有答案，再把还没答的请求导出到 `<data_dir>/subscription/<step>/`：一份 `INSTRUCTIONS.md`，
     每个请求一个文件夹 `<课程-wNlM>-<哈希前 12 位>/`，里面是 `system.md`、`prompt-01.md`…（每份约 8K token 以内，在行间切开，带结束标记）、
     `schema.json`、`request.json`。AI 在同一个文件夹写 `answer.json`。前一步没做完就报错；请求变了要删的文件夹里有还没 ingest 的答案，逐个报出来。
   - `ingest --agent claude-code|codex|antigravity|manual --model M` 逐个检查 `answer.json`：UTF-8 → JSON → 是对象、没套代码块 →
     pydantic schema → 讲次对得上（每份答案抄写自己 prompt 第一行的讲次）→ 这一步已有的规则（分节答案里提到计分作业的节必须标 graded，
     或在 `confirmed_not_graded` 里确认不是）→ 请求哈希。合格的写成 cassette 并写进数据库；不合格的报"哪个文件夹、哪个字段、为什么"，退出码 1，不写 cassette。
   - `--demo DIR` 第一次用时建好 DEMO1000 的工作目录（不放答案键和包里的 cassette），可以分步跑完整条流程；之后沿用 DIR 的语言，传了不一致的 `--language` 就报错。
3. **订阅 cassette 和 API 的分开存、分开算哈希。** 存在 `<cassettes>/subscription/<哈希>.json`（API 的在根目录，兼容服务在 `<cassettes>/<provider>/`）；
   哈希在请求外包一层 `provider: "subscription"` 再算，不含模型名和 effort。cassette 记 `agent`、`agent_model`、`served_model: "<agent>/<model>"`、
   `cost_usd: 0`、`ingested_at`；`llm_call` 记 `provider=subscription`、花费和 token 都是 0。"谁答的"由 `--agent`、`--model` 声明，程序核实不了。
4. **回放要显式开关**：`segment|map|notes|demo --provider subscription` 只读订阅 cassette、不联网；`--mode record`、`--model`、`--effort` 都被拒（退出码 2）。
   `eval.md` 第一行写明每一步是哪一家、哪个模型答的。不加开关时一切照旧。
5. **给 AI 的说明分两层**：每一步的细节由 `prepare` 写进 `INSTRUCTIONS.md`，跟着程序版本走；三家各一份薄的 `SKILL.md` 作入口（各家都推荐用 skill 放多步流程），
   放在 `src/course_triage/integrations/<家>/`，随安装包发布。`course-triage skill claude-code|codex|antigravity` 只打印 skill 和该放的位置，
   由用户自己复制，程序不往家目录写（作者 2026-12-15 定）。`integrations/README.md` 写给用户看。主路径是交互式，用户守在终端前。
   说明要求 AI 只读请求文件夹，不读包里的 cassette、`examples/`、答案键，计分作业只写老师说的、不解题（ADR 0030）；先清掉 API key 变量，否则官方命令行会改走 API 计费。
6. **支持范围**（作者 2026-11-25 定）：
   - **Claude Code：支持，推荐 `claude-opus-5-5`**，`claude-sonnet-5-5` 也支持；别的模型，skill 先停下，用户知情同意才继续（ADR 0025：Haiku 认错过计分作业）。只管订阅模式，API 的默认模型不变（设计 §10）。
   - **Codex：支持，但只限 `gpt-6.2-astra` 或 `gpt-6.2-sol`，推理强度 `high`。** Codex 的 skill 开头先看会话头里的模型和强度，对不上就停下，告诉用户怎么重开。
   - **Antigravity：实验性。** 测过 `gemini-4-hydrogen-high`；skill 开头先告诉用户条款不明、有停号个案，用户同意才继续。
   - 依据是禁读沙盒里的重跑：AI 读不到答案键、包里的 cassette、旧对话和别的试跑；每种配置 DEMO1000 英文跑 1 次，ingest 全部 0 拒绝，第 1、2 层全过。
     Opus 5.5 是 2026-12-19 按 skill 在交互式会话里跑的（事后查会话记录，没读请求文件夹以外的文件）；答案键在 ADR 0030 后改过，总数不同，不和下表直接比：
     级别 16/18、漏标 🔴 0/10、依据 16/18、概念 26/26。

   | | Claude Code sonnet-5-5 | Codex astra high | Codex sol high | Codex sol medium | Antigravity hydrogen high |
   |---|---|---|---|---|---|
   | 级别 | 16/17 | 15/17 | 15/17 | 14/17 | 16/17 |
   | 漏标 🔴 | 0/9 | 0/9 | 1/9 | 1/9（严重 1） | 0/9 |
   | 依据 | 16/17 | 16/17 | 15/17 | 15/17 | 14/17 |
   | 概念 | 21/22 | 20/22 | 21/22 | 21/22 | 22/22 |

## 理由

- **支持范围**：sol medium 把一处 🔴 判成严重漏标，所以 Codex 要限定强度；sol high 也漏了 1 处，但不算严重，作者认为可以接受。Antigravity 依据最低（14/17），条款风险也最大，所以只标实验性。每种配置只跑了 1 次，差 1 项可能是波动。
- **订阅推荐 Opus 5.5**：不按次收费，所以按质量选；漏标 🔴 是 0，同一讲重复跑时地图也比 Sonnet 5.5 稳定。代价是可能更快用完订阅额度（没测过），所以 Sonnet 5.5 仍然支持。
- **为什么是路线 A**：只有它在三家的禁区外面。发请求的是用户自己登录的官方命令行，course-triage 只是一个被调用的本机程序，和"程序代用户用订阅"方向相反。
- **命令名**：`export` 容易和 ADR 0020 的单讲导出混；`add` 已经是"放进 inbox"；`ingest` 有"校验合格才收下"的意思。手动模式（§15）以后可以直接复用这两个命令，`--agent manual` 已经留好。
- **请求拆成纯文本小文件**：JSON 里的字幕是一整行，AI 读不动。三家读文件都有上限：Claude Read 一次约 2.5 万 token，Codex 一条 shell 输出约 1 万 token，agy 首读据说 800 行。
- **JSON 由 `ingest` 把关，不靠命令行的 schema 参数**：`--json-schema`、`--output-schema` 只管最后一条回复，管不到文件，而且只在非交互模式下有。
  pydantic 和每一步已有的规则本来就是 API 路径的关口，ADR 0025 第 3 条同理。讲次和计分节两道只有订阅模式需要：API 一次只答一个请求，串不了讲。
- **哈希不含模型名**：同一个请求换谁来答都是同一份题；外包 `provider` 保证两条路永远读不到对方的 cassette（`test_subscription_and_api_hashes_never_meet`）。
- **`ingest` 当场写数据库**：下一步 `prepare` 不用再回放一次；最终成绩由 `demo --provider subscription` 用新建的数据库重放，只取决于 cassette。
- **文件夹名带讲次**：一眼看出是哪节课，照样能用哈希核对。
- **skill 随安装包、只打印**：用 pip 装的用户找不到仓库里的文件；程序直接写 `~/.claude` 这类目录，等于去改别家工具的配置。

## 考虑过但不采用

- **程序自己调 `claude -p`、`codex exec`、`agy -p`（路线 B）**：就是"第三方程序借订阅调模型"，Google FAQ 明说不支持，论坛有拉起 agy 后被停用的个案。
- **程序读取或转交订阅登录信息、用 Agent SDK 加账号登录**：Anthropic 和 OpenAI 的条款都明文禁止。
- **答案走命令行的 `--json-schema` 输出**：只在 `-p` 下有；headless 页说 `--bare` 以后会成为 `-p` 的默认，bare 模式不读订阅登录、不加载 skill。
- **订阅 cassette 和 API 的混存、共用哈希**：分不出谁答的，也可能让 API 回放读到订阅答案。
- **说明写进 `CLAUDE.md`、`AGENTS.md`、`GEMINI.md`**：课程目录多半不是 git 仓库，Codex 和 agy 找不到；还有大小上限。
- **程序把 skill 装进家目录、只在 README 里写**：理由见上。

## 后果

- 订阅用户每节课要走三步、守在终端前，不能定时运行；定时任务仍然只跑 API 或 `--no-llm`。API 路径不变：`demo` 和 `examples/` 逐字一致，已有 cassette 一个没动。
- 字幕和讲义会经用户的命令行发给那一家，数据去向和用那家的聊天一样。
- **红线命中过一次，已修**（作者 2026-12-15 定）。第一次真跑时 Codex（`gpt-6.2-sol`，没设推理强度）把两讲的分节答案写串了，`ingest` 只查行号范围没发现，
  计分节没标 graded 也只打 ⚠️ 照收，一句计分作业的话进了笔记。之后加了决定第 2 条里讲次和计分节两道检查，禁读重跑五种配置都没再犯。
- skill 放在家目录（`integrations/README.md` 的位置）都能找到（作者 2026-12-14 核对）：Claude Code、Codex 各找到 1 个；agy 也读 Codex 那份所在的 `~/.agents/skills`，但只列出 1 个 `course-triage`，没有重复。

## 没定的事

- **Plus 能不能用 `gpt-6.2-astra`**：作者 2026-12-14 看时 ChatGPT 会员已到期，`/model` 里没有 astra，没能核实。skill 照旧允许 astra 或 sol + `high`；Plus 没有 astra 的话，Plus 用户只剩 sol high。
- **agy 列出的是哪一份**：只核对了"只有 1 个"，没看它展开的是自己那份（开头有实验性提醒）还是 Codex 那份。
- **`GEMINI_API_KEY`、`GOOGLE_API_KEY` 会不会让 agy 改走 API 计费**：没核对，skill 先一律清掉。
- **订阅模式下什么叫"支持"**：这次按禁读重跑结果由作者逐家定（决定第 6 条），还没写成固定门槛；要不要照搬 ADR 0025 第 9 条另议。
- **以后再做**（作者 2026-12-15 定）：
  - 答案被这一步的规则拒掉时，仍会留一行 0 花费的 `llm_call`：`status` 和 `scripts/compare_runs.py` 的调用次数会多算，
    `eval.md` 第一行也会列出答案被拒的那一家；成绩不受影响（由新建的数据库重放）。
  - `ingest` 先把结果写进数据库、再写 cassette：两步之间磁盘写满或被打断，这一讲在库里算做完却没有 cassette，回放不出来，
    下次 `prepare` 还会把它的答案当成"请求变了"删掉。
  - `doctor` 在订阅模式下会叫用户把 key 放进 `.env`，用户的 AI 照做就回到按量计费；建议只新增一个 `--subscription` 开关，不带时输出一字不变。
  - `run_launchctl` 只放行 `bootout` 和 `bootstrap`，在程序这一侧堵住借 launchctl 拉起 AI 的路；现在由 `tests/test_no_ai_cli_spawn.py` 守住"程序不拉起 AI"。
