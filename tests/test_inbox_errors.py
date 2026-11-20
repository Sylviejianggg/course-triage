"""What sync passes over in the inbox: doctor and sync name the file and say how to fix it.

Before, a misnamed lecture, slide or course folder was reported only as the rule it broke
("name is not w<week>l<seq>.json|vtt"), and doctor did not look at slides/ or docs/ at all.
These run the same inbox through `course-triage doctor` (the command line) and through the
sync function, and check the whole output: the place, the fix, the exit code, no traceback.
"""

from pathlib import Path

import pytest

from course_triage import cli
from course_triage.cli import EXIT_OK, main, run_sync
from course_triage.config import Config, Course
from course_triage.demo.build import write_course

VTT = "WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nhello\n"

# (what is in the inbox, the place the message names, the fix the message gives)
PROBLEMS = [
    ("COMP9999/", "COMP9999/: no course with this code in the config",
     "rename the folder to a course code, or add the course to [[courses]]"),
    ("week2.vtt", "DEMO1000/week2.vtt: name is not w<week>l<seq>.json|vtt",
     "rename it like w3l2.vtt (week 3, lecture 2)"),
    ("slides/lecture1.pdf", "DEMO1000/slides/lecture1.pdf: name must start with w<week>",
     "rename it like w3-intro.pdf or w3l2-intro.pdf"),
    ("slides/w1-intro.pptx", "DEMO1000/slides/w1-intro.pptx: only .pdf, .md and .ipynb are read",
     "save it as a PDF"),
    ("docs/exams/", "DEMO1000/docs/exams: put documents in one of docs/outline/",
     "docs/past_exams/, docs/practice/"),
    ("w1l1.vtt", "DEMO1000/w1l1.vtt: using the JSON for this lecture", ""),
]  # fmt: skip


@pytest.fixture
def config(tmp_path: Path) -> Config:
    """DEMO1000 with one good lecture, and every kind of file sync passes over."""
    write_course(tmp_path / "demo")
    inbox = tmp_path / "data" / "inbox"
    course = inbox / "DEMO1000"
    (course / "slides").mkdir(parents=True)
    (course / "docs" / "exams").mkdir(parents=True)
    (inbox / "COMP9999").mkdir()
    (course / "w1l1.json").write_bytes((tmp_path / "demo/transcripts/w1l1.json").read_bytes())
    (course / "w1l1.vtt").write_text(VTT)  # the same lecture twice: the JSON wins
    (course / "week2.vtt").write_text(VTT)
    (course / "slides" / "lecture1.pdf").write_bytes(b"%PDF-1.4\n")
    (course / "slides" / "w1-intro.pptx").write_text("x")
    (tmp_path / "config.toml").write_text(
        f'data_dir = "{tmp_path / "data"}"\n[[courses]]\ncode = "DEMO1000"\nterm = "T1"\n'
    )
    return Config(data_dir=tmp_path / "data", courses=(Course("DEMO1000", "T1"),))


def check(output: str) -> None:
    assert "Traceback" not in output
    for _, place, fix in PROBLEMS:
        assert place in output
        assert fix in output


def test_doctor_names_each_file_and_its_fix(
    config: Config, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    monkeypatch.setattr(cli, "LAUNCH_AGENTS", tmp_path / "LaunchAgents")
    code = main(["doctor", "--config", str(tmp_path / "config.toml"),
                 "--env", str(tmp_path / "none.env")])  # fmt: skip
    captured = capsys.readouterr()
    check(captured.out + captured.err)
    # Warnings, not failures: sync skips these files and goes on with the rest.
    assert code == EXIT_OK
    assert "DEMO1000: 1 lecture(s) in the inbox" in captured.out


def test_sync_names_each_file_and_its_fix(
    config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    # No Ed course configured: nothing leaves this machine.
    assert run_sync(config, {}) == EXIT_OK  # warnings: the good lecture is still imported
    captured = capsys.readouterr()
    check(captured.out + captured.err)
    assert "Transcripts DEMO1000 (folder_import): 1 new" in captured.out
