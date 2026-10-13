---
course: DEMO1000
lecture: w1l1
kind: notes
generated_by: course-triage
content_hash: 1c65159a295e78b7251c9829dc9693949f209d6895ab990a144044ca4fe92709
---
# DEMO1000 · Week 1, lecture 1: notes

> [!NOTE]
> **AI-written notes** of this lecture, in lecture order. They may contain mistakes: check the slides and the recording for anything that matters.
> 💬 stressed by the lecturer · ⚠️ common mistake · 🎬 said in class, not on the slides

Triage it with the [lecture map](w1l1-map.md).

## 0. Course logistics & assessment

- Slides are uploaded to the course page after every lecture. (§2)
- A quiz runs every week and closes Wednesday at 11:59 am. (§3)
- The final exam is worth 60% and is a hurdle: you need 40% of the exam to pass the course. (§3)
- Everything about assessment is in the course outline; read it this week. (§3)
- In lab 1 you will load the cafe sales file with read_csv; be able to do it without looking. (§4)
- Next class is on Thursday. (§10)

## 1. Loading and inspecting data

### Reading a CSV with pd.read_csv

*§4 · 🔴 · slides w1l1 p.2 · related: lab1*

- Use pandas: `import pandas as pd`, then `df = pd.read_csv("cafe_sales.csv")`.
- You give it a path and it returns a `DataFrame`.
- By default the first row of the file becomes the column names (`header=0`).
- 🎬 You will load the cafe sales file this way in lab 1, so be able to do it without looking it up.

### Inspecting data: head, info, describe

*§5 · 🟡 · slides w1l1 p.3*

Look at the data before doing anything else.
- `df.head()`: first five rows.
- `df.info()`: column types and non-null counts (shows how many values are missing).
- `df.describe()`: summary statistics of the numeric columns.
- 🎬 No need to memorise every option; just know these exist.

### Parsing date columns with parse_dates

*§6 · 🔴 · slides w1l1 p.4*

- 💬 A date column stays as plain text when read from a CSV unless you ask pandas to parse it.
- Pass the column name: `df = pd.read_csv("cafe_sales.csv", parse_dates=["date"])`.
- ⚠️ If you forget, sorting by date sorts the text alphabetically and gives wrong answers.
- 🎬 The lecturer said this catches people every year.

### Selecting rows: loc vs iloc

*§7 · 🔴 · slides w1l1 p.5 · related: past_exam*

| | selects by | end of slice |
|---|---|---|
| `df.loc[a:b]` | label | included |
| `df.iloc[a:b]` | position (0, 1, 2, ...) | excluded |

- 💬 ⚠️ `loc` slices include the end label; `iloc` slices do not.
- 🎬 Last year's exam had a question that only made sense if you knew this difference.

### Reading Excel files

*§8 · ⚪*

- 🎬 `read_excel` works the same way as `read_csv`, but needs an extra package installed.
- In this course every data set is CSV, so you don't need it.

### Check df.shape around row-changing operations

*§9 · 🔴*

- 🎬 Not on the slides. 💬 Said to be on the final.
- Check `df.shape` before and after any operation that changes the rows.
- If the number of rows changes unexpectedly, stop and find out why.

---

Before an exam, review the [📌 key points](w1l1-map.md#-key-points).
