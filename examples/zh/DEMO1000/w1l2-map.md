---
course: DEMO1000
lecture: w1l2
kind: map
generated_by: course-triage
content_hash: 387e5b3f286bdcfe0b4a72ab39c4bd3cf9dd435378aa3b7d4c9ceebab10fece9
---
# DEMO1000 · 第 1 周第 2 讲 · 讲次地图

> [!NOTE]
> **这张地图是预测**，根据这节课和课程材料生成，帮你决定先学什么；它不能代替系统学习，考试也可能有变化。
> 🔴 **重点**：很可能考，先学（拿不准时地图标 🔴）· 🟡 **了解**：知道是什么，有时间再深入 · ⚪ **低优先**：仍然可能考，最后学。⚪ 从来不是"可以跳过"。
> ⚠️ 表示程序没能核对的引用，见页面末尾。
> **你的标记会保留。** 觉得级别不对，就改级别列：换成别的符号，或者直接写 红、黄、白（也可以写 重点、了解、低优先）。某一节考到了，就加 📝 或者写"考"，后面跟考试名，用空格隔开（`红 考 Quiz 1`）。下次运行时程序会读出来、换回符号，纠正过的行自动加上 ✏️。

详细内容见[课堂笔记](w1l2-notes.md)。

| § | 时间 | 主题 | 级别 | 依据 | 摘要 | 去哪学 |
|---|---|---|---|---|---|---|
| §1 | 00:03 | 开场与上节回顾（Opening and recap） | ⚪ | 推断 | 开场并回顾上节内容（加载数据、日期），属于闲聊，无需学习。 | — |
| §2 | 00:18 | 缺失值 NaN 的含义（Missing values and NaN） | 🔴 | 往年考题（past_exam） | 缺失值在 pandas 中表示为 NaN（not a number），空单元格会被读成 NaN；NaN 是 float，所以含一个 NaN 的整数列会变成浮点列。 | w1l2 p.2 · [笔记](w1l2-notes.md#缺失值-nan-的含义missing-values-and-nan) |
| §3 | 00:44 | 检测缺失值 isna（Detecting missing values） | 🔴 | 练习/实验（lab2） | 用 df.isna() 找出缺失位置（缺失处为 True），再用 df.isna().sum() 统计每列的缺失值个数，这是处理新数据集的第一步。 | w1l2 p.3 · [笔记](w1l2-notes.md#用-isna-检测缺失值finding-missing-values-with-isna) |
| §4 | 01:03 | 删除缺失值 dropna（Dropping missing values） | 🔴 | 讲师原话 | df.dropna() 删除含缺失值的行，但返回的是新的 DataFrame，原 df 不变；不把结果赋值回去就什么都不会发生。 | w1l2 p.4 · [笔记](w1l2-notes.md#用-dropna-删除缺失值dropping-with-dropna) |
| §5 | 01:29 | 填充缺失值 fillna（Filling missing values） | 🔴 | 往年考题（past_exam） | 用 fillna 填充缺失值，常见做法是用列均值填充：df["price"].fillna(df["price"].mean())；mean() 默认跳过 NaN，只对已有的值求平均。 | w1l2 p.5 · [笔记](w1l2-notes.md#用-fillna-填充缺失值filling-with-fillna) |
| §6 | 01:56 | Assignment 1, task 2（计分） | 🔴 | 考核说明 | 作业 1（第 4 周截止）的任务 2：清洗自行车租赁数据集并报告剩余的行程数；讲师不会说明该删除哪些行，这需要自己判断；要仔细阅读说明，尤其是关于重复行程的部分。 | 本行 · [笔记](w1l2-notes.md#清洗自行车租赁数据cleaning-the-bike-hire-data) |
| §7 | 02:22 | 工作中的小故事（Personal anecdote） | ⚪ | 推断 | 讲师讲了自己第一份工作中因一个缺失值误删客户表一半数据的小故事，属于闲聊。 | — |
| §8 | 02:39 | 下周预告与幻灯片（Next week preview） | ⚪ | 推断 | 预告下周内容：groupby（分组汇总），例如按咖啡店统计总销售额，并建议周一前看一下幻灯片。 | w1l2 p.6 |
| §9 | 02:54 | NaN 不等于自身（NaN equality comparison） | 🔴 | 讲师原话 | NaN 不等于任何值，包括它自己，所以 x == NaN 永远为 False；判断缺失应使用 isna。 | 本行 · [笔记](w1l2-notes.md#nan-不等于自身nan-is-not-equal-to-itself) |
| §10 | 03:07 | 结束语（Closing） | 🔴 | 讲师原话 | 结束语，但讲师强调上一节关于 NaN 不等于自身的内容也会在期末考试中出现。 | — |

## 📌 本节要点

### 公式和规则

- df.isna().sum() 统计每列的缺失值个数；df.isna() 在缺失处为 True。（w1l2 p.3 · §3）
- df["price"] = df["price"].fillna(df["price"].mean())：用列均值填充缺失值。（w1l2 p.5 · §5）

### ⚠️ 易错

- 只写 df.dropna() 不赋值 → 要写 clean = df.dropna()，否则原 df 仍含缺失值。（w1l2 p.4 · §4）
- 用 x == NaN 判断缺失 → 用 isna() 判断，因为 NaN 不等于自身，该比较永远为 False。（§9）

### 🫥 易忘

- 一个 NaN 就会让整数列变成浮点列，因为 NaN 是 float。（w1l2 p.2 · §2）
- dropna() 返回新的 DataFrame，除非赋值回去，否则原 DataFrame 不变。（w1l2 p.4 · §4）
- mean() 默认跳过 NaN，所以 4.0、NaN、6.0 的均值是 5.0。（w1l2 p.5 · §5）
- 作业 1 任务 2：讲师不会说明该删除哪些行；要仔细阅读说明，尤其是关于重复行程的部分。（§6）
