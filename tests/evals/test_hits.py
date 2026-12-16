"""Layer 2: the maps' predictions against the user's labels (ADR 0005, 0018)."""

import re
from pathlib import Path

import pytest

from course_triage.cli import EXIT_OK, run_all, run_eval
from course_triage.config import Config, Course
from course_triage.demo.build import cassette_dir, write_inbox
from course_triage.evals.hits import BasisHits, Hits, LectureLabels, hits, render_hits
from course_triage.models import GRADED_TITLE, Label, MapRow, Section

# Five § of 10 s each: red, yellow, white, graded (always red), red.
SECTIONS = [
    Section(1, 0, 10_000, "content", "a"),
    Section(2, 10_000, 20_000, "content", "b"),
    Section(3, 20_000, 30_000, "content", "c"),
    Section(4, 30_000, 40_000, "graded", GRADED_TITLE),
    Section(5, 40_000, 50_000, "content", "e"),
]


def row(n: int, level: str, basis: str = "inferred") -> MapRow:
    source = "exam" if basis == "past_exam" else None
    return MapRow(n, level, basis, source, "s", "this_row", None, (), "q", 0)


ROWS = [row(1, "red"), row(2, "yellow"), row(3, "white"), row(4, "red"), row(5, "red")]


def lecture(*labels: Label) -> LectureLabels:
    return LectureLabels(SECTIONS, ROWS, list(labels))


def test_no_labels_yet() -> None:
    h = hits([lecture()])
    assert (h.examined, h.missed, h.severe, h.corrections) == (0, 0, 0, 0)
    assert (h.put_off_ms, h.total_ms) == (0, 0)  # no marked lecture to measure on


def test_time_put_off_counts_the_marked_lectures_only() -> None:
    """Time put off keeps "everything red" from looking good, so it is measured on the
    lectures the misses are: an unmarked lecture all ⚪ would hide a marked one all 🔴."""
    all_white = LectureLabels(SECTIONS, [row(r.section, "white") for r in ROWS], [])
    all_red = LectureLabels(SECTIONS, [row(r.section, "red") for r in ROWS], [Label(3, "examined")])
    h = hits([all_red, all_white])
    assert (h.missed, h.put_off_ms, h.total_ms) == (0, 0, 50_000)
    # A correction marks a lecture too: §2 and §3 of it are put off.
    h = hits([lecture(Label(1, "correction", level="yellow")), all_white])
    assert (h.put_off_ms, h.total_ms) == (20_000, 50_000)


def test_misses_and_severe_misses() -> None:
    h = hits([lecture(Label(1, "examined"), Label(2, "examined"), Label(3, "examined"))])
    assert (h.examined, h.missed, h.severe) == (3, 2, 1)


def test_misses_use_the_models_level_not_the_corrected_one() -> None:
    # The user raised §3 to red and it was then examined: still a severe miss of the map.
    h = hits([lecture(Label(3, "correction", level="red"), Label(3, "examined"))])
    assert (h.missed, h.severe) == (1, 1)
    assert (h.corrections, h.raised_to_red, h.raised_from_white) == (1, 1, 1)


def test_corrections() -> None:
    h = hits(
        [
            lecture(
                Label(1, "correction", level="yellow"),
                Label(2, "correction", level="red"),
                Label(3, "correction", level="yellow"),
            )
        ]
    )
    assert (h.corrections, h.raised_to_red, h.raised_from_white, h.lowered_from_red) == (
        3,
        1,
        0,
        1,
    )


def test_lectures_add_up() -> None:
    h = hits([lecture(Label(2, "examined")), lecture(Label(5, "examined"))])
    assert (h.lectures, h.examined, h.missed, h.total_ms) == (2, 2, 1, 100_000)


def test_by_chance_counts_content_sections_only() -> None:
    # Content §1, §2, §3, §5: half red. The graded §4 is red by rule, not by the model.
    h = hits([lecture(Label(1, "examined"), Label(2, "examined"), Label(3, "examined"))])
    assert h.by_chance == 1.5
    assert hits([lecture()]).by_chance == 0  # nothing examined, nothing to miss
    assert hits([]).by_chance is None  # nothing mapped: no share to draw at


