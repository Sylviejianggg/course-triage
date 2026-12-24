# Changelog

What changed in each release, written for people using Course Triage. Releases are tagged
`vX.Y.Z` in git.

## Unreleased

The first release will be 0.1.0.

### What it does

- Reads a lecture's transcript, its slides and the course documents (outline, past exams,
  practice tasks), and writes a **lecture map**: a level for every part of the lecture
  (🔴 study first, 🟡 know the idea, ⚪ study last), the evidence behind it, and where to study it.
- Writes **notes** with every knowledge point in lecture order, keeping the key code of
  programming lectures as it was shown, and an **index** of the whole course.
- Checks each model result against the sources: quotes, page references and code blocks that
  cannot be found are marked instead of passed on.
- Parts of a lecture about graded work keep only what the lecturer said about it (requirements,
  hints, deadlines), are marked as graded and are always 🔴. Graded quizzes and assignments
  themselves are never fetched, and the guide to adding materials asks you not to add them.
- `course-triage cheatsheet` puts the 📌 key points of chosen weeks on a printable page for an
  exam that allows a cheat sheet, without calling the model.
- Maps, notes and the index can be written in Simplified Chinese (`language = "zh"`), with the
  English term in brackets after each Chinese one.

### Getting lectures in

- Transcripts as Echo360's VTT or JSON in an inbox folder. `course-triage add` copies the files
  you downloaded into the inbox and asks which lecture each one is.
- A small Chrome extension in `extension/` that saves the open lecture's transcript.
- Slides and course documents as PDF, markdown or Jupyter notebooks.
- Staff posts from the course's Ed discussion board (optional), anonymised before they are
  stored. `sync --full` deletes the threads deleted or made private on Ed, unless so many are
  gone at once that the student's own access is the likelier cause.

### Output

- Markdown for Obsidian or any markdown editor. Files you edited are not overwritten.
- Optional HTML: one page per lecture and an index, readable without Obsidian.
- Corrections on the map itself: change the symbol in the Level column, or write `📝` and the
  exam's name when a part was assessed. The notes and the index follow the correction.

### Running it

- `course-triage run` does every step; `run --no-llm` only imports and renders.
- `course-triage schedule install` runs after each lecture on your timetable. It asks whether
  scheduled runs may call the API; the default is no.
- `course-triage doctor` checks the setup and `course-triage status` shows where each lecture
  is, without spending anything.
- A monthly budget for API spending, kept locally.
- Subscription mode: instead of an API key, your own AI's command line (Claude Code or Codex,
  signed in with your plan) answers the requests, with `course-triage prepare` and
  `course-triage ingest`. course-triage never starts the AI or touches your sign-in.
- Other model providers, including models on your own Mac. Only models that passed the demo
  evaluation are supported; the rest are experimental.
- `course-triage demo` runs the whole pipeline on a fake course, offline, and
  `course-triage eval` reports how much the maps missed.
