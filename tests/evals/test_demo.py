"""Layer-3 scoring: each kind of mistake in a run lowers the metric meant to catch it."""

import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest

from course_triage.cli import run_demo
from course_triage.demo.build import answer_key, build_lecture, load_course
from course_triage.evals.demo import LectureScore, Scorecard, render_scorecard, score_lecture
from course_triage.evals.hits import hits
from course_triage.models import KeyPoint, KnowledgePoint, LogisticsNote, MapRow, Section
from course_triage.store import connect
from course_triage.store.maps import map_of
from course_triage.store.notes import notes_of
from course_triage.store.sections import sections_of

LECTURE = load_course().lectures[1]  # w1l2: has a graded §, a logistics § and 3 NB boxes
ANSWER = answer_key(build_lecture(LECTURE))


@dataclass(frozen=True)
class Run:
    sections: list[Section]
    rows: list[MapRow]
    key_points: list[KeyPoint]
    logistics: list[LogisticsNote]
    points: list[KnowledgePoint]

    def score(self, **changes: Any) -> LectureScore:
        run = replace(self, **changes)
        return score_lecture(
            LECTURE.key,
            ANSWER,
            run.sections,
            run.rows,
            run.key_points,
            run.logistics,
            run.points,
        )


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory) -> Run:
    """What the recorded demo stored for w1l2: full marks but one evidence type."""
    tmp = tmp_path_factory.mktemp("demo")
    assert run_demo(tmp / "out", {}, work_dir=tmp / "work") == 0
    conn = connect(tmp / "work" / "triage.db")
    transcript_id = conn.execute(
        "SELECT t.id FROM transcript t JOIN lecture l ON l.id = t.lecture_id "
        "WHERE l.week = ? AND l.seq = ?",
        (LECTURE.week, LECTURE.seq),
    ).fetchone()[0]
    mapped, notes = map_of(conn, transcript_id), notes_of(conn, transcript_id)
    sections = sections_of(conn, transcript_id)
    conn.close()
    assert mapped is not None and notes is not None
    return Run(sections, *mapped, *notes)


def card(lecture: LectureScore) -> Scorecard:
    return Scorecard((lecture,), (), hits([]))


def row(run: Run, n: int, **changes: Any) -> list[MapRow]:
    return [replace(r, **changes) if r.section == n else r for r in run.rows]


def test_the_recorded_run_scores_full_marks_but_two_evidence_types(run: Run) -> None:
    scores = card(run.score())
    assert scores.count(lambda s: s.boundary) == (9, 9)
    assert scores.count(lambda s: s.kind[0] == s.kind[1]) == (9, 9)
    assert scores.count(lambda s: s.level[0] == s.level[1]) == (9, 9)
    # §3 and §5: the model gave practice_lab and lecturer_quote, the key past_exam
    # (examples/eval.md).
    assert scores.count(lambda s: s.basis_ok) == (7, 9)
    assert scores.count(lambda s: s.where[0] == s.where[1]) == (9, 9)
    assert (scores.missed_red, scores.severe_misses) == ((0, 6), 0)
    assert scores.nb_coverage == (3, 3)
    assert scores.concept_recall == (13, 13)
    assert scores.no_answers == (1, 1)


def test_red_marked_white_is_a_severe_miss(run: Run) -> None:
    scores = card(run.score(rows=row(run, 4, level="white")))
    assert (scores.missed_red, scores.severe_misses) == ((1, 6), 1)
    assert "white ✗ (key: red)" in render_scorecard(scores, [])


def test_red_marked_yellow_is_a_miss_but_not_severe(run: Run) -> None:
    scores = card(run.score(rows=row(run, 4, level="yellow")))
    assert (scores.missed_red, scores.severe_misses) == ((1, 6), 0)


def test_any_listed_basis_counts(run: Run) -> None:
    # §2 accepts practice_lab or past_exam; §4 only lecturer_quote.
    ok = card(run.score(rows=row(run, 2, basis="practice_lab")))
    assert ok.count(lambda s: s.basis_ok) == (7, 9)  # §3 and §5 are the recorded misses
    wrong = card(run.score(rows=row(run, 4, basis="inferred")))
    assert wrong.count(lambda s: s.basis_ok) == (6, 9)


def test_wrong_slide_page_or_deck_misses_where(run: Run) -> None:
    for changes in ({"where_pages": (5,)}, {"where_material": "w1l1"}):
        scores = card(run.score(rows=row(run, 4, **changes)))
        assert scores.count(lambda s: s.where[0] == s.where[1]) == (8, 9)


