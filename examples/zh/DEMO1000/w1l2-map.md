---
course: DEMO1000
lecture: w1l2
kind: map
generated_by: course-triage
content_hash: 5e680e49abde20f0bcd84401958344136ca16b048303bb22684eec194982b6cc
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
| §1 | 00:03 | Recap of last time（上节课回顾） | ⚪ | 推断 | 回顾上节课：加载数据并查看数据，提到了日期（dates）相关内容，没有新知识点。 | — |
| §2 | 00:18 | Missing values and NaN（缺失值与NaN） | 🔴 | 练习/实验（lab2） | 空单元格在 pandas 中读作 NaN（非数值），NaN 属于 float，因此只要有一个 NaN，整数列（integer column）就会变成 float 列；Lab 2 会遇到这一点。 | w1l2 p.2 · [笔记](w1l2-notes.md#nan缺失值的表示) |
| §3 | 00:44 | Detecting missing values with isna（用isna检测缺失值） | 🔴 | 往年考题（past_exam） | 用 df.isna() 找出缺失位置（缺失处为 True），再链式调用 .sum() 得到每列的缺失值个数；这是处理新数据集时首先要运行的检查，往年考题 Q3 用到了 df.isna().sum().sum()。 | w1l2 p.3 · [笔记](w1l2-notes.md#isna-detection用-isna-检测缺失值) |
| §4 | 01:03 | Removing rows with dropna（用dropna删除行） | 🔴 | 讲师原话 | dropna() 用来删除含缺失值的行，但它返回新的 DataFrame，不会修改原数据；不把结果赋值回去就什么都没变。讲师明确说会考。 | w1l2 p.4 · [笔记](w1l2-notes.md#dropna-removing-rows用-dropna-删除含缺失值的行) |
| §5 | 01:29 | Filling missing values with fillna（用fillna填充缺失值） | 🔴 | 往年考题（past_exam） | 用 fillna() 填充缺失值，常见做法是用列的 mean() 填充；mean() 默认跳过 NaN，所以结果是已有数值的平均值。往年考题 Q2 考过含 NaN 时的平均值。 | w1l2 p.5 · [笔记](w1l2-notes.md#fillna-filling-with-the-mean用-fillna-填充缺失值) |
| §6 | 01:56 | 计分作业讲解 | 🔴 | 考核说明 | 计分作业讲解 | 录播 §6 |
| §7 | 02:22 | Personal story about deleted data（删除数据的个人故事） | ⚪ | 推断 | 讲师讲了自己第一份工作中因一个缺失值删掉半张客户表的个人故事，没有考点。 | — |
| §8 | 02:39 | Next week: groupby preview（下周预告：分组汇总） | 🟡 | 往年考题（past_exam） | 下周预告：groupby（分组）可按类别汇总，例如每个 cafe 的总 sales；建议周一前先看 slides。往年考题 Q4 考过这种写法。 | w1l2 p.6 · [笔记](w1l2-notes.md#groupby-preview分组汇总预告) |

## 📌 本节要点

### 公式和规则

- df.isna() 在缺失处返回 True；df.isna().sum() 给出每列的 missing values（缺失值）个数；df.isna().sum().sum() 给出整个表的缺失总数。（w1l2 p.3 · §3）
- clean = df.dropna() 删除含缺失值的行并返回新的 DataFrame（数据框）。（w1l2 p.4 · §4）
- df["price"] = df["price"].fillna(df["price"].mean()) 用列均值填充缺失值，并把结果赋值回原列。（w1l2 p.5 · §5）

### ⚠️ 易错

- 只写 df.dropna() 就以为 df 里的缺失行已被删除 → dropna() 返回新对象，必须赋值回去，如 df = df.dropna() 或 clean = df.dropna()。（w1l2 p.4 · §4）

### 🫥 易忘

- NB：只要有一个 NaN，整数列就会变成 float 列，因为 NaN 本身是 float。（w1l2 p.2 · §2）
- NB：dropna() 返回新的 DataFrame；除非赋值回去，否则原 DataFrame 不变（往年考题 Q3：原 df 仍含缺失值）。（w1l2 p.4 · §4）
- NB：mean() 默认跳过 NaN，例如 4.0, NaN, 6.0 的均值是 5.0，而不是 NaN。（w1l2 p.5 · §5）
