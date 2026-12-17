import sqlite3
from pathlib import Path

import pytest

from course_triage.cli import run_sync
from course_triage.config import Config, Course, EdCourse
from course_triage.demo.build import answer_key, build_lecture, load_course
from course_triage.models import Material, Section, Segment
from course_triage.pipelines.clean import Cleaner, Rule
from course_triage.pipelines.lines import Line, to_lines
from course_triage.pipelines.map_inputs import (
    LectureInput,
    assign_lines,
    render_ed,
    render_materials,
    render_transcript,
)
from course_triage.store import connect
from course_triage.store.ed import staff_threads
from tests.pipelines.test_segment import demo_lines
from tests.sources.ed.fake_ed import COURSE_ID, FakeEd

BUILT = {lec.key: build_lecture(lec) for lec in load_course().lectures}


def demo_sections(key: str) -> tuple[Section, ...]:
    return tuple(
        Section(
            s["n"],
            s["start_ms"],
            s["end_ms"],
            s["kind"],
            s["title"],
        )
        for s in answer_key(BUILT[key])["sections"]
    )


def demo_input(key: str, **extra: object) -> LectureInput:
    fields: dict[str, object] = {
        "lines": tuple(demo_lines(key)),
        "sections": demo_sections(key),
        "slides": (),
        "documents": (),
        "ed": (),
    }
    fields.update(extra)
    return LectureInput(**fields)  # type: ignore[arg-type]


@pytest.mark.parametrize("key", BUILT)
def test_every_line_is_in_the_section_that_starts_before_it(key: str) -> None:
    inp = demo_input(key)
    of = inp.section_of_line
    assert set(of) == {line.n for line in inp.lines}
    for line in inp.lines:
        s = inp.sections[of[line.n] - 1]
        assert s.start_ms <= line.start_ms <= s.end_ms


def test_lines_that_moved_a_little_still_find_their_section() -> None:
    sections = [Section(1, 0, 9_000, "content", "a"), Section(2, 10_000, 20_000, "content", "b")]
    lines = [Line(0, 0, 4_000, "x", range(0, 1)), Line(1, 9_500, 12_000, "y", range(1, 2))]
    assert assign_lines(lines, sections) == {0: 1, 1: 1}  # starts before §2 does


def test_graded_lines_are_sent_like_the_others() -> None:
    """ADR 0030 decision 2: the map and notes write up what the lecturer said about it."""
    inp = demo_input("w1l2")
    graded = next(s for s in inp.sections if s.kind == "graded")
    lines = [line for line in inp.lines if inp.section_of_line[line.n] == graded.n]
    assert lines  # the DEMO lecture does explain assessed work
    text = render_transcript(inp)
    assert f"§{graded.n} graded: {graded.title}\n" in text
    for line in lines:
        assert f"[{line.n}] {line.text}" in text
    assert set(inp.line_by_n()) == {line.n for line in inp.lines}


def test_a_new_asr_rule_cannot_pull_one_sections_words_onto_anothers_line() -> None:
    """§2 was cut where "etc." ended a line; a rule added later drops that full stop. The
    graded § keeps its own lines, so its evidence stays its own (ADR 0026, 0030).
    Reverse-verified: without the section starts this test fails."""
    segments = [
        Segment(0, 3000, "We covered joins, etc.", 0.95),
        Segment(3000, 6000, "The assignment answer is forty two.", 0.95),
        Segment(6000, 9000, "Back to joins.", 0.95),
    ]
    sections = (
        Section(1, 0, 3000, "content", "Joins"),
        Section(2, 3000, 6000, "graded", "Assignment answer"),
        Section(3, 6000, 9000, "content", "More joins"),
    )
    cleaned = Cleaner([Rule("etc.", "etc", "replace")], "X").clean(segments)
    inp = LectureInput(
        lines=tuple(to_lines(cleaned, [s.start_ms for s in sections])),
        sections=sections,
        slides=(),
        documents=(),
        ed=(),
    )
    of = inp.section_of_line
    said = [line for line in inp.lines if "forty two" in line.text]
    assert [of[line.n] for line in said] == [2]
    assert all("joins" not in line.text for line in said)


def test_other_sections_are_sent_in_full() -> None:
    inp = demo_input("w1l2")
    text = render_transcript(inp)
    for line in inp.line_by_n().values():
        assert f"[{line.n}] {line.text}" in text


def test_materials_are_sent_page_by_page() -> None:
    slides = Material("slides", "w1-intro", 1, None, "pdf", "0" * 64, ("Welcome", "NB: look first"))
    outline = Material("outline", "outline", None, None, "md", "1" * 64, ("Exam 60%",))
    text = render_materials(demo_input("w1l1", slides=(slides,), documents=(outline,)))
    assert '<slides name="w1-intro" pages="2">\n--- page 1 ---\nWelcome\n--- page 2 ---\n' in text
    assert '<document kind="outline" name="outline" pages="1">\nExam 60%\n</document>' in text


def test_only_staff_writing_reaches_the_model(tmp_path: Path) -> None:
    """Students' posts never leave the store (ADR 0016); their questions keep only a title."""
    config = Config(
        data_dir=tmp_path / "data",
        courses=(Course("DEMO1000", "T1", ed=EdCourse(COURSE_ID)),),
        ed_min_interval_s=0,
    )
    assert run_sync(config, {"ED_API_TOKEN": "fake-token"}, ed_transport=FakeEd().transport) == 0
    conn: sqlite3.Connection = connect(config.db_path)
    threads = staff_threads(conn, 1)
    conn.close()

    assert [t.title for t in threads] == [
        "Week 1: lab times and quiz deadline",
        "Does dropna() modify the frame in place?",
    ]  # "Study group?" has no staff post at all
    assert all(p.author == "staff" for t in threads for p in t.posts)
    text = render_ed(demo_input("w1l1", ed=tuple(threads)))
    assert "It returns a new frame." in text
    assert "Thanks" not in text  # a student's comment
    assert "Anyone keen" not in text  # a student-only thread
