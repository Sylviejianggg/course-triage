---
course: DEMO1000
lecture: w1l2
kind: notes
generated_by: course-triage
content_hash: 1d9badf5097e66b6fb8fb25c36d00ecc74123cfd23c960381822aa860678c120
---
# DEMO1000 · Week 1, lecture 2: notes

> [!NOTE]
> **AI-written notes** of this lecture, in lecture order. They may contain mistakes: check the slides and the recording for anything that matters.
> 💬 stressed by the lecturer · ⚠️ common mistake · 🎬 said in class, not on the slides

Triage it with the [lecture map](w1l2-map.md).

## 0. Course logistics & assessment

- 00:18 · §2: [1. Missing values](w1l2-notes.md#course-logistics-2)
- 01:56 · §6: [3. Course logistics](w1l2-notes.md#3-course-logistics)
- 02:39 · §8: [5. Course logistics](w1l2-notes.md#5-course-logistics)

## 1. Missing values

*Continued in [6. Missing values (continued from 1)](w1l2-notes.md#6-missing-values-continued-from-1)*

### What a missing value is: NaN

*§2 · 🔴 · slides w1l2 p.2 · related: lab2*

- An empty cell in the file is read by pandas as `NaN` ("not a number").
- `NaN` is a float.
- ⚠️ Because `NaN` is a float, **one** missing value turns an integer column into floats.
- 🎬 You will see this in lab 2, so watch for it.

### Course logistics (§2)

- Lab 2 will show the integer-to-float effect of NaN, so watch for it. (§2)

### Finding missing values with isna

*§3 · 🔴 · slides w1l2 p.3 · related: lab1*

```python
df.isna()  # True where missing
df.isna().sum()  # missing values per column
```

- `df.isna()` gives `True` where a value is missing.
- Chaining `.sum()` counts the missing values in each column.
- 🎬 This is the first thing to run on any new data set.

### Dropping rows with dropna

*§4 · 🔴 · slides w1l2 p.4 · related: past_exam*

```python
clean = df.dropna()
```

- `dropna()` removes the rows with missing values.
- ⚠️ It returns a **new** DataFrame and does not change the original. If you don't assign the result back, nothing happens.
- 💬 This will be on the final exam.

### Filling missing values with fillna and the mean

*§5 · 🔴 · slides w1l2 p.5 · related: past_exam*

```python
df["price"] = df["price"].fillna(df["price"].mean())
```

- `fillna` fills missing values instead of removing them; a common choice is the column mean.
- `mean()` skips `NaN` by default, so it is the mean of the values actually present.
- 💬 The past exam asked exactly this: what the mean is when some values are missing.

## 2. Assignment 1, task 2 (cleaning)

### Assignment 1 task 2: cleaning the bike hire data

*§6 · 🔴 · related: outline* (Graded)

- Assignment 1 is due in week 4.
- In task 2 you clean the bike hire data set and report how many trips are left.
- The lecturer will not say which rows to drop: deciding that is the point of the task.
- Read the specification carefully, especially the part about duplicate trips.

## 3. Course logistics

- Assignment 1 is due in week 4 (worth 20%). Read the specification carefully, especially the part about duplicate trips. (§6)

## 4. Next week

### Preview: groupby

*§8 · 🟡 · slides w1l2 p.6*

- Next week: `groupby` (split, apply, combine), which summarises by category.
- Example: total sales for each cafe.

## 5. Course logistics

- Next week's topic is groupby; look at the slides before Monday if you can. (§8)

## 6. Missing values (continued from 1)

*Continued from [1. Missing values](w1l2-notes.md#1-missing-values)*

### NaN is not equal to itself

*§9 · 🔴 · related: past_exam*

- 🎬 `NaN` is not equal to anything, not even itself.
- So a test like `x == NaN` is always `False`; use `isna()` to detect missing values instead.
- 💬 This is on the final exam.

---

Before an exam, review the [📌 key points](w1l2-map.md#-key-points).
