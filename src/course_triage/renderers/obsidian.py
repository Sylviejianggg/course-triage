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
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from course_triage.models import (
    DEFAULT_LANGUAGE,
    KeyPoint,
    KnowledgePoint,
    Label,
    LogisticsNote,
    MapRow,
    RowMarks,
    Section,
)
from course_triage.pipelines.index import IndexEntry
from course_triage.pipelines.notes import coverage_gaps, level_of
from course_triage.renderers.strings import Strings, strings_for

LEVEL_MARK = {"red": "🔴", "yellow": "🟡", "white": "⚪"}
CORRECTED = "✏️"
EXAMINED = "📝"
# What a reader may type instead of the symbols, in any output language and any case (ADR 0018
# revision): emoji are awkward to type in a table cell. Whole words only; a render writes the
# symbols back.
LEVEL_WORDS = {
    "red": "red",
    "yellow": "yellow",
    "white": "white",
    "红": "red",
    "黄": "yellow",
    "白": "white",
    # the names the Chinese legend gives the levels
    "重点": "red",
    "了解": "yellow",
    "低优先": "white",
    "低优先级": "white",
}
_EXAMINED_WORD = re.compile(r"(?<!\S)(?:exam|考)(?!\S)", re.IGNORECASE)


@dataclass(frozen=True)
class Lecture:
    course: str
    week: int
    seq: int
    title: str = ""
    language: str = DEFAULT_LANGUAGE  # of everything written for this lecture (ADR 0023)
    # The renderers default to GitHub anchors, as in examples/; a config defaults to Obsidian's.
    links: str = "github"  # how links point at headings (ADR 0024)

    @property
    def key(self) -> str:
        return f"w{self.week}l{self.seq}"

    @property
    def strings(self) -> Strings:
        return strings_for(self.language)

    @property
    def heading(self) -> str:
        name = self.strings.lecture_heading.format(course=self.course, week=self.week, seq=self.seq)
        return (
            self.strings.titled_heading.format(name=name, title=self.title) if self.title else name
        )


def clock(ms: int) -> str:
    s = ms // 1000
    h, m, s = s // 3600, s // 60 % 60, s % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def github_slug(heading: str) -> str:
    """The anchor GitHub gives a heading: lower case, punctuation dropped, spaces to hyphens."""
    slug = re.sub(r"[^\w\- ]", "", heading.strip().lower())
    return slug.replace(" ", "-")


# Characters that would end or change a link's target in markdown or a URL: percent-encoded in
# an Obsidian anchor. Everything else, Chinese included, stays readable in the file.
_ENCODED = {c: f"%{ord(c):02X}" for c in "% ()<>[]#|^\\`"}


def obsidian_anchor(heading: str) -> str:
    """The anchor Obsidian follows to a heading: the heading's text, encoded for a link."""
    return "".join(_ENCODED.get(c, c) for c in heading.strip())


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


def section_list(numbers: Sequence[int], separator: str) -> str:
    """§ numbers as runs, each a ``section_span``: [5, 6, 7, 9] is §5 to §7, then §9."""
    runs: list[list[int]] = []
    for n in sorted(set(numbers)):
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    return separator.join(section_span(first, last) for first, last in runs)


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
        # The examined mark: 📝, or the word, whichever comes first; the assessment follows it.
        starts = [(cell.find(EXAMINED), len(EXAMINED))] if EXAMINED in cell else []
        if word := _EXAMINED_WORD.search(cell):
            starts.append((word.start(), len(word.group())))
        at, length = min(starts) if starts else (len(cell), 0)
        examined = bool(starts)
        assessment = cell[at + length :]
        # Symbols count anywhere, as before; words only before the assessment, a free text.
        words = cell[:at].replace(CORRECTED.replace("\ufe0f", ""), " ")
        for symbol in by_symbol:
            words = words.replace(symbol, " ")
        found = {by_symbol[ch] for ch in cell if ch in by_symbol} | {
            LEVEL_WORDS[w] for w in words.casefold().split() if w in LEVEL_WORDS
        }
        marks[int(cells[0][1:])] = RowMarks(
            level=found.pop() if len(found) == 1 else None,
            examined=examined,
            assessment=" ".join(assessment.replace(CORRECTED.replace("\ufe0f", ""), "").split()),
            other=" ".join(w for w in words.split() if w.casefold() not in LEVEL_WORDS),
        )
    return marks


# A link to a heading: the file part, then the anchor in either style (ADR 0024).
_HEADING_LINK = re.compile(r"(\]\([^)\s#]+\.md#)([^)\s]+)\)")


def _without_anchors(body: str) -> str:
    """``body`` with the anchor of every link to a heading left out, whatever its style."""
    return _HEADING_LINK.sub(lambda m: f"{m[1]})", body)


