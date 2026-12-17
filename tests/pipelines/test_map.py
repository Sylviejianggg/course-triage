import hashlib
from importlib.resources import files
from typing import Any

import pytest

from course_triage.demo.build import answer_key
from course_triage.models import Material
from course_triage.pipelines.map import (
    GRADED_RULE,
    PURPOSE,
    SYSTEM,
    Evidence,
    KeyPointOut,
    MapError,
    MapOut,
    RowOut,
    Where,
    build_request,
    quote_on_line,
    to_map,
)
from course_triage.pipelines.map_inputs import LectureInput
from course_triage.sources.materials import markdown_pages
from tests.pipelines.test_map_inputs import BUILT, demo_input

DEMO = files("course_triage.demo").joinpath("demo1000")


def material(kind: str, name: str, file: str, week: int | None = None) -> Material:
    text = DEMO.joinpath(*file.split("/")).read_text("utf-8")
    return Material(
        kind,
        name,
        week,
        None,
        "md",
        hashlib.sha256(text.encode()).hexdigest(),
        tuple(markdown_pages(text)),
    )


DOCUMENTS = (
    material("outline", "outline", "outline.md"),
    material("past_exam", "past_exam", "past_exam.md"),
    material("practice", "lab1", "lab1.md"),
    material("practice", "lab2", "lab2.md"),
)


def full_input(key: str) -> LectureInput:
    slides = (material("slides", key, f"slides/{key}.md", week=1),)
    return demo_input(key, slides=slides, documents=DOCUMENTS)


def reference(key: str, inp: LectureInput) -> MapOut:
    """The map the answer key expects, as the model would return it."""
    of = inp.section_of_line
    rows = []
    for s in answer_key(BUILT[key])["sections"]:
        line = next(
            line
            for line in inp.lines
            if of[line.n] == s["n"] and s["key_quote"].lower() in line.text.lower()
        )
        source = {
            "assessment_info": "outline",
            "past_exam": "past_exam",
            "practice_lab": "lab1" if key == "w1l1" else "lab2",
        }.get(s["basis"][0])
        if s["where"].startswith("slides:"):
            where = Where(kind="slides", material=key, pages=[int(s["where"].split(":")[1])])
        else:
            where = Where(kind=s["where"], material=None, pages=[])
        rows.append(
            RowOut(
                section=s["n"],
                level=s["level"],
                basis=s["basis"][0],
                basis_source=source,
                summary=s["title"],
                where=where,
                evidence=Evidence(line=line.n, quote=s["key_quote"]),
            )
        )
    key_points = [
        KeyPointOut(kind="forget", text=b["text"], section=None, material=key, page=b["page"])
        for b in answer_key(BUILT[key])["nb_boxes"]
    ]
    key_points.append(
        KeyPointOut(kind="formula", text="x", section=rows[-1].section, material=None, page=None)
    )
    return MapOut(rows=rows, key_points=key_points)


def edit(out: MapOut, target: int, **changes: Any) -> MapOut:
    rows = [r.model_copy(update=changes) if r.section == target else r for r in out.rows]
    return out.model_copy(update={"rows": rows})


@pytest.mark.parametrize("key", BUILT)
def test_the_answer_key_map_passes_every_check(key: str) -> None:
    inp = full_input(key)
    rows, key_points = to_map(reference(key, inp), inp)
    expected = answer_key(BUILT[key])["sections"]
    assert [(r.section, r.level, r.basis) for r in rows] == [
        (s["n"], s["level"], s["basis"][0]) for s in expected
    ]
    assert [r.problems for r in rows] == [()] * len(rows)
    assert [k.problems for k in key_points] == [()] * len(key_points)


def test_the_graded_row_is_the_models_with_the_programs_level_and_basis() -> None:
    """ADR 0030 decision 3. Reverse-verified: without the override the level stays yellow."""
    inp = full_input("w1l2")
    out = edit(
        reference("w1l2", inp),
        6,
        level="yellow",
        basis="past_exam",
        basis_source="past_exam",
        summary="Assignment 1 is due in week four; the lecturer will not say which rows to drop.",
    )
    rows, _ = to_map(out, inp)
    graded = rows[5]
    assert (graded.section, graded.level, graded.basis, graded.basis_source) == (
        6,
        "red",
        "assessment_info",
        None,
    )
    assert graded.summary.startswith("Assignment 1 is due in week four")
    assert graded.evidence_quote == "deciding that is the point of the task"
    assert graded.problems == ()


