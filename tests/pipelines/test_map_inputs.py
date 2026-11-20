import sqlite3
from pathlib import Path

import pytest

from course_triage.cli import run_sync
from course_triage.config import Config, Course, EdCourse
from course_triage.demo.build import answer_key, build_lecture, load_course
from course_triage.models import GRADED_TITLE, Material, Section, Segment
from course_triage.pipelines.clean import Cleaner, Rule
from course_triage.pipelines.lines import Line, to_lines
from course_triage.pipelines.map_inputs import (
    GRADED_PLACEHOLDER,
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
            GRADED_TITLE if s["kind"] == "graded" else s["title"],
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


def test_graded_lines_never_reach_the_model() -> None:
    """Red line (ADR 0016). Reverse-verified: without the placeholder this test fails."""
    inp = demo_input("w1l2")
    graded = next(s for s in inp.sections if s.kind == "graded")
    hidden = [line for line in inp.lines if inp.section_of_line[line.n] == graded.n]
    assert hidden  # the DEMO lecture does explain assessed work
    text = render_transcript(inp)
    for line in hidden:
        assert line.text not in text
        assert f"[{line.n}]" not in text  # no line number to cite either
    assert "bike hire" not in text and "duplicate trips" not in text
    assert f"§{graded.n} graded: {GRADED_TITLE}\n{GRADED_PLACEHOLDER}" in text
    assert set(inp.visible_lines()) == {line.n for line in inp.lines} - {h.n for h in hidden}


def test_a_new_asr_rule_cannot_pull_graded_words_into_a_visible_line() -> None:
    """Red line (ADR 0026). §2 is graded and was cut where "etc." ended a line; a rule added
    later drops that full stop. Reverse-verified: without the section starts this test fails."""
    segments = [
        Segment(0, 3000, "We covered joins, etc.", 0.95),
        Segment(3000, 6000, "The assignment answer is forty two.", 0.95),
        Segment(6000, 9000, "Back to joins.", 0.95),
    ]
    sections = (
        Section(1, 0, 3000, "content", "Joins"),
        Section(2, 3000, 6000, "graded", GRADED_TITLE),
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
    sent = render_transcript(inp)
    assert "forty two" not in sent
    assert all("forty two" not in line.text for line in inp.visible_lines().values())
    assert "We covered joins, etc" in sent and "Back to joins." in sent


def test_other_sections_are_sent_in_full() -> None:
    inp = demo_input("w1l2")
    text = render_transcript(inp)
    for line in inp.visible_lines().values():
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
