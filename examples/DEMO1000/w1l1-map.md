---
course: DEMO1000
lecture: w1l1
kind: map
generated_by: course-triage
content_hash: 49d95dba24224bc0e6568bb6c105c08593650dbd22669425c5bfaeb1da0c874a
---
# DEMO1000 · Week 1, lecture 1: map

> [!NOTE]
> **This map is a prediction**, made from the lecture and the course materials. It helps you decide what to study first; it does not replace studying the course, and exams can change.
> 🔴 **Key**: likely to be examined, study first (when unsure, the map says red) · 🟡 **Know**: know the idea, go deeper if there is time · ⚪ **Low priority**: may still be examined, study last. ⚪ never means "skip".
> ⚠️ marks a reference the program could not verify; see the end of the page.
> **Your marks are kept.** To correct a level, change it in the Level column: another symbol, or just the word red, yellow or white. Once a § was examined, add 📝 or the word exam, then the assessment's name (`red exam Quiz 1`). The next run reads them, writes the symbols back and adds ✏️ to the rows you corrected.

Study it in the [lecture notes](w1l1-notes.md).

| § | Time | Topic | Level | Basis | Summary | Where to study |
|---|---|---|---|---|---|---|
| §1 | 00:03 | Greetings and welcome | ⚪ | Inferred | Greetings and welcome to DEMO1000, plus small talk about the rain. | — |
| §2 | 00:19 | Slides availability | ⚪ | Inferred | Slides are uploaded to the course page after every lecture. | This row |
| §3 | 00:30 | Course assessment: quizzes and final exam | ⚪ | Assessment info (outline) | Weekly quizzes (20%) close Wednesday 11:59 am with no extensions, Assignment 1 is 20%, and the final exam is 60% with a hurdle of at least 40% of the exam to pass. | This row |
| §4 | 00:58 | Loading data with pandas read_csv | 🔴 | Practice/lab (lab1) | Load a CSV with pd.read_csv(path), which returns a DataFrame whose column names come from the first row (header=0). | w1l1 p.2, 6 · [notes](w1l1-notes.md#loading-a-csv-with-pdread_csv) |
| §5 | 01:27 | Inspecting a data frame: head, info, describe | 🟡 | Lecturer | Inspect data first with df.head() (first five rows), df.info() (column types and non-null counts) and df.describe() (statistics of numeric columns); only know that they exist. | w1l1 p.3, 6 · [notes](w1l1-notes.md#inspecting-a-dataframe-head-info-describe) |
| §6 | 01:51 | Parsing dates when reading CSV | 🔴 | Lecturer | Date columns stay as text unless you pass parse_dates=["date"] to read_csv, otherwise sorting by date sorts alphabetically and gives wrong answers. | w1l1 p.4, 6 · [notes](w1l1-notes.md#parsing-dates-with-parse_dates) |
| §7 | 02:17 | Selecting rows with loc and iloc | 🔴 | Past exam (past_exam) | df.loc selects by label and includes the end of the slice, while df.iloc selects by position and excludes the end. | w1l1 p.5, 6 · [notes](w1l1-notes.md#selecting-rows-loc-vs-iloc) |
| §8 | 02:44 | Question: reading Excel files | ⚪ | Lecturer | read_excel works like read_csv but needs an extra package installed; all data sets in this course are CSV. | This row · [notes](w1l1-notes.md#reading-excel-files) |
| §9 | 03:03 | Checking df.shape around row operations | 🔴 | Lecturer | Not on the slides: check df.shape before and after any operation that changes rows, and if the row count changes unexpectedly, find out why. | This row · [notes](w1l1-notes.md#check-dfshape-around-row-operations) |
| §10 | 03:24 | Sign-off | ⚪ | Inferred | Sign-off; the next class is on Thursday. | — |

## 📌 Key points

### Formulas and rules

- pd.read_csv("cafe_sales.csv") returns a DataFrame; the first row becomes the column names (header=0). (w1l1 p.2 · §4)
- df.head() shows the first five rows; df.info() shows column types and non-null counts; df.describe() gives summary statistics of numeric columns. (w1l1 p.3 · §5)
- pd.read_csv("cafe_sales.csv", parse_dates=["date"]) parses the date column. (w1l1 p.4 · §6)
- df.loc[a:b] selects by label; df.iloc[a:b] selects by position. (w1l1 p.5 · §7)

### ⚠️ Common mistakes

- Sorting by a date column without parse_dates (sorts text alphabetically) → pass parse_dates=["date"] so it sorts in date order. (w1l1 p.4 · §6)
- Treating df.loc[a:b] like df.iloc[a:b] on the end of the slice → loc includes the end label, iloc excludes the end position. (w1l1 p.5 · §7)

### 🫥 Easy to forget

- Note: date columns stay as text unless you pass parse_dates. (w1l1 p.4 · §6)
- NB: loc slices include the end label; iloc slices do not. (w1l1 p.5 · §7)
- Check df.shape before and after any operation that changes rows; if the row count changes unexpectedly, find out why (said in class, not on the slides). (§9)
