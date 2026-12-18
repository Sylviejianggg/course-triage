---
course: DEMO1000
lecture: w1l1
kind: notes
generated_by: course-triage
content_hash: 04ff49c171dc3bcf3ee408c4627077e099d7d294e2e798ee3468d97a8273df8e
---
# DEMO1000 · 第 1 周第 1 讲 · 课堂笔记

> [!NOTE]
> **AI 写的课堂笔记**，按课上的顺序。可能有错：重要的地方请对照讲义和录播。
> 💬 讲师强调 · ⚠️ 易错 · 🎬 课上讲了、讲义上没有

先看[讲次地图](w1l1-map.md)，决定先学什么。

## 0. 课程安排和考核

- 00:19 · §2–§3：[1. 课程安排](w1l1-notes.md#1-课程安排)
- 02:44 · §8：[3. 选择行与检查结果（Selecting rows and checking results）](w1l1-notes.md#课程安排8)

## 1. 课程安排

- 课后课件会上传到课程网页。（§2）
- 每周小测占 20%，周三上午 11:59 截止，不延期。（§3）
- 期末考试占 60%，是及格门槛（hurdle）：考试成绩至少要达到 40% 才能通过课程。（§3）
- 以上考核细节都写在课程大纲里，本周请阅读大纲。（§3）

## 2. 加载与查看数据（Loading and inspecting data）

### 用 read_csv 读取 CSV 文件（Reading a CSV with read_csv）

*§4 · 🔴 · 讲义 w1l1 p.2 · 相关：lab1*

用 pandas 的 `read_csv` 函数读取 CSV 文件：给它一个文件路径，返回一个数据框（DataFrame）。

```python
import pandas as pd

df = pd.read_csv("cafe_sales.csv")
```

- 默认文件的第一行成为列名（`header=0`）。
- 🎬 Lab 1 要求用这种方式加载 cafe_sales 文件，讲师要求做到不看资料也能写出来。

### 先看数据：head、info、describe（Inspecting data）

*§5 · 🟡 · 讲义 w1l1 p.3*

数据读入后，先查看再做其他操作（Look before you leap）：

- `df.head()`：显示前五行。
- `df.info()`：显示各列类型和非空计数（即有多少值缺失）。
- `df.describe()`：给出数值列的汇总统计。

🎬 讲师说不需要记住这些函数的所有选项，只需知道它们存在。

### 日期解析 parse_dates（Parsing dates）

*§6 · 🔴 · 讲义 w1l1 p.4*

读取 CSV 时，日期列默认保持为普通文本，除非用 `parse_dates` 指定列名让 pandas 解析。

```python
df = pd.read_csv("cafe_sales.csv", parse_dates=["date"])
```

⚠️ 忘记解析的话，按日期排序实际上是把文本按字母顺序排序，结果会出错。🎬 讲师说这是每年都有人犯的错误。

## 3. 选择行与检查结果（Selecting rows and checking results）

### loc 与 iloc 的区别（loc vs iloc）

*§7 · 🔴 · 讲义 w1l1 p.5 · 相关：past_exam*

选择行有两种方式：

| | 依据 | 切片末端 |
|---|---|---|
| `df.loc[a:b]` | 标签（label） | 包含 |
| `df.iloc[a:b]` | 位置（position，0、1、2……） | 不包含 |

💬 去年期末考试有题目只有理解这个区别才能作答，属于考试重点。

⚠️ 易错点：loc 切片包含末端标签，iloc 切片不包含末端位置。

### 读取 Excel 文件（Reading Excel files）

*§8 · ⚪*

🎬 `read_excel` 的用法与 `read_csv` 类似，但需要额外安装一个包。本课程所有数据集都是 CSV，所以不必担心。

### 课程安排（§8）

- 本课程所有数据集都是 CSV 格式。（§8）

### 用 df.shape 检查行数（Checking df.shape）

*§9 · 🔴 · 相关：past_exam*

🎬 这一点不在课件上。

- 在任何会改变行数的操作前后，都要检查 `df.shape`。
- 如果行数出现意料之外的变化，要停下来查明原因。

💬 讲师明确强调这会出现在期末考试中。

---

考前复习[📌 本节要点](w1l1-map.md#-本节要点)。
