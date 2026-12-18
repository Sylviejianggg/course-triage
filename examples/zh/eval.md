# DEMO1000 evaluation (output language: zh, ADR 0023)

Written by `course-triage demo` (ADR 0005). No LLM is called to evaluate.

## Layer 1: deterministic checks

The checks every lecture gets, real or not. Invariants: the § cover every caption
without overlapping, each has one map row, the files have the expected shape, and a
graded § is 🔴 and marked in the map, with notes from it (any knowledge point marked).
NB boxes are found with a simple rule not yet tried on real slides.

| Lecture | Invariants | Longest gap | Evidence verified | References resolved | Content § in the notes | 🔴 § in the notes | NB boxes in 🫥 easy to forget | Graded work? |
|---|---|--:|--:|--:|--:|--:|--:|---|
| w1l1 | ✓ | 00:01 | 16/16 | 25/25 | 6/6 | 4/4 | 2/2 | ✓ |
| w1l2 | ✓ | 00:01 | 16/16 | 24/24 | 5/5 | 7/7 | 3/3 | ✓ |

## Layer 2: against what was examined

The maps' levels against the course's post-exam labels
(`src/course_triage/demo/demo1000/labels.toml`: topic names and the § that taught them).

| Metric | Result |
|---|---|
| **Missed**: examined §, not 🔴 on the map (main) | 0/6 (0%) |
| … by chance: 🔴 on 82% of content §, at random | 1.1/6 |
| Severe misses: examined §, ⚪ on the map | 0/6 (0%) |
| **Time put off**: lecture time marked 🟡 or ⚪ | 37% |
| Your corrections | 0 |

| Content § by basis | § | 🔴 | Examined | Missed |
|---|---|---|---|---|
| lecturer_quote | 6 | 4/6 (67%) | 3 | 0 |
| past_exam | 3 | 3/3 (100%) | 2 | 0 |
| practice_lab | 2 | 2/2 (100%) | 1 | 0 |

## Layer 3: against the answer keys

The run scored against the answer keys written into the lecture scripts
(`src/course_triage/demo/demo1000/lectures/`).

The keys were written before any model ran. Wherever the first live runs disagreed
with them, the materials were read again, and the keys were changed where the
materials supported the model: the welcome became two sections, a preview of the next
lecture became logistics, two levels changed (one to 🔴, one to ⚪), and four sections
accept a second evidence type. One sentence of lab 1 changed too. For Chinese output,
a concept may also be written as a Chinese word (Wednesday as 周三). Every change and
its reason: `git log -p -- src/course_triage/demo/demo1000/lectures/
src/course_triage/demo/demo1000/lab1.md`.

| Metric | Result |
|---|---|
| § boundaries found (main) | 18/18 |
| Extra splits (reference only) | 2 |
| § kind | 18/18 |
| Level | 17/18 |
| Missed red: 🔴 in the key, not 🔴 on the map | 0/10 |
| Severe misses: 🔴 in the key, ⚪ on the map | 0 |
| Evidence type | 17/18 |
| Where to study | 18/18 |
| NB boxes in 🫥 easy to forget | 5/5 |
| Concept recall in the notes | 26/26 |
| Graded §: no answer the lecturer did not give | 1/1 |

### Cost

What the recorded responses cost (a replay is free).

| Step | Calls | Input tokens | Output tokens | Cost |
|---|--:|--:|--:|--:|
| segment | 2 | 3,856 | 768 | $0.015 |
| map | 2 | 10,091 | 4,292 | $0.063 |
| notes | 2 | 9,257 | 3,190 | $0.050 |
| **Total** | 6 | 23,204 | 8,250 | $0.129 |

### w1l1

| § | Section | Model § | Kind | Level | Evidence | Where | Concepts |
|---|---|---|---|---|---|---|---|
| 1 | Welcome | §1 | chatter | white | inferred | none | — |
| 2 | Slides after each lecture | §2 | logistics | white | inferred | this_row | 1/1 |
| 3 | How the course is assessed | §3 | logistics | yellow | assessment_info | this_row | 2/2 |
| 4 | Reading a CSV file | §4 | content | red | practice_lab | slides:2 | 2/2 |
| 5 | Looking at the data first | §5 | content | yellow | lecturer_quote | slides:3 | 3/3 |
| 6 | Dates stay as text unless parsed | §6 | content | red | lecturer_quote | slides:4 | 1/1 |
| 7 | Selecting rows: loc and iloc | §7 | content | red | past_exam | slides:5 | 2/2 |
| 8 | Question: Excel files | §8 | content | white | lecturer_quote | this_row | 1/1 |
| 9 | Check the shape around every row change | §9 | content | red | lecturer_quote | this_row | 1/1 |

Extra splits: 1.

NB boxes: p.4 ✓, p.5 ✓.

### w1l2

| § | Section | Model § | Kind | Level | Evidence | Where | Concepts |
|---|---|---|---|---|---|---|---|
| 1 | Recap | §1 | chatter | white | inferred | none | — |
| 2 | What a missing value is | §2 | content | red | past_exam | slides:2 | 2/2 |
| 3 | Counting missing values | §3 | content | red | practice_lab ✗ (key: past_exam) | slides:3 | 2/2 |
| 4 | dropna returns a new frame | §4 | content | red | lecturer_quote | slides:4 | 2/2 |
| 5 | Filling missing values | §5 | content | red | past_exam | slides:5 | 2/2 |
| 6 | Assignment 1 | §6 | graded | red | assessment_info | this_row | 2/2 |
| 7 | A story | §7 | chatter | white | inferred | none | — |
| 8 | Next week: groupby | §8 | logistics | white ✗ (key: yellow) | inferred | slides:6 | 1/1 |
| 9 | NaN is not equal to itself | §9 | content | red | lecturer_quote | this_row | 2/2 |

Extra splits: 1.

NB boxes: p.2 ✓, p.4 ✓, p.5 ✓.
