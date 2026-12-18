"""Layer-1 checks: the recorded demo passes, and each breach is caught by the check meant for it."""

import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest

from course_triage.cli import run_demo
from course_triage.demo.build import load_course
from course_triage.evals.checks import (
    LectureChecks,
    check_lecture,
    nb_boxes,
    possible_graded,
    render_checks,
)
from course_triage.models import (
    KeyPoint,
    KnowledgePoint,
    LogisticsNote,
    MapRow,
    Material,
    Section,
    Segment,
)
from course_triage.renderers.obsidian import Lecture
from course_triage.store import connect
from course_triage.store.courses import ensure_course
from course_triage.store.maps import map_of
from course_triage.store.materials import lecture_slides
from course_triage.store.notes import notes_of
from course_triage.store.sections import sections_of
from course_triage.store.transcripts import segments_of

DEMO = load_course()
LECTURE = Lecture(DEMO.code, 1, 2, "")  # w1l2: §6 is graded
GRADED = 6


@dataclass(frozen=True)
class Run:
    captions: list[Segment]
    sections: list[Section]
    rows: list[MapRow]
    key_points: list[KeyPoint]
    points: list[KnowledgePoint]
    logistics: list[LogisticsNote]
    slides: list[Material]
    map_text: str | None
    notes_text: str | None

    def check(self, **changes: Any) -> LectureChecks:
        r = replace(self, **changes)
        return check_lecture(
            LECTURE,
            r.captions,
            r.sections,
            r.rows,
            r.key_points,
            r.points,
            r.logistics,
            r.slides,
            r.map_text,
            r.notes_text,
        )


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory) -> Run:
    tmp = tmp_path_factory.mktemp("demo")
    assert run_demo(tmp / "out", {}, work_dir=tmp / "work") == 0
    conn = connect(tmp / "work" / "triage.db")
    course_id = ensure_course(conn, DEMO.code, DEMO.term)
    transcript_id = conn.execute(
        "SELECT t.id FROM transcript t JOIN lecture l ON l.id = t.lecture_id "
        "WHERE l.week = 1 AND l.seq = 2"
    ).fetchone()[0]
    mapped, notes = map_of(conn, transcript_id), notes_of(conn, transcript_id)
    assert mapped is not None and notes is not None
    folder = tmp / "out" / DEMO.code
    stored = Run(
        segments_of(conn, transcript_id),
        sections_of(conn, transcript_id),
        *mapped,
        notes[1],
        notes[0],
        lecture_slides(conn, course_id, 1, 2),
        (folder / "w1l2-map.md").read_text(encoding="utf-8"),
        (folder / "w1l2-notes.md").read_text(encoding="utf-8"),
    )
    conn.close()
    return stored


def test_the_recorded_run_passes(run: Run) -> None:
    c = run.check()
    assert c.failures == ()
    assert c.max_gap_ms < 2000
    assert c.evidence == (16, 16)  # the graded row's evidence too (ADR 0030)
    assert c.references == (25, 25)
    assert (c.content_covered, c.red_covered, c.nb_boxes) == ((5, 5), (6, 6), (3, 3))
    assert c.possible_graded == ()  # the graded walkthrough was found by segmentation


# ---------------------------------------------------------------- invariants


def test_overlapping_sections(run: Run) -> None:
    s = list(run.sections)
    s[2] = replace(s[2], start_ms=s[1].end_ms - 1)
    assert "§2 and §3 overlap" in run.check(sections=s).failures


def test_captions_left_out_of_every_section(run: Run) -> None:
    s = list(run.sections)
    s[2] = replace(s[2], end_ms=s[2].start_ms + 1000)  # §3 loses most of its captions
    assert any("captions are in no §" in f for f in run.check(sections=s).failures)


def test_sections_numbered_wrongly(run: Run) -> None:
    s = [replace(x, n=x.n + 1) for x in run.sections]
    assert "§ are not numbered 1..n" in run.check(sections=s).failures


def test_a_section_without_a_map_row(run: Run) -> None:
    rows = [r for r in run.rows if r.section != 3]
    assert "the map does not have exactly one row per §" in run.check(rows=rows).failures


def test_missing_files(run: Run) -> None:
    failures = run.check(map_text=None, notes_text=None).failures
    assert {"map file: missing", "notes file: missing"} <= set(failures)


def edited(text: str | None, old: str, new: str) -> str:
    assert text is not None and old in text
    return text.replace(old, new, 1)


def test_map_file_shape(run: Run) -> None:
    row4 = next(line for line in (run.map_text or "").splitlines() if line.startswith("| §4 |"))
    dropped = run.check(map_text=edited(run.map_text, row4 + "\n", ""))
    assert "map file: 8 table rows for 9 §" in dropped.failures
    relevelled = run.check(map_text=edited(run.map_text, row4, row4.replace("🔴", "🟡")))
    assert "map file: §4 level '🟡' is not the stored one" in relevelled.failures


