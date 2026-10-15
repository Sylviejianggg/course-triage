"""Markdown output for Obsidian and GitHub (ADR 0017).

Per course: ``w1l1-map.md`` (the map and 📌 key points, for triage), ``w1l1-notes.md`` (the
lecture notes, for study) and ``index.md`` (every knowledge point). Links are standard
markdown with GitHub-style heading anchors. Every file starts with front matter holding a hash
of its body: a file whose body no longer matches was edited by its reader and is never
overwritten.

Rendering is pure: these functions turn stored data into text. ``write_file`` is the only
place that touches the disk.
"""

import hashlib
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from course_triage.models import (
    KeyPoint,
    KnowledgePoint,
    Label,
    LogisticsNote,
    MapRow,
    RowMarks,
    Section,
)
from course_triage.pipelines.index import IndexEntry
from course_triage.pipelines.notes import level_of

LEVEL_MARK = {"red": "🔴", "yellow": "🟡", "white": "⚪"}
CORRECTED = "✏️"
EXAMINED = "📝"
BASIS_NAME = {
    "lecturer_quote": "Lecturer",
    "assessment_info": "Assessment info",
    "past_exam": "Past exam",
    "practice_lab": "Practice/lab",
    "ed_staff": "Ed (staff)",
    "inferred": "Inferred",
}
KEY_POINT_HEADING = {
    "formula": "Formulas and rules",
    "mistake": "⚠️ Common mistakes",
    "forget": "🫥 Easy to forget",
}
MAP_NOTE = """\
> [!NOTE]
> **This map is a prediction**, made from the lecture and the course materials. It helps you \
decide what to study first; it does not replace studying the course, and exams can change.
> 🔴 **Key**: likely to be examined, study first (when unsure, the map says red) · \
🟡 **Know**: know the idea, go deeper if there is time · ⚪ **Low priority**: may still be \
examined, study last. ⚪ never means "skip".
> ⚠️ marks a reference the program could not verify; see the end of the page.
> **Your marks** in the Level column are kept: change the symbol to correct a level \
(✏️ shows it was corrected), add 📝 and the assessment's name once a § was examined."""
NOTES_NOTE = """\
> [!NOTE]
> **AI-written notes** of this lecture, in lecture order. They may contain mistakes: check the \
slides and the recording for anything that matters.
> 💬 stressed by the lecturer · ⚠️ common mistake · 🎬 said in class, not on the slides"""
INDEX_NOTE = """\
> [!NOTE]
> Every knowledge point of the course, A to Z. Search with your editor's search; each name \
links to its notes. The level comes from the lecture map."""


@dataclass(frozen=True)
class Lecture:
    course: str
    week: int
    seq: int
    title: str = ""

    @property
    def key(self) -> str:
        return f"w{self.week}l{self.seq}"

    @property
    def heading(self) -> str:
        name = f"{self.course} · Week {self.week}, lecture {self.seq}"
        return f"{name}: {self.title}" if self.title else name


def clock(ms: int) -> str:
    s = ms // 1000
    h, m, s = s // 3600, s // 60 % 60, s % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def github_slug(heading: str) -> str:
    """The anchor GitHub gives a heading: lower case, punctuation dropped, spaces to hyphens."""
    slug = re.sub(r"[^\w\- ]", "", heading.strip().lower())
    return slug.replace(" ", "-")


class Slugs:
    """Anchors for the headings of one file; repeats get -1, -2 as on GitHub."""

    def __init__(self) -> None:
        self.seen: dict[str, int] = {}

    def __call__(self, heading: str) -> str:
        slug = github_slug(heading)
        n = self.seen.get(slug, 0)
        self.seen[slug] = n + 1
        return slug if n == 0 else f"{slug}-{n}"


def section_span(first: int, last: int) -> str:
    return f"§{first}" if first == last else f"§{first}\u2013§{last}"  # en dash


def cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def level_cell(row: MapRow, labels: Sequence[Label]) -> str:
    """The Level cell: the corrected level if any (with ✏️), then 📝 and the assessment."""
    mine = {b.kind: b for b in labels if b.section == row.section}
    correction, examined = mine.get("correction"), mine.get("examined")
    cell = LEVEL_MARK[correction.level if correction and correction.level else row.level]
    if correction:
        cell += f" {CORRECTED}"
    if examined:
        cell += f" {EXAMINED} {examined.assessment}".rstrip()
    return cell


def _table_rows(body: str) -> list[tuple[int, list[str]]]:
    """(line index, cells) of each § row of the map table."""
    rows = []
    for i, line in enumerate(body.splitlines()):
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip())[1:-1]]
        if len(cells) >= 4 and re.fullmatch(r"§\d+", cells[0]):
            rows.append((i, cells))
    return rows


