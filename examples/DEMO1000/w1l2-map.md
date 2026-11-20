---
course: DEMO1000
lecture: w1l2
kind: map
generated_by: course-triage
content_hash: 6d03ce3122456b4d7f6335bdd9719af27ec51b098b257fef7df3e99e0a3a09ce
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
| §1 | 00:03 | Opening and recap of last lecture | ⚪ | Inferred | Opening chatter and a recap of last lecture (loading data, dates), with a remark that the quiz showed some students struggled with dates. | — |
| §2 | 00:18 | Missing values and NaN in pandas | 🔴 | Past exam (past_exam) | A missing cell is read as NaN (not a number), which is a float, so one NaN turns an integer column into floats. | w1l2 p.2 · [notes](w1l2-notes.md#missing-values-and-nan) |
| §3 | 00:44 | Detecting missing values with isna | 🔴 | Past exam (past_exam) | df.isna() gives True where a value is missing, and df.isna().sum() counts missing values per column; run it first on any new data set. | w1l2 p.3 · [notes](w1l2-notes.md#finding-missing-values-with-isna) |
| §4 | 01:03 | Removing rows with dropna | 🔴 | Lecturer | df.dropna() returns a new DataFrame and does not change the original unless you assign the result back (clean = df.dropna()). | w1l2 p.4 · [notes](w1l2-notes.md#dropping-rows-with-dropna) |
| §5 | 01:29 | Filling missing values with fillna | 🔴 | Past exam (past_exam) | fillna fills missing values, commonly with the column mean via df["price"].fillna(df["price"].mean()); mean() skips NaN by default, so it averages only the values present. | w1l2 p.5 · [notes](w1l2-notes.md#filling-missing-values-with-fillna) |
| §6 | 01:56 | Graded task walkthrough | 🔴 | Assessment info | Graded task walkthrough | Recording §6 |
| §7 | 02:22 | Story about deleting a customer table | ⚪ | Inferred | Anecdote about the lecturer deleting half a customer table over one missing value; no examinable content. | — |
| §8 | 02:39 | Next week preview and slides to read | 🟡 | Past exam (past_exam) | Next week covers groupby (split, apply, combine) to summarise by category, e.g. total sales for each cafe; read the slides before Monday. | w1l2 p.6 |

## 📌 Key points

### Formulas and rules

- df.isna() is True where a value is missing; df.isna().sum() gives the number of missing values per column. (w1l2 p.3 · §3)
- Fill missing prices with the column mean: df["price"] = df["price"].fillna(df["price"].mean()). (w1l2 p.5 · §5)
- clean = df.dropna() removes rows with missing values and returns a new DataFrame. (w1l2 p.4 · §4)

### ⚠️ Common mistakes

- Calling df.dropna() without assigning → assign the result back (clean = df.dropna() or df = df.dropna()), otherwise df still has the missing rows. (w1l2 p.4 · §4)

### 🫥 Easy to forget

- NB: one NaN turns an integer column into floats, because NaN is a float. (w1l2 p.2 · §2)
- NB: dropna() returns a new DataFrame; the original is unchanged unless you assign it back. (w1l2 p.4 · §4)
- NB: mean() skips NaN by default, so the mean of 4.0, NaN, 6.0 is the mean of the values present only. (w1l2 p.5 · §5)
