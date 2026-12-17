---
course: DEMO1000
lecture: w1l1
kind: map
generated_by: course-triage
content_hash: 3aeb81a71a22edf86852ac9dc481723c338d25f2df5bce7520ac294aee0b0724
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
| §1 | 00:03 | Welcome and greetings（欢迎与问候） | ⚪ | 推断 | 开场问候，介绍课程 DEMO1000 Introduction to Data Wrangling，并闲聊了下雨天，没有学习内容。 | — |
| §2 | 00:19 | Slides availability（课件上传） | ⚪ | 推断 | 课件会在每次课后上传到课程页面。 | — |
| §3 | 00:30 | Course assessment（课程考核） | 🟡 | 考核说明（outline） | 考核方式：每周 quiz 占 20%，周三上午 11:59 截止且不延期；Assignment 1 占 20%，第 4 周截止；期末考试占 60%，是 hurdle（门槛），考试成绩至少要拿到 40% 才能通过课程。 | 本行 |
| §4 | 00:58 | Loading data with read_csv（用read_csv读取数据） | 🔴 | 讲师原话 | 用 pandas 的 pd.read_csv 读取 CSV 文件，传入路径，返回 DataFrame（数据框）；默认文件第一行成为列名（header=0）。 | w1l1 p.2 · [笔记](w1l1-notes.md#read_csv-loading-a-csv-file用-read_csv-读取-csv-文件) |
| §5 | 01:27 | Inspecting a data frame（查看数据框） | 🟡 | 讲师原话 | 加载数据后先查看：df.head() 显示前五行，df.info() 显示列类型和非空值数量，df.describe() 给出数值列的汇总统计；只需知道这些方法存在，不必记住所有选项。 | w1l1 p.3 · [笔记](w1l1-notes.md#inspecting-a-dataframe-head-info-describe查看数据框) |
| §6 | 01:51 | Parsing dates（解析日期） | 🔴 | 讲师原话 | 读取 CSV 时日期列默认是纯文本，必须用 parse_dates=["date"] 指定解析；否则按日期排序会变成按字母顺序排序，结果出错。 | w1l1 p.4 · [笔记](w1l1-notes.md#parse_dates-parsing-date-columns解析日期列) |
| §7 | 02:17 | loc versus iloc（loc与iloc行选择） | 🔴 | 往年考题（past_exam） | df.loc 按 label（标签）选行，切片包含末端；df.iloc 按 position（位置）选行，切片不包含末端；去年的期末考试 Question 1 就考了这一区别。 | w1l1 p.5 · [笔记](w1l1-notes.md#loc-vs-iloc按标签与按位置选行) |
| §8 | 02:44 | Reading Excel files（读取Excel文件） | ⚪ | 讲师原话 | read_excel 的用法与 read_csv 类似，但需要额外安装包；本课程所有数据集都是 CSV，所以无需担心。 | 本行 · [笔记](w1l1-notes.md#read_excel-for-spreadsheets读取-excel-文件) |
| §9 | 03:03 | Checking df.shape（检查数据形状） | 🔴 | 讲师原话 | 在任何会改变行数的操作前后都要检查 df.shape；如果行数出现意料之外的变化，要停下来查明原因。这点不在课件上，但老师明确说会考。 | 本行 · [笔记](w1l1-notes.md#checking-dfshape-around-row-changing-operations用-dfshape-检查行数) |
| §10 | 03:24 | Closing remarks（结束语） | ⚪ | 推断 | 结束语，下次课在周四。 | — |

## 📌 本节要点

### 公式和规则

- pd.read_csv("cafe_sales.csv") 返回 DataFrame（数据框），第一行默认成为列名（header=0）。（w1l1 p.2 · §4）
- 查看数据三件套：df.head() 前五行；df.info() 列类型与 non-null 计数；df.describe() 数值列的 summary statistics（汇总统计）。（w1l1 p.3 · §5）
- df.loc[a:b] 按 label（标签）选择，末端包含；df.iloc[a:b] 按 position（位置）选择，末端不包含。（w1l1 p.5 · §7）

### ⚠️ 易错

- 直接读入日期列并按日期排序（日期是文本，按字母顺序排） → 读取时用 parse_dates=["date"] 显式解析日期。（w1l1 p.4 · §6）
- 以为 iloc[a:b] 和 loc[a:b] 一样包含末端 → iloc 不包含末端，loc 包含末端。（w1l1 p.5 · §7）

### 🫥 易忘

- Note：日期列保持为文本，除非传入 parse_dates。（w1l1 p.4 · §6）
- NB：loc 的切片包含末端 label，iloc 的切片不包含。例如 index 为 10, 20, 30, 40 时，df.loc[10:30] 返回 3 行，df.iloc[0:2] 返回 2 行。（w1l1 p.5 · §7）
- 任何改变行数的操作前后都要检查 df.shape；行数意外变化时要找出原因（老师说会考）。（§9）
- 期末考试是 hurdle（门槛）：考试成绩至少 40% 才能通过课程；每周 quiz 周三 11:59 am 截止，不延期。（outline p.1 · §3）
