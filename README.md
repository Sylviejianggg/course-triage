# Course Triage

Turns scattered course materials (discussion boards, lecture transcripts, slides) into
**lecture maps**: for each part of a lecture, how likely it is to be assessed, the evidence
behind that prediction, and where to study it, rendered as Obsidian markdown.

Maps are predictions to help students decide what to study **first**, not a substitute for
studying the course.

> Work in progress. See [docs/01-设计.md](docs/01-设计.md) for the design and
> [docs/adr/](docs/adr/) for the decisions behind it.

## Reading without Obsidian

`course-triage render` writes plain markdown to `<output_dir>/<course>/` (by default
`data/out/`): a map and notes for each lecture, and an index. See
[examples/DEMO1000/](examples/DEMO1000/) for what they look like. Obsidian is one way to read
them, not the only one:

- **Any markdown editor** (Typora, VS Code, …). Marking works there too: change a symbol in a
  map's Level column to correct it, or add 📝 and the assessment's name once a § was examined.
- **Notion**: Settings → Import → Text & Markdown, or zip the course folder to keep its
  structure. Links to headings do not survive the import.
- **HTML pages**: set `html = true` in your config, and every render also writes
  `<output_dir>/<course>/html/`: one page per lecture (the map, then the notes) and
  `index.html`. Open them in a browser, or print a lecture to PDF to annotate it in GoodNotes or
  Notability. Word opens them too, and Notion imports them. They are read-only: marks only work
  in the markdown.

See [ADR 0019](docs/adr/0019-readers-without-obsidian.md) for why there is no Obsidian plugin.

## Development

```bash
uv sync
uv run pre-commit install
uv run pytest
```

## Licence

[MIT](LICENSE)
