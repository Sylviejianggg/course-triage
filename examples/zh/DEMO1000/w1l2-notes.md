---
course: DEMO1000
lecture: w1l2
kind: notes
generated_by: course-triage
content_hash: 14b0015a0fc5bbe6af8defb21df2b60fd8fef8ca8bd842c6604d13f0c7325f06
---
# DEMO1000 · 第 1 周第 2 讲 · 课堂笔记

> [!NOTE]
> **AI 写的课堂笔记**，按课上的顺序。可能有错：重要的地方请对照讲义和录播。
> 💬 讲师强调 · ⚠️ 易错 · 🎬 课上讲了、讲义上没有

先看[讲次地图](w1l2-map.md)，决定先学什么。

## 0. 课程安排和考核

- 01:56 · §6：[3. 课程安排](w1l2-notes.md#3-课程安排)
- 02:39 · §8：[5. 课程安排](w1l2-notes.md#5-课程安排)
- 03:07 · §10：[7. 课程安排](w1l2-notes.md#7-课程安排)

## 1. Missing values in pandas（pandas 中的缺失值）

*后面接着讲：[6. Missing values in pandas（pandas 中的缺失值）（接 1）](w1l2-notes.md#6-missing-values-in-pandaspandas-中的缺失值接-1)*

### NaN（缺失值）and float columns（浮点列）

*§2 · 🔴 · 讲义 w1l2 p.2 · 相关：lab2*

- pandas 中的缺失值（missing value）是 `NaN`，意思是 "not a number"（非数字）。
- 文件中的**空单元格**会被读成 `NaN`。
- `NaN` 本身是 **float**（浮点数）。
- ⚠️ 因此，只要整数列中有一个 `NaN`，整列就会变成 float。
- 🎬 老师提到，这一点会在 lab 2 中遇到，要留意。

### isna() to detect missing values（检测缺失值）

*§3 · 🔴 · 讲义 w1l2 p.3 · 相关：lab2*

`isna()` 在缺失处返回 True；再接 `sum()` 可统计每列缺失值的数量。

```python
df.isna()  # True where missing
df.isna().sum()  # missing values per column
```

- 🎬 💬 拿到任何新数据集，这是要运行的第一步。

### dropna() returns a new DataFrame（删除缺失行）

*§4 · 🔴 · 讲义 w1l2 p.4 · 相关：past_exam*

用 `dropna()` 删除含缺失值的行。

```python
clean = df.dropna()
```

- ⚠️ `dropna()` **不会修改**原来的 DataFrame，而是返回一个新的；如果不把结果赋值回去，原数据保持不变。
- 💬 老师明确说这一点会考期末。

### fillna() with the mean（用均值填充）

*§5 · 🔴 · 讲义 w1l2 p.5 · 相关：past_exam*

另一种做法是填充缺失值，常用该列的均值。

```python
df["price"] = df["price"].fillna(df["price"].mean())
```

- `mean()` 默认**跳过** NaN，所以得到的是已有数值的平均值。
- 💬 往年考试正好考过：有缺失值时均值是多少。

## 2. Assignment 1 task 2（作业一任务二）

### Cleaning the bike hire data（清洗 bike hire 数据）

*§6 · 🔴 · 相关：outline*（计分）

- 作业一第 4 周截止。
- 任务二：清洗 bike hire 数据集，并报告剩下多少次行程（trips）。
- 老师**不会**告诉你该删除哪些行，判断本身就是任务的要点。
- 要仔细阅读说明（specification），尤其是关于重复行程（duplicate trips）的部分。

## 3. 课程安排

- 作业一（Assignment 1）第 4 周截止。（§6）

## 4. Next week preview（下周预告）

### groupby preview（groupby 预告）

*§8 · ⚪ · 讲义 w1l2 p.6*

- 下周开始讲 `groupby`：split, apply, combine。
- 🎬 它可以按类别汇总，例如每家 cafe 的总销售额。

## 5. 课程安排

- 下周开始讲 groupby；建议周一之前先看一下 slides。（§8）

## 6. Missing values in pandas（pandas 中的缺失值）（接 1）

*接 [1. Missing values in pandas（pandas 中的缺失值）](w1l2-notes.md#1-missing-values-in-pandaspandas-中的缺失值)*

### NaN is not equal to itself（NaN 不等于自身）

*§9–§10 · 🔴 · 相关：past_exam*

- 🎬 NaN 不等于任何值，包括它自己。
- 因此 `x == NaN` 这样的判断**永远是 False**，不能用它来检测缺失值（应使用 `isna()`）。
- 💬 老师说这一点也会考期末。

## 7. 课程安排

- NaN 相关内容（drop 不修改原数据、NaN 不等于自身）会出现在期末考试中。（§10）

---

考前复习[📌 本节要点](w1l2-map.md#-本节要点)。
