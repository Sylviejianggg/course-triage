---
course: DEMO1000
lecture: w1l2
kind: notes
generated_by: course-triage
content_hash: 30086482c0bbf75418e66dc7b80c93b8321ce5c64f68370197ab13e427ed6220
---
# DEMO1000 · Week 1, lecture 2: notes

> [!NOTE]
> **AI-written notes** of this lecture, in lecture order. They may contain mistakes: check the slides and the recording for anything that matters.
> 💬 stressed by the lecturer · ⚠️ common mistake · 🎬 said in class, not on the slides

Triage it with the [lecture map](w1l2-map.md).

## 0. Course logistics & assessment

- 01:56 · §6: [5. Course logistics](w1l2-notes.md#5-course-logistics)
- 02:39 · §8: [7. Course logistics](w1l2-notes.md#7-course-logistics)

## 1. Missing values in pandas

*Continued in [8. Missing values in pandas (continued from 1)](w1l2-notes.md#8-missing-values-in-pandas-continued-from-1)*

### What a missing value is: NaN

*§2 · 🔴 · slides w1l2 p.2 · related: lab2*

- An empty cell in the file is read by pandas as `NaN` ("not a number").
- `NaN` is a float.
- So one `NaN` in an integer column turns the whole column into floats.
- 🎬 You will meet this in lab 2, so watch for it.

## 2. Detecting missing values

### Finding missing values with isna

*§3 · 🔴 · slides w1l2 p.3 · related: lab2*

```python
df.isna()  # True where missing
df.isna().sum()  # missing values per column
```

- `df.isna()` gives `True` where a value is missing.
- Chaining `.sum()` counts the missing values in each column.
- 🎬 This is the first thing to run on any new data set.

## 3. Handling missing values

### Dropping rows with dropna

*§4 · 🔴 · slides w1l2 p.4 · related: past_exam*

```python
clean = df.dropna()
```

- `dropna()` removes rows with missing values.
- ⚠️ It returns a new DataFrame and does not change the original. If you do not assign the result back, nothing happens.
- 💬 Lecturer said this will be on the final.

### Filling with fillna and the column mean

*§5 · 🔴 · slides w1l2 p.5 · related: past_exam*

```python
df["price"] = df["price"].fillna(df["price"].mean())
```

- `fillna` fills missing values instead of removing them.
- A common choice is the column mean.
- `mean()` skips `NaN` by default, so it is the mean of the values actually present.
- 💬 The past exam asked exactly this: what the mean is when some values are missing.

## 4. Assignment 1, task 2

### Assignment 1 task 2: cleaning the bike hire data

*§6 · 🔴* (Graded)

- In task 2 you clean the bike hire data set and report how many trips are left.
- The lecturer will not say which rows to drop: deciding that is the point of the task.
- Read the specification carefully, especially the part about duplicate trips.

## 5. Course logistics

- Assignment 1 is due in week 4 and is worth 20%. (§6)

## 6. Next week

### Preview: groupby

*§8 · 🟡 · slides w1l2 p.6*

- Next week covers `groupby` (split, apply, combine), which summarises by category.
- Example: total sales for each cafe.

## 7. Course logistics

- Look at the slides on groupby before Monday, ahead of next week's lecture. (§8)

## 8. Missing values in pandas (continued from 1)

*Continued from [1. Missing values in pandas](w1l2-notes.md#1-missing-values-in-pandas)*

### NaN is not equal to anything

*§9 · 🔴 · related: past_exam*

- `NaN` is not equal to anything, not even itself.
- So a test like `x == NaN` is always `False`. 💬 Lecturer said this is on the final.
- ⚠️ Do not use `==` to look for missing values; use `isna` instead (see the point on finding missing values).

---

Before an exam, review the [📌 key points](w1l2-map.md#-key-points).
