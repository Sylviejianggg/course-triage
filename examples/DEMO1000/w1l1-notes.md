---
course: DEMO1000
lecture: w1l1
kind: notes
generated_by: course-triage
content_hash: 777e45b8ba3ba3eb619ca2c700c4f106c2e96d6e1996c7b9318c8f66f1da17b7
---
# DEMO1000 · Week 1, lecture 1: notes

> [!NOTE]
> **AI-written notes** of this lecture, in lecture order. They may contain mistakes: check the slides and the recording for anything that matters.
> 💬 stressed by the lecturer · ⚠️ common mistake · 🎬 said in class, not on the slides

Triage it with the [lecture map](w1l1-map.md).

## 0. Course logistics & assessment

- 00:19 · §2–§3: [1. Course logistics](w1l1-notes.md#1-course-logistics)
- 03:24 · §10: [6. Course logistics](w1l1-notes.md#6-course-logistics)

## 1. Course logistics

- Slides are uploaded to the course page after every lecture. (§2)
- There is a quiz every week; it closes on Wednesday at 11:59 am. (§3)
- The final exam is worth 60% and is a hurdle: you need at least 40% of the exam to pass the course. (§3)
- Everything about assessment is in the course outline; read it this week. (§3)

## 2. Loading and inspecting data

### Loading a CSV with read_csv

*§4 · 🔴 · slides w1l1 p.2, 6 · related: lab1*

Load a data set with pandas: give `read_csv` a path and it returns a `DataFrame`.

```python
import pandas as pd

df = pd.read_csv("cafe_sales.csv")
```

- By default the first row of the file becomes the column names (`header=0`).
- 🎬 Lab 1 loads the cafe sales file this way, so be able to do it without looking at notes.

### Inspecting a DataFrame: head, info, describe

*§5 · 🟡 · slides w1l1 p.3, 6*

Look at the data before doing anything else ("look before you leap").

- `df.head()` — first five rows
- `df.info()` — column types and non-null counts (shows how many values are missing)
- `df.describe()` — summary statistics of the numeric columns

🎬 You do not need to memorise every option; just know these three exist.

## 3. Dates

### Parsing dates with parse_dates

*§6 · 🔴 · slides w1l1 p.4, 6*

A date column stays as plain text unless you ask pandas to parse it. Pass `parse_dates` with the column name(s):

```python
df = pd.read_csv("cafe_sales.csv", parse_dates=["date"])
```

⚠️ If you forget, sorting by date sorts the text alphabetically and your answer will be wrong. 🎬 The lecturer said this catches people every single year.

## 4. Selecting rows

### loc vs iloc

*§7 · 🔴 · slides w1l1 p.5, 6 · related: past_exam*

| | selects by | end of slice |
|---|---|---|
| `df.loc[a:b]` | label | included |
| `df.iloc[a:b]` | position (0, 1, 2, ...) | excluded |

⚠️ `loc` slices include the end label; `iloc` slices do not.

💬 🎬 Last year's exam had a question that only made sense if you knew this difference.

## 5. Other file formats and good habits

### Reading Excel files

*§8 · ⚪*

🎬 `read_excel` works like `read_csv`, but needs an extra package installed. All data sets in this course are CSV, so you do not need to worry about it.

### Check df.shape around row operations

*§9 · 🔴*

🎬 Not on the slides: before and after any operation that changes the rows, check `df.shape`. If the number of rows changes and you did not expect it, stop and find out why.

💬 The lecturer stressed this will be on the final exam.

## 6. Course logistics

- The next class is on Thursday. (§10)

---

Before an exam, review the [📌 key points](w1l1-map.md#-key-points).
