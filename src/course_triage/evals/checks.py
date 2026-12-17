"""Layer 1 (ADR 0005, design §7): deterministic checks on any lecture. No LLM, no answer key.

Most references are already verified when the pipelines write them (the ``problems`` of each
row and point); here they are counted. Three things are invariants rather than measurements, and
any breach is a failure: the § cover the lecture and each has one map row; the rendered files
have the expected shape; a graded § shows only its time (design §9), checked on the files
themselves, the last place it could leak.

"Notes agree with the map" (design §7) is not checked: a point's level is computed from the map
when it is rendered, and its § range is validated when it is written.
"""

import re
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, replace
from itertools import pairwise
from pathlib import Path

from course_triage.models import (
    KeyPoint,
    KnowledgePoint,
    Label,
    LogisticsNote,
    MapRow,
    Material,
    Section,
    Segment,
)
from course_triage.pipelines.notes import coverage_gaps, without_code
from course_triage.renderers.obsidian import (
    LEVEL_MARK,
    Lecture,
    clock,
    level_cell,
    notes_subheadings,
    split_front_matter,
)
from course_triage.renderers.strings import EN, Strings
from course_triage.store.courses import ensure_course
from course_triage.store.labels import labels_of
from course_triage.store.maps import map_of, mapped_lectures
from course_triage.store.materials import lecture_slides
from course_triage.store.notes import notes_of
from course_triage.store.sections import output_language_of, sections_of
from course_triage.store.transcripts import segments_of

MAX_GAP_MS = 5 * 60 * 1000

# Words that name a piece of assessed work. The red line (design §9) rests on one LLM decision,
# the segmentation's "graded"; a § that says these but is not graded may be a walkthrough that
# was missed, and is flagged for the user to look at. Never acted on: logistics say them too.
# Not "specification": in a real lecture it was the subject matter (a function's spec), not work.
GRADED_CUES = re.compile(
    r"\b(?:assignments?|projects?|homework|task|lab test)\s+(?:\d+|one|two|three|four|five)\b"
    r"|\bdue (?:in|on|by|next|this)\b|\bsubmi(?:t|ssion)\b"
    r"|\bhand(?:ed)? in\b",
    re.IGNORECASE,
)
# A citation such as "(§4)" in either kind of bracket: a Chinese file has full-width ones
# (Strings.cite), and a check that knew only one kind would pass the other unread.
_OPEN, _CLOSE = "[(\uff08]", "[)\uff09]"
_CITATION_AT_END = rf"{_OPEN}([^()\uff08\uff09]*){_CLOSE}( ⚠️)?$"
REFERENCE_PROBLEMS = ("basis:", "where:", "source:", "slides:", "related:", "code:")

# An NB or Note box, as pypdf or markdown gives it: a line starting "NB:" / "N.B." / "Note -",
# perhaps quoted. Not yet calibrated on real slides (design §14).
NB_BOX = re.compile(
    r"^[ \t]*(?:>[ \t]*)?(?:N\.?B\.?|Note)[ \t]*[:.\-\u2013][ \t]*(\S.*)$", re.MULTILINE
)


@dataclass(frozen=True)
class LectureChecks:
    key: str
    failures: tuple[str, ...]  # breached invariants
    max_gap_ms: int  # longest stretch between two § (or before the first, after the last)
    evidence: tuple[int, int]  # (verified, cited): map rows and knowledge points
    references: tuple[int, int]  # (resolved, items): map rows, key points, knowledge points
    content_covered: tuple[int, int]  # content § with a knowledge point
    red_covered: tuple[int, int]  # red § (not graded) with a knowledge point
    nb_boxes: tuple[int, int]  # NB boxes found on the slides that reached 🫥 easy to forget
    possible_graded: tuple[int, ...] = ()  # § not graded whose captions name assessed work


def nb_boxes(slides: Sequence[Material]) -> list[tuple[str, int, str]]:
    """(slides name, page, text) of every NB box found on the slides."""
    return [
        (m.name, page, text.strip())
        for m in slides
        for page, body in enumerate(m.pages, 1)
        for text in NB_BOX.findall(body)
    ]


def possible_graded(sections: Sequence[Section], captions: Sequence[Segment]) -> list[int]:
    """§ not marked graded whose captions name assessed work: worth a look (design §9)."""
    flagged = []
    for s in sections:
        if s.kind == "graded":
            continue
        said = " ".join(c.text for c in captions if s.start_ms <= c.start_ms < s.end_ms)
        if GRADED_CUES.search(said):
            flagged.append(s.n)
    return flagged


def section_failures(sections: Sequence[Section], captions: Sequence[Segment]) -> list[str]:
    """§ numbered 1..n, in order, not overlapping, and every caption inside one of them."""
    found = []
    if not sections:
        return ["no §"]
    if [s.n for s in sections] != list(range(1, len(sections) + 1)):
        found.append("§ are not numbered 1..n")
    for prev, cur in pairwise(sections):
        if cur.start_ms < prev.end_ms:
            found.append(f"§{prev.n} and §{cur.n} overlap")
    for s in sections:
        if s.end_ms <= s.start_ms:
            found.append(f"§{s.n} is empty")
    outside = [
        c for c in captions if not any(s.start_ms <= c.start_ms < s.end_ms for s in sections)
    ]
    if outside:
        found.append(
            f"{len(outside)} captions are in no §, the first at {clock(outside[0].start_ms)}"
        )
    return found


