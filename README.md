# Course Triage

Turns scattered course materials (discussion boards, lecture transcripts, slides) into
**lecture maps**: for each part of a lecture, how likely it is to be assessed, the evidence
behind that prediction, and where to study it, rendered as Obsidian markdown.

Maps are predictions to help students decide what to study **first**, not a substitute for
studying the course.

> Work in progress. See [docs/01-设计.md](docs/01-设计.md) for the design and
> [docs/adr/](docs/adr/) for the decisions behind it.

## Development

```bash
uv sync
uv run pre-commit install
uv run pytest
```

## Licence

[MIT](LICENSE)
