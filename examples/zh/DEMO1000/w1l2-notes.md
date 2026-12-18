---
course: DEMO1000
lecture: w1l2
kind: notes
generated_by: course-triage
content_hash: ad9280dcbc24424a9b9fce063f247a4c90d31949d5cf304094b6b947d6c6dd08
---
# DEMO1000 · 第 1 周第 2 讲 · 课堂笔记

> [!NOTE]
> **AI 写的课堂笔记**，按课上的顺序。可能有错：重要的地方请对照讲义和录播。
> 💬 讲师强调 · ⚠️ 易错 · 🎬 课上讲了、讲义上没有

先看[讲次地图](w1l2-map.md)，决定先学什么。

## 0. 课程安排和考核

- 00:18 · §2：[1. Missing values（缺失值）](w1l2-notes.md#课程安排2)
- 01:56 · §6：[3. 课程安排](w1l2-notes.md#3-课程安排)
- 02:39 · §8：[5. 课程安排](w1l2-notes.md#5-课程安排)

## 1. Missing values（缺失值）

*后面接着讲：[6. Missing values（缺失值）（接 1）](w1l2-notes.md#6-missing-values缺失值接-1)*

### NaN（缺失值的表示）

*§2 · 🔴 · 讲义 w1l2 p.2 · 相关：lab2*

- pandas 中缺失值记为 `NaN`（not a number，非数字）。
- 文件中的空单元格会被读成 `NaN`。
- `NaN` 是 float 类型。
- ⚠️ 只要整数列里有一个 `NaN`，整列就会变成 float。
- 🎬 老师提示：这一点会在 lab2 中遇到。

### 课程安排（§2）

- lab2 中会遇到整数列因 NaN 变成 float 的情况，需留意。（§2）

### isna（检测缺失值）

*§3 · 🔴 · 讲义 w1l2 p.3*

`isna()` 在缺失处返回 True；链接 `sum()` 可得到每列缺失值的数量。

```python
df.isna()  # True where missing
df.isna().sum()  # missing values per column
```

- 🎬 拿到任何新数据集，这是第一件要运行的检查。

### dropna（删除缺失行）

*§4 · 🔴 · 讲义 w1l2 p.4 · 相关：past_exam*

`dropna()` 删除含缺失值的行，但返回的是**新的** DataFrame，原 df 不变。

```python
clean = df.dropna()
```

- ⚠️ 如果不把结果赋值回去，原数据什么都不会变。
- 💬 老师明确说这点会考期末。

### fillna（用均值填充缺失值）

*§5 · 🔴 · 讲义 w1l2 p.5 · 相关：past_exam*

另一种做法是填充缺失值，常用该列的均值。

```python
df["price"] = df["price"].fillna(df["price"].mean())
```

- `mean()` 默认跳过 NaN，所以得到的是已有数值的平均值。
- 💬 往年考试正好考过：有缺失值时均值是多少。

## 2. Assignment 1 task 2（作业一任务二）

### Cleaning the bike hire data（清洗 bike hire 数据）

*§6 · 🔴*（计分）

- 任务二：清洗 bike hire 数据集，并报告剩余多少次行程（trips）。
- 老师不会说明该删除哪些行，这需要自己判断，正是任务的重点。
- 要仔细阅读说明，尤其是关于重复行程（duplicate trips）的部分。

## 3. 课程安排

- 作业一（Assignment 1）第 4 周截止。（§6）

## 4. Next week preview: groupby（下周预告）

### groupby preview（groupby 预告）

*§8 · ⚪ · 讲义 w1l2 p.6*

- 下周学习 `groupby`：split, apply, combine。
- 作用：按类别汇总，例如每家 cafe 的总销售额。

## 5. 课程安排

- 下周开始 groupby，建议周一前先看 slides。（§8）

## 6. Missing values（缺失值）（接 1）

*接 [1. Missing values（缺失值）](w1l2-notes.md#1-missing-values缺失值)*

### NaN 不等于自身（NaN is not equal to itself）

*§9–§10 · 🔴 · 相关：past_exam*

- 🎬 `NaN` 不等于任何值，包括它自己。
- 因此 `x == NaN` 这样的判断永远是 False。
- 💬 老师说这也会考期末。

---

考前复习[📌 本节要点](w1l2-map.md#-本节要点)。