def max_gap(sections: Sequence[Section], captions: Sequence[Segment]) -> int:
    edges = [captions[0].start_ms, *(x for s in sections for x in (s.start_ms, s.end_ms))]
    edges.append(captions[-1].end_ms)
    return max(max(0, b - a) for a, b in zip(edges[::2], edges[1::2], strict=True))


def _cells(line: str) -> list[str]:
    return [c.strip() for c in re.split(r"(?<!\\)\|", line.strip())[1:-1]]


def map_file_failures(
    text: str,
    sections: Sequence[Section],
    rows: Sequence[MapRow],
    labels: Sequence[Label] = (),
    strings: Strings = EN,
) -> list[str]:
    """Shape of the rendered map, and nothing but a time for a graded §.

    A Level cell shows the stored level, or the reader's correction and marks (``labels``).
    ``strings``: the fixed text of the lecture's language.
    """
    found = []
    body = split_front_matter(text)[1]
    header = _cells(strings.map_header)  # by cell, so a table its reader aligned still counts
    table = [
        line for line in body.splitlines() if line.startswith("| §") and _cells(line) != header
    ]
    if len(table) != len(sections):
        found.append(f"map file: {len(table)} table rows for {len(sections)} §")
    by_n = {r.section: r for r in rows}
    graded = {s.n for s in sections if s.kind == "graded"}
    for line, s in zip(table, sections, strict=False):
        cells = _cells(line)
        if len(cells) != 7:
            found.append(f"map file: §{s.n} has {len(cells)} columns, not 7")
            continue
        n, time, topic, level, _, summary, where = cells
        if n != f"§{s.n}" or time != clock(s.start_ms):
            found.append(f"map file: row {n} {time} is not §{s.n} at {clock(s.start_ms)}")
        if s.n not in by_n or level != level_cell(by_n[s.n], labels):
            found.append(f"map file: §{s.n} level {level!r} is not the stored one")
        if s.n in graded and (topic, summary, where) != (
            strings.graded_title,
            strings.graded_title,
            strings.where_recording.format(n=s.n),
        ):
            found.append(f"red line: map file shows more than the time of graded §{s.n}")
    for line in body.splitlines():
        cited = re.search(_CITATION_AT_END, line) if line.startswith("- ") else None
        if cited and graded & {int(n) for n in re.findall(r"§(\d+)", cited.group(1))}:
            found.append("red line: a key point in the map file cites a graded §")
    return found


def notes_file_failures(
    text: str,
    sections: Sequence[Section],
    points: Sequence[KnowledgePoint],
    strings: Strings = EN,
    logistics: Sequence[LogisticsNote] = (),
) -> list[str]:
    """Shape of the rendered notes, in the order taught (ADR 0030 decision 11), and nothing
    but a time for a graded §."""
    found = []
    body = split_front_matter(text)[1]
    # A comment in copied code can look like a heading.
    headings = [line for line in without_code(body).splitlines() if line.startswith("### ")]
    expected = notes_subheadings(points, logistics, strings)
    if len(headings) != len(expected):
        n = len(headings) - (len(expected) - len(points))  # less the logistics inside topics
        found.append(f"notes file: {n} point headings for {len(points)} points")
    elif [h.strip() for h in headings] != [h.strip() for h in expected]:
        found.append("notes file: the headings are not the notes in the order taught")
    for meta in re.findall(r"^\*(§[^*]*)\*", body, re.MULTILINE):
        parts = meta.split(" · ")
        if len(parts) < 2 or parts[1] not in LEVEL_MARK.values():
            found.append(f"notes file: no level in {meta!r}")
    graded = {s.n for s in sections if s.kind == "graded"}
    for s in sections:
        if s.n not in graded:
            continue
        fixed = strings.graded_note.format(
            title=strings.graded_title, time=clock(s.start_ms), n=s.n
        )
        if len(re.findall(rf"{_OPEN}§{s.n}{_CLOSE}", body)) != 1 or fixed not in body:
            found.append(f"red line: notes file shows more than the time of graded §{s.n}")
        if re.search(rf"^\*§{s.n} · ", body, re.MULTILINE):
            found.append(f"red line: a knowledge point in the notes file is graded §{s.n} only")
    return found


def count(items: Sequence[tuple[str, ...]], prefixes: tuple[str, ...]) -> tuple[int, int]:
    """(items with no problem starting with ``prefixes``, items)."""
    clean = sum(not any(p.startswith(prefixes) for p in problems) for problems in items)
    return clean, len(items)


