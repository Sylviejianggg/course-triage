---
course: DEMO1000
lecture: w1l1
kind: notes
generated_by: course-triage
content_hash: f164a3ac94dc641857d0ae97a4929476d69f466dac10c742c87e350e86ac3e81
---
# DEMO1000 · 第 1 周第 1 讲 · 课堂笔记

> [!NOTE]
> **AI 写的课堂笔记**，按课上的顺序。可能有错：重要的地方请对照讲义和录播。
> 💬 讲师强调 · ⚠️ 易错 · 🎬 课上讲了、讲义上没有

先看[讲次地图](w1l1-map.md)，决定先学什么。

## 0. 课程安排和考核

- 00:19 · §2–§3：[1. 课程安排](w1l1-notes.md#1-课程安排)
- 00:58 · §4：[2. Loading and inspecting data（加载与检查数据）](w1l1-notes.md#课程安排4)

## 1. 课程安排

- 课件会在每次课后上传到课程页面。（§2）
- 每周有一次 quiz，截止时间是周三上午 11:59。（§3）
- 期末考试占 60%，是 hurdle（门槛）：至少要拿到考试分数的 40% 才能通过课程。（§3）
- 以上内容都写在 course outline 里，请本周阅读。（§3）

## 2. Loading and inspecting data（加载与检查数据）

### read_csv（用 read_csv 读取 CSV 文件）

*§4 · 🔴 · 讲义 w1l1 p.2 · 相关：lab1*

用 pandas 的 `read_csv` 读取文件：传入文件路径，返回一个 `DataFrame`（数据框）。

```python
import pandas as pd

df = pd.read_csv("cafe_sales.csv")
```

- 默认文件的第一行会成为列名（column names），即 `header=0`。
- 💬 讲师要求能不看资料写出这段代码；Lab 1 会用同样的方式加载 cafe sales 文件。

### 课程安排（§4）

- Lab 1 会用 read_csv 加载 cafe sales 文件，要能不看资料写出来。（§4）

### Inspecting a DataFrame（读入后先检查数据）

*§5 · 🟡 · 讲义 w1l1 p.3 · 相关：lab1* ⚠️

读入数据后，先看数据再做别的事（Look before you leap）。三个常用方法：

```python
df.head()
df.info()
df.describe()
```

- `df.head()`：显示前五行。
- `df.info()`：显示各列的类型（types）和非空值数量，可据此看出缺失值情况。
- `df.describe()`：给出数值列（numeric columns）的汇总统计量。
- 🎬 讲师说不需要记住每个选项，只要知道这些方法存在即可。

### parse_dates（解析日期列）

*§6 · 🔴 · 讲义 w1l1 p.4*

读取 CSV 时，日期列默认保持为纯文本（text），除非用 `parse_dates` 指定要解析的列名。

```python
df = pd.read_csv("cafe_sales.csv", parse_dates=["date"])
```

- ⚠️ 如果忘记传 `parse_dates`，按日期排序实际上是把文本按字母顺序排序，结果是错的。
- 💬 讲师说这是每年都有人犯的错误。

### loc vs iloc（按标签与按位置选择行）

*§7 · 🔴 · 讲义 w1l1 p.5 · 相关：past_exam* ⚠️

选择行有两种方式：

| | 依据 | 切片末端 |
|---|---|---|
| `df.loc[a:b]` | label（标签） | 包含（included） |
| `df.iloc[a:b]` | position（位置，0、1、2…） | 不包含（excluded） |

```python
df.loc[a:b]
df.iloc[a:b]
```

- ⚠️ `loc` 的切片包含末端标签，`iloc` 的切片不包含，这是最容易搞混的地方。
- 💬 去年期末考试的 Question 1 直接考了这个区别，只有懂这个差别才能做对。

### read_excel（读取 Excel 文件）

*§8 · ⚪*

🎬 `read_excel` 的用法与 `read_csv` 类似，但需要额外安装一个包。本课程所有数据集都是 CSV，所以不用担心这个问题。

### Checking df.shape（操作前后检查 df.shape）

*§9 · 🔴 · 相关：past_exam*

🎬 这一点不在课件上，是讲师在课堂上专门补充的。

- 在任何会改变行数的操作前后，都要检查 `df.shape`。
- 如果行数出乎意料地变化，先停下来查明原因，不要继续往下做。
- 💬 讲师明确说这会出现在期末考试中。

---

考前复习[📌 本节要点](w1l1-map.md#-本节要点)。

## 未核对的引用

程序没能核对下面这些（原因保持英文），阅读时请留意。

- Inspecting a DataFrame（读入后先检查数据）: code: 3 of 3 lines not on the cited pages
- loc vs iloc（按标签与按位置选择行）: code: 2 of 2 lines not on the cited pages