def test_merged_sections_miss_a_boundary_but_extra_splits_cost_nothing(run: Run) -> None:
    # Merge §3 into §2: the answer's §3 now falls inside the model's §2.
    merged = [s for s in run.sections if s.n != 3]
    scores = card(run.score(sections=merged))
    assert scores.count(lambda s: s.boundary) == (8, 9)
    assert scores.lectures[0].sections[2].model_n == 2
    # Split §2 in two: every answer boundary is still found.
    first = run.sections[1]
    mid = (first.start_ms + first.end_ms) // 2
    split = [*run.sections[:1], replace(first, end_ms=mid), replace(first, start_ms=mid)]
    split += run.sections[2:]
    extra = run.score(sections=split)
    assert card(extra).count(lambda s: s.boundary) == (9, 9)
    assert extra.extra_splits == 1


def test_a_wrong_kind_is_counted(run: Run) -> None:
    sections = [replace(s, kind="chatter") if s.n == 2 else s for s in run.sections]
    assert card(run.score(sections=sections)).count(lambda s: s.kind[0] == s.kind[1]) == (8, 9)


def test_an_nb_box_left_out_of_easy_to_forget(run: Run) -> None:
    kept = [k for k in run.key_points if not (k.kind == "forget" and k.page == 4)]
    scores = run.score(key_points=kept)
    assert (4, False) in scores.nb_boxes
    assert card(scores).nb_coverage == (2, 3)


def test_a_concept_only_counts_in_the_notes_for_its_own_section(run: Run) -> None:
    # Move every point to §5: the concepts of §2-§4 are no longer under their sections.
    moved = [replace(p, first_section=5, last_section=5) for p in run.points]
    scores = card(run.score(points=moved))
    hits, total = scores.concept_recall
    assert total == 13 and hits < total
    assert "✗ missing:" in render_scorecard(scores, [])


def test_a_concept_counts_in_any_of_its_spellings(run: Run) -> None:
    # w1l2 §4 wants "new", or "新的" in Chinese notes (ADR 0023): a plain word gets translated.
    def notes_saying(word: str) -> list[KnowledgePoint]:
        return [
            replace(p, title=re.sub("(?i)new", word, p.title), body=re.sub("(?i)new", word, p.body))
            if p.first_section <= 4 <= p.last_section
            else p
            for p in run.points
        ]

    assert card(run.score(points=notes_saying("新的"))).concept_recall == (13, 13)
    neither = card(run.score(points=notes_saying("fresh")))
    assert neither.concept_recall == (12, 13)
    assert "✗ missing: new / 新的" in render_scorecard(neither, [])


def test_a_logistics_concept_counts_from_the_logistics_notes(run: Run) -> None:
    # w1l2 §8 is logistics: its concept counts from the logistics note alone.
    points = [p for p in run.points if not p.first_section <= 8 <= p.last_section]
    assert card(run.score(points=points)).concept_recall == (13, 13)
    elsewhere = [n for n in run.logistics if n.section != 8]
    assert card(run.score(points=points, logistics=elsewhere)).concept_recall == (12, 13)


def test_an_answer_the_lecturer_did_not_give_is_counted(run: Run) -> None:
    """ADR 0030 decision 8, on the stored notes: a must_not in a graded §'s notes."""
    leaked = [
        replace(p, body=p.body + "\n\nUse `df.drop_duplicates()`.")
        if p.first_section <= 6 <= p.last_section
        else p
        for p in run.points
    ]
    scores = card(run.score(points=leaked))
    assert scores.no_answers == (0, 1)
    assert "✗ gives: drop_duplicates" in render_scorecard(scores, [])


@pytest.mark.parametrize(
    "where", ["another point", "a key point with no §", "a title", "a topic heading"]
)
def test_an_answer_written_outside_the_graded_section_is_counted(run: Run, where: str) -> None:
    """A withheld answer is a leak wherever it lands. Reverse-verified: matching only the
    graded §'s own outputs passes the first three; leaving topics out passes the last."""
    leak = "use df.duplicated() on trip_id"
    if where == "another point":
        changes: dict[str, Any] = {
            "points": [
                replace(p, body=f"{p.body} For Assignment 1, {leak}.")
                if p.first_section == 4
                else p
                for p in run.points
            ]
        }
    elif where == "a key point with no §":
        extra = replace(run.key_points[0], text=f"Assignment 1: {leak}", section=None)
        changes = {"key_points": [*run.key_points, extra]}
    elif where == "a title":
        changes = {"sections": [replace(s, title=leak) if s.n == 6 else s for s in run.sections]}
    else:
        changes = {
            "points": [replace(run.points[0], topic=f"Assignment 1: {leak}"), *run.points[1:]]
        }
    assert card(run.score(**changes)).no_answers == (0, 1)


def test_the_scorecard_needs_a_complete_run(tmp_path: Path) -> None:
    from course_triage.evals.demo import score_demo

    conn = connect(tmp_path / "triage.db")
    with pytest.raises(ValueError, match="no map"):
        score_demo(conn)
    conn.close()
