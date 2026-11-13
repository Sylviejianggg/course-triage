# Course Triage

You have six recorded lectures a week and not enough time to study all of them equally well.
Course Triage reads a lecture's transcript, its slides and the course documents (outline, past
exams, practice tasks), and writes a **lecture map**: for every part of the lecture, how likely
it is to be assessed, the evidence behind that, and where to study it. It also writes notes with
every knowledge point, in lecture order, keeping the key code of programming lectures as it was
shown, and an index of the whole course.

A map is a **prediction** that helps you decide what to study first. It does not replace
studying the course.

![The offline demo running, then a lecture map and its notes](docs/demo.gif)

From [`examples/DEMO1000/w1l1-map.md`](examples/DEMO1000/w1l1-map.md) (a fake course written for
this project; columns shortened):

| § | Time | Topic | Level | Basis | Where to study |
|---|---|---|---|---|---|
| §5 | 01:27 | Inspecting data: head, info, describe | 🟡 | Lecturer | w1l1 p.3 · notes |
| §6 | 01:51 | Parsing date columns | 🔴 | Lecturer | w1l1 p.4 · notes |
| §7 | 02:17 | Selecting rows with loc and iloc | 🔴 | Past exam | w1l1 p.5 · notes |
| §8 | 02:44 | Question: reading Excel files | ⚪ | Lecturer | This row · notes |

🔴 study first · 🟡 know the idea · ⚪ study last (never "skip").

## How it differs from asking a chatbot

You can upload a transcript to NotebookLM or a chat assistant and ask what matters, and for one
lecture that works well. Course Triage is for doing it every week, the same way:

- **Every part of the lecture gets a level, a time and a reason.** The basis is one of a fixed
  set (the lecturer said so, the outline, a past exam, a practice task, a staff post on Ed, or
  inferred), and every quote and page reference is checked against the sources by the program,
  as is code copied from a notebook or markdown slides. What it cannot verify is marked ⚠️.
- **Graded work stays out.** When a lecture explains a graded assignment or quiz, the map shows
  only its time, and the notes leave it out. Checks in code enforce this, not just the prompt.
- **It runs after each lecture.** From your timetable, a scheduled job processes new lectures
  90 minutes after they end.
- **You can check it.** Correct a level on the map, or mark what was examined; `course-triage
  eval` reports how much the maps missed.
- **Everything stays on your Mac.** Nothing goes anywhere except the Claude API calls that make
  the maps.

## Results

On the fake course [DEMO1000](src/course_triage/demo/demo1000/) (two lectures with a known
answer for every part), the current prompts find every section boundary (17/17), give the
expected level to every section (17/17), miss none of the examined topics (0/6), recall every
concept in the notes (22/22), and keep the graded assignment out. See
[`examples/eval.md`](examples/eval.md).

The fake course is easy on purpose; it tests the pipeline, not the predictions. Results on real
courses will be added once a term's exams have been marked against the maps.

## What it costs

Course Triage calls the Claude API with your own key, using Claude Sonnet 5.5 for every step.
A Claude Pro subscription does not include API use.

| | Cost |
|---|--:|
| One two-hour lecture (three measured) | $0.50–0.55 |
| Three courses, two lectures a week each, ten weeks | $30–35 |
| The offline demo | free |

Course Triage records what every call cost and stops calling the API once $30 has been spent
in a month. Set a limit in the Console as well; that one is enforced by Anthropic. Cheaper models and lower effort
were tried and rejected: they marked fewer parts 🔴 (see [design §10](docs/01-设计.md)).

## Quick start: the demo, offline

