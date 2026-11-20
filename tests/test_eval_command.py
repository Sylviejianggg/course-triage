"""course-triage eval when a layer-1 invariant is broken: it fails and says which (ADR 0005)."""

import pytest

from course_triage.cli import EXIT_FAILED, EXIT_OK, run_eval
from course_triage.config import Config
from tests.test_marks_flow import path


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
    assert any(line.startswith("  w1l2: ") for line in out.splitlines())
