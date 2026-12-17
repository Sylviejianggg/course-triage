---
course: DEMO1000
lecture: w1l2
kind: map
generated_by: course-triage
content_hash: 8c7655f5c7f1b6a2e78f4856ad3bee692a65518b28af7bd57795ef64980a0dce
---
# DEMO1000 · Week 1, lecture 2: map

> [!NOTE]
> **This map is a prediction**, made from the lecture and the course materials. It helps you decide what to study first; it does not replace studying the course, and exams can change.
> 🔴 **Key**: likely to be examined, study first (when unsure, the map says red) · 🟡 **Know**: know the idea, go deeper if there is time · ⚪ **Low priority**: may still be examined, study last. ⚪ never means "skip".
> ⚠️ marks a reference the program could not verify; see the end of the page.
> **Your marks are kept.** To correct a level, change it in the Level column: another symbol, or just the word red, yellow or white. Once a § was examined, add 📝 or the word exam, then the assessment's name (`red exam Quiz 1`). The next run reads them, writes the symbols back and adds ✏️ to the rows you corrected.

Study it in the [lecture notes](w1l2-notes.md).

| § | Time | Topic | Level | Basis | Summary | Where to study |
|---|---|---|---|---|---|---|
| §1 | 00:03 | Greeting and recap of last lecture | ⚪ | Inferred | Greeting and a recap of last lecture (loading data, dates); no new content. | — |
| §2 | 00:18 | Missing values and NaN in pandas | 🔴 | Past exam (past_exam) | A missing value (empty cell) is read as NaN, which is a float, so one NaN turns an integer column into floats. | w1l2 p.2 · [notes](w1l2-notes.md#what-a-missing-value-is-nan) |
| §3 | 00:44 | Detecting missing values with isna | 🔴 | Practice/lab (lab2) | df.isna() gives True where a value is missing, and df.isna().sum() counts missing values per column; run it first on any new data set. | w1l2 p.3 · [notes](w1l2-notes.md#finding-missing-values-with-isna) |
| §4 | 01:03 | Removing rows with dropna | 🔴 | Lecturer | df.dropna() returns a new DataFrame and does not change the original, so you must assign the result back. | w1l2 p.4 · [notes](w1l2-notes.md#dropping-rows-with-dropna) |
| §5 | 01:29 | Filling missing values with fillna and mean | 🔴 | Lecturer | fillna fills missing values, commonly with the column mean, and mean() skips NaN by default so it is the mean of the values present. | w1l2 p.5 · [notes](w1l2-notes.md#filling-missing-values-with-fillna-and-the-mean) |
| §6 | 01:56 | Assignment 1, task 2 (Graded) | 🔴 | Assessment info | Assignment 1 (due week 4, worth 20%): in task 2 you clean the bike hire data set and report how many trips are left; the lecturer will not say which rows to drop, as deciding that is the point of the task, and says to read the specification carefully, especially the part about duplicate trips. | This row · [notes](w1l2-notes.md#assignment-1-task-2-cleaning-the-bike-hire-data) |
| §7 | 02:22 | Story about deleting a customer table | ⚪ | Inferred | Personal story about deleting half a customer table because of one missing value; no exam content. | — |
| §8 | 02:39 | Next week: groupby and slides | 🟡 | Past exam (past_exam) | Next week covers groupby, which summarises by category (for example total sales for each cafe); look at the slides before Monday. | w1l2 p.6 · [notes](w1l2-notes.md#preview-groupby) |
| §9 | 02:54 | NaN is not equal to itself | 🔴 | Lecturer | NaN is not equal to anything, not even itself, so a test like x == NaN is always False. | This row · [notes](w1l2-notes.md#nan-is-not-equal-to-itself) |

## 📌 Key points

### Formulas and rules

- df.isna() is True where a value is missing; df.isna().sum() gives the number of missing values per column. (w1l2 p.3 · §3)
- clean = df.dropna() returns a new DataFrame with the rows containing missing values removed. (w1l2 p.4 · §4)
- df["price"] = df["price"].fillna(df["price"].mean()) fills missing prices with the column mean. (w1l2 p.5 · §5)

### ⚠️ Common mistakes

- Calling df.dropna() without assigning the result and expecting df to change → assign it back (df = df.dropna()) or use the returned DataFrame. (w1l2 p.4 · §4)

### 🫥 Easy to forget

- One NaN turns an integer column into floats, because NaN is a float. (w1l2 p.2 · §2)
- dropna() returns a new DataFrame; the original is unchanged unless you assign it back. (w1l2 p.4 · §4)
- mean() skips NaN by default, so the mean of 4.0, NaN, 6.0 is 5.0. (w1l2 p.5 · §5)
- NaN is not equal to anything, not even itself, so x == NaN is always False. (§9)
- Assignment 1 task 2: the lecturer will not say which rows to drop; read the specification carefully, especially the part about duplicate trips. Due week 4. (§6)
