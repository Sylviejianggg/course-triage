---
course: DEMO1000
lecture: w1l2
kind: notes
generated_by: course-triage
content_hash: 58bd8f090cc3719cec41f1682743f576616236dc0908999ac9b01fa39f016fe2
---
# DEMO1000 · 第 1 周第 2 讲 · 课堂笔记

> [!NOTE]
> **AI 写的课堂笔记**，按课上的顺序。可能有错：重要的地方请对照讲义和录播。
> 💬 讲师强调 · ⚠️ 易错 · 🎬 课上讲了、讲义上没有

先看[讲次地图](w1l2-map.md)，决定先学什么。

## 0. 课程安排和考核

- 01:56 · §6、§8：[4. 课程安排](w1l2-notes.md#4-课程安排)

## 1. 缺失值的表示与检测（Missing values: NaN and detection）

*后面接着讲：[5. 缺失值的表示与检测（Missing values: NaN and detection）（接 1）](w1l2-notes.md#5-缺失值的表示与检测missing-values-nan-and-detection接-1)*

### 缺失值 NaN 的含义（Missing values and NaN）

*§2 · 🔴 · 讲义 w1l2 p.2 · 相关：lab2*

- 在 pandas 中，缺失值表示为 `NaN`（not a number，“不是一个数”）。
- 文件中的空单元格会被读成 `NaN`。
- `NaN` 本身是浮点数（float）。
- ⚠️ 只要整数列里有一个 `NaN`，整列就会变成浮点列。
- 🎬 讲师提示：这一点会在 lab2 中遇到，要留意。

### 用 isna 检测缺失值（Finding missing values with isna）

*§3 · 🔴 · 讲义 w1l2 p.3*

`isna()` 在缺失处返回 True；再接 `sum()` 可统计每列缺失值个数。

```python
df.isna()  # True where missing
df.isna().sum()  # missing values per column
```

🎬 讲师强调：这是处理任何新数据集时应首先运行的操作。

## 2. 处理缺失值（Handling missing values）

### 用 dropna 删除缺失值（Dropping with dropna）

*§4 · 🔴 · 讲义 w1l2 p.4 · 相关：outline*

`dropna()` 删除含缺失值的行。

```python
clean = df.dropna()
```

- ⚠️ `dropna()` 返回的是新的 DataFrame，原来的 df 不变；如果不把结果赋值回去，什么都不会发生。
- 💬 讲师保证这个陷阱会出现在期末考试中。

### 用 fillna 填充缺失值（Filling with fillna）

*§5 · 🔴 · 讲义 w1l2 p.5 · 相关：past_exam*

另一种做法是填充缺失值，常见的是用该列的均值填充。

```python
df["price"] = df["price"].fillna(df["price"].mean())
```

- `mean()` 默认跳过 `NaN`，所以得到的是已有值的均值。
- 💬 往年试卷恰好考过：有缺失值时均值是多少。

## 3. 作业1 任务2（Assignment 1, task 2）

### 清洗自行车租赁数据（Cleaning the bike hire data）

*§6 · 🔴*（计分）

- 任务：清洗自行车租赁（bike hire）数据集，并报告剩余的行程数。
- 讲师不会说明该删除哪些行，决定删除哪些行正是这个任务的要点，需要自己判断。
- 提醒：仔细阅读任务说明，尤其是关于重复行程（duplicate trips）的部分。

## 4. 课程安排

- 作业1（Assignment 1）第4周截止。（§6）
- 下周开始讲 groupby，请在周一前看一下幻灯片。（§8）

## 5. 缺失值的表示与检测（Missing values: NaN and detection）（接 1）

*接 [1. 缺失值的表示与检测（Missing values: NaN and detection）](w1l2-notes.md#1-缺失值的表示与检测missing-values-nan-and-detection)*

### NaN 不等于自身（NaN is not equal to itself）

*§9–§10 · 🔴 · 相关：past_exam*

- `NaN` 不等于任何值，包括它自己，所以像 `x == NaN` 这样的判断永远为 False。
- ⚠️ 判断是否缺失不能用 `==`，应使用 `isna`。
- 💬 讲师说明这一点也会出现在期末考试中。

---

考前复习[📌 本节要点](w1l2-map.md#-本节要点)。
