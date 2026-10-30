# ADR 0019：不做 Obsidian 插件；不用 Obsidian 的读者用 README 说明和可选的 HTML 输出

- 状态：已接受
- 日期：2026-10-30

## 背景

输出一直写成"给 Obsidian"，但大多数学生不用 Obsidian。常见的是 OneNote（UNSW 学生有免费的 Office 365）、
Notion、iPad 上的 GoodNotes 和 Notability（在 PDF 讲义上手写）、Word，以及纸笔。Obsidian 是小众工具。
这一点没有可靠的大样本调查，测评文章和厂商博客说法一致，可以当作方向性的判断。

关于学生怎么看录播，有研究支持：

- 85% 的学生会倍速看录播（Murphy 等，2022）。
- 只看特定片段的学生，成绩高于看完整节课的学生；成绩最差的是反复看完整节课的人（Owston 2011，
  引自 Nordmann 等 2022 的综述，综述建议"先找出薄弱点，只看相关片段"）。
- 有了录播，学生上课记笔记变少：只有录播的课里 49% 的人记笔记，现场课是 96%（Morehead 2019，同一篇综述引用）。

地图上的"§ + 时间点"正是"找到特定片段"的工具，课堂笔记按顺序写全，补的就是"有录播所以没记"的那部分。
所以输出的**内容**不用改，要解决的是**不用 Obsidian 的人怎么读到它**。

另外，现在的输出其实不依赖 Obsidian：它是 GitHub 风格的 markdown，没有 wikilink，`> [!NOTE]` 在别的编辑器里
就是普通的引用块。改 Level 列符号的纠错（ADR 0018）在任何文本编辑器里都能做。

## 决定

1. **不做 Obsidian 插件。** 等真实用户反映"手改表格里的符号太麻烦"时再考虑。
2. **README 写一段"不用 Obsidian 怎么读"**：用 Typora、VS Code 等 markdown 编辑器直接打开（纠错照常可用）；
   导入 Notion（打成 ZIP 能保留文件夹，但锚点链接不会导入）；打开 HTML，或者打印成 PDF。
3. **可选的 HTML 输出**：
   - **开关**：配置项 `html = true`，默认 `false`。打开后，`render` 和定时运行（`run`）都会同时生成 HTML。
   - **位置**：`<output_dir>/<课程代码>/html/`，和 markdown 分开放，Obsidian 用户的 vault 里不会混进 HTML。
   - **划分**：每节课一个文件（`w1l1.html`），前半是地图、后半是笔记；每门课一个 `index.html`。
     一节课正好打印成一份 PDF，可以放进 GoodNotes 或 Notability 批注。
   - **生成方式**：先照常渲染出 markdown 文本，再用 markdown-it-py 转成 HTML。锚点用和 markdown 相同的
     `github_slug`；链接改写成页内锚点（地图 → 同一页的笔记）或 `.html` 文件（→ 索引、别的课）。
     用的是**新渲染出的文本**（库里的数据，级别已按纠错改过），不是磁盘上用户改过的 markdown 文件。
   - **只读**：HTML 每次整份重写，不做哈希保护。纠错和 📝 标签只能在 markdown 里做。
   - **自包含**：CSS 写在文件里，不用 JavaScript，不引用任何外部资源（离线能打开，也不会向外发请求）。
     有打印样式：表格不被截断，笔记从新的一页开始。
4. **不直接写入 OneNote、Notion 或 Word**，也不生成 docx。

## 理由

- **插件**：要用 TypeScript 再维护一套代码，还要通过 Obsidian 的审核，只服务本来就是少数的 Obsidian 用户。
  插件能多做的（点按钮改级别、在 Obsidian 里运行命令、修正锚点）都不是必需的。按原则 6，现在不做。
- **一种 HTML 覆盖大多数读者**：浏览器能直接看；打印成 PDF 就能手写批注；Word 能打开 HTML；Notion 能导入 HTML。
  不需要为每个软件各做一种格式。
- **由 markdown 转换**：只有一份渲染逻辑，HTML 和 markdown 不会不一致。从数据库直接写 HTML，要把渲染器的
  400 多行再写一遍。代价是多一个小依赖。
- **配置开关**：不用 Obsidian 的用户设一次就行，定时运行也会生成；Obsidian 用户默认不受影响。
- **不写入 OneNote、Notion**：要接 Microsoft Graph 或 Notion API，就多一套授权和 token，多一个对外的网络请求，
  违反"本地运行"（ADR 0002）。docx 要么加 pandoc 这种外部程序，要么自己写排版，而 Word 本来就能打开 HTML。
- **HTML 只读**：纠错的来源只能有一个（ADR 0018 里地图文件是标签的来源）。如果 HTML 也能标记，就要处理两边冲突。
  HTML 读者没有纠错闭环，评测的标签只来自 markdown 读者，这个取舍可以接受。
- **不算"Web 界面"**：设计 §15 的非目标是服务器、账号、多用户。本地生成、离线打开的静态文件不属于这一类。

## 后果

- 新依赖 markdown-it-py（锚点如果要用插件，再加 mdit-py-plugins）。
- 新配置项 `html`，新模块 `renderers/html.py`。`render` 汇报里加上 HTML 的数量。
- 同一页里地图和笔记的标题可能重名，锚点要在整页范围内去重，并且和链接改写用同一套规则。
- `demo` 不生成 HTML，`examples/` 不变（GitHub 上 HTML 文件只显示源码，放进去没有展示价值）。HTML 用单元测试覆盖。
- 第 1 层检查（`evals/checks.py`）只查 markdown，不变。
- 用户在 markdown 里自己加的内容不会出现在 HTML 里。
