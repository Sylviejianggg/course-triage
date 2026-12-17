---
name: course-triage
description: Answer the requests course-triage prepares (segment, map, notes) with the user's own Google AI plan, and hand them back with `course-triage ingest`. Experimental. Use only when the user asks to run course-triage in subscription mode.
---

# course-triage in subscription mode (Antigravity CLI)

> **Experimental: tell the user this before you start.** Google's terms for Antigravity are
> unclear on this use: they restrict using the service "in connection with products not
> provided by us", and the FAQ says wrapping `agy` inside third-party applications is not
> supported on consumer plans (here it is the other way round: you call course-triage, it never
> calls you). Some users report suspended accounts. course-triage lists Antigravity as
> experimental, not supported: it was tested once, with `gemini-4-hydrogen-high`, and its
> answers were less often backed by the right evidence than Claude Code's or Codex's. Go on
> only if the user says so.

You are the user's AI. course-triage turns lecture transcripts into lecture maps and notes. In
subscription mode it never calls an AI: `prepare` writes each request into a folder, you write the
answer, and `ingest` checks it.

Only you, running in the user's own terminal, call the program. course-triage never starts
`agy`, `claude`, `codex` or any other AI command line. Do not make it do so: no wrapper script,
no scheduled job, no unattended loop that starts Antigravity for the user.

## Before you start

1. **Billing.** If an API key variable is set (for example `GEMINI_API_KEY` or
   `GOOGLE_API_KEY`), the user may be paying API prices instead of using their Google AI plan.
   Check without printing the values:

       test -n "$GEMINI_API_KEY" && echo "GEMINI_API_KEY is set" || echo "GEMINI_API_KEY not set"
       test -n "$GOOGLE_API_KEY" && echo "GOOGLE_API_KEY is set" || echo "GOOGLE_API_KEY not set"

   If either is set, stop and tell the user: quit `agy`, `unset` that variable (and remove it
   from the shell profile if it is there), start `agy` again signed in with their Google
   account. Never print, copy or write down a key or token.
2. **Install.** Run `course-triage --version`. If the command is not found, stop and ask the
   user to install course-triage.
3. **Which course.** Ask the user if it is not clear. Below, `WHERE` stands for one of these,
   written the same way in every command:
   - The fake demo course: `--demo DIR`, with `DIR` a new folder the user agrees on (for example
     `course-triage-demo`). The first `prepare` creates it with its own `config.toml` and inbox;
     `DIR` is also the data folder. For Chinese output add `--language zh` to that first
     `prepare` only.
   - The user's own courses: `--config CONFIG`, their config file. First run
     `course-triage doctor --config CONFIG` (read-only). Its warnings about a missing `.env` or
     an empty `ANTHROPIC_API_KEY` do not apply here: subscription mode needs no key, so never
     ask for one. Getting transcripts into the inbox is the user's job; do not run `sync` or
     `add` yourself.

## How to run it

Do three steps in this order: `segment`, then `map`, then `notes`. For each `STEP`:

1. **Prepare.** `course-triage prepare STEP WHERE`. It replays the answers already accepted,
   then writes one folder per request still waiting under `<data folder>/subscription/STEP/`,
   and prints that path and the exact `ingest` command.
2. **Answer.** Open `INSTRUCTIONS.md` in that folder and follow it for every request folder:
   read `system.md`, then `prompt-01.md`, `prompt-02.md`... in order (each part ends with
   `[end of part i of n]`), then `schema.json`; write `answer.json` (see "What to hand back").
   Read one file at a time. If a part does not end with its `[end of part i of n]` line, you
   did not see all of it: read the rest before answering.
3. **Ingest.** `course-triage ingest STEP WHERE --agent antigravity --model MODEL`, where
   `MODEL` is the exact model id you run as (the one `agy models` lists and the user chose). If
   you do not know it, ask the user; do not guess.
4. **Replay.** `ingest` keeps every accepted answer, and the next `prepare` replays them, so
   nothing else is needed between steps. When `ingest` exits 0 it prints
   `Next: course-triage prepare ...`: go on with that step.

