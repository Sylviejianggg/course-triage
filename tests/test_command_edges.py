"""Edge cases of the commands a user runs by hand: cheatsheet's arguments and empty stores,
and render meeting files it did not write. On the DEMO1000 store of an offline demo run."""

import shutil
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from course_triage import cli
from course_triage.cli import (
    EXIT_CONFIG,
    EXIT_FAILED,
    EXIT_OK,
    main,
    run_cheatsheet,
    run_demo,
    week_range,
)
from course_triage.cli import run_render as render
from course_triage.config import Config, Course
from course_triage.renderers.cheatsheet import sheet_name
from course_triage.renderers.strings import EN, ZH, Strings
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


def run_main(argv: list[str], config: Config, monkeypatch: pytest.MonkeyPatch) -> int:
    monkeypatch.setattr(cli, "load_config", lambda _: config)
    try:
        return main(argv)
    except SystemExit as exc:  # argparse rejects bad arguments this way
        return int(exc.code or 0)


def set_languages(config: Config, languages: dict[int, str]) -> None:
    """The output language of the demo lectures, by lecture number (seq) in week 1."""
    conn = sqlite3.connect(config.db_path)
    for seq, language in languages.items():
        conn.execute(
            "UPDATE output_language SET language = ? WHERE transcript_id IN (SELECT t.id FROM"
            " transcript t JOIN lecture l ON l.id = t.lecture_id WHERE l.week = 1 AND l.seq = ?)",
            (language, seq),
        )
    conn.commit()
    conn.close()


# --- cheatsheet: arguments ---------------------------------------------------------------


def test_a_single_week_from_the_command_line(
    config: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_main(["cheatsheet", "DEMO1000", "--weeks", "1"], config, monkeypatch) == EXIT_OK
    assert (config.output_dir / "DEMO1000" / "cheatsheet-w1-w1.html").is_file()
    assert "2 page(s)" in capsys.readouterr().out  # --pages defaults to 2


@pytest.mark.parametrize(
    ("text", "weeks"),
    [("3", (3, 3)), ("1-5", (1, 5)), (" 2-4 ", (2, 4)), ("1\u20135", (1, 5))],
    ids=["one", "range", "spaces", "en-dash"],
)
def test_weeks_are_read_as_written(text: str, weeks: tuple[int, int]) -> None:
    assert week_range(text) == weeks


@pytest.mark.parametrize("weeks", ["1-", "-3", "1-2-3", "", "1 to 3"])
def test_half_written_week_ranges_are_refused(
    weeks: str,
    config: Config,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert run_main(["cheatsheet", "DEMO1000", "--weeks", weeks], config, monkeypatch) != EXIT_OK
    err = capsys.readouterr().err
    assert "is not a week range: write the first and last week, like 1-5" in err
    assert "Traceback" not in err
    assert not (config.output_dir / "DEMO1000").exists()


@pytest.mark.parametrize(("option", "value"), [("--weeks", "²"), ("--pages", "²")])
def test_digits_that_are_not_numbers_get_the_same_explanation(
    option: str,
    value: str,
    config: Config,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # str.isdigit() accepts superscripts that int() rejects; argparse then said only
    # "invalid week_range value", without how to write it.
    argv = ["cheatsheet", "DEMO1000", "--weeks", "1", option, value]
    assert run_main(argv, config, monkeypatch) != EXIT_OK
    err = capsys.readouterr().err
    assert "invalid" not in err and "Traceback" not in err
    assert ("like 1-5" if option == "--weeks" else "use 1 or more") in err


def test_week_zero_has_no_maps(
    config: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_main(["cheatsheet", "DEMO1000", "--weeks", "0"], config, monkeypatch) == (
        EXIT_FAILED
    )
    assert "No lecture maps for DEMO1000 in weeks 0-0; weeks with maps: 1." in (
        capsys.readouterr().err
    )


def test_one_page_is_enough_for_the_demo_reds(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    argv = ["cheatsheet", "DEMO1000", "--weeks", "1", "--pages", "1"]
    assert run_main(argv, config, monkeypatch) == EXIT_OK


# --- cheatsheet: stores without maps -----------------------------------------------------


def test_a_course_the_database_has_never_seen(
    config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    config = replace(config, courses=(DEMO, Course("COMP2000", "T1")))
    assert run_cheatsheet(config, "COMP2000", (1, 5), 2) == EXIT_FAILED
    err = capsys.readouterr().err
    assert "No lecture maps for COMP2000 in weeks 1-5. Choose weeks that have maps" in err
    assert "weeks with maps" not in err  # none to list


def test_a_database_without_any_lecture(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config = Config(data_dir=tmp_path, courses=(DEMO,), output=tmp_path / "vault")
    connect(config.db_path).close()  # what the first sync leaves when the inbox is empty
    assert run_cheatsheet(config, "DEMO1000", (1, 1), 2) == EXIT_FAILED
    assert "No lecture maps for DEMO1000 in weeks 1-1." in capsys.readouterr().err
    assert not config.output_dir.exists()


def test_no_courses_in_the_config(config: Config, capsys: pytest.CaptureFixture[str]) -> None:
    assert run_cheatsheet(replace(config, courses=()), "DEMO1000", (1, 1), 2) == EXIT_CONFIG
    assert "(courses: none)" in capsys.readouterr().err


# --- cheatsheet: the language of its fixed text ------------------------------------------


def note_of(config: Config) -> str:
    page = (config.output_dir / "DEMO1000" / sheet_name(1, 1)).read_text(encoding="utf-8")
    return page.split('<p class="note">', 1)[1].split("</p>", 1)[0]


def test_lectures_in_one_language_keep_it_whatever_the_setting(config: Config) -> None:
    set_languages(config, {1: "zh", 2: "zh"})
    assert run_cheatsheet(config, "DEMO1000", (1, 1), 2) == EXIT_OK  # configured: en
    assert note_of(config) == ZH.cheatsheet_note


@pytest.mark.parametrize(("setting", "strings"), [("en", EN), ("zh", ZH)])
def test_lectures_in_two_languages_use_the_setting(
    config: Config, setting: str, strings: Strings
) -> None:
    set_languages(config, {1: "zh", 2: "en"})
    assert run_cheatsheet(replace(config, language=setting), "DEMO1000", (1, 1), 2) == EXIT_OK
    assert note_of(config) == strings.cheatsheet_note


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