def test_an_aligned_map_header_is_still_the_header(run: Run) -> None:
    header = next(line for line in (run.map_text or "").splitlines() if line.startswith("| § |"))
    aligned = "| §  | Time   " + header.removeprefix("| § | Time ") + "  "
    assert run.check(map_text=edited(run.map_text, header, aligned)).failures == ()


def test_a_graded_row_on_the_map_file(run: Run) -> None:
    """ADR 0030 decision 7: 🔴, and marked. Reverse-verified: without either check this fails."""
    assert not run.check().failures
    row = next(line for line in run.map_text.splitlines() if line.startswith(f"| §{GRADED} |"))
    unmarked = edited(run.map_text, row, row.replace(" (Graded) |", " |", 1))
    assert f"map file: graded §{GRADED} is not marked as graded" in (
        run.check(map_text=unmarked).failures
    )
    yellow = [replace(r, level="yellow") if r.section == GRADED else r for r in run.rows]
    assert f"map file: graded §{GRADED} is not 🔴" in run.check(rows=yellow).failures


def test_a_graded_section_in_the_notes_file(run: Run) -> None:
    """Decision 7: a graded § has notes, and each knowledge point from it is marked."""
    taught = [p for p in run.points if p.first_section <= GRADED <= p.last_section]
    assert taught
    others = [p for p in run.points if p not in taught]
    elsewhere = [n for n in run.logistics if n.section != GRADED]
    assert f"notes file: nothing in the notes for graded §{GRADED}" in (
        run.check(points=others, logistics=elsewhere).failures
    )
    marked = len(taught)
    bare = run.notes_text.replace("* (Graded)\n", "*\n")
    assert f"notes file: 0 points marked as graded for {marked} from graded §" in (
        run.check(notes_text=bare).failures
    )
    extra = re.sub(
        r"^(\*§4 · [^\n]*\*)$", r"\1 (Graded)", run.notes_text, count=1, flags=re.MULTILINE
    )
    assert extra != run.notes_text
    assert f"notes file: {marked + 1} points marked as graded for {marked} from graded §" in (
        run.check(notes_text=extra).failures
    )


def test_a_graded_section_with_only_a_deadline_has_notes(run: Run) -> None:
    """Decision 7: where the lecturer only gave a deadline, a logistics line is the notes."""
    others = [p for p in run.points if not p.first_section <= GRADED <= p.last_section]
    elsewhere = [n for n in run.logistics if n.section != GRADED]
    due = LogisticsNote("Assignment 1 is due in week 4.", GRADED, ())
    c = run.check(points=others, logistics=[*elsewhere, due])
    assert not [f for f in c.failures if f"graded §{GRADED}" in f]
    noted, red = c.red_covered
    assert noted == red
    assert run.check(points=others, logistics=elsewhere).red_covered == (red - 1, red)


def test_notes_file_shape(run: Run) -> None:
    no_level = edited(run.notes_text, "*§4 · 🔴", "*§4")
    assert any("no level" in f for f in run.check(notes_text=no_level).failures)
    n = len(run.points)
    one_less = run.check(points=run.points[:-1]).failures
    assert f"notes file: {n} point headings for {n - 1} points" in one_less
    code = run.notes_text + "\n```python\n### a comment, not a heading\n```\n"
    assert not any("point headings" in f for f in run.check(notes_text=code).failures)


# ---------------------------------------------------------------- measurements


def test_longest_gap(run: Run) -> None:
    # A six-minute break before §4: everything from §4 on starts later.
    cut, gap = run.sections[3].start_ms, 6 * 60 * 1000

    def later[T: (Section, Segment)](x: T) -> T:
        return (
            replace(x, start_ms=x.start_ms + gap, end_ms=x.end_ms + gap) if x.start_ms >= cut else x
        )

    c = run.check(
        sections=[later(s) for s in run.sections], captions=[later(x) for x in run.captions]
    )
    # A break is not a breach (the rendered files, still with the old times, are another matter).
    assert not [f for f in c.failures if not f.startswith(("map file", "notes file", "red line"))]
    assert c.max_gap_ms > gap
    assert "⚠️" in render_checks([c])[2]


def test_unverified_evidence_and_references_are_counted(run: Run) -> None:
    rows = [
        replace(r, problems=("evidence: the quote is not on line 9",)) if r.section == 2 else r
        for r in run.rows
    ]
    assert run.check(rows=rows).evidence == (15, 16)
    rows = [
        replace(r, problems=("where: 'w1l2' has no page 9 (1..6)",)) if r.section == 2 else r
        for r in run.rows
    ]
    c = run.check(rows=rows)
    assert (c.evidence, c.references) == ((16, 16), (24, 25))
    points = [replace(run.points[0], problems=("code: 1 of 2 lines not on the cited pages",))]
    assert run.check(points=points + run.points[1:]).references == (24, 25)