def read_marks(body: str) -> dict[int, RowMarks]:
    """The reader's marks, by §, from the body of a rendered map."""
    by_symbol = {mark: level for level, mark in LEVEL_MARK.items()}
    marks = {}
    for _, cells in _table_rows(body):
        cell = cells[3].replace("\ufe0f", "")  # emoji presentation selector, as some editors add
        found = {by_symbol[ch] for ch in cell if ch in by_symbol}
        examined = EXAMINED in cell
        assessment = cell.split(EXAMINED, 1)[1] if examined else ""
        marks[int(cells[0][1:])] = RowMarks(
            level=found.pop() if len(found) == 1 else None,
            examined=examined,
            assessment=" ".join(assessment.replace(CORRECTED.replace("\ufe0f", ""), "").split()),
        )
    return marks


def only_level_cells_differ(old: str, new: str) -> bool:
    """True when two map bodies are the same but for what the Level cells say."""

    def without_levels(body: str) -> list[str]:
        lines = body.splitlines()
        for i, cells in _table_rows(body):
            cells[3] = ""
            lines[i] = "| " + " | ".join(cells) + " |"
        return lines

    return without_levels(old) == without_levels(new)


def front_matter(lecture: Lecture | None, course: str, kind: str, body: str) -> str:
    digest = hashlib.sha256(body.encode()).hexdigest()
    lines = ["---", f"course: {course}"]
    if lecture is not None:
        lines.append(f"lecture: {lecture.key}")
    lines += [f"kind: {kind}", "generated_by: course-triage", f"content_hash: {digest}", "---", ""]
    return "\n".join(lines)


def _pages(material: str | None, pages: Sequence[int]) -> str:
    if material is None:
        return ""
    return f"{material} p.{', '.join(map(str, pages))}" if pages else material


def _point_anchors(points: Sequence[KnowledgePoint]) -> list[str]:
    """The anchor of each point's heading in the notes file, in the order rendered."""
    slugs = Slugs()
    slugs(NOTES_LOGISTICS)
    anchors = []
    topic = None
    n = 0
    for p in points:
        if p.topic != topic:
            topic, n = p.topic, n + 1
            slugs(f"{n}. {topic}")
        anchors.append(slugs(p.title))
    return anchors


NOTES_LOGISTICS = "0. Course logistics & assessment"


def render_map(
    lecture: Lecture,
    sections: Sequence[Section],
    rows: Sequence[MapRow],
    key_points: Sequence[KeyPoint],
    points: Sequence[KnowledgePoint] = (),
    labels: Sequence[Label] = (),
) -> str:
    """The map; ``rows`` as the model made them, ``labels`` the reader's marks on them."""
    notes_file = f"{lecture.key}-notes.md"
    anchors = _point_anchors(points)
    by_n = {s.n: s for s in sections}
    out = [f"# {lecture.heading}: map", "", MAP_NOTE, ""]
    if points:
        out += [f"Study it in the [lecture notes]({notes_file}).", ""]
    out += [
        "| § | Time | Topic | Level | Basis | Summary | Where to study |",
        "|---|---|---|---|---|---|---|",
    ]
    unverified = []
    for r in rows:
        s = by_n[r.section]
        basis = BASIS_NAME[r.basis] + (f" ({r.basis_source})" if r.basis_source else "")
        where = {
            "slides": _pages(r.where_material, r.where_pages),
            "this_row": "This row",
            "transcript": f"Recording §{r.section}",
            "none": "—",
        }[r.where_kind]
        links = [
            f"[notes]({notes_file}#{anchors[i]})"
            for i, p in enumerate(points)
            if p.first_section <= r.section <= p.last_section
        ]
        if links and r.where_kind != "none":
            where += " · " + " ".join(dict.fromkeys(links))
        summary = cell(r.summary) + (" ⚠️" if r.problems else "")
        out.append(
            f"| §{r.section} | {clock(s.start_ms)} | {cell(s.title)} | {level_cell(r, labels)} "
            f"| {basis} | {summary} | {where} |"
        )
        unverified += [f"§{r.section}: {p}" for p in r.problems]

    out += ["", "## 📌 Key points"]
    for kind, heading in KEY_POINT_HEADING.items():
        items = [k for k in key_points if k.kind == kind]
        if not items:
            continue
        out += ["", f"### {heading}", ""]
        for k in items:
            source = " · ".join(
                x
                for x in (
                    _pages(k.material, [k.page] if k.page else []),
                    f"§{k.section}" if k.section else "",
                )
                if x
            )
            out.append(
                f"- {k.text}" + (f" ({source})" if source else "") + (" ⚠️" if k.problems else "")
            )
            unverified += [f"📌 {k.text[:40]}…: {p}" for p in k.problems]
    out += _unverified(unverified)
    return "\n".join(out) + "\n"


