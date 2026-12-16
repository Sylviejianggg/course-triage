"""course-triage status: how far each lecture got, read-only, counts and states only."""

import hashlib
import json
import sqlite3
import subprocess
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from course_triage.cli import EXIT_CONFIG, EXIT_OK, main, run_notes
from course_triage.config import Config, Course
from course_triage.models import Label, RunStatus
from course_triage.status import local_time, status
from course_triage.store import connect, transaction
from course_triage.store.courses import ensure_course
from course_triage.store.failures import record_failure
from course_triage.store.labels import replace_labels
from course_triage.store.runs import finish_run, start_run
from course_triage.store.sections import sections_of
from tests.llm.fake_anthropic import FakeAnthropic, Reply
from tests.pipelines.test_map import full_input
from tests.pipelines.test_notes import reference as reference_notes
from tests.test_cli import demo_config, mapped, segmented

__all__ = ["demo_config"]  # the fixture

NOW = datetime(2026, 11, 14, 6, 0, tzinfo=UTC)


def leave_a_write_halfway(db: Path) -> None:
    """A process killed in the middle of a write: its rollback journal stays behind."""
    writer = subprocess.Popen(
        [
            sys.executable,
            "-c",
            f"""
import sqlite3, time
conn = sqlite3.connect({str(db)!r}, autocommit=True)
conn.execute("PRAGMA cache_size = 1")  # the write reaches the database file before COMMIT
conn.execute("BEGIN IMMEDIATE")
conn.execute("CREATE TABLE halfway (x TEXT)")
for _ in range(2000):
    conn.execute("INSERT INTO halfway VALUES (hex(randomblob(200)))")
print("written", flush=True)
time.sleep(60)
""",
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    assert writer.stdout is not None
    assert writer.stdout.readline() == "written\n"
    writer.kill()
    writer.wait()
    assert db.with_name(db.name + "-journal").exists()


def show(config: Config) -> tuple[bool, list[str]]:
    lines: list[str] = []
    shown = status(config, out=lines.append)  # this month: when the fake calls were recorded
    return shown, lines


def row(lines: list[str], lecture: str) -> list[str]:
    return next(line.split() for line in lines if line.strip().startswith(lecture + " "))


def test_no_database_yet(tmp_path: Path) -> None:
    shown, lines = show(Config(data_dir=tmp_path, courses=(Course("COMP1234", "T1"),)))
    assert shown
    assert "No database yet" in lines[0]


def test_imported_but_not_generated(demo_config: Config) -> None:
    shown, lines = show(demo_config)
    assert shown
    assert "DEMO1000 T1: 2 lecture(s)" in lines
    assert row(lines, "w1l1") == ["w1l1", *["-"] * 7]
    assert "  waiting: 2 to segment" in lines
    assert any(line.split()[2:4] == ["sync", "succeeded"] for line in lines)
    assert "API spend this month: $0.00 of the $30.00 budget." in lines
    assert lines[-1].startswith("`course-triage run` generates what is waiting")


def test_the_spend_line_gives_the_configured_budget(demo_config: Config) -> None:
    _, lines = show(replace(demo_config, monthly_budget_usd=60.0))
    assert "API spend this month: $0.00 of the $60.00 budget." in lines


def test_mapped_lectures_wait_for_their_notes(demo_config: Config) -> None:
    mapped(demo_config)
    _, lines = show(demo_config)
    w1l1 = row(lines, "w1l1")
    assert int(w1l1[1]) > 0
    assert w1l1[2:5] == ["yes", "-", "en"]
    assert "  waiting: 2 to notes" in lines
    assert sum("waiting:" in line for line in lines) == 1
    assert "API spend this month: $0.02 of the $30.00 budget." in lines  # the fake's usage


def test_segmented_lectures_wait_for_their_map(demo_config: Config) -> None:
    segmented(demo_config)
    _, lines = show(demo_config)
    assert "  waiting: 2 to map" in lines


def test_your_marks_are_counted(demo_config: Config) -> None:
    mapped(demo_config)
    conn = connect(demo_config.db_path)
    transcript_id = 1
    content = [s.n for s in sections_of(conn, transcript_id) if s.kind == "content"]
    with transaction(conn):
        replace_labels(
            conn,
            transcript_id,
            [
                Label(content[0], "correction", level="red"),
                Label(content[1], "correction", level="white"),
                Label(content[1], "examined"),
            ],
        )
    conn.close()
    _, lines = show(demo_config)
    assert row(lines, "w1l1")[5:7] == ["2", "1"]
    assert row(lines, "w1l2")[5:7] == ["0", "0"]


def test_what_the_program_could_not_check_counts_logistics_too(demo_config: Config) -> None:
    mapped(demo_config)
    notes = {key: reference_notes(key, full_input(key)) for key in ("w1l1", "w1l2")}
    logistics = notes["w1l1"].logistics
    logistics[0] = logistics[0].model_copy(update={"section": 999})  # no such §
    replies = [Reply(json.dumps(notes[key].model_dump())) for key in ("w1l1", "w1l2")]
    fake = FakeAnthropic(replies)
    assert run_notes(demo_config, {}, mode="auto", anthropic_client=fake.client()) == EXIT_OK
    _, lines = show(demo_config)
    assert row(lines, "w1l1")[7] == "1"
    assert row(lines, "w1l2")[7] == "0"


def test_a_course_with_nothing_imported(demo_config: Config) -> None:
    config = replace(demo_config, courses=(*demo_config.courses, Course("COMP9999", "T1")))
    _, lines = show(config)
    assert "COMP9999 T1: no lectures imported yet" in lines


def test_a_failed_run_shows_its_error_on_one_short_line(demo_config: Config) -> None:
    conn = connect(demo_config.db_path)
    run_id = start_run(conn, "run")
    finish_run(conn, run_id, RunStatus.FAILED, "NotesError:\nknowledge point 3 " + "x" * 200)
    conn.close()
    _, lines = show(demo_config)
    failed = next(line for line in lines if " failed: " in line)
    assert "NotesError: knowledge point 3" in failed
    assert failed.endswith("…")
    assert len(failed) < 120


def test_times_are_local() -> None:
    utc = "2026-11-14T06:00:00Z"
    assert local_time(utc) == NOW.astimezone().strftime("%Y-%m-%d %H:%M")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_status_writes_nothing(demo_config: Config) -> None:
    mapped(demo_config)
    before = digest(demo_config.db_path)
    show(demo_config)
    assert digest(demo_config.db_path) == before


def test_an_older_database_is_not_upgraded(demo_config: Config) -> None:
    conn = sqlite3.connect(demo_config.db_path)
    conn.execute("PRAGMA user_version = 3")
    conn.close()
    shown, lines = show(demo_config)
    assert not shown
    assert "schema v3" in lines[0]
    conn = sqlite3.connect(demo_config.db_path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 3
    conn.close()


def test_a_write_left_halfway_is_explained_then_undone(demo_config: Config) -> None:
    leave_a_write_halfway(demo_config.db_path)
    shown, lines = show(demo_config)
    assert not shown
    assert lines == [
        "A run stopped in the middle of a write to the database. The next run, or "
        "`course-triage render` (no API calls), undoes it; then status works again."
    ]
    connect(demo_config.db_path).close()  # what the next run does first
    shown, lines = show(demo_config)
    assert shown
    assert "DEMO1000 T1: 2 lecture(s)" in lines


def test_a_file_that_is_not_a_database(tmp_path: Path) -> None:
    config = Config(data_dir=tmp_path, courses=())
    config.db_path.write_text("not sqlite " * 20)
    shown, lines = show(config)
    assert not shown
    assert "Cannot read the database" in lines[0]


def test_the_command_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config = tmp_path / "config.toml"
    config.write_text('data_dir = "data"\n[[courses]]\ncode = "COMP1234"\nterm = "T1"\n')
    args = ["--config", str(config), "status"]
    assert main(args) == EXIT_OK
    assert "No database yet" in capsys.readouterr().out
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "triage.db").write_text("not sqlite " * 20)
    assert main(args) == EXIT_CONFIG


def test_a_long_list_of_failed_lectures_says_how_many_are_left_out(demo_config: Config) -> None:
    conn = connect(demo_config.db_path)
    run_id = start_run(conn, "map")
    lectures = ", ".join(f"DEMO1000 w{w}l1" for w in range(1, 13))
    finish_run(conn, run_id, RunStatus.FAILED, f"failed: {lectures}")
    conn.close()
    _, lines = show(demo_config)
    failed = next(line for line in lines if " failed: " in line)
    assert "failed: DEMO1000 w1l1, DEMO1000 w2l1," in failed
    assert failed.endswith(" more)")
    shown = failed.count("DEMO1000 w")
    assert f"(+{12 - shown} more)" in failed
    assert len(failed) < 120


def test_the_latest_failure_is_shown_even_after_five_good_runs(demo_config: Config) -> None:
    conn = connect(demo_config.db_path)
    finish_run(conn, start_run(conn, "notes"), RunStatus.FAILED, "failed: DEMO1000 w1l2")
    for _ in range(5):
        finish_run(conn, start_run(conn, "render"), RunStatus.SUCCEEDED)
    conn.close()
    _, lines = show(demo_config)
    latest = lines.index("Latest runs (local time):")
    assert not any("notes" in line for line in lines[latest : latest + 6])
    assert any(
        line.startswith("Latest failure:") and "notes    failed: DEMO1000 w1l2" in line
        for line in lines
    )


def test_courses_in_the_database_but_not_in_the_config_are_named(demo_config: Config) -> None:
    conn = connect(demo_config.db_path)
    with transaction(conn):
        ensure_course(conn, "OLD1000", "T3")
    conn.close()
    _, lines = show(demo_config)
    assert "The database also has OLD1000 T3, not in the config." in lines


def test_status_help_gives_its_exit_codes(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["status", "--help"])
    help_text = " ".join(capsys.readouterr().out.split())
    assert "Exit code 0" in help_text and "2 if the database cannot be read" in help_text


def test_a_lecture_a_step_failed_on_says_why_on_one_short_line(demo_config: Config) -> None:
    """ADR 0029 decision 2: the step's cell says failed, the reason is listed under the table."""
    segmented(demo_config)
    error = "invalid map: no row for §3. The response is in the cassette; " + "x" * 200
    conn = connect(demo_config.db_path)
    run_id = start_run(conn, "map")
    with transaction(conn):
        record_failure(conn, 2, "map", run_id, error)
    conn.close()
    _, lines = show(demo_config)
    assert row(lines, "w1l1")[2] == "-"
    assert row(lines, "w1l2")[2:4] == ["failed", "-"]
    [reason] = [line for line in lines if line.startswith("  w1l2 map failed ")]
    assert "invalid map: no row for §3." in reason
    assert reason.endswith("…")
    assert len(reason.split(": ", 1)[1]) <= 70
    assert "  waiting: 2 to map" in lines  # the next run tries it again


def test_a_lecture_that_failed_to_segment_says_so_in_its_first_cell(demo_config: Config) -> None:
    assert run_notes(demo_config, {}, mode="replay") == EXIT_OK  # nothing to do yet
    conn = connect(demo_config.db_path)
    run_id = start_run(conn, "segment")
    with transaction(conn):
        record_failure(conn, 1, "segment", run_id, "segment: no cassette\nfor this request")
    conn.close()
    _, lines = show(demo_config)
    assert row(lines, "w1l1") == ["w1l1", "failed", *["-"] * 6]
    assert row(lines, "w1l2") == ["w1l2", *["-"] * 7]
    assert any(
        line.startswith("  w1l1 segment failed ")
        and line.endswith(": segment: no cassette for this request")
        for line in lines
    )


def test_no_reasons_are_listed_when_nothing_failed(demo_config: Config) -> None:
    mapped(demo_config)
    _, lines = show(demo_config)
    assert not any(" failed " in line for line in lines if line.startswith("  w"))
