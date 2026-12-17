---
course: DEMO1000
lecture: w1l2
kind: notes
generated_by: course-triage
content_hash: 7124619de299360a2efd0aa330deaf278aebcce985acfaf07aa21dff7c0cf1e3
---
# DEMO1000 · Week 1, lecture 2: notes

> [!NOTE]
> **AI-written notes** of this lecture, in lecture order. They may contain mistakes: check the slides and the recording for anything that matters.
> 💬 stressed by the lecturer · ⚠️ common mistake · 🎬 said in class, not on the slides

Triage it with the [lecture map](w1l2-map.md).

## 0. Course logistics & assessment

- 02:39 · §8: [2. Course logistics](w1l2-notes.md#2-course-logistics)
- Graded task walkthrough at 01:56 (§6): not summarised; watch the recording.

## 1. Missing values in pandas

### Missing values and NaN

*§2 · 🔴 · slides w1l2 p.2 · related: lab2*

- An empty cell in the file is read by pandas as `NaN` ("not a number").
- `NaN` is a float.
- ⚠️ Because `NaN` is a float, **one** missing value turns an integer column into floats.
- 🎬 You will meet this in lab 2, so watch for it.

### Finding missing values with isna

*§3 · 🔴 · slides w1l2 p.3*

```python
df.isna()  # True where missing
df.isna().sum()  # missing values per column
```

- `df.isna()` gives `True` where a value is missing.
- Chaining `.sum()` counts the missing values in each column.
- 💬 🎬 This is the first thing to run on any new data set.

### Dropping rows with dropna

*§4 · 🔴 · slides w1l2 p.4 · related: past_exam*

```python
clean = df.dropna()
```

- `dropna()` removes the rows that contain missing values.
- ⚠️ It returns a **new** DataFrame and does not change the original. If you do not assign the result back (as in `clean = df.dropna()`), nothing happens.
- 💬 The lecturer said this will be on the final exam.

### Filling missing values with fillna

*§5 · 🔴 · slides w1l2 p.5 · related: past_exam*

```python
df["price"] = df["price"].fillna(df["price"].mean())
```

- `fillna` fills missing values instead of removing them.
- A common choice is to fill with the column mean.
- `mean()` skips `NaN` by default, so it is the mean of only the values actually present.
- 💬 🎬 The past exam asked exactly this: what the mean is when some values are missing.

## 2. Course logistics

- Look at the slides on groupby (split, apply, combine) before Monday, ahead of next week's lecture. (§8)

---

Before an exam, review the [📌 key points](w1l2-map.md#-key-points).