You need macOS, [uv](https://docs.astral.sh/uv/) and git.

```bash
git clone https://github.com/Sylviejianggg/course-triage.git
cd course-triage
uv sync
uv run course-triage demo
```

This runs every step on DEMO1000 from recorded responses, with no API key and no cost, and
writes the maps, notes and index to `demo-out/`, the same files as in `examples/`.

## Using it for your own courses

For UNSW students: recordings from Echo360, and optionally the course's Ed discussion board.

1. **Configure.** Copy `config.example.toml` to `config.local.toml` and replace the fake course
   with your courses and lecture times. Copy `.env.example` to `.env` and add your
   `ANTHROPIC_API_KEY` from the [Claude Console](https://console.anthropic.com). Ed is optional:
   to use it, set the course's Ed id and `ED_API_TOKEN`, and the maps also use staff posts from
   the discussion board. Otherwise delete the course's `[courses.ed]` block.
2. **Add lectures.** Each lecture's transcript goes in the inbox as
   `<COURSE>/w<week>l<seq>.json` or `.vtt`. On the recording's page in Echo360, choose
   **Download** and save the **VTT** from the Transcript tab (the Download on the course's list
   of recordings only has video and audio). Then run `uv run course-triage add`: it finds the
   new files in `~/Downloads` by their course code, proposes which lecture each one is, and
   copies it to the inbox once you confirm. Download the lectures in order, so the proposals
   are right.

   Or use the [transcript exporter](extension/), a Chrome extension you load yourself, which
   saves the lecture you have open to `Downloads/course-triage`. Set
   `inbox_dir = "~/Downloads/course-triage"` in your config so that folder is the inbox;
   without it, the inbox is `data/inbox`.
3. **Add course materials** next to the transcripts, as PDF, markdown or Jupyter notebooks.
   Download them from wherever your course posts them (Moodle, WebCMS3, …);
   [Adding slides and course documents](docs/adding-materials.md) explains where to find them,
   how to name them, and what to do with PowerPoint files:

   ```text
   <COURSE>/slides/w4-relations.pdf     every lecture of week 4
   <COURSE>/slides/w4l2-plpgsql.pdf     only lecture 2 of week 4
   <COURSE>/docs/outline/               assessment information
   <COURSE>/docs/past_exams/            previous exams
   <COURSE>/docs/practice/              practice and lab tasks
   ```

4. **Run it.** `uv run course-triage run` imports what is new, then sections the lectures,
   maps them, writes the notes and renders the markdown. This step spends money;
   `run --no-llm` only imports and renders.
5. **Schedule it** (optional). `uv run course-triage schedule install` runs every step after
   each lecture on your timetable, and again four hours later. It asks whether scheduled runs
   may call the API; the default is no. You still export each lecture yourself.

The output is in `data/out/<COURSE>/`, or wherever `output_dir` points.

## Reading the output

`course-triage render` writes plain markdown: a map and notes for each lecture, and an index.
[Obsidian](https://obsidian.md) is one way to read them, not the only one:

- **Any markdown editor** (Typora, VS Code, …). Marking works there too: change a symbol in a
  map's Level column to correct it, or add 📝 and the assessment's name once a § was examined.
  Files you have edited are never overwritten.
- **Notion**: Settings → Import → Text & Markdown, or zip the course folder to keep its
  structure. Links to headings do not survive the import.
- **HTML pages**: set `html = true` in your config, and every render also writes
  `<output_dir>/<course>/html/`: one page per lecture (the map, then the notes) and
  `index.html`. Open them in a browser, or print a lecture to PDF to annotate it in GoodNotes or
  Notability. Word opens them too, and Notion imports them. They are read-only: marks only work
  in the markdown.

See [ADR 0019](docs/adr/0019-readers-without-obsidian.md) for why there is no Obsidian plugin.

## Responsible use

- Use it only for courses you are enrolled in and materials you are allowed to access. The
  repository contains no course materials, and the output is for your own study: do not share
  it.
- It never touches graded quizzes or assignments, and never writes answers for them.
- It only reads: every request goes through one read-only, rate-limited client, limited to the
  sites and paths each source declares.
- Posts from Ed are anonymised before they are stored.
- Not affiliated with UNSW, Ed, Echo360 or Anthropic.

## How it is built

Python, SQLite and the Claude API. Only three steps call the model; the program checks each
result against the sources, and sections marked as graded are never sent to the later steps.

```mermaid
flowchart TD
    T["Transcripts"] --> DB
    M["Slides and course documents"] --> DB
    E["Ed staff posts, optional"] --> DB
    DB[("SQLite, on your Mac")] --> C["Clean captions: rules, no LLM"]
    C --> S["Sections and their kind: Claude"]
    S --> P["Map: Claude, then checked"]
    P --> N["Notes: Claude, then checked"]
    N --> I["Knowledge index: no LLM"]
    I --> R["Render: no LLM"]
    R --> O["Markdown and HTML"]
    O -->|"your corrections and 📝 marks"| DB
    DB --> V["course-triage eval: how much the maps missed"]
```

[Making an LLM pipeline you can check](docs/design-article.md) explains how the output is checked
and what went wrong along the way. Every decision has a record in [`docs/adr/`](docs/adr/) (in
Chinese), and the design is in [`docs/01-设计.md`](docs/01-设计.md).

```bash
uv sync
uv run pre-commit install
uv run pytest
```

## Licence

[MIT](LICENSE)
