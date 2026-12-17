---
name: course-triage
description: Answer the requests course-triage prepares (segment, map, notes) with the user's own ChatGPT plan, and hand them back with `course-triage ingest`. Use only when the user asks to run course-triage in subscription mode.
---

# course-triage in subscription mode (Codex)

You are the user's AI. course-triage turns lecture transcripts into lecture maps and notes. In
subscription mode it never calls an AI: `prepare` writes each request into a folder, you write the
answer, and `ingest` checks it.

Only you, running in the user's own terminal, call the program. course-triage never starts
`codex`, `claude`, `agy` or any other AI command line. Do not make it do so: no wrapper script,
no scheduled job, no unattended loop that starts Codex for the user.

## Before you start

1. **Billing.** If `CODEX_API_KEY` is set, Codex uses that key and the user pays API prices
   instead of using their ChatGPT plan; `OPENAI_API_KEY` may do the same. Check without
   printing the values:

       test -n "$CODEX_API_KEY" && echo "CODEX_API_KEY is set" || echo "CODEX_API_KEY not set"
       test -n "$OPENAI_API_KEY" && echo "OPENAI_API_KEY is set" || echo "OPENAI_API_KEY not set"

   If either is set, stop and tell the user: quit Codex, `unset` that variable (and remove it
   from the shell profile if it is there), start `codex` again signed in with their ChatGPT
   plan. A `shell_environment_policy` in the user's Codex config can filter which variables
   your shell sees, so "not set" here is not proof: ask the user whether they ran these two lines in their own terminal before
   starting Codex, and if not, to do so. Never print, copy or write down a key or token.
2. **Model.** course-triage supports Codex with two settings only: model `gpt-6.2-astra` or
   `gpt-6.2-sol`, reasoning effort `high`. Others were not tested, or (`gpt-6.2-sol` at
   `medium`) missed an important section on the demo course. Look at the session header for
   the model and reasoning effort; if it shows another model or effort, or you cannot tell,
   stop and tell the user to restart Codex with, for example,
   `codex -m gpt-6.2-astra -c model_reasoning_effort=high`. Go on with other settings only if
   the user says so, and tell them the results are not supported.
3. **Install.** Run `course-triage --version`. If the command is not found, stop and ask the
   user to install course-triage.
4. **Which course.** Ask the user if it is not clear. Below, `WHERE` stands for one of these,
   written the same way in every command:
   - The fake demo course: `--demo DIR`, with `DIR` a new folder the user agrees on, inside the
     folder Codex was started in (for example `course-triage-demo`), so your sandbox can write
     there. The first `prepare` creates it with its own `config.toml` and inbox; `DIR` is also
     the data folder. For Chinese output add `--language zh` to that first `prepare` only.
   - The user's own courses: `--config CONFIG`, their config file. Your sandbox lets
     course-triage write only inside the folder Codex was started in, and it writes its
     database and request folders in the config's data folder: so Codex must be started in
     that data folder. First run `course-triage doctor --config CONFIG` (read-only). Its
     warnings about a missing `.env` or an empty `ANTHROPIC_API_KEY` do not apply here:
     subscription mode needs no key, so never ask for one. Getting transcripts into the inbox
     is the user's job; do not run `sync` or `add` yourself.

   If `prepare`, `ingest` or `render` fails with a permission or read-only error, stop and ask
   the user to start Codex in the data folder; if only `render` fails (its output folder is
   elsewhere), ask the user to run `course-triage render --config CONFIG` themselves.

## How to run it

Do three steps in this order: `segment`, then `map`, then `notes`. For each `STEP`:

1. **Prepare.** `course-triage prepare STEP WHERE`. It replays the answers already accepted,
   then writes one folder per request still waiting under `<data folder>/subscription/STEP/`,
   and prints that path and the exact `ingest` command.
2. **Answer.** Open `INSTRUCTIONS.md` in that folder and follow it for every request folder:
   read `system.md`, then `prompt-01.md`, `prompt-02.md`... in order (each part ends with
   `[end of part i of n]`), then `schema.json`; write `answer.json` (see "What to hand back").
   Read one file per shell command (`cat FILE`): a command shows you at most about 10,000
   tokens of output and may cut long output in the middle. If the output shows any truncation
   notice, or a part does not end with its `[end of part i of n]` line, you did not see all of
   it: count its lines with `wc -l FILE` and read it in ranges with `sed -n '1,150p' FILE`.
3. **Ingest.** `course-triage ingest STEP WHERE --agent codex --model MODEL`, where `MODEL` is
   the exact model id you run as (`gpt-6.2-astra` or `gpt-6.2-sol`, as the session header shows it).
   If you do not know it, ask the user; do not guess.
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

If the user invokes you with `codex exec` instead of the chat window and this skill is not
found, they can put "Read <path to this file> and follow it" in the prompt instead.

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
- the ChatGPT plan's usage limit is reached: say which step and folder you stopped at;
- the billing check above found an API key.