def only_level_cells_differ(old: str, new: str) -> bool:
    """True when two map bodies are the same but for what the Level cells say.

    Anchors do not count either: the renderer writes them, in the style ``links`` asks for, and
    GitHub's -1, -2 for a repeated heading have no Obsidian form. So after ``links`` changes, a
    map the reader marked is still rewritten with the new links (ADR 0024).
    """

    def without_levels(body: str) -> list[str]:
        body = _without_anchors(body)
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


def _anchor(heading: str, links: str) -> str:
    """The anchor of a heading whose text is unique in its file."""
    return obsidian_anchor(heading) if links == "obsidian" else github_slug(heading)


def _topic_headings(points: Sequence[KnowledgePoint]) -> list[str]:
    """The heading of each point's topic in the notes file: topics are numbered from 1."""
    headings = []
    topic = None
    number = 0
    for p in points:
        if p.topic != topic:
            topic, number = p.topic, number + 1
        headings.append(f"{number}. {topic}")
    return headings


def _obsidian_anchors(points: Sequence[KnowledgePoint], strings: Strings) -> list[str]:
    """Obsidian opens the first heading with a link's text, so a title the notes file has more
    than once is reached through its topic's heading, "2. Topic#Title" (tried in Obsidian
    2026-12-15); only through a topic heading said once, as Obsidian looks under the first."""
    topics = _topic_headings(points)
    headings = [strings.notes_logistics, *dict.fromkeys(topics), *(p.title for p in points)]
    said = Counter(h.strip() for h in headings)
    anchors = []
    for p, topic in zip(points, topics, strict=True):
        through = said[p.title.strip()] > 1 and said[topic.strip()] == 1
        anchors.append((f"{obsidian_anchor(topic)}#" if through else "") + obsidian_anchor(p.title))
    return anchors


def _point_anchors(
    points: Sequence[KnowledgePoint], strings: Strings, links: str = "github"
) -> list[str]:
    """The anchor of each point's heading in the notes file, in the order rendered."""
    if links == "obsidian":
        return _obsidian_anchors(points, strings)
    slugs = Slugs()
    slugs(strings.notes_logistics)
    anchors = []
    topic = None
    n = 0
    for p in points:
        if p.topic != topic:
            topic, n = p.topic, n + 1
            slugs(f"{n}. {topic}")
        anchors.append(slugs(p.title))
    return anchors


def render_map(
    lecture: Lecture,
    sections: Sequence[Section],
    rows: Sequence[MapRow],
    key_points: Sequence[KeyPoint],
    points: Sequence[KnowledgePoint] = (),
    labels: Sequence[Label] = (),
) -> str:
    """The map; ``rows`` as the model made them, ``labels`` the reader's marks on them."""
    S = lecture.strings
    notes_file = f"{lecture.key}-notes.md"
    anchors = _point_anchors(points, S, lecture.links)
    by_n = {s.n: s for s in sections}
    out = [f"# {S.map_title.format(heading=lecture.heading)}", "", S.map_note, ""]
    if points:
        out += [S.study_in_notes.format(href=notes_file), ""]
    out += [S.map_header, "|---|---|---|---|---|---|---|"]
    unverified = []
    for r in rows:
        s = by_n[r.section]
        graded = s.kind == "graded"
        basis = S.basis_name[r.basis]
        if r.basis_source:
            basis = S.basis_with_source.format(name=basis, source=r.basis_source)
        where = {
            "slides": _pages(r.where_material, r.where_pages),
            "this_row": S.where_this_row,
            "transcript": S.where_recording.format(n=r.section),
            "none": "—",
        }[r.where_kind]
        links = [
            f"[{S.notes_link}]({notes_file}#{anchors[i]})"
            for i, p in enumerate(points)
            if p.first_section <= r.section <= p.last_section
        ]
        # A graded row shows only its time, by § kind: its where_kind is "transcript" too, and a
        # knowledge point may span it (§5-§7 around a graded §6).
        if links and r.where_kind != "none" and not graded:
            where += " · " + " ".join(dict.fromkeys(links))
        title = S.graded_title if graded else cell(s.title)
        summary = (S.graded_title if graded else cell(r.summary)) + (" ⚠️" if r.problems else "")
        out.append(
            f"| §{r.section} | {clock(s.start_ms)} | {title} | {level_cell(r, labels)} "
            f"| {basis} | {summary} | {where} |"
        )
        unverified += [f"§{r.section}: {p}" for p in r.problems]

    out += ["", f"## {S.key_points}"]
    for kind, heading in S.key_point_heading.items():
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
                f"- {k.text}"
                + (S.cite.format(x=source) if source else "")
                + (" ⚠️" if k.problems else "")
            )
            unverified += [f"📌 {k.text[:40]}…: {p}" for p in k.problems]
    out += _unverified(unverified, S)
    return "\n".join(out) + "\n"