def test_by_basis() -> None:
    rows = [
        row(1, "red", "past_exam"),
        row(2, "yellow", "past_exam"),
        row(3, "white"),
        row(4, "red", "lecturer_quote"),  # graded: not a content §, whatever its basis
        row(5, "red", "lecturer_quote"),
    ]
    labels = [Label(2, "examined"), Label(4, "examined"), Label(5, "examined")]
    h = hits([LectureLabels(SECTIONS, rows, labels)])
    assert h.by_basis == (
        BasisHits("lecturer_quote", 1, 1, 1, 0),
        BasisHits("past_exam", 2, 1, 1, 1),
        BasisHits("inferred", 1, 0, 0, 0),
    )
    assert (h.examined, h.missed) == (3, 1)  # the graded § still counts in the totals


def test_render() -> None:
    lines = render_hits(hits([lecture(Label(2, "examined"), Label(5, "examined"))]))
    assert "| **Missed**: examined §, not 🔴 on the map (main) | 1/2 (50%) |" in lines
    assert "| … by chance: 🔴 on 50% of content §, at random | 1.0/2 |" in lines
    assert "| **Time put off**: lecture time marked 🟡 or ⚪ | 40% |" in lines
    assert not any("raised" in line for line in lines)  # no corrections: no detail rows
    assert lines[-1] == "| inferred | 4 | 2/4 (50%) | 2 | 1 |"
    empty = render_hits(Hits(0, 0, 0, 0, 0, 0, 0, 0, 0, 0, ()))
    assert "| … by chance: 🔴 at random | — |" in empty
    assert "| Severe misses: examined §, ⚪ on the map | 0/0 |" in empty
    assert "| **Time put off**: lecture time marked 🟡 or ⚪ | — |" in empty
    assert empty[-1] == "| Your corrections | 0 |"  # no content §: no basis table


# ---------------------------------------------------------------- the eval command


@pytest.fixture
def config(tmp_path: Path) -> Config:
    """DEMO1000 run from the shipped cassettes; w1l2 has §1 ⚪, §2-§5 🔴, §8 🟡."""
    config = Config(
        data_dir=tmp_path / "data",
        courses=(Course("DEMO1000", "T1"),),
        output=tmp_path / "out",
        cassettes=cassette_dir(),
    )
    write_inbox(config.inbox_dir / "DEMO1000")
    assert run_all(config, {}, llm=True) == EXIT_OK
    return config


def mark(config: Config, section: int, cell: str) -> None:
    file = config.output_dir / "DEMO1000" / "w1l2-map.md"
    row = re.compile(rf"^(\| §{section} \|[^|]*\|[^|]*\|) [^|]* \|", re.MULTILINE)
    text, count = row.subn(rf"\1 {cell} |", file.read_text(encoding="utf-8"))
    assert count == 1
    file.write_text(text, encoding="utf-8")


def test_eval_reads_the_latest_marks(config: Config, capsys: pytest.CaptureFixture[str]) -> None:
    # Marked after the last render: eval must still see them.
    mark(config, 1, "⚪ 📝 Quiz 1")
    mark(config, 4, "🔴 📝 Quiz 1")
    mark(config, 8, "🔴 📝 Final")
    capsys.readouterr()
    assert run_eval(config) == EXIT_OK
    out = capsys.readouterr().out
    assert "## DEMO1000: 2 lectures" in out
    assert "Layer 1: 0 invariants broken." in out
    assert "| **Missed**: examined §, not 🔴 on the map (main) | 2/3 (67%) |" in out
    assert "| Severe misses: examined §, ⚪ on the map | 1/3 (33%) |" in out
    assert "| Your corrections | 1 |" in out
    assert "| … raised to 🔴 (from ⚪) | 1 (0) |" in out


def test_eval_before_anything_is_mapped(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config = Config(data_dir=tmp_path / "data", courses=(Course("DEMO1000", "T1"),))
    assert run_eval(config) == EXIT_OK
    assert "DEMO1000: nothing mapped yet." in capsys.readouterr().out