After `notes`:
- Demo: `course-triage demo DIR/out --provider subscription --config DIR/config.toml`. It
  replays every accepted answer into a fresh database and writes the maps, the notes and
  `DIR/out/eval.md`. Tell the user where `eval.md` is.
- Own courses: `course-triage render --config CONFIG` writes the maps, notes and index.

`course-triage segment --provider subscription --config CONFIG` (then `map`, `notes`; for the
demo `CONFIG` is `DIR/config.toml`) replays accepted answers into lectures that do not have that
step yet, for example in a new database. It never calls an AI, never redoes a step a lecture
already has (then it prints nothing), and fails for a lecture with no accepted answer.

Prefer the interactive `agy` session. With `agy -p`, a tool call that needs confirmation is
refused without an error and the run still exits 0, so an `answer.json` can silently go
unwritten: after writing each one, check that the file exists (`ls` the folder). `ingest`
also reports any folder with no answer.

## What to hand back

- One file per request folder: `answer.json`, in the same folder as its `request.json`.
- Its content is exactly one JSON object that matches `schema.json`, in UTF-8. JSON only: no
  markdown code fence, no comments, no text before or after it.
- Every answer has a `lecture` field, copied from the first line of the `prompt-01.md` you
  answered (`[lecture: ...]`). Answer one folder at a time, from that folder's own files only:
  `ingest` rejects an answer whose `lecture` is another folder's.
- Answer from that folder's `system.md` and prompt parts only. Do not change `request.json`,
  `system.md`, the prompt parts or `schema.json`, and write nothing else anywhere.
- Read only `<data folder>/subscription/STEP/` (its `INSTRUCTIONS.md` and request folders) and
  what the commands print. Do not open anything else for help: not the course-triage package's
  own files, its recorded responses, or the demo's answer keys. Answers must come from the
  request.
- Graded work (a marked assignment or quiz) is written up only as the lecturer said it, never
  solved: do what `system.md` says about it.
- To the user, report how many answers were accepted, not the answers themselves.

## When ingest rejects an answer

`ingest` exits 0 when every answer is accepted, 1 when any answer is rejected or missing, 2 on
a configuration error. Accepted answers are kept, so fix only the folders it names. Each
rejection is one line `STEP/FOLDER: why`, for example:

    notes/DEMO1000-w1l2-c355d03e19f6: answer.json does not match schema.json: topics[0].points[0].first_section: Input should be a valid integer ...

| Message says | What to do |
|---|---|
| `answer.json is not valid JSON` / `It starts with` a code fence | Rewrite the file as the JSON object alone. |
| `must be one JSON object` | Wrap the answer in the single object `schema.json` describes. |
| `does not match schema.json: <field>: ...` | Fix the named field (type, required, allowed value); re-read `schema.json`. |
| A rule of the step (for example where the first section starts) | Fix what it names; re-read `system.md`. |
| `request.json is missing or was changed` | Do not edit it: run `course-triage prepare STEP WHERE` again and answer the folders it writes. |
| `no pending request has this hash` | The request changed or the step is already done: run `prepare` again. |
| `this answer is for lecture X but this folder is lecture Y` | Answers were mixed up between lectures: rewrite this folder's `answer.json` from its own prompt parts. |
| `§N name assessed work ... but are not graded` | Re-read those sections' lines. Graded work: set its `kind` to `"graded"`. Not graded work: add N to `confirmed_not_graded`. Never just retry. |
| `lecture(s) have no answer yet` | Write the missing `answer.json` files (run `prepare` again if a folder is missing). |

Then run the same `ingest` command again. `prepare` saying `lecture(s) still need segment` (or
`map`) means an earlier step is not done: do that one first. `Nothing to prepare` means this
step is done.

Stop and tell the user, quoting the message, when:
- the same answer is rejected three times;
- a command exits 2 (`Configuration error`) or crashes;
- `prepare` or `ingest` exits 1 without naming a request folder (and it is not the
  `still need` case above), for example a database error;
- a fix would need any change other than an `answer.json`;
- the plan's usage limit is reached (for example `RESOURCE_EXHAUSTED`): say which step and
  folder you stopped at, and the message;
- the billing check above found an API key.
