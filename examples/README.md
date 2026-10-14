# Examples

What Course Triage produces, for the fake course DEMO1000 (all content written for this project;
see `src/course_triage/demo/demo1000/`).

| File | What it is |
|---|---|
| [`DEMO1000/w1l1-map.md`](DEMO1000/w1l1-map.md), [`w1l2-map.md`](DEMO1000/w1l2-map.md) | Lecture maps: a priority for every §, why, where to study it, and 📌 key points |
| [`DEMO1000/w1l1-notes.md`](DEMO1000/w1l1-notes.md), [`w1l2-notes.md`](DEMO1000/w1l2-notes.md) | Lecture notes: every knowledge point, in lecture order |
| [`DEMO1000/index.md`](DEMO1000/index.md) | Knowledge index of the course |
| [`eval.md`](eval.md) | Evaluation: layer-1 checks, then the run scored against the answer keys in the lecture scripts, and what it cost |

Generated on 2026-10-14 by live calls to `claude-sonnet-5-5` (segment, map, notes: about $0.10
for both lectures), then `course-triage render`. Lecture 2 explains a graded assignment: its
section appears only as a timestamp.

`course-triage demo` reproduces these files offline from the recorded responses in
`src/course_triage/demo/demo1000/cassettes/`, and a test checks that they still match the code.
After a prompt or schema change, re-record (a live call, about $0.10) and update them with
`uv run course-triage demo examples --mode auto`, then delete the cassettes no longer used.