def test_a_key_point_about_a_graded_section_is_kept() -> None:
    inp = full_input("w1l2")
    out = reference("w1l2", inp)
    said = KeyPointOut(
        kind="forget", text="Assignment 1 is due in week four", section=6, material=None, page=None
    )
    _, key_points = to_map(out.model_copy(update={"key_points": [*out.key_points, said]}), inp)
    assert [(k.text, k.section, k.problems) for k in key_points if k.section == 6] == [
        ("Assignment 1 is due in week four", 6, ())
    ]


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda o: o.model_copy(update={"rows": o.rows[1:]}), "no row for §1"),
        (lambda o: o.model_copy(update={"rows": [*o.rows, o.rows[0]]}), "two rows for §1"),
        (lambda o: edit(o, 9, section=12), "§12 does not exist"),
        # The database refuses an empty summary: that raised a bare IntegrityError, which
        # stopped every lecture after this one.
        (lambda o: edit(o, 9, summary="  \n "), "§9 has no summary"),
        (lambda o: edit(o, 9, summary="　"), "§9 has no summary"),  # full-width space
        (lambda o: edit(o, 9, summary="\u200b\u2060"), "§9 has no summary"),  # zero-width only
    ],
)
def test_a_broken_structure_is_rejected(change: Any, problem: str) -> None:
    inp = full_input("w1l1")
    with pytest.raises(MapError, match=problem):
        to_map(change(reference("w1l1", inp)), inp)


def test_a_key_point_of_invisible_characters_is_dropped() -> None:
    """Like an empty one: it would be a bullet nobody can see."""
    inp = full_input("w1l1")
    out = reference("w1l1", inp)
    blank = KeyPointOut(kind="formula", text="\u200b\ufeff", section=None, material=None, page=None)
    _, kept = to_map(out.model_copy(update={"key_points": [*out.key_points, blank]}), inp)
    _, before = to_map(out, inp)
    assert kept == before


def problems_of(key: str, section: int, **changes: Any) -> tuple[str, ...]:
    inp = full_input(key)
    rows, _ = to_map(edit(reference(key, inp), section, **changes), inp)
    return rows[section - 1].problems


def test_evidence_from_another_section_is_flagged() -> None:
    assert problems_of("w1l1", 4, evidence=Evidence(line=0, quote="good morning everyone")) == (
        "evidence: line 0 is in §1, not §4",
    )


def test_evidence_from_a_graded_section_for_another_row_is_flagged() -> None:
    inp = full_input("w1l2")
    line = next(n for n, s in inp.section_of_line.items() if s == 6)
    found = problems_of("w1l2", 5, evidence=Evidence(line=line, quote="Assignment one"))
    assert found == (f"evidence: line {line} is in §6, not §5",)


def test_a_quote_that_is_not_on_the_line_is_flagged() -> None:
    inp = full_input("w1l1")
    line = reference("w1l1", inp).rows[3].evidence.line
    found = problems_of("w1l1", 4, evidence=Evidence(line=line, quote="this is on the final"))
    assert found == (f"evidence: the quote is not on line {line}",)


@pytest.mark.parametrize(
    ("where", "problem"),
    [
        (Where(kind="slides", material="w9l9", pages=[1]), "no material 'w9l9' was given"),
        (Where(kind="slides", material="w1l1", pages=[99]), "'w1l1' has no page 99 (1..6)"),
        (Where(kind="slides", material="w1l1", pages=[]), "no page given for 'w1l1'"),
        (Where(kind="slides", material=None, pages=[2]), "no material named"),
    ],
)
def test_bad_slide_references_are_flagged(where: Where, problem: str) -> None:
    assert problems_of("w1l1", 4, where=where) == (f"where: {problem}",)


