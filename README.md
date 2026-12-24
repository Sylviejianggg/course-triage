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

Every row links to its notes. The notes of §6, from
[`examples/DEMO1000/w1l1-notes.md`](examples/DEMO1000/w1l1-notes.md):

> **Parsing dates with parse_dates**
>
> *§6 · 🔴 · slides w1l1 p.4, 6*
>
> A date column stays as plain text unless you ask pandas to parse it. Pass `parse_dates` with the column name(s):
>
> ```python
> df = pd.read_csv("cafe_sales.csv", parse_dates=["date"])
> ```
>
> ⚠️ If you forget, sorting by date sorts the text alphabetically and your answer will be wrong. 🎬 The lecturer said this catches people every single year.

⚠️ a common mistake · 🎬 said in class, not on the slides.

## Quick start: the demo, offline

You need [uv](https://docs.astral.sh/uv/) and git. The demo runs on macOS or Linux; scheduled
runs need macOS.

**On Windows**, use [WSL](https://learn.microsoft.com/windows/wsl/install) (Linux inside
Windows), and run everything below in its terminal: all but scheduled runs work there. WSL sees
your Windows folders under `/mnt/c/`, so give `add` your Windows downloads folder with
`add --from /mnt/c/Users/<you>/Downloads`, and `output_dir` may be a Windows folder too.

```bash
git clone https://github.com/Sylviejianggg/course-triage.git
cd course-triage
uv sync
uv run course-triage demo
```

This runs every step on DEMO1000 from recorded responses, with no API key and no cost, and
writes the maps, notes and index to `demo-out/`, the same files as in `examples/` when it starts
from an empty folder. Run again on the same folder, it keeps what you edited there.

## How to use a map

Read the map before the notes. It is built for three uses:

- **See what is coming.** One table shows every part of the lecture, what it is about, and
  which parts matter most, before you start studying.
- **Get the big picture without the notes.** The summaries and the 📌 key points tell you what
  the lecture covered and what its main points are, so you can build the structure of the
  course week by week.
- **Review right before an assessment**, such as a quiz. Go through the 🔴 rows and the 📌 key
  points first. With more time, follow the notes link under "Where to study" to that knowledge
  point (in Obsidian it opens at the heading).

## How it differs from asking a chatbot

You can upload a transcript to NotebookLM or a chat assistant and ask what matters, and for one
lecture that works well. Course Triage is for doing it every week, the same way:

- **Every part of the lecture gets a level, a time and a reason.** The basis is one of a fixed
  set (the lecturer said so, the outline, a past exam, a practice task, a staff post on Ed, or
  inferred), and every quote and page reference is checked against the sources by the program,
  as is code copied from a notebook or markdown slides. What it cannot verify is marked ⚠️.
- **It runs after each lecture.** From your timetable, a scheduled job processes new lectures
  90 minutes after they end.
- **You can check it.** Correct a level on the map, or mark what was examined; `course-triage
  eval` reports how much the maps missed.

## Results

On the fake course [DEMO1000](src/course_triage/demo/demo1000/) (two lectures with a known
answer for every part), the current prompts find every section boundary (18/18), give the
expected level to all but one section (17/18), miss none of the examined topics (0/6), recall
every concept in the notes (26/26), and give no answer for the graded assignment. See
[`examples/eval.md`](examples/eval.md). In Chinese the scores above are the same:
[`examples/zh/eval.md`](examples/zh/eval.md).

The fake course is easy on purpose; it tests the pipeline, not the predictions. Results on real
courses will be added once there are enough of them to report. What each kind of
check shows:

- **The tests** (more than 1,400, offline in CI) show the program does what it is written to do,
  not that a map is right.
- **The DEMO numbers** come from one recorded run that `course-triage demo` replays offline. A
  new run can differ, and the answer keys were corrected after the first runs (`eval.md` says
  where).
- **The predictions** on real courses have no published score. One course's exam was compared
  privately, to find bugs, and one course is too few to report. Read the basis before you rely
  on a level. [Why full marks on a fake course prove less than they seem
  to](docs/design-article.md#full-marks-on-a-fake-course-prove-less-than-they-seem-to).

## What it costs

Course Triage calls the Claude API with your own key, using Claude Sonnet 5.5 for every step.
A Claude Pro subscription does not include API use; in
[subscription mode](integrations/README.md) your own AI answers instead, and the requests count
against your plan's usage, not against an API bill.

| | Cost |
|---|--:|
| One two-hour lecture (three lectures, one run each) | $0.49–0.57 |
| Three courses, two lectures a week each, ten weeks | $30–35 |
| The offline demo | free |

Course Triage records what every call cost and stops calling the API once $30 has been spent
in a month; `monthly_budget_usd` in the config changes that. Set a limit in the Console as well; that one is enforced by Anthropic. Cheaper models and lower effort
were tried and rejected: they marked fewer parts 🔴. Each was run once, so this is a leaning, not
a measurement (see [design §10](docs/01-设计.md)).

## Using it for your own courses

For UNSW students: recordings from Echo360, and optionally the course's Ed discussion board.
Run each command in the `course-triage` folder from the quick start.

1. **Choose what answers the requests: an API key or your subscription.**
   - **An API key**: create one in the [Claude Console](https://console.anthropic.com) and add
     credit; a Claude Pro subscription does not include API use
     ([What it costs](#what-it-costs)). Other providers work too; see
     [Other LLM providers](docs/other-providers.md).
   - **Your subscription** (Claude Pro or Max, or ChatGPT): your own AI's command line, Claude
     Code or Codex, answers course-triage's requests in your terminal, with no API key. Do
     steps 2 to 4, then follow [Instructions for your own AI](integrations/README.md) instead of
     step 5. course-triage never starts the AI and never touches your sign-in.
2. **Configure.** Copy the two example files:

   ```bash
   cp config.example.toml config.local.toml
   cp .env.example .env
   ```

   In `.env`, set `ANTHROPIC_API_KEY` (not needed with a subscription). In `config.local.toml`:
   - Replace the fake course `DEMO1000` with each of your courses: its `code`, `term` and
     `title`, and a `[[courses.timetable]]` entry for each lecture of the week.
   - Delete the course's `[courses.ed]` block, unless you use Ed. To use it, set the course's
     Ed id there and `ED_API_TOKEN` in `.env`; the maps then also use staff posts from the
     discussion board.
   - **Where the output goes**: uncomment `output_dir` and set it to any folder, for example
     one in your Obsidian vault: `output_dir = "~/Obsidian/Courses"`. Without it, the output
     goes to `data/out/`.
   - For maps and notes in Chinese, set `language = "zh"` (see *Output in Simplified
     Chinese* below).

   Then check the setup. `doctor` checks the config, whether the keys have a value, the inbox,
   the database and the schedule; it only reads, and costs nothing:

   ```bash
   uv run course-triage doctor
   ```

3. **Add the slides and course documents first.** A lecture is mapped once, and slides added
   after that are not used for its map. Put them in the course's inbox folder
   (`data/inbox/<COURSE>/`, or `inbox_dir` in the config), under `slides/` and `docs/`, as PDF,
   markdown or Jupyter notebooks. Download them from wherever your course posts them (Moodle,
   WebCMS3, …); [Adding slides and course documents](docs/adding-materials.md) explains where to
   find them, how to name them, and what to do with PowerPoint files:

   ```text
   <COURSE>/slides/w4-relations.pdf     every lecture of week 4
   <COURSE>/slides/w4l2-plpgsql.pdf     only lecture 2 of week 4
   <COURSE>/docs/outline/               assessment information
   <COURSE>/docs/past_exams/            previous exams
   <COURSE>/docs/practice/              practice and lab tasks
   ```

4. **Add the lectures.** On the recording's page in Echo360, choose **Download** and save the
   **VTT** from the Transcript tab (the Download on the course's list of recordings only has
   video and audio). Download the lectures in order, so the proposals below are right. Then:

   ```bash
   uv run course-triage add
   ```

   It finds the new files in `~/Downloads` by their course code, proposes which lecture each
   one is, and copies it to the inbox once you confirm. Then it asks whether to generate the
   maps and notes now with the API (step 5); the answer defaults to no. With a subscription,
   answer no.

   Other ways to add transcripts:
   - Transcripts you keep elsewhere, as `.vtt` or Echo360 `.json`:
     `add --from <folder> --course <COURSE>` takes every transcript in that folder, and
     proposes the lecture a name like `week9.1.json` gives.
   - The small Chrome extension in [`extension/`](extension/) saves the open lecture's
     transcript; its README explains the setup. Its files are already named for the inbox, in a
     folder that `inbox_dir` points at: run `uv run course-triage sync` after exporting, not
     `add`, which does not look in that folder. The extension takes course codes of 2 to 12
     letters and digits.
   - By hand: a transcript in the inbox named `<COURSE>/w<week>l<seq>.json` or `.vtt` is
     picked up by the next `run`.

5. **Generate the maps and notes**, if you did not let `add` do it:

   ```bash
   uv run course-triage run
   ```

   It imports what is new, then sections the lectures, maps them, writes the notes and renders
   the markdown. This step spends money; `run --no-llm` only imports and renders.
   `uv run course-triage status` shows how far each lecture got, the latest runs and this
   month's spend.
6. **Open the output.** Each course has a folder in `output_dir` (`data/out/<COURSE>/` by
   default): for each lecture a map (`w1l1-map.md`) and its notes (`w1l1-notes.md`), and
   `index.md`, every knowledge point of the course with a link to its notes. Start from a
   lecture's map; [How to use a map](#how-to-use-a-map) and
   [Reading the output](#reading-the-output) explain the rest.
7. **Schedule it** (optional). `uv run course-triage schedule install` runs every step after
   each lecture on your timetable, and again four hours after it ends. It asks whether scheduled runs
   may call the API; the default is no. You still export each lecture yourself.

**Output in Simplified Chinese.** Set `language = "zh"` in your config, and new lectures get
their maps, notes and index in Simplified Chinese. Terms are written in Chinese with the
English term in brackets the first time, as in 二叉搜索树（binary search tree）, so the notes still
match the slides and the exams. Headings do the same, and the index sorts them A–Z by the
English term. Quotes from the lecture stay in English, so they can still be
checked against the transcript. A lecture keeps the language it was first processed in:
changing the setting does not redo, or re-bill, the lectures you already have. On two real
lectures it cost $0.52 and $0.64, about the same as English. The fake course in Chinese is in
[`examples/zh/`](examples/zh/).

## Setting it up with an AI assistant

You can hand this README to an AI coding assistant (Claude Code, Codex, …) and ask it to set
Course Triage up for you.

**For the assistant.** Follow "Using it for your own courses" above. Before you start, ask the
user for their courses this term (code, term, title), when each lecture is (day, start, end,
weeks without lectures), and whether they use an API key or their subscription. Then:

- Never ask for a key or token in the chat: say which line of `.env` to fill in, and check it
  with `uv run course-triage doctor`.
- Before any command that may call the API (`run` without `--no-llm`, `segment`, `map`,
  `notes`), say what it may cost and wait for the user's yes.
- Leave downloading to the user: it needs their university login. With the
  [Chrome extension](extension/) it is one click per lecture, and you can then run `sync`.
  Transcripts they downloaded without it need `uv run course-triage add` in their own
  terminal: it asks them to confirm each lecture.
- In [subscription mode](integrations/README.md), follow the skill it gives you instead.

## Where your data goes

The three LLM steps send each lecture's transcript (including the parts about graded work), the
text of its slides, notebooks and course
documents, and (with Ed) anonymised staff posts, with the titles of the threads they answer
(usually written by students, anonymised too), to the provider you configured. Before the
scheduled job or `add` spends anything, it names that provider and its address. Nothing else
leaves your Mac.

What the providers' own pages say about their paid APIs, as read on 2026-11-14. They change, so
read them before you send course materials:

| Provider | Trains on API data? | How long it is kept | Where |
|---|---|---|---|
| Anthropic (default) | [No, by default](https://privacy.claude.com/en/articles/7996868-is-my-data-used-for-model-training) | [Deleted within 30 days](https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data), longer if flagged by safety systems | Not stated |
| OpenAI | [No, unless you opt in](https://developers.openai.com/api/docs/guides/your-data) | Abuse-monitoring logs up to 30 days | Regional options on request |
| DeepSeek | [Its privacy policy](https://cdn.deepseek.com/policies/en-US/deepseek-privacy-policy.html) lists training its models; it gives a right to opt out, but no API setting | As long as you have an account | China |
| Google Gemini | [Paid: no. Free: yes, and people may read it](https://aistudio.google.com/docs/terms). **Do not use a free key.** | Paid: logged for a limited time, for abuse | Any country Google has facilities in |
| OpenRouter | Passes each request to another provider. Course Triage asks it to use only [providers that do not collect data](https://openrouter.ai/docs/features/provider-routing) | Its own: [prompts and responses not logged by default](https://openrouter.ai/docs/faq), only metadata such as model and token counts (read 2026-11-21) | Depends on the provider |
| Groq | [No, unless you allow it](https://console.groq.com/docs/legal/services-agreement) (read 2026-11-21) | [Not kept by default](https://console.groq.com/docs/your-data); inputs and outputs logged up to 30 days only to fix errors or look into abuse, which you can turn off in Data Controls (read 2026-11-21) | Kept data: the United States |
| Cerebras | [No](https://www.cerebras.ai/terms-of-service) (read 2026-11-21) | [Inputs and outputs not kept](https://www.cerebras.ai/privacy-policy) (policy dated 2024-08-27, read 2026-11-21) | The United States and other countries |
| Together | [Only if you opt in](https://docs.together.ai/docs/privacy-and-security), but by default it **stores your prompts and responses** and may use them to improve its products (read 2026-11-21) | No period stated; you can delete them. An organisation admin can turn storage off in its privacy settings (zero data retention). Some models pass your prompts and responses on to another provider, under that provider's own policy | Not stated |
| Ollama, LM Studio, llama.cpp | Stays on your Mac, except Ollama's `-cloud` models, which run on Ollama's servers | | |

For any other provider, read its terms first.

## Other LLM providers (experimental)

Claude is the only tested option. Any API that speaks OpenAI's Chat Completions also runs, and a
model on your Mac through Ollama, LM Studio or llama.cpp; see [Other LLM providers](docs/other-providers.md).

## Reading the output

`course-triage render` writes plain markdown: a map and notes for each lecture, and an index.
[Obsidian](https://obsidian.md) is one way to read them, not the only one. In Obsidian, a link
from the map opens the notes at that knowledge point's heading:

- **Any markdown editor** (Typora, VS Code, …). Marking works there too, and is optional: in a
  map's Level column, change the symbol, or type red, yellow or white, to correct a level; add
  📝 or the word exam and the assessment's name once a § was examined (`red exam Quiz 1`). The
  next render writes the symbols back, keeping only the level and 📝 marks of that cell. Other
  edits are never overwritten: a file changed outside the Level column is left as it is. Links open
  the right file; to have them land on the heading outside Obsidian too, set
  `links = "github"` in your config.
- **Notion**: Settings → Import → Text & Markdown, or zip the course folder to keep its
  structure. Links to headings do not survive the import.
- **HTML pages**: set `html = true` in your config, and every render also writes
  `<output_dir>/<course>/html/`: one page per lecture (the map, then the notes) and
  `index.html`. Open them in a browser, or print a lecture to PDF to annotate it in GoodNotes or
  Notability. Word opens them too, and Notion imports them. They are read-only: marks only work
  in the markdown.

For an exam that allows a cheat sheet, `course-triage cheatsheet COURSE --weeks 1-5 [--pages 2]`
puts the 📌 key points of those weeks on an A4 landscape HTML page to print, 🔴 first, then 🟡
while there is room (no API calls; [ADR 0022](docs/adr/0022-cheat-sheet.md)).

See [ADR 0019](docs/adr/0019-readers-without-obsidian.md) for why there is no Obsidian plugin.

## Responsible use

- Use it only for courses you are enrolled in and materials you are allowed to access. The
  repository contains no course materials, and the output is for your own study: do not share
  it.
- It never fetches graded quizzes or assignments themselves, and never writes answers for them:
  when a lecturer talks about one in class, the map and notes keep only what the lecturer said,
  marked as graded. Do not add graded work to your materials either
  ([Adding slides and course documents](docs/adding-materials.md)).
- It only reads from course sites: every request to them goes through one read-only,
  rate-limited client, limited to the sites and paths each source declares. The only other
  requests are the LLM calls (see [where your data goes](#where-your-data-goes)).
- Posts from Ed are anonymised before they are stored.
- Not affiliated with UNSW, Ed, Echo360 or Anthropic.

## How it is built

Python, SQLite and the Claude API (or another provider). Only three steps call the model; the
program checks each result against the sources. Sections about graded work are written up only
as the lecturer said them; the program marks them and keeps them red.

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

## Development

```bash
uv sync
uv run pre-commit install
uv run pytest
```

## Licence

[MIT](LICENSE)