def test_sections_without_notes(run: Run) -> None:
    c = run.check(points=[p for p in run.points if not p.first_section <= 4 <= p.last_section])
    assert (c.content_covered, c.red_covered) == ((4, 5), (5, 6))


def test_a_red_logistics_section_counts_as_noted_by_its_logistics_line(run: Run) -> None:
    # §8 is logistics, yellow on the map, with a line in the notes' logistics
    assert 8 in [n.section for n in run.logistics]
    rows = [replace(r, level="red") if r.section == 8 else r for r in run.rows]
    points = [p for p in run.points if not p.first_section <= 8 <= p.last_section]
    assert run.check(rows=rows, points=points).red_covered == (7, 7)
    elsewhere = [n for n in run.logistics if n.section != 8]
    assert run.check(rows=rows, points=points, logistics=elsewhere).red_covered == (6, 7)


def test_nb_box_left_out_of_easy_to_forget(run: Run) -> None:
    kept = [k for k in run.key_points if not (k.kind == "forget" and k.page == 4)]
    assert run.check(key_points=kept).nb_boxes == (2, 3)


@pytest.mark.parametrize(
    ("page", "found"),
    [
        ("> NB: loc includes the end label.", True),
        ("NB: loc includes the end label.", True),
        ("  N.B. loc includes the end label.", True),
        ("Note - loc includes the end label.", True),
        ("Note: loc includes the end label.", True),
        ("Notebook: open lab1.ipynb", False),
        ("Notes: see the slides", False),
        ("See NB: loc includes the end label.", False),
    ],
)
def test_nb_box_rule(page: str, found: bool) -> None:
    slides = Material("slides", "w1l1", 1, 1, "pdf", "0" * 64, ("Title\n" + page + "\nmore",))
    assert bool(nb_boxes([slides])) is found


def test_nb_boxes_are_found_on_the_right_page() -> None:
    slides = Material(
        "slides", "w1l1", 1, 1, "md", "0" * 64, ("intro", "x\n> NB: one\n> Note: two")
    )
    assert nb_boxes([slides]) == [("w1l1", 2, "one"), ("w1l1", 2, "two")]


def test_failures_are_listed() -> None:
    c = LectureChecks("w1l1", ("§1 is empty",), 0, (0, 0), (0, 0), (0, 0), (0, 0), (0, 0))
    assert render_checks([c])[-1] == "- w1l1: §1 is empty"


def test_the_examples_show_no_failures() -> None:
    # The demo exits non-zero on any breach; examples/eval.md shows none.
    text = (Path(__file__).parents[2] / "examples" / "eval.md").read_text(encoding="utf-8")
    assert "Failures:" not in text


# ---------------------------------------------------------------- graded work not marked graded


def caption(start: int, text: str) -> Segment:
    return Segment(start, start + 1000, text)


SPLIT = [
    Section(1, 0, 10_000, "logistics", "Assessment"),
    Section(2, 10_000, 20_000, "graded", "Assignment 1, task 2"),
    Section(3, 20_000, 30_000, "content", "Dates"),
]


@pytest.mark.parametrize(
    ("said", "flagged"),
    [
        ("Now a few words about Assignment one, which is due in week four.", True),
        ("In task 2 you clean the data.", True),
        ("Read the specification carefully.", False),
        ("Please submit it through Moodle.", True),
        ("The project 1 brief is out.", True),
        ("There are two quizzes and a final exam worth sixty percent.", False),
        ("The quiz showed some of you struggled with dates.", False),
        ("Each task in the lab is optional.", False),
        ("Hand in your answers on Friday.", True),
        ("It has to be handed in by week five.", True),
        # "on the one hand" / "on the other hand", then "in": not handing in work
        ("We are interested on the one hand in some event.", False),
        ("On the other hand in practice it rarely happens.", False),
    ],
)
def test_possible_graded(said: str, flagged: bool) -> None:
    captions = [
        caption(0, said),
        caption(10_000, "Assignment one: task two."),
        caption(20_000, "x"),
    ]
    # §2 is graded already: never flagged, whatever it says.
    assert possible_graded(SPLIT, captions) == ([1] if flagged else [])


def test_the_table_points_at_what_to_look_at() -> None:
    c = LectureChecks("w1l2", (), 0, (0, 0), (0, 0), (0, 0), (0, 0), (0, 0), (5,))
    lines = render_checks([c])
    assert lines[2].endswith("| ⚠️ §5 |")
    assert lines[-1] == (
        "- w1l2 §5: names assessed work but is not marked graded; check what its map row "
        "and notes say"
    )
