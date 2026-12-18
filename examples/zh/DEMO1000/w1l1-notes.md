---
course: DEMO1000
lecture: w1l1
kind: notes
generated_by: course-triage
content_hash: ce770296437198c43a3b70bc342f139dd9e0b17213b499166781b94958bc6bf7
---
# DEMO1000 · 第 1 周第 1 讲 · 课堂笔记

> [!NOTE]
> **AI 写的课堂笔记**，按课上的顺序。可能有错：重要的地方请对照讲义和录播。
> 💬 讲师强调 · ⚠️ 易错 · 🎬 课上讲了、讲义上没有

先看[讲次地图](w1l1-map.md)，决定先学什么。

## 0. 课程安排和考核

- 00:19 · §2–§3：[1. 课程安排](w1l1-notes.md#1-课程安排)
- 03:24 · §10：[4. 课程安排](w1l1-notes.md#4-课程安排)

## 1. 课程安排

- 课件会在每次课后上传到课程页面。（§2）
- 每周有一个 quiz，截止时间为周三上午 11:59。（§3）
- 期末考试占 60%，是 hurdle（门槛）：考试部分至少要拿到 40% 才能通过课程。（§3）
- 课程 outline 中有全部考核信息，请本周读完。（§3）

## 2. Loading and inspecting data（加载并查看数据）

### read_csv and DataFrame（用 read_csv 读取 CSV，得到数据框）

*§4 · 🔴 · 讲义 w1l1 p.2 · 相关：lab1*

用 pandas 加载数据，函数是 `pd.read_csv`。传入文件路径，返回一个 `DataFrame`（数据框）。

```python
import pandas as pd

df = pd.read_csv("cafe_sales.csv")
```

- 默认文件的第一行成为列名（`header=0`）。
- 🎬 lab 1 会用这种方式加载 cafe sales 文件，要做到不看资料也能写出来。

### head, info, describe（加载后先查看数据）

*§5 · 🟡 · 讲义 w1l1 p.3 · 相关：lab1*

加载之后，先看数据，再做其他操作（Look before you leap）。

- `df.head()`：显示前五行。
- `df.info()`：显示各列类型和非空值数量，可以看出缺失值情况。
- `df.describe()`：给出数值列的汇总统计。

🎬 不需要记住这些方法的所有选项，只要知道它们存在即可。

### parse_dates（解析日期列）

*§6 · 🔴 · 讲义 w1l1 p.4 · 相关：lab1*

读取 CSV 时，日期列默认是纯文本，除非明确要求 pandas 解析。用 `parse_dates` 传入列名：

```python
df = pd.read_csv("cafe_sales.csv", parse_dates=["date"])
```

⚠️ 忘记传 `parse_dates` 是每年都有人犯的错误：按日期排序时，实际上是把文本按字母顺序排序，结果会出错。

💬 老师强调这是每年都会有人踩的坑。

## 3. Selecting rows and checking results（选择行与检查结果）

### loc vs iloc（按标签与按位置选行）

*§7 · 🔴 · 讲义 w1l1 p.5 · 相关：past_exam*

选择行有两种方式：

| | 选择依据 | 切片末端 |
|---|---|---|
| `df.loc[a:b]` | label（标签） | 包含 |
| `df.iloc[a:b]` | position（位置，0、1、2……） | 不包含 |

⚠️ `loc` 的切片包含末端标签，`iloc` 的切片不包含末端，容易混淆。

💬 去年期末考试有一道题，只有理解这个区别才能做对。

### read_excel（读取 Excel 文件）

*§8 · ⚪*

🎬 数据在电子表格中时可以用 `read_excel`，用法与 `read_csv` 类似，但需要额外安装一个包。本课程所有数据集都是 CSV，所以不用担心这一点。

### Checking df.shape（用 df.shape 检查行数）

*§9 · 🔴 · 相关：past_exam*

🎬 这一点不在课件上。

在任何会改变行数的操作前后，都检查 `df.shape`。如果行数发生了你没预料到的变化，就要停下来，查明原因。

💬 老师明确说这会考，会出现在期末考试中。

## 4. 课程安排

- 下次课在周四。（§10）

---

考前复习[📌 本节要点](w1l1-map.md#-本节要点)。
