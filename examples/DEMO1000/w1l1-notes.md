---
course: DEMO1000
lecture: w1l1
kind: notes
generated_by: course-triage
content_hash: fb3d1533469b4686050733051b3ab197b5ebf41a95243ac709c961df8fadb9bf
---
# DEMO1000 · Week 1, lecture 1: notes

> [!NOTE]
> **AI-written notes** of this lecture, in lecture order. They may contain mistakes: check the slides and the recording for anything that matters.
> 💬 stressed by the lecturer · ⚠️ common mistake · 🎬 said in class, not on the slides

Triage it with the [lecture map](w1l1-map.md).

## 0. Course logistics & assessment

- 00:19 · §2–§3: [1. Course logistics](w1l1-notes.md#1-course-logistics)
- 00:58 · §4: [2. Loading and inspecting data](w1l1-notes.md#course-logistics-4)
- 03:24 · §10: [3. Course logistics](w1l1-notes.md#3-course-logistics)

## 1. Course logistics

- Slides are uploaded to the course page after every lecture. (§2)
- A quiz is held every week and closes on Wednesday at 11:59 am. (§3)
- The final exam is worth 60% and is a hurdle: you need at least 40% of the exam to pass the course. (§3)
- Everything about assessment is in the course outline; read it this week. (§3)

## 2. Loading and inspecting data

### Loading a CSV with pd.read_csv

*§4 · 🔴 · slides w1l1 p.2, 6 · related: lab1*

`read_csv` takes a file path and returns a `DataFrame`. By default the first row of the file becomes the column names (`header=0`).

```python
import pandas as pd

df = pd.read_csv("cafe_sales.csv")
```

🎬 In lab 1 you load the cafe sales file this way; be able to do it without looking.

### Course logistics (§4)

- In lab 1 you will load the cafe sales file with read_csv; be able to do it without looking. (§4)

### Inspecting a DataFrame: head, info, describe

*§5 · 🟡 · slides w1l1 p.3, 6*

Look at the data before doing anything else:

- `df.head()` shows the first five rows.
- `df.info()` shows column types and non-null counts (so how many values are missing).
- `df.describe()` gives summary statistics of the numeric columns.

🎬 You do not need to memorise every option; just know these exist.

### Parsing dates with parse_dates

*§6 · 🔴 · slides w1l1 p.4, 6*

A date column stays as plain text when you read a CSV unless you ask pandas to parse it. Pass the column name to `parse_dates`:

```python
df = pd.read_csv("cafe_sales.csv", parse_dates=["date"])
```

⚠️ If you forget, sorting by date sorts the text alphabetically and your answer will be wrong. 💬 The lecturer said this catches people every year.

### Selecting rows: loc vs iloc

*§7 · 🔴 · slides w1l1 p.5, 6 · related: past_exam*

| | selects by | end of slice |
|---|---|---|
| `df.loc[a:b]` | label | included |
| `df.iloc[a:b]` | position (0, 1, 2, ...) | excluded |

⚠️ loc slices include the end label; iloc slices do not.

💬 🎬 Last year's exam had a question that only made sense if you knew this difference.

### Reading Excel files

*§8 · ⚪*

🎬 `read_excel` works the same way as `read_csv`, but needs an extra package installed. All data sets in this course are CSV, so this is not a concern.

### Check df.shape around row operations

*§9 · 🔴*

🎬 Not on the slides: before and after any operation that changes the rows, check `df.shape`. If the number of rows changes and you did not expect it, stop and find out why.

💬 The lecturer said this will be on the final.

## 3. Course logistics

- Next class is on Thursday. (§10)

---

Before an exam, review the [📌 key points](w1l1-map.md#-key-points).
