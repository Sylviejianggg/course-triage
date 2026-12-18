---
course: DEMO1000
lecture: w1l1
kind: map
generated_by: course-triage
content_hash: 3d0e680d0051fbbbd753a66bfc0893d5dd72aa7aba97dfd57ebc971c01e20f38
---
# DEMO1000 · 第 1 周第 1 讲 · 讲次地图

> [!NOTE]
> **这张地图是预测**，根据这节课和课程材料生成，帮你决定先学什么；它不能代替系统学习，考试也可能有变化。
> 🔴 **重点**：很可能考，先学（拿不准时地图标 🔴）· 🟡 **了解**：知道是什么，有时间再深入 · ⚪ **低优先**：仍然可能考，最后学。⚪ 从来不是"可以跳过"。
> ⚠️ 表示程序没能核对的引用，见页面末尾。
> **你的标记会保留。** 觉得级别不对，就改级别列：换成别的符号，或者直接写 红、黄、白（也可以写 重点、了解、低优先）。某一节考到了，就加 📝 或者写"考"，后面跟考试名，用空格隔开（`红 考 Quiz 1`）。下次运行时程序会读出来、换回符号，纠正过的行自动加上 ✏️。

详细内容见[课堂笔记](w1l1-notes.md)。

| § | 时间 | 主题 | 级别 | 依据 | 摘要 | 去哪学 |
|---|---|---|---|---|---|---|
| §1 | 00:03 | 问候与开场（Greetings and welcome） | ⚪ | 推断 | 开场问候和欢迎来到 DEMO1000，没有课程内容。 | — |
| §2 | 00:19 | 课件上传（Slides availability） | ⚪ | 推断 | 每次课后课件都会上传到课程网页。 | 本行 |
| §3 | 00:30 | 课程考核方式（Course assessment） | 🟡 | 考核说明（outline） | 考核方式：每周小测占 20%，周三上午 11:59 截止，不延期；期末考试占 60%，是及格门槛（hurdle），考试成绩至少要达到 40% 才能通过课程。 | 本行 |
| §4 | 00:58 | 用 pandas 读取 CSV（Loading data with read_csv） | 🔴 | 练习/实验（lab1） | 用 pandas 的 read_csv 读取 CSV 文件，返回数据框（DataFrame），默认第一行作为列名（header=0）；Lab 1 要求用它加载 cafe_sales.csv。 | w1l1 p.2 · [笔记](w1l1-notes.md#用-read_csv-读取-csv-文件reading-a-csv-with-read_csv) |
| §5 | 01:27 | 查看数据概况（Inspecting data: head, info, describe） | 🟡 | 讲师原话 | 读入数据后先查看：df.head() 显示前五行，df.info() 显示列类型和非空计数，df.describe() 给出数值列的汇总统计；讲师说只需知道它们存在，不必记住所有选项。 | w1l1 p.3 · [笔记](w1l1-notes.md#先看数据headinfodescribeinspecting-data) |
| §6 | 01:51 | 日期解析（Parsing dates） | 🔴 | 讲师原话 | 日期列读入后默认是文本，需要用 parse_dates=["date"] 解析；忘记的话按日期排序会变成按字母顺序排序，结果出错，这是每年都有人犯的错误。 | w1l1 p.4 · [笔记](w1l1-notes.md#日期解析-parse_datesparsing-dates) |
| §7 | 02:17 | 按行选择：loc 与 iloc（Selecting rows with loc and iloc） | 🔴 | 往年考题（past_exam） | 用 df.loc 按标签选行、df.iloc 按位置选行；loc 切片包含末端标签，iloc 切片不包含末端位置；去年期末考试有题直接考这个区别。 | w1l1 p.5 · [笔记](w1l1-notes.md#loc-与-iloc-的区别loc-vs-iloc) |
| §8 | 02:44 | 读取 Excel 文件（Reading Excel files） | ⚪ | 讲师原话 | read_excel 用法与 read_csv 类似，但需要额外安装包；本课程所有数据集都是 CSV，所以不必担心。 | 本行 · [笔记](w1l1-notes.md#读取-excel-文件reading-excel-files) |
| §9 | 03:03 | 用 shape 检查行数（Checking df.shape） | 🔴 | 讲师原话 | 在任何会改变行数的操作前后都要检查 df.shape；如果行数出现意料之外的变化，要停下来查明原因；此内容不在课件上，讲师明确说会考。 | 本行 · [笔记](w1l1-notes.md#用-dfshape-检查行数checking-dfshape) |
| §10 | 03:24 | 下课道别（Closing） | ⚪ | 推断 | 下课道别，周四再见。 | — |

## 📌 本节要点

### 公式和规则

- pd.read_csv("cafe_sales.csv") 返回数据框（DataFrame），第一行默认成为列名（header=0）。（w1l1 p.2 · §4）
- df.loc[a:b] 按标签选行，包含末端标签；df.iloc[a:b] 按位置选行，不包含末端位置。例如标签为 10,20,30,40 时，df.loc[10:30] 返回 3 行，df.iloc[0:2] 返回 2 行。（w1l1 p.5 · §7）
- df.head() 看前五行，df.info() 看列类型和非空计数，df.describe() 看数值列汇总统计。（w1l1 p.3 · §5）

### ⚠️ 易错

- 读入 CSV 后直接按日期排序 → 读取时用 parse_dates=["date"] 把日期列解析为日期类型，否则按文本的字母顺序排序，结果出错。（w1l1 p.4 · §6）
- 认为 loc 和 iloc 的切片规则一样 → loc 包含末端标签，iloc 不包含末端位置。（w1l1 p.5 · §7）

### 🫥 易忘

- 注意：日期列除非传入 parse_dates，否则保持为文本。（w1l1 p.4 · §6）
- NB：loc 切片包含末端标签，iloc 切片不包含末端。（w1l1 p.5 · §7）
- 在任何会改变行数的操作前后都检查 df.shape；行数出现意外变化就要查明原因（讲师说会考，不在课件上）。（§9）
- 期末考试是及格门槛（hurdle）：考试成绩至少要达到 40% 才能通过课程；每周小测周三 11:59 am 截止，不延期。（outline p.1 · §3）
