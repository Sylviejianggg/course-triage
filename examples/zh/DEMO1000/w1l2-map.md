---
course: DEMO1000
lecture: w1l2
kind: map
generated_by: course-triage
content_hash: 64ed07101e2447c7907a83b9b9daddd9ada5502fdd901b361b12c41ed45f0887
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
| §1 | 00:03 | Recap and quiz remark（回顾与小测评论） | ⚪ | 推断 | 课程开场，回顾上节课加载数据和日期内容，并提到小测中有人在日期上出错。 | — |
| §2 | 00:18 | Missing values, NaN（缺失值） | 🔴 | 练习/实验（lab2） | 缺失值在 pandas 中是 NaN（not a number，非数字），空单元格会被读成 NaN，NaN 是 float，所以含一个 NaN 的整数列会变成 float 列。 | w1l2 p.2 · [笔记](w1l2-notes.md#nan缺失值and-float-columns浮点列) |
| §3 | 00:44 | Detecting missing values with isna（检测缺失值） | 🔴 | 往年考题（past_exam） | 用 df.isna() 找出缺失位置（缺失处为 True），再用 df.isna().sum() 统计每列缺失值数量，这是处理新数据集的第一步。 | w1l2 p.3 · [笔记](w1l2-notes.md#isna-to-detect-missing-values检测缺失值) |
| §4 | 01:03 | Dropping rows with dropna（删除缺失行） | 🔴 | 讲师原话 | df.dropna() 返回新的 DataFrame，不会修改原 df；如果不把结果赋值回去，原数据不变，期末考试会考这一点。 | w1l2 p.4 · [笔记](w1l2-notes.md#dropna-returns-a-new-dataframe删除缺失行) |
| §5 | 01:29 | Filling with fillna and the mean（填充缺失值） | 🔴 | 往年考题（past_exam） | 用 fillna 填充缺失值，常用列的 mean() 来填；mean() 默认跳过 NaN，所以是已有数值的平均值，往年考试考过。 | w1l2 p.5 · [笔记](w1l2-notes.md#fillna-with-the-mean用均值填充) |
| §6 | 01:56 | Assignment 1, task 2（作业一任务二）（计分） | 🔴 | 考核说明 | 作业一（Assignment 1，第 4 周截止）的任务二：清洗 bike hire 数据集并报告剩余多少次行程；老师不会说明该删哪些行，这需要自己判断；要仔细阅读说明，尤其是关于重复行程（duplicate trips）的部分。 | 本行 · [笔记](w1l2-notes.md#cleaning-the-bike-hire-data清洗-bike-hire-数据) |
| §7 | 02:22 | Story about deleting a table（删表的故事） | ⚪ | 推断 | 老师讲了自己第一份工作中因为一个缺失值误删半张客户表的故事，只是闲聊。 | — |
| §8 | 02:39 | Next week: groupby preview（下周预告） | ⚪ | 推断 | 下周预告：groupby 可按类别汇总，例如每家 cafe 的总销售额，建议周一前先看slides。 | w1l2 p.6 · [笔记](w1l2-notes.md#groupby-previewgroupby-预告) |
| §9 | 02:54 | NaN is not equal to itself（NaN 不等于自身） | 🔴 | 讲师原话 | NaN 不等于任何值，包括它自己，所以 x == NaN 的判断永远是 False；老师说这个也会考期末。 ⚠️ | 本行 · [笔记](w1l2-notes.md#nan-is-not-equal-to-itselfnan-不等于自身) |
| §10 | 03:07 | Closing（结束语） | ⚪ | 推断 | 结束语，感谢大家，仅提醒上一节的 NaN 内容也会考。 | — |

## 📌 本节要点

### 公式和规则

- df.isna().sum() 统计每列缺失值个数；df.isna().sum().sum() 得到整个 DataFrame 的缺失值总数。（w1l2 p.3 · §3）
- 用均值填充：df["price"] = df["price"].fillna(df["price"].mean())。（w1l2 p.5 · §5）

### ⚠️ 易错

- 直接调用 df.dropna() 却不赋值 → 要写 clean = df.dropna()，或把结果赋值回 df。（w1l2 p.4 · §4）

### 🫥 易忘

- 一个 NaN 会让整数列（integer column）变成 float 列，因为 NaN 是 float。（w1l2 p.2 · §2）
- dropna() 返回新的 DataFrame，除非赋值回去，否则原 df 不变（过去试题 Question 3：df 仍含缺失行）。（w1l2 p.4 · §4）
- mean() 默认跳过 NaN，所以 4.0、NaN、6.0 的均值是 5.0（过去试题 Question 2）。（w1l2 p.5 · §5）
- NaN 不等于任何值，包括它自己，所以 x == NaN 永远是 False，应该用 isna() 检测。（§9）
- 作业一任务二：老师不会说明该删哪些行，需要自己判断；要仔细阅读说明中关于 duplicate trips 的部分。（§6）

## 未核对的引用

程序没能核对下面这些（原因保持英文），阅读时请留意。

- §9: evidence: line 30 is in §10, not §9