def check_lecture(
    lecture: Lecture,
    captions: Sequence[Segment],
    sections: Sequence[Section],
    rows: Sequence[MapRow],
    key_points: Sequence[KeyPoint],
    points: Sequence[KnowledgePoint],
    logistics: Sequence[LogisticsNote],
    slides: Sequence[Material],
    map_text: str | None,
    notes_text: str | None,
    labels: Sequence[Label] = (),
) -> LectureChecks:
    failures = section_failures(sections, captions)
    if sorted(r.section for r in rows) != [s.n for s in sections]:
        failures.append("the map does not have exactly one row per §")
    if map_text is None:
        failures.append("map file: missing")
    else:
        failures += map_file_failures(map_text, sections, rows, labels, lecture.strings)
    if (points or logistics) and notes_text is None:
        failures.append("notes file: missing")
    elif notes_text is not None:
        failures += notes_file_failures(notes_text, sections, points, lecture.strings, logistics)

    cited = [r for r in rows if r.evidence_quote is not None]  # all but graded rows
    content, red = coverage_gaps(sections, rows, points, logistics)
    n_content = sum(s.kind == "content" for s in sections)
    graded = {s.n for s in sections if s.kind == "graded"}
    n_red = sum(r.level == "red" and r.section not in graded for r in rows)
    boxes = nb_boxes(slides)
    forgotten = {(k.material, k.page) for k in key_points if k.kind == "forget"}
    return LectureChecks(
        key=lecture.key,
        failures=tuple(failures),
        max_gap_ms=max_gap(sections, captions) if sections and captions else 0,
        evidence=count([r.problems for r in cited] + [p.problems for p in points], ("evidence:",)),
        references=count(
            [r.problems for r in cited]
            + [k.problems for k in key_points]
            + [p.problems for p in points],
            REFERENCE_PROBLEMS,
        ),
        content_covered=(n_content - len(content), n_content),
        red_covered=(n_red - len(red), n_red),
        nb_boxes=(sum((name, page) in forgotten for name, page, _ in boxes), len(boxes)),
        possible_graded=tuple(possible_graded(sections, captions)),
    )


def check_course(
    conn: sqlite3.Connection, code: str, term: str, output_dir: Path
) -> list[LectureChecks]:
    """Check every mapped lecture of a course, and its files under ``output_dir/code``."""
    course_id = ensure_course(conn, code, term)
    checked = []
    for transcript_id, week, seq, title in mapped_lectures(conn, course_id):
        lecture = Lecture(code, week, seq, title, output_language_of(conn, transcript_id))
        mapped = map_of(conn, transcript_id)
        assert mapped is not None
        logistics, points = notes_of(conn, transcript_id) or ([], [])
        files: dict[str, str | None] = {}
        unreadable = []
        for kind in ("map", "notes"):
            path = output_dir / code / f"{lecture.key}-{kind}.md"
            try:
                files[kind] = path.read_text(encoding="utf-8") if path.is_file() else None
            except UnicodeDecodeError:  # one file saved in another encoding: say which
                files[kind] = None
                unreadable.append(kind)
        checks = check_lecture(
            lecture,
            segments_of(conn, transcript_id),
            sections_of(conn, transcript_id),
            *mapped,
            points,
            logistics,
            lecture_slides(conn, course_id, week, seq),
            files["map"],
            files["notes"],
            labels_of(conn, transcript_id),
        )
        if unreadable:
            missing = {f"{kind} file: missing" for kind in unreadable}
            checks = replace(
                checks,
                failures=tuple(f for f in checks.failures if f not in missing)
                + tuple(f"{kind} file: not UTF-8 text" for kind in unreadable),
            )
        checked.append(checks)
    return checked


def _ratio(hits_total: tuple[int, int]) -> str:
    return f"{hits_total[0]}/{hits_total[1]}"


def render_checks(checked: Sequence[LectureChecks]) -> list[str]:
    """Markdown lines: one table row per lecture, then every failure."""
    out = [
        "| Lecture | Invariants | Longest gap | Evidence verified | References resolved "
        "| Content § in the notes | 🔴 § in the notes | NB boxes in 🫥 easy to forget "
        "| Graded work? |",
        "|---|---|--:|--:|--:|--:|--:|--:|---|",
    ]
    for c in checked:
        gap = clock(c.max_gap_ms) + (" ⚠️" if c.max_gap_ms > MAX_GAP_MS else "")
        out.append(
            f"| {c.key} | {'✗ ' + str(len(c.failures)) if c.failures else '✓'} | {gap} "
            f"| {_ratio(c.evidence)} | {_ratio(c.references)} | {_ratio(c.content_covered)} "
            f"| {_ratio(c.red_covered)} | {_ratio(c.nb_boxes)} "
            f"| {' '.join(f'⚠️ §{n}' for n in c.possible_graded) or '✓'} |"
        )
    failures = [f"- {c.key}: {f}" for c in checked for f in c.failures]
    out += ["", "Failures:", "", *failures] if failures else []
    looks = [
        f"- {c.key} §{n}: names assessed work but is not marked graded; check what its map row "
        "and notes say"
        for c in checked
        for n in c.possible_graded
    ]
    return out + (["", "Look at:", "", *looks] if looks else [])