def test_a_basis_needs_a_source_that_was_given() -> None:
    assert problems_of("w1l1", 7, basis_source="exam-2019") == (
        "basis: past_exam source 'exam-2019' was not given",
    )
    assert problems_of("w1l1", 7, basis="ed_staff", basis_source="ed:501") == (
        "basis: ed_staff source 'ed:501' was not given",
    )
    assert problems_of("w1l1", 7, basis_source="w1l2") == (
        "basis: past_exam source 'w1l2' was not given",
    )
    assert problems_of("w1l1", 7, basis="ed_staff", basis_source="w1l1") == (
        "basis: ed_staff source 'w1l1' was not given",
    )


@pytest.mark.parametrize("basis", ["assessment_info", "past_exam", "practice_lab"])
def test_the_lectures_slides_can_be_the_source(basis: str) -> None:
    # Slides can hold an exercise, a past exam question or assessment details.
    assert problems_of("w1l1", 7, basis=basis, basis_source="w1l1") == ()


def test_a_source_for_an_unsourced_basis_is_dropped() -> None:
    inp = full_input("w1l1")
    rows, _ = to_map(edit(reference("w1l1", inp), 6, basis_source="outline"), inp)
    assert rows[5].basis == "lecturer_quote"
    assert rows[5].basis_source is None


def test_key_point_sources_are_checked() -> None:
    inp = full_input("w1l1")
    out = reference("w1l1", inp)
    extra = [
        KeyPointOut(kind="formula", text="a", section=None, material=None, page=None),
        KeyPointOut(kind="formula", text="b", section=None, material="w1l1", page=9),
        KeyPointOut(kind="mistake", text="c", section=None, material="past_exam", page=1),
        # Page 0 broke the database's CHECK (page >= 1) with a bare IntegrityError, which
        # stopped every lecture after this one: flagged like any page that does not exist.
        KeyPointOut(kind="formula", text="d", section=None, material="w1l1", page=0),
        KeyPointOut(kind="formula", text="e", section=4, material=None, page=0),
    ]
    _, key_points = to_map(out.model_copy(update={"key_points": extra}), inp)
    assert [k.problems for k in key_points] == [
        ("source: neither a § nor a material",),
        ("source: 'w1l1' has no page 9 (1..6)",),
        (),
        ("source: 'w1l1' has no page 0 (1..6)",),
        ("source: no page 0",),
    ]
    assert [k.page for k in key_points] == [None, 9, 1, None, None]


def test_a_page_without_a_material_is_flagged() -> None:
    """A page with nothing to look it up in cannot be checked or shown: flagged, not kept.
    Reverse-verified: without the flag in ``to_map`` this test fails."""
    inp = full_input("w1l1")
    extra = [
        KeyPointOut(kind="formula", text="a", section=4, material=None, page=99),
        KeyPointOut(kind="forget", text="b", section=None, material=None, page=2),
        KeyPointOut(kind="mistake", text="c", section=4, material=None, page=None),
    ]
    out = reference("w1l1", inp)
    _, key_points = to_map(out.model_copy(update={"key_points": extra}), inp)
    assert [k.problems for k in key_points] == [
        ("source: page 99 given without a material",),
        ("source: neither a § nor a material", "source: page 2 given without a material"),
        (),
    ]
    assert [k.page for k in key_points] == [None, None, None]  # the flag says what was cited


@pytest.mark.parametrize(
    ("quote", "line", "ok"),
    [
        (
            "this catches people every single year",
            "Now, dates. This one catches people every single year.",
            True,
        ),
        ("This one CATCHES people!", "this one catches people", True),
        ("use loc for labels", "So use lock for labels, okay?", True),  # one ASR slip
        ("this will be on the final", "Dates stay as text unless parsed.", False),
        ("", "anything", False),
    ],
)
def test_quote_matching(quote: str, line: str, ok: bool) -> None:
    assert quote_on_line(quote, line) is ok


def test_request_carries_everything_graded_lines_too() -> None:
    inp = full_input("w1l2")
    request = build_request(inp)
    assert request.purpose == PURPOSE
    assert request.system == SYSTEM
    for part in ('<slides name="w1l2"', '<document kind="past_exam"', "<transcript>"):
        assert part in request.prompt
    assert "bike hire" in request.prompt and "duplicate trips" in request.prompt  # ADR 0030
    assert GRADED_RULE in request.system
