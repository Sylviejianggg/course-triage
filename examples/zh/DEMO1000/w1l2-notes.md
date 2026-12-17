---
course: DEMO1000
lecture: w1l2
kind: notes
generated_by: course-triage
content_hash: 17034fb801d56747162e8f0a5f2f5b1aad78dc5b8ac24fcf987123f47e5b852b
---
# DEMO1000 · 第 1 周第 2 讲 · 课堂笔记

> [!NOTE]
> **AI 写的课堂笔记**，按课上的顺序。可能有错：重要的地方请对照讲义和录播。
> 💬 讲师强调 · ⚠️ 易错 · 🎬 课上讲了、讲义上没有

先看[讲次地图](w1l2-map.md)，决定先学什么。

## 0. 课程安排和考核

- 02:39 · §8：[3. 课程安排](w1l2-notes.md#3-课程安排)
- 计分作业讲解，01:56（§6）：不做摘要，请看录播。

## 1. Missing values（缺失值）

### NaN（缺失值的表示）

*§2 · 🔴 · 讲义 w1l2 p.2 · 相关：lab2*

- 文件中的空单元格在 pandas 中被读作 `NaN`（not a number，非数值），即缺失值。
- `NaN` 本身是 float（浮点数）。
- ⚠️ 因此只要整数列（integer column）里有一个 NaN，整列就会变成 float。
- 🎬 讲师提示：Lab 2 会遇到这一点，要留意。

### isna() detection（用 isna 检测缺失值）

*§3 · 🔴 · 讲义 w1l2 p.3 · 相关：past_exam*

- `df.isna()`：缺失处为 True，其余为 False。
- 链式调用 `.sum()` 得到每列缺失值的个数。

```python
df.isna()  # True where missing
df.isna().sum()  # missing values per column
```

- 💬 这是处理任何新数据集时首先要运行的检查。
- 🎬 往年考题 Q3 用到了 `df.isna().sum().sum()`（再求一次 sum，得到全表缺失值总数）。

### dropna() removing rows（用 dropna 删除含缺失值的行）

*§4 · 🔴 · 讲义 w1l2 p.4 · 相关：past_exam*

- `dropna()` 删除含缺失值的行。
- ⚠️ 它返回一个新的 DataFrame，不会修改原数据；如果不把结果赋值回去，什么都没有改变。

```python
clean = df.dropna()
```

- 💬 讲师明确说这点会在期末考试中考到。

### fillna() filling with the mean（用 fillna 填充缺失值）

*§5 · 🔴 · 讲义 w1l2 p.5 · 相关：past_exam*

- 另一种处理方式是用 `fillna()` 填充缺失值，常见做法是用该列的均值填充。

```python
df["price"] = df["price"].fillna(df["price"].mean())
```

- `mean()` 默认跳过 NaN，所以结果是已有数值的平均值。
- 💬 往年考题（Q2）考过：有缺失值时平均值是多少。

## 2. Next week preview: groupby（下周预告）

### groupby preview（分组汇总预告）

*§8 · 🟡 · 讲义 w1l2 p.6 · 相关：past_exam*

- 下周内容：`groupby`，即 split, apply, combine（拆分、应用、合并）。
- 🎬 可以按类别汇总，例如每个 cafe 的总 sales。
- 往年考题 Q4 考过这种写法。

## 3. 课程安排

- 下周开始讲 groupby；建议周一之前先看一下 slides。（§8）

---

考前复习[📌 本节要点](w1l2-map.md#-本节要点)。
