"""course-triage eval when a layer-1 invariant is broken: it fails and says which (ADR 0005)."""

import pytest

from course_triage.cli import EXIT_FAILED, EXIT_OK, run_eval
from course_triage.config import Config
from tests.test_marks_flow import path, set_level_cell


def test_a_clean_course_passes(demo_config: Config) -> None:
    assert run_eval(demo_config) == EXIT_OK


def test_a_broken_invariant_fails_the_command_and_is_listed(
    demo_config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    file = path(demo_config, "w1l2-map.md")
    lines = file.read_text(encoding="utf-8").splitlines(keepends=True)
    # The reader deleted a § row: render keeps a file edited beyond its Level column
    file.write_text("".join(line for line in lines if not line.startswith("| §8 |")))
    capsys.readouterr()
    assert run_eval(demo_config) == EXIT_FAILED
    out = capsys.readouterr().out
    assert "Layer 1: 0 invariants broken." not in out
    assert any(line.startswith("- w1l2: ") for line in out.splitlines())  # under Failures:


def test_a_rendered_file_that_is_not_utf8_is_a_broken_invariant(
    demo_config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    # An editor saved the notes in another encoding: eval used to stop with a traceback
    # instead of checking the other files and saying which one is wrong.
    file = path(demo_config, "w1l1-notes.md")
    file.write_bytes(file.read_bytes() + b"\xff\xfe saved as Latin-1\n")
    capsys.readouterr()
    assert run_eval(demo_config) == EXIT_FAILED
    out = capsys.readouterr().out
    assert "notes file: not UTF-8 text" in out
    assert not any(line.startswith("  w1l2: ") for line in out.splitlines())


def test_eval_says_which_lectures_it_measured(
    demo_config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    """No mark at all reads "Missed 0/0", like a perfect score: say there is nothing to measure,
    and which lectures were marked."""
    assert run_eval(demo_config) == EXIT_OK
    out = capsys.readouterr().out
    assert "## DEMO1000: 2 lectures mapped, none marked\n" in out
    assert "No 📝 or corrections on the maps yet: layer 2 has nothing to measure." in out

    set_level_cell(demo_config, 4, "🔴 📝 Quiz 1")  # a mark on w1l2's map, as in Obsidian
    assert run_eval(demo_config) == EXIT_OK
    out = capsys.readouterr().out
    assert "## DEMO1000: 2 lectures mapped, 1 marked (w1l2)\n" in out
    assert "nothing to measure" not in out


def test_eval_prints_the_layer_1_measures(
    demo_config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    """Not only the invariants: the measures and the graded work to look at."""
    assert run_eval(demo_config) == EXIT_OK
    out = capsys.readouterr().out
    assert "| Lecture | Invariants | Longest gap | Evidence verified |" in out
    assert "| w1l1 | ✓ |" in out and "| w1l2 | ✓ |" in out
