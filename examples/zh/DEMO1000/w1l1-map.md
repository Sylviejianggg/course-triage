---
course: DEMO1000
lecture: w1l1
kind: map
generated_by: course-triage
content_hash: 617db09c7af6f993ac35d0d4ce7f177af1ee613c632145ac796ded138e4be65c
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
| §1 | 00:03 | Welcome and greetings（欢迎与问候） | ⚪ | 推断 | 开场问候和关于下雨的闲聊，没有课程内容。 | — |
| §2 | 00:19 | Slides availability（课件发布） | ⚪ | 推断 | 课件会在每次课后上传到课程页面。 | — |
| §3 | 00:30 | Course assessment（课程考核） | 🟡 | 考核说明（outline） | 考核方式：每周 quiz 占 20%，周三上午 11:59 截止且不延期；Assignment 1 占 20%，第 4 周截止；期末考试占 60%，是 hurdle（门槛），至少要拿到考试 40% 才能通过课程。 | 本行 |
| §4 | 00:58 | Loading data with read_csv（用read_csv读取数据） | 🔴 | 讲师原话 | 用 pandas 的 read_csv 读取文件，返回 DataFrame，默认第一行作为列名（header=0）；讲师要求能不看资料写出来，Lab 1 也会用到。 | w1l1 p.2 · [笔记](w1l1-notes.md#read_csv用-read_csv-读取-csv-文件) |
| §5 | 01:27 | Inspecting a data frame（查看数据框） | 🟡 | 讲师原话 | 读入数据后先检查：df.head() 看前五行，df.info() 看列类型和缺失情况，df.describe() 看数值列的统计量；只需知道这些方法存在，不必记所有选项。 | w1l1 p.3 · [笔记](w1l1-notes.md#inspecting-a-dataframe读入后先检查数据) |
| §6 | 01:51 | Parsing dates（解析日期） | 🔴 | 讲师原话 | 日期列读入后默认是纯文本，必须用 parse_dates=["date"] 解析；否则按日期排序实际上是按字母顺序排序，结果会出错。 | w1l1 p.4 · [笔记](w1l1-notes.md#parse_dates解析日期列) |
| §7 | 02:17 | loc versus iloc row selection（loc与iloc选择行） | 🔴 | 往年考题（past_exam） | df.loc 按 label（标签）选行，切片包含末端；df.iloc 按 position（位置）选行，切片不包含末端；去年期末考试 Question 1 直接考了这个区别。 | w1l1 p.5 · [笔记](w1l1-notes.md#loc-vs-iloc按标签与按位置选择行) |
| §8 | 02:44 | Reading Excel files（读取Excel文件） | ⚪ | 讲师原话 | read_excel 用法与 read_csv 类似但需要额外安装包；本课程所有数据集都是 CSV，讲师说不用担心。 | 本行 · [笔记](w1l1-notes.md#read_excel读取-excel-文件) |
| §9 | 03:03 | Checking df.shape（检查数据框形状） | 🔴 | 讲师原话 | 课件上没有的内容：在任何会改变行数的操作前后都要检查 df.shape；如果行数出乎意料地变化，要先查明原因。讲师明确说这会出现在期末考试中。 | 本行 · [笔记](w1l1-notes.md#checking-dfshape操作前后检查-dfshape) |
| §10 | 03:24 | Sign-off（结束语） | ⚪ | 推断 | 下课告别，下次周四见。 | — |

## 📌 本节要点

### 公式和规则

- pd.read_csv("cafe_sales.csv") 返回 DataFrame（数据框），第一行默认成为列名（header=0）。（w1l1 p.2 · §4）
- df.head() 看前五行；df.info() 看列类型和 non-null 计数；df.describe() 看数值列的 summary statistics（汇总统计）。（w1l1 p.3 · §5）
- pd.read_csv("cafe_sales.csv", parse_dates=["date"]) 把 date 列解析为日期类型。（w1l1 p.4 · §6）
- df.loc[a:b] 按 label 选行，末端包含；df.iloc[a:b] 按 position 选行，末端不包含。（w1l1 p.5 · §7）

### ⚠️ 易错

- 不加 parse_dates，直接对 date 列排序 → 日期列是文本，会按字母顺序排序，必须用 parse_dates 先解析再排序。（w1l1 p.4 · §6）
- 以为 df.loc[10:30] 和 df.iloc[0:2] 的切片规则一样 → loc 包含末端标签，iloc 不包含末端位置；例如标签 10,20,30,40 时，loc[10:30] 返回 3 行，iloc[0:2] 返回 2 行。（past_exam p.1 · §7）

### 🫥 易忘

- Note：不传 parse_dates 时，日期列保持为文本。（w1l1 p.4 · §6）
- NB：loc 的切片包含末端标签，iloc 的切片不包含末端。（w1l1 p.5 · §7）
- 任何会改变行数的操作前后都要检查 df.shape；行数意外变化时要先查明原因（讲师强调会考，课件上没有）。（§9）
