---
course: DEMO1000
lecture: w1l1
kind: notes
generated_by: course-triage
content_hash: 20ffde39f5c50617d6949ae6c19411868e6cc94ebad9fc4cfec95bdced34101f
---
# DEMO1000 · Week 1, lecture 1: notes

> [!NOTE]
> **AI-written notes** of this lecture, in lecture order. They may contain mistakes: check the slides and the recording for anything that matters.
> 💬 stressed by the lecturer · ⚠️ common mistake · 🎬 said in class, not on the slides

Triage it with the [lecture map](w1l1-map.md).

## 0. Course logistics & assessment

- 00:19 · §2–§3: [1. Course logistics](w1l1-notes.md#1-course-logistics)
- 00:58 · §4: [2. Loading and inspecting data](w1l1-notes.md#course-logistics-4)

## 1. Course logistics

- Slides are uploaded to the course page after every lecture. (§2)
- A quiz runs every week and closes Wednesday at 11:59 am. (§3)
- The final exam is worth 60% and is a hurdle: you need at least 40% of the exam to pass the course. (§3)
- Everything about assessment is in the course outline; read it this week. (§3)

## 2. Loading and inspecting data

### Reading a CSV with read_csv

*§4 · 🔴 · slides w1l1 p.2 · related: lab1*

Use pandas to load a data set. `read_csv` takes a path and returns a `DataFrame`.

```python
import pandas as pd

df = pd.read_csv("cafe_sales.csv")
```

- By default the first row of the file becomes the column names (`header=0`).
- 🎬 In lab 1 you load the cafe sales file this way; be able to do it without looking.

### Course logistics (§4)

- In lab 1 you will load the cafe sales file with read_csv; be able to do it without looking. (§4)

### Inspecting data: head, info, describe

*§5 · 🟡 · slides w1l1 p.3*

Look at the data before doing anything else.

- `df.head()` shows the first five rows.
- `df.info()` shows column types and non-null counts (so how many values are missing).
- `df.describe()` gives summary statistics of the numeric columns.

🎬 You do not need to memorise every option; just know these exist.

### Parsing date columns

*§6 · 🔴 · slides w1l1 p.4*

A date column stays as plain text unless you ask pandas to parse it. Pass `parse_dates` with the column name:

```python
df = pd.read_csv("cafe_sales.csv", parse_dates=["date"])
```

⚠️ 💬 If you forget, sorting by date sorts the text alphabetically and your answer will be wrong. The lecturer said this catches people every year.

### Selecting rows with loc and iloc

*§7 · 🔴 · slides w1l1 p.5 · related: past_exam*

| | selects by | end of slice |
|---|---|---|
| `df.loc[a:b]` | label | included |
| `df.iloc[a:b]` | position (0, 1, 2, ...) | excluded |

⚠️ loc slices include the end label; iloc slices do not.

💬 🎬 Last year's exam had a question that only made sense if you knew this difference.

### Reading Excel files

*§8 · ⚪*

🎬 `read_excel` works like `read_csv` but needs an extra package installed. In this course every data set is CSV, so you do not need it.

### Check df.shape around row changes

*§9 · 🔴*

🎬 Not on the slides: before and after any operation that changes the rows, check `df.shape`. If the number of rows changes unexpectedly, stop and find out why.

💬 The lecturer said this will be on the final exam.

---

Before an exam, review the [📌 key points](w1l1-map.md#-key-points).
