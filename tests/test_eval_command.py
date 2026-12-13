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
