---
course: DEMO1000
lecture: w1l1
kind: map
generated_by: course-triage
content_hash: 9c593a314af4e7d80687afbb39c9741d66181f39ed5e6fb9722489d0795b7fd7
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
| §1 | 00:03 | Greetings and small talk | ⚪ | Inferred | Greetings and small talk about the rain before the first DEMO1000 lecture starts. | — |
| §2 | 00:19 | Slides availability | ⚪ | Inferred | Logistics: the slides are uploaded to the course page after every lecture. | This row |
| §3 | 00:30 | Course assessment: quizzes and final exam | 🟡 | Assessment info (outline) | Weekly quizzes (20%) close Wednesday 11:59 am with no extensions, Assignment 1 is 20% and due week 4, and the final exam is 60% and a hurdle needing at least 40% of the exam to pass. | This row |
| §4 | 00:58 | Loading data with pandas read_csv | 🔴 | Practice/lab (lab1) | pd.read_csv(path) returns a DataFrame and by default the first row becomes the column names (header=0). | w1l1 p.2 · [notes](w1l1-notes.md#reading-a-csv-with-read_csv) |
| §5 | 01:27 | Inspecting data: head, info, describe | 🟡 | Lecturer | After loading, inspect with df.head() (first five rows), df.info() (column types and non-null counts) and df.describe() (summary statistics of numeric columns); just know these exist. | w1l1 p.3 · [notes](w1l1-notes.md#inspecting-data-head-info-describe) |
| §6 | 01:51 | Parsing date columns | 🔴 | Lecturer | Date columns stay as text unless you pass parse_dates=["date"] to read_csv; otherwise sorting by date sorts alphabetically and gives wrong answers. | w1l1 p.4 · [notes](w1l1-notes.md#parsing-date-columns) |
| §7 | 02:17 | Selecting rows with loc and iloc | 🔴 | Past exam (past_exam) | df.loc[a:b] selects by label and includes the end label, while df.iloc[a:b] selects by position and excludes the end. | w1l1 p.5 · [notes](w1l1-notes.md#selecting-rows-with-loc-and-iloc) |
| §8 | 02:44 | Question: reading Excel files | ⚪ | Lecturer | read_excel works like read_csv but needs an extra package installed; in this course every data set is CSV. | This row · [notes](w1l1-notes.md#reading-excel-files) |
| §9 | 03:03 | Checking df.shape around row changes | 🔴 | Lecturer | Check df.shape before and after any operation that changes the rows; if the row count changes unexpectedly, find out why. | This row · [notes](w1l1-notes.md#check-dfshape-around-row-changes) |
| §10 | 03:24 | Closing remarks | ⚪ | Inferred | Closing remark: the next class is on Thursday. | — |

## 📌 Key points

### Formulas and rules

- pd.read_csv("file.csv") returns a DataFrame; the first row becomes the column names (header=0). (w1l1 p.2 · §4)
- df.head() shows the first five rows; df.info() shows column types and non-null counts; df.describe() gives summary statistics of numeric columns. (w1l1 p.3 · §5)
- pd.read_csv("cafe_sales.csv", parse_dates=["date"]) parses the date column. (w1l1 p.4 · §6)
- df.loc[a:b] selects by label; df.iloc[a:b] selects by position. (w1l1 p.5 · §7)

### ⚠️ Common mistakes

- Reading a date column without parse_dates and sorting it → pass parse_dates=["date"] so sorting is by date and not alphabetical text order. (w1l1 p.4 · §6)
- Treating loc and iloc as the same → loc uses labels, iloc uses positions (0, 1, 2, ...). (w1l1 p.5 · §7)

### 🫥 Easy to forget

- Date columns stay as text unless you pass parse_dates. (w1l1 p.4 · §6)
- loc slices include the end label; iloc slices do not (e.g. with labels 10,20,30,40, loc[10:30] gives 3 rows and iloc[0:2] gives 2 rows). (w1l1 p.5 · §7)
- Check df.shape before and after any operation that changes the rows; if the row count changes unexpectedly, find out why (not on the slides, said in class as exam material). (§9)
- The final exam is a hurdle: at least 40% of the exam mark is needed to pass the course; quizzes close Wednesday 11:59 am with no extensions. (outline p.1 · §3)