def render_notes(
    lecture: Lecture,
    sections: Sequence[Section],
    rows: Sequence[MapRow],
    logistics: Sequence[LogisticsNote],
    points: Sequence[KnowledgePoint],
) -> str:
    S = lecture.strings
    out = [
        f"# {S.notes_title.format(heading=lecture.heading)}",
        "",
        S.notes_note,
        "",
        S.triage_link.format(href=f"{lecture.key}-map.md"),
        "",
        f"## {S.notes_logistics}",
        "",
    ]
    unverified = []
    graded = [s for s in sections if s.kind == "graded"]
    if not logistics and not graded:
        out.append(S.no_logistics)
    for n in logistics:
        out.append(f"- {n.text}{S.cite.format(x=f'§{n.section}')}" + (" ⚠️" if n.problems else ""))
        unverified += [S.unverified_logistics.format(n=n.section, problem=p) for p in n.problems]
    for s in graded:
        out.append(S.graded_note.format(title=S.graded_title, time=clock(s.start_ms), n=s.n))
    heading = None
    for p, topic in zip(points, _topic_headings(points), strict=True):
        if topic != heading:
            heading = topic
            out += ["", f"## {topic}"]
        span = section_span(p.first_section, p.last_section)
        meta = [span, LEVEL_MARK[level_of(p, rows)]]
        if p.slides:
            meta.append(S.slides_meta.format(pages=_pages(p.slides, p.pages)))
        if p.related:
            meta.append(S.related_meta.format(names=", ".join(p.related)))
        out += [
            "",
            f"### {p.title}",
            "",
            f"*{' · '.join(meta)}*" + (" ⚠️" if p.problems else ""),
            "",
            p.body,
        ]
        unverified += [f"{p.title}: {x}" for x in p.problems]
    out += ["", "---", ""]
    # Worked out here, not stored: the red ones follow the map as the reader corrected it, as
    # the levels above do (ADR 0015).
    content, red = coverage_gaps(sections, rows, points, logistics)
    if missing := sorted(set(content) | set(red)):
        listed = section_list(missing, S.list_separator)
        if red:
            listed += S.uncovered_red.format(sections=section_list(red, S.list_separator))
        out += [S.uncovered.format(sections=listed), ""]
    out += [
        S.review_key_points.format(
            href=f"{lecture.key}-map.md#{_anchor(S.key_points, lecture.links)}"
        ),
    ]
    out += _unverified(unverified, S)
    return "\n".join(out) + "\n"


def render_index(
    course: str,
    entries: Sequence[IndexEntry],
    language: str = DEFAULT_LANGUAGE,
    links: str = "github",
    lecture_number: Callable[[int, int], int | None] | None = None,
) -> str:
    """``lecture_number`` gives which lecture of the course a week and seq is (Course does).

    Topics A to Z, the same topic (ignoring case) together across lectures; within a topic, in
    the order taught (ADR 0030 decision 11). Each lecture names its own topics: the program
    does not guess which differently worded ones are the same."""
    S = strings_for(language)

    def lecture(week: int, seq: int) -> str:
        n = lecture_number(week, seq) if lecture_number else None
        if n is None:
            return S.index_lecture.format(week=week, seq=seq)
        return S.index_lecture_number.format(week=week, seq=seq, n=n)

    out = [
        f"# {S.index_title.format(course=course)}",
        "",
        S.index_note,
        "",
        S.index_header,
        "|---|---|---|---|---|---|---|",
    ]
    by_lecture: dict[tuple[int, int], list[IndexEntry]] = {}
    for e in entries:
        by_lecture.setdefault((e.week, e.seq), []).append(e)
    linked = []
    for (week, seq), lecture_entries in by_lecture.items():
        # Anchors come from the notes file's own headings, in its own language (ADR 0023).
        notes_strings = strings_for(lecture_entries[0].language)
        slugs = _point_anchors([_as_point(e) for e in lecture_entries], notes_strings, links)
        linked += [
            (e, f"w{week}l{seq}-notes.md#{a}") for e, a in zip(lecture_entries, slugs, strict=True)
        ]

    def taught(e: IndexEntry) -> tuple[str, int, int, int]:
        return e.topic.casefold(), e.week, e.seq, e.first_section

    # sorted() is stable: points that start in the same § keep the notes' order.
    for e, href in sorted(linked, key=lambda x: taught(x[0])):
        span = section_span(e.first_section, e.last_section)
        flag = (S.graded_mark if e.graded else "") + ("" if e.verified else " ⚠️")
        out.append(
            f"| {cell(e.topic)} | [{cell(e.title)}]({href}){flag} | {lecture(e.week, e.seq)} "
            f"| {span} "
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


def _unverified(items: Sequence[str], strings: Strings) -> list[str]:
    if not items:
        return []
    return [
        "",
        f"## {strings.unverified_heading}",
        "",
        strings.unverified_text,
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
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:  # saved in another encoding: not a file we can update
            return Written.FOREIGN
        digest, old_body = split_front_matter(text)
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
