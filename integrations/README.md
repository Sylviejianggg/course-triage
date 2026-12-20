# Instructions for your own AI (subscription mode)

Subscription mode lets the AI you already pay for answer course-triage's requests, instead of
course-triage calling a model with an API key. You start the AI's official command line in your
own terminal; it runs `course-triage prepare`, writes the answers, and runs
`course-triage ingest`. course-triage itself never starts an AI and never touches your sign-in.

The skills ship with course-triage (in `src/course_triage/integrations/`, one folder per AI).
`course-triage skill AGENT` prints one, and says where to save it; course-triage itself writes
nothing in your home folder. For Claude Code, for example:

```
mkdir -p ~/.claude/skills/course-triage && course-triage skill claude-code > ~/.claude/skills/course-triage/SKILL.md
```

| AI | `AGENT` | Save it as | Start it with |
|---|---|---|---|
| Claude Code (supported; Claude Opus 5.5 recommended, Sonnet 5.5 also tried) | `claude-code` | `~/.claude/skills/course-triage/SKILL.md` | `/course-triage` in `claude --model claude-opus-5-5` |
| Codex (supported with `gpt-6.2-astra` or `gpt-6.2-sol` at reasoning effort `high`) | `codex` | `~/.agents/skills/course-triage/SKILL.md` | `$course-triage` in `codex` |
| Antigravity CLI (experimental) | `antigravity` | `~/.gemini/config/skills/course-triage/SKILL.md` | `/course-triage` in `agy` |

Before starting, unset any API key variable the AI's command line would use instead of your plan
(`ANTHROPIC_API_KEY`; `CODEX_API_KEY` and `OPENAI_API_KEY`; for Antigravity, `GEMINI_API_KEY`
and `GOOGLE_API_KEY` to be safe). Each skill checks this first.

Use the interactive session (`claude`, `codex`, `agy`). In print or exec mode (`claude -p`,
`codex exec`, `agy -p`) the AI cannot ask you to approve a command or a file write, so those can
be refused unless you approved them in advance, and an answer file can go missing. If you do use
`claude -p`, do not add `--bare`: bare mode does not use your Claude plan sign-in and does not
load the skill.

Stay at the terminal while it runs: these are meant for your own use, not an unattended job.
