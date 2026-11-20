"""Edge cases of the commands a user runs by hand: render meeting files it did not write,
and status with an empty config. On the DEMO1000 store of an offline demo run."""

import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from course_triage.cli import EXIT_OK, run_demo
from course_triage.cli import run_render as render
from course_triage.config import Config, Course
from course_triage.status import status
from course_triage.store import connect
from course_triage.store.labels import labels_of

DEMO = Course("DEMO1000", "T1")


@pytest.fixture(scope="module")
def demo_work(tmp_path_factory: pytest.TempPathFactory) -> Path:
    tmp = tmp_path_factory.mktemp("demo")
    assert run_demo(tmp / "out", {}, work_dir=tmp / "work") == EXIT_OK
    return tmp / "work"


@pytest.fixture
def config(demo_work: Path, tmp_path: Path) -> Config:
    data = tmp_path / "data"
    data.mkdir()
    shutil.copy(demo_work / "triage.db", data / "triage.db")
    return Config(data_dir=data, courses=(DEMO,), output=tmp_path / "vault")


# --- render and status: what the reader left in the output folder ------------------------


def test_render_keeps_a_file_it_did_not_write_and_reads_no_marks_from_it(
    config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = config.output_dir / "DEMO1000"
    folder.mkdir(parents=True)
    mine = (
        "My own page\n\n| § | Section | Why | Level |\n|---|---|---|---|\n| §1 | x | y | 🔴 ✏️ |\n"
    )
    (folder / "w1l1-map.md").write_text(mine, encoding="utf-8")
    assert render(config) == EXIT_OK
    out, err = capsys.readouterr()
    assert "kept: not written by course-triage DEMO1000/w1l1-map.md" in err
    assert "1 kept: not written by course-triage" in out
    assert (folder / "w1l1-map.md").read_text(encoding="utf-8") == mine
    conn = connect(config.db_path)
    (tid,) = conn.execute(
        "SELECT t.id FROM transcript t JOIN lecture l ON l.id = t.lecture_id WHERE l.seq = 1"
    ).fetchone()
    assert labels_of(conn, tid) == []
    conn.close()


def test_render_rewrites_a_deleted_file_and_leaves_the_others(
    config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    assert render(config) == EXIT_OK
    notes = config.output_dir / "DEMO1000" / "w1l2-notes.md"
    first = notes.read_text(encoding="utf-8")
    notes.unlink()
    capsys.readouterr()
    assert render(config) == EXIT_OK
    assert "1 new" in capsys.readouterr().out
    assert notes.read_text(encoding="utf-8") == first


def test_status_with_no_courses_in_the_config(config: Config) -> None:
    lines: list[str] = []
    assert status(replace(config, courses=()), out=lines.append)
    assert any(line.startswith("API spend this month:") for line in lines)