def render_notes(
    lecture: Lecture,
    sections: Sequence[Section],
    rows: Sequence[MapRow],
    logistics: Sequence[LogisticsNote],
    points: Sequence[KnowledgePoint],
) -> str:
    out = [
        f"# {lecture.heading}: notes",
        "",
        NOTES_NOTE,
        "",
        f"Triage it with the [lecture map]({lecture.key}-map.md).",
        "",
        f"## {NOTES_LOGISTICS}",
        "",
    ]
    unverified = []
    graded = [s for s in sections if s.kind == "graded"]
    if not logistics and not graded:
        out.append("Nothing about the course itself was said in this lecture.")
    for n in logistics:
        out.append(f"- {n.text} (§{n.section})" + (" ⚠️" if n.problems else ""))
        unverified += [f"§{n.section} logistics: {p}" for p in n.problems]
    for s in graded:
        out.append(
            f"- Graded task walkthrough at {clock(s.start_ms)} (§{s.n}): not summarised; "
            "watch the recording."
        )
    topic = None
    number = 0
    for p in points:
        if p.topic != topic:
            topic, number = p.topic, number + 1
            out += ["", f"## {number}. {topic}"]
        span = section_span(p.first_section, p.last_section)
        meta = [span, LEVEL_MARK[level_of(p, rows)]]
        if p.slides:
            meta.append("slides " + _pages(p.slides, p.pages))
        if p.related:
            meta.append("related: " + ", ".join(p.related))
        out += [
            "",
            f"### {p.title}",
            "",
            f"*{' · '.join(meta)}*" + (" ⚠️" if p.problems else ""),
            "",
            p.body,
        ]
        unverified += [f"{p.title}: {x}" for x in p.problems]
    out += [
        "",
        "---",
        "",
        f"Before an exam, review the [📌 key points]({lecture.key}-map.md#-key-points).",
    ]
    out += _unverified(unverified)
    return "\n".join(out) + "\n"


def render_index(course: str, entries: Sequence[IndexEntry]) -> str:
    out = [
        f"# {course} · Knowledge index",
        "",
        INDEX_NOTE,
        "",
        "| Knowledge point | Lecture | § | Level | Slides | Related |",
        "|---|---|---|---|---|---|",
    ]
    by_lecture: dict[tuple[int, int], list[IndexEntry]] = {}
    for e in entries:
        by_lecture.setdefault((e.week, e.seq), []).append(e)
    linked = []
    for (week, seq), lecture_entries in by_lecture.items():
        slugs = _point_anchors([_as_point(e) for e in lecture_entries])
        linked += [
            (e, f"w{week}l{seq}-notes.md#{a}") for e, a in zip(lecture_entries, slugs, strict=True)
        ]
    for e, href in sorted(linked, key=lambda x: (x[0].title.casefold(), x[0].week, x[0].seq)):
        span = section_span(e.first_section, e.last_section)
        flag = "" if e.verified else " ⚠️"
        out.append(
            f"| [{cell(e.title)}]({href}){flag} | W{e.week} L{e.seq} | {span} "
            f"| {LEVEL_MARK[e.level]} | {_pages(e.slides, e.pages) or '—'} "
            f"| {', '.join(e.related) or '—'} |"
        )
    return "\n".join(out) + "\n"


def _as_point(e: IndexEntry) -> KnowledgePoint:
    return KnowledgePoint(
        e.topic,
        e.title,
        e.first_section,
        e.last_section,
        e.slides,
        e.pages,
        "x",
        "",
        None,
        e.related,
    )


def _unverified(items: Sequence[str]) -> list[str]:
    if not items:
        return []
    return [
        "",
        "## Unverified references",
        "",
        "The program could not check these; read them with care.",
        "",
    ] + [f"- {i}" for i in items]


class Written(StrEnum):
    NEW = "new"
    UPDATED = "updated"
    UNCHANGED = "unchanged"
    EDITED = "kept: edited by you"
    FOREIGN = "kept: not written by course-triage"


_HASH = re.compile(r"^content_hash: ([0-9a-f]{64})$", re.MULTILINE)


def split_front_matter(text: str) -> tuple[str | None, str]:
    """(content hash, body) of a file we wrote; (None, text) for anything else."""
    if not text.startswith("---\n"):
        return None, text
    end = text.find("\n---\n", 4)
    if end < 0:
        return None, text
    head, body = text[4:end], text[end + 5 :]
    match = _HASH.search(head)
    if match is None or "generated_by: course-triage" not in head:
        return None, text
    return match.group(1), body


def write_file(
    path: Path,
    lecture: Lecture | None,
    course: str,
    kind: str,
    body: str,
    replaceable: Callable[[str], bool] | None = None,
) -> Written:
    """Write a rendered file, unless its reader has edited it since we wrote it.

    An edited file is still replaced when ``replaceable(its body)`` says the edits are all
    carried into ``body`` (the marks on a map, once they are stored as labels).
    """
    if path.exists():
        digest, old_body = split_front_matter(path.read_text(encoding="utf-8"))
        if digest is None:
            return Written.FOREIGN
        edited = hashlib.sha256(old_body.encode()).hexdigest() != digest
        if edited and not (replaceable and replaceable(old_body)):
            return Written.EDITED
        if old_body == body:
            return Written.UNCHANGED
        status = Written.UPDATED
    else:
        status = Written.NEW
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(front_matter(lecture, course, kind, body) + body, encoding="utf-8")
    tmp.replace(path)
    return status
