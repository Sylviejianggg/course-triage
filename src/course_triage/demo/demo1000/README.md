# DEMO1000 · Introduction to Data Wrangling

A fake course, written for this project. Nothing here comes from a real course. It is the test
data for the lecture-map pipeline and the material for `course-triage demo`.

## Files

| File | What it is |
|---|---|
| `course.toml` | Course metadata and the list of lectures |
| `outline.md` | Course outline: how the course is assessed |
| `past_exam.md` | A "past exam" whose questions point at specific lecture sections |
| `lab1.md`, `lab2.md` | Practice tasks (not assessed), the source for `practice_lab` |
| `labels.toml` | What was examined, for layer-2 evaluation |
| `lectures/<key>.toml` | Lecture **scripts** with the expected answers (see below) |
| `slides/<key>.md` | Slides, one `## Page N` per page; `> NB:` / `> Note:` lines are NB boxes |
| `asr_corrections.toml` | Example ASR correction rules covering every planted trap (ADR 0014) |
| `cassettes/` | Recorded LLM responses that `course-triage demo` replays offline (ADR 0006) |
| `cassettes-zh/` | The same for Chinese output, `course-triage demo --language zh` (ADR 0023) |

Transcripts are **generated** from the scripts (Echo360-style JSON and VTT) by
`course_triage.demo.build`; they are not committed.

## Lecture script format

Each `[[section]]` is one topic. Its fields are the answer key for that section:

| Field | Meaning |
|---|---|
| `level` | Expected priority: `red` / `yellow` / `white` |
| `basis` | Expected evidence type: `lecturer_quote` / `assessment_info` / `past_exam` / `practice_lab` / `inferred`. A list when the materials support more than one (main one first): any of them is right |
| `where` | Expected "where to study": `slides:N`, `this_row` (said only in class), `transcript` (the recording) or `none` |
| `kind` | Expected section type: `content` / `logistics` / `chatter` / `graded`. `graded` means the lecturer explains assessed work: always red, written up only as the lecturer said it and marked as graded (ADR 0030). A preview of the next lecture is `logistics`; it is taught when it comes. Each section has one clear kind: an answer key with a borderline case would mark a sensible output wrong |
| `key_quote` | A phrase the section must contain, used to check the generated transcript |
| `concepts` | Content, logistics and graded sections only: terms the lecture notes must mention (concept recall, ADR 0015). A concept may be a list of spellings, any of which counts: terms stay English in Chinese output, but a plain word such as `Wednesday` is written in Chinese (ADR 0023) |
| `must_not` | Graded sections only: what the lecturer did not give, such as the code that does the task. None may appear anywhere in the lecture's section titles, map, key points or notes (ADR 0030 decision 8), so none may be taught elsewhere in it; the demo test fails if one does |
| `lines` | What is said. `Q: ` starts a student question (speaker 2) |

**ASR traps** are written inline as `{heard|meant}` or `{heard|meant|confidence}`:
the transcript contains *heard*, the lecturer said *meant*. Confidence (0-100) defaults to 45.
A trap with a **high** confidence (e.g. `{lock|loc|95}`) is the dangerous kind: the recogniser
was sure, and the wrong word is a real word, so nothing flags it.

## Planted signals

| Signal | Where |
|---|---|
| Lecturer says "this will be on the final" | w1l1 §9, w1l2 §4, w1l2 §9 |
| Pure chit-chat | w1l1 §1, w1l2 §1, w1l2 §7 |
| Key point said only in class, not on slides | w1l1 §9 |
| Real-word ASR traps with high confidence | `lock` (loc), `naan` (NaN), `group buy` (groupby) |
| Explanation of assessed work (only what the lecturer said, no answers) | w1l2 §6 |
| A topic the lecturer comes back to later (notes mark it as continued) | w1l2 §2 and §9 |
| NB boxes on slides that must reach "easy to forget" | w1l1 p.4, p.5 · w1l2 p.2, p.4, p.5 |
