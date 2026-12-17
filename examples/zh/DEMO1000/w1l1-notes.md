---
course: DEMO1000
lecture: w1l1
kind: notes
generated_by: course-triage
content_hash: b4d14c513bfb3fb8e6fe1c9eef0ee7a1d1420cd639c1271d8220e133d2c7c4ce
---
# DEMO1000 · 第 1 周第 1 讲 · 课堂笔记

> [!NOTE]
> **AI 写的课堂笔记**，按课上的顺序。可能有错：重要的地方请对照讲义和录播。
> 💬 讲师强调 · ⚠️ 易错 · 🎬 课上讲了、讲义上没有

先看[讲次地图](w1l1-map.md)，决定先学什么。

## 0. 课程安排和考核

- 00:19 · §2–§3：[1. 课程安排](w1l1-notes.md#1-课程安排)
- 00:58 · §4：[2. Loading and inspecting data（加载与查看数据）](w1l1-notes.md#课程安排4)
- 03:24 · §10：[5. 课程安排](w1l1-notes.md#5-课程安排)

## 1. 课程安排

- 课件会在每次课后上传到课程页面。（§2）
- 每周有一次 quiz，截止时间为周三上午 11:59。（§3）
- 期末考试占 60%，是 hurdle（门槛）：考试成绩至少要拿到 40% 才能通过课程。（§3）
- 考核细节都写在 course outline 里，本周请阅读。（§3）

## 2. Loading and inspecting data（加载与查看数据）

### read_csv: loading a CSV file（用 read_csv 读取 CSV 文件）

*§4 · 🔴 · 讲义 w1l1 p.2 · 相关：lab1*

用 pandas 的 `read_csv` 读取数据：传入文件路径，返回一个 `DataFrame`（数据框）。

```python
import pandas as pd

df = pd.read_csv("cafe_sales.csv")
```

- 默认文件的第一行会成为列名（`header=0`）。
- 🎬 Lab 1 中会用这种方式加载 cafe sales 文件，要能不看资料就写出来。

### 课程安排（§4）

- Lab 1 会用 read_csv 读取 cafe sales 文件，要做到不看资料也能完成。（§4）

### Inspecting a DataFrame: head, info, describe（查看数据框）

*§5 · 🟡 · 讲义 w1l1 p.3*

数据加载后，先查看再做其他操作（Look before you leap）：

- `df.head()`：显示前五行。
- `df.info()`：显示各列的类型和非空值数量（可据此发现缺失值）。
- `df.describe()`：给出数值列的汇总统计。

🎬 不需要记住这些方法的所有选项，只需知道它们存在。

### parse_dates: parsing date columns（解析日期列）

*§6 · 🔴 · 讲义 w1l1 p.4*

读取 CSV 时，日期列默认保持为纯文本，除非用 `parse_dates` 指定要解析的列名。

```python
df = pd.read_csv("cafe_sales.csv", parse_dates=["date"])
```

⚠️ 💬 老师强调这是每年都有人犯的错误：如果忘记传 `parse_dates`，按日期排序实际上是把文本按字母顺序排序，结果会出错。

## 3. Selecting rows（选择行）

### loc vs iloc（按标签与按位置选行）

*§7 · 🔴 · 讲义 w1l1 p.5 · 相关：past_exam*

选行有两种方式，区别在于依据和切片末端：

| | 依据 | 切片末端 |
|---|---|---|
| `df.loc[a:b]` | label（标签） | 包含 |
| `df.iloc[a:b]` | position（位置，0、1、2……） | 不包含 |

⚠️ 容易混淆：`loc` 的切片包含末端标签，`iloc` 的切片不包含末端位置。

💬 去年期末考试的 Question 1 就考了这一区别，不懂这个差别就无法作答。

## 4. Other formats and sanity checks（其他格式与检查）

### read_excel for spreadsheets（读取 Excel 文件）

*§8 · ⚪*

🎬 `read_excel` 的用法与 `read_csv` 类似，但需要额外安装一个包。本课程所有数据集都是 CSV，所以无需担心。

### Checking df.shape around row-changing operations（用 df.shape 检查行数）

*§9 · 🔴*

🎬 这一点不在课件上。

- 在任何会改变行数的操作之前和之后，都要检查 `df.shape`。
- 如果行数发生了意料之外的变化，要停下来，查明原因。

💬 老师明确说这会出现在期末考试中。

## 5. 课程安排

- 下次课在周四。（§10）

---

考前复习[📌 本节要点](w1l1-map.md#-本节要点)。
