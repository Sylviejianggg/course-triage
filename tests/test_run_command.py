"""`course-triage run`: every step in order, what the schedule runs (ADR 0013)."""

import json
import sqlite3
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from course_triage import notify as notify_module
from course_triage.cli import (
    DATABASE_NOTICE,
    EXIT_CONFIG,
    EXIT_FAILED,
    EXIT_LOGIN_EXPIRED,
    EXIT_OK,
    EXIT_OUT_OF_CREDIT,
    GRADED_NOTICE,
    RUN_NOTICES,
    main,
    run_all,
    run_segment,
    run_sync,
    segment_one,
)
from course_triage.config import Config, Course, EdCourse
from course_triage.demo.build import (
    answer_key,
    build_lecture,
    cassette_dir,
    load_course,
    write_inbox,
)
from course_triage.models import Section
from course_triage.pipelines.segment import SegmentationOut
from course_triage.store import connect, transaction, utc_now
from course_triage.store.courses import ensure_course
from course_triage.store.db import StoreError
from course_triage.store.llm_calls import LlmCall, add_llm_call
from course_triage.store.sections import add_sections, unsegmented_transcripts
from tests.llm.fake_anthropic import FakeAnthropic, Reply
from tests.pipelines.test_segment import reference


@pytest.fixture
def config(tmp_path: Path) -> Config:
    """DEMO1000 in the inbox; the shipped cassettes, so auto mode replays without a key."""
    config = Config(
        data_dir=tmp_path / "data",
        courses=(Course("DEMO1000", "T1"),),
        output=tmp_path / "out",
        cassettes=cassette_dir(),
    )
    write_inbox(config.inbox_dir / "DEMO1000")
    return config


def commands(config: Config) -> list[tuple[str, str]]:
    conn = sqlite3.connect(config.db_path)
    rows = conn.execute("SELECT command, status FROM run ORDER BY id").fetchall()
    conn.close()
    return rows


def llm_calls(config: Config) -> int:
    conn = sqlite3.connect(config.db_path)
    (n,) = conn.execute("SELECT count(*) FROM llm_call").fetchone()
    conn.close()
    return int(n)


def test_run_does_every_step_then_nothing_new(config: Config) -> None:
    heard: list[str] = []
    assert run_all(config, {}, llm=True, notify=heard.append) == EXIT_OK
    assert sorted(p.name for p in (config.output_dir / "DEMO1000").iterdir()) == [
        "index.md",
        "w1l1-map.md",
        "w1l1-notes.md",
        "w1l2-map.md",
        "w1l2-notes.md",
    ]
    steps = ["sync", "segment", "map", "notes", "render"]
    assert commands(config) == [(c, "succeeded") for c in steps]
    assert llm_calls(config) == 6
    # The next scheduled run finds nothing new: no LLM call at all, not even a replay.
    assert run_all(config, {}, llm=True, notify=heard.append) == EXIT_OK
    assert llm_calls(config) == 6
    assert heard == []


def test_run_without_llm_never_calls_the_api(config: Config) -> None:
    assert run_all(config, {}, llm=False) == EXIT_OK
    assert commands(config) == [("sync", "succeeded"), ("render", "succeeded")]
    assert llm_calls(config) == 0


def test_a_failed_step_does_not_stop_the_later_ones(config: Config, tmp_path: Path) -> None:
    # No cassettes and no key: segment fails; map and notes find nothing; render still runs.
    heard: list[str] = []
    empty = replace(config, cassettes=tmp_path / "none")
    assert run_all(empty, {}, llm=True, notify=heard.append) == EXIT_FAILED
    assert [c for c, _ in commands(empty)] == ["sync", "segment", "map", "notes", "render"]
    assert heard == [RUN_NOTICES[EXIT_FAILED]]


def test_a_rejected_key_stops_the_run(config: Config, tmp_path: Path) -> None:
    heard: list[str] = []
    fake = FakeAnthropic(
        [Reply("invalid x-api-key", status=401, error_type="authentication_error")]
    )
    empty = replace(config, cassettes=tmp_path / "none")
    code = run_all(empty, {}, llm=True, notify=heard.append, anthropic_client=fake.client())
    assert code == EXIT_LOGIN_EXPIRED
    assert [c for c, _ in commands(empty)] == ["sync", "segment"]  # no map, notes or render
    assert heard == [RUN_NOTICES[EXIT_LOGIN_EXPIRED]]


def spent_live(config: Config, cost: float) -> None:
    conn = connect(config.db_path)
    with transaction(conn):
        call = LlmCall(None, "segment", "m", "m", "live", "0" * 64, "end_turn", 0, 0, 0, 0, cost,
                       utc_now(), 0)  # fmt: skip
        add_llm_call(conn, call)
    conn.close()


def test_the_configured_monthly_budget_stops_live_calls(config: Config, tmp_path: Path) -> None:
    # $1 already spent live this month: under the default $30, over a configured $0.50.
    empty = replace(config, cassettes=tmp_path / "none")
    assert run_sync(empty, {}) == EXIT_OK
    spent_live(empty, 1.0)

    fake = FakeAnthropic([Reply("not a segmentation")])
    tight = replace(empty, monthly_budget_usd=0.5)
    assert run_segment(tight, {}, mode="record", anthropic_client=fake.client()) == EXIT_FAILED
    assert fake.requests == []  # stopped before sending anything
    conn = sqlite3.connect(empty.db_path)
    (error,) = conn.execute("SELECT error FROM run ORDER BY id DESC LIMIT 1").fetchone()
    conn.close()
    assert "the budget is $0.50" in error

    # The default lets the same calls through (they fail on the fake's replies instead).
    assert run_segment(empty, {}, mode="record", anthropic_client=fake.client()) == EXIT_FAILED
    assert fake.requests


def test_a_configuration_error_stops_the_run(config: Config) -> None:
    heard: list[str] = []
    with_ed = replace(config, courses=(Course("DEMO1000", "T1", ed=EdCourse(1000)),))
    # No ED_API_TOKEN: stopped before any request is made.
    assert run_all(with_ed, {}, llm=True, notify=heard.append) == EXIT_CONFIG
    assert commands(with_ed) == [("sync", "failed")]
    assert heard == [RUN_NOTICES[EXIT_CONFIG]]


def test_ed_being_down_does_not_hold_back_the_inbox(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lectures already exported to the inbox are imported and processed even when Ed
    cannot be reached; the run still fails, so the user hears about Ed."""
    with_ed = replace(config, courses=(Course("DEMO1000", "T1", ed=EdCourse(1000)),))

    def ed_down(*args: object, **kwargs: object) -> None:
        raise OSError("Network is unreachable")

    monkeypatch.setattr("course_triage.cli.sync_ed", ed_down)
    heard: list[str] = []
    code = run_all(with_ed, {"ED_API_TOKEN": "x"}, llm=True, notify=heard.append)
    assert code == EXIT_FAILED
    assert heard == [RUN_NOTICES[EXIT_FAILED]]
    assert commands(with_ed)[0] == ("sync", "failed")
    assert sorted(p.name for p in (config.output_dir / "DEMO1000").iterdir()) == [
        "index.md",
        "w1l1-map.md",
        "w1l1-notes.md",
        "w1l2-map.md",
        "w1l2-notes.md",
    ]


def test_the_notify_help_names_both_notices(capsys: pytest.CaptureFixture[str]) -> None:
    """--notify also reports a lecture that may summarise graded work, not only failures."""
    with pytest.raises(SystemExit):
        main(["run", "--help"])
    help_text = " ".join(capsys.readouterr().out.split())
    assert "if the run fails" in help_text
    assert "graded work" in help_text


def test_notify_only_when_asked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    heard: list[str] = []
    monkeypatch.setattr("course_triage.cli.macos_notify", heard.append)
    config = tmp_path / "config.toml"
    config.write_text(
        'data_dir = "data"\n\n[[courses]]\ncode = "DEMO1000"\nterm = "T1"\n'
        "  [courses.ed]\n  course_id = 1000\n"
    )
    env = str(tmp_path / "none.env")
    base = ["--config", str(config), "--env", env, "run", "--no-llm"]
    assert main(base) == EXIT_CONFIG
    assert heard == []
    assert main([*base, "--notify"]) == EXIT_CONFIG
    assert heard == [RUN_NOTICES[EXIT_CONFIG]]


def _scheduled_run(tmp_path: Path, config_text: str) -> list[str]:
    """The arguments of ``run`` as the schedule calls it, minus --notify and the LLM."""
    config = tmp_path / "config.toml"
    config.write_text(config_text)
    (tmp_path / "data").mkdir(exist_ok=True)
    return ["--config", str(config), "--env", str(tmp_path / "none.env"), "run", "--no-llm"]


CONFIG = 'data_dir = "data"\n\n[[courses]]\ncode = "DEMO1000"\nterm = "T1"\n'


def test_a_database_newer_than_the_code_is_notified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The schedule runs from a checkout: after switching back to an older branch, every
    scheduled run stops on the database, so it must say so, not stop silently."""
    heard: list[str] = []
    monkeypatch.setattr("course_triage.cli.macos_notify", heard.append)
    base = _scheduled_run(tmp_path, CONFIG)
    sqlite3.connect(tmp_path / "data" / "triage.db").execute("PRAGMA user_version = 999")
    assert main(base) == EXIT_FAILED
    assert heard == []
    assert main([*base, "--notify"]) == EXIT_FAILED
    assert heard == [DATABASE_NOTICE]


def test_a_misspelled_config_key_is_notified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A misspelled key stops every command, so a scheduled run must not stop silently."""
    heard: list[str] = []
    monkeypatch.setattr("course_triage.cli.macos_notify", heard.append)
    base = _scheduled_run(tmp_path, 'output-dir = "out"\n' + CONFIG)
    assert main(base) == EXIT_CONFIG
    assert heard == []
    assert main([*base, "--notify"]) == EXIT_CONFIG
    assert heard == [RUN_NOTICES[EXIT_CONFIG]]


@pytest.mark.parametrize(
    ("step", "error"),
    [
        ("run_render", RuntimeError("a bug in render")),
        ("run_sync", sqlite3.OperationalError("database is locked")),
    ],
)
def test_a_run_stopped_by_an_unexpected_error_is_notified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, step: str, error: Exception
) -> None:
    """Any error that ends a scheduled run, not only a config or database one, must say so:
    the traceback goes to a log nobody reads. The traceback itself is kept."""
    heard: list[str] = []
    monkeypatch.setattr("course_triage.cli.macos_notify", heard.append)

    def fail(*args: object, **kwargs: object) -> int:
        raise error

    monkeypatch.setattr(f"course_triage.cli.{step}", fail)
    base = _scheduled_run(tmp_path, CONFIG)
    with pytest.raises(type(error)):
        main(base)
    assert heard == []
    with pytest.raises(type(error)):
        main([*base, "--notify"])
    assert heard == [RUN_NOTICES[EXIT_FAILED]]


def test_notification_text_is_escaped_for_applescript(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Any] = []
    monkeypatch.setattr(notify_module.sys, "platform", "darwin")
    monkeypatch.setattr(notify_module.subprocess, "run", lambda args, **_: calls.append(args))
    notify_module.notify('say "hi" \\ bye')
    [[program, flag, script]] = calls
    assert (program, flag) == ("osascript", "-e")
    assert script == r'display notification "say \"hi\" \\ bye" with title "Course Triage"'


def test_no_notification_off_macos(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(notify_module.sys, "platform", "linux")
    monkeypatch.setattr(notify_module.subprocess, "run", lambda *a, **k: pytest.fail("ran"))
    notify_module.notify("x")


# ------------------------------------------------------------------ graded work missed


def segment_missing_the_graded_walkthrough(config: Config, env: object, **_: object) -> int:
    """Segment as DEMO's answer keys say, but call the graded walkthrough logistics."""
    conn = connect(config.db_path)
    course_id = ensure_course(conn, "DEMO1000", "T1")
    for transcript_id, week, seq in unsegmented_transcripts(conn, course_id):
        lecture = next(x for x in load_course().lectures if (x.week, x.seq) == (week, seq))
        sections = [
            Section(
                a["n"],
                a["start_ms"],
                a["end_ms"],
                "logistics" if a["kind"] == "graded" else a["kind"],
                "Assignment one" if a["kind"] == "graded" else a["title"],
            )
            for a in answer_key(build_lecture(lecture))["sections"]
        ]
        with transaction(conn):
            add_sections(conn, transcript_id, sections, "en")
    conn.close()
    return EXIT_OK


def test_a_missed_graded_walkthrough_is_notified_once(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("course_triage.cli.run_segment", segment_missing_the_graded_walkthrough)
    monkeypatch.setattr("course_triage.cli.run_map", lambda *a, **k: EXIT_OK)
    monkeypatch.setattr("course_triage.cli.run_notes", lambda *a, **k: EXIT_OK)
    heard: list[str] = []
    assert run_all(config, {}, llm=True, notify=heard.append) == EXIT_OK
    assert heard == [GRADED_NOTICE]
    # The next run segments nothing new: no second notification for the same lecture.
    assert run_all(config, {}, llm=True, notify=heard.append) == EXIT_OK
    assert heard == [GRADED_NOTICE]


def test_a_correct_segmentation_is_not_notified(config: Config) -> None:
    heard: list[str] = []
    assert run_all(config, {}, llm=True, notify=heard.append) == EXIT_OK
    assert heard == []


def test_segment_says_which_section_to_check(
    config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeAnthropic(
        [Reply(json.dumps(missed(reference(k)).model_dump())) for k in ("w1l1", "w1l2")]
    )
    assert run_sync(config, {}) == EXIT_OK
    empty = replace(config, cassettes=config.data_dir / "none")
    capsys.readouterr()
    assert run_segment(empty, {}, mode="auto", anthropic_client=fake.client()) == EXIT_OK
    out = capsys.readouterr().out
    assert "w1l1: 9 sections (6 content, 2 logistics, 1 chatter, 0 graded)\n" in out
    assert (
        "w1l2: 8 sections (4 content, 2 logistics, 2 chatter, 0 graded); ⚠️ §6 names assessed "
        "work but is not graded: check its map and notes" in out
    )


def missed(out: SegmentationOut) -> SegmentationOut:
    """The model's answer with every graded section called logistics."""
    sections = [
        s.model_copy(update={"kind": "logistics", "title": "Assignment one"})
        if s.kind == "graded"
        else s
        for s in out.sections
    ]
    return out.model_copy(update={"sections": sections})


def test_asr_rules_that_cannot_be_read_stop_the_run_with_a_notice(config: Config) -> None:
    rules = config.asr_rules_path
    rules.parent.mkdir(parents=True, exist_ok=True)
    rules.write_text('[[replace]]\nheard = "a"\nmeant = "b"\n')
    rules.chmod(0)
    notices: list[str] = []
    try:
        code = run_all(config, {}, llm=True, notify=notices.append)
    finally:
        rules.chmod(0o600)
    assert code == EXIT_CONFIG
    assert notices == [RUN_NOTICES[EXIT_CONFIG]]


def test_out_of_credit_stops_the_whole_run(config: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    """Map and notes would each ask once more and fail the same way: the run stops, and the
    notice says what to do."""
    called: list[str] = []
    monkeypatch.setattr("course_triage.cli.run_segment", lambda *a, **k: EXIT_OUT_OF_CREDIT)
    monkeypatch.setattr("course_triage.cli.run_map", lambda *a, **k: called.append("map"))
    monkeypatch.setattr("course_triage.cli.run_notes", lambda *a, **k: called.append("notes"))
    heard: list[str] = []
    assert run_all(config, {}, llm=True, notify=heard.append) == EXIT_OUT_OF_CREDIT
    assert called == []
    assert heard == [RUN_NOTICES[EXIT_OUT_OF_CREDIT]]
    assert "top up" in heard[0]


def test_a_failed_step_does_not_swallow_the_graded_notice(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The graded notice is a red-line reminder, and it is only ever sent on the run that
    segments the lecture: a failure later in that run must not replace it."""
    monkeypatch.setattr("course_triage.cli.run_segment", segment_missing_the_graded_walkthrough)
    monkeypatch.setattr("course_triage.cli.run_map", lambda *a, **k: EXIT_OK)
    monkeypatch.setattr("course_triage.cli.run_notes", lambda *a, **k: EXIT_FAILED)
    heard: list[str] = []
    assert run_all(config, {}, llm=True, notify=heard.append) == EXIT_FAILED
    assert heard == [RUN_NOTICES[EXIT_FAILED], GRADED_NOTICE]
    # The next run succeeds and segments nothing new: neither is said again.
    monkeypatch.setattr("course_triage.cli.run_notes", lambda *a, **k: EXIT_OK)
    assert run_all(config, {}, llm=True, notify=heard.append) == EXIT_OK
    assert heard == [RUN_NOTICES[EXIT_FAILED], GRADED_NOTICE]


@pytest.mark.parametrize(
    "error",
    [sqlite3.OperationalError("database is locked"), StoreError("the database is damaged")],
    ids=["sqlite", "store"],  # connect() refuses a damaged database with a StoreError
)
def test_a_database_error_in_the_graded_check_is_said_not_raised(
    config: Config,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    error: Exception,
) -> None:
    """When the step failed because of the database, checking it for graded work may fail
    too: the run still ends with its own failure, said once, and no traceback."""
    monkeypatch.setattr("course_triage.cli.run_segment", segment_missing_the_graded_walkthrough)
    monkeypatch.setattr("course_triage.cli.run_map", lambda *a, **k: EXIT_OK)
    monkeypatch.setattr("course_triage.cli.run_notes", lambda *a, **k: EXIT_FAILED)

    def broken(*args: object) -> int:
        raise error

    monkeypatch.setattr("course_triage.cli.newly_flagged", broken)
    heard: list[str] = []
    assert run_all(config, {}, llm=True, notify=heard.append) == EXIT_FAILED
    assert heard == [RUN_NOTICES[EXIT_FAILED]]
    assert str(error) in capsys.readouterr().err


@pytest.mark.parametrize("stop", [EXIT_LOGIN_EXPIRED, EXIT_OUT_OF_CREDIT])
def test_a_stop_that_needs_the_user_outranks_an_earlier_plain_failure(
    config: Config, monkeypatch: pytest.MonkeyPatch, stop: int
) -> None:
    """Ed down (1) then a rejected API key (3) or an empty LLM account (4): the run stops
    either way, and the notice must be the one the user has to act on, not "see the log"."""
    monkeypatch.setattr("course_triage.cli.run_sync", lambda *a, **k: EXIT_FAILED)
    monkeypatch.setattr("course_triage.cli.run_segment", lambda *a, **k: stop)
    heard: list[str] = []
    assert run_all(config, {}, llm=True, notify=heard.append) == stop
    assert heard == [RUN_NOTICES[stop]]


def test_an_unexpected_error_in_one_lecture_does_not_stop_the_others(
    config: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A bug or a database error in one lecture fails that lecture, as an invalid response
    does: the other lectures and the later steps still run."""

    def broken_for_w1l1(*args: Any, **kwargs: Any) -> str:
        if args[7:9] == (1, 1):
            raise RuntimeError("a bug")
        return segment_one(*args, **kwargs)

    monkeypatch.setattr("course_triage.cli.segment_one", broken_for_w1l1)
    heard: list[str] = []
    assert run_all(config, {}, llm=True, notify=heard.append) == EXIT_FAILED
    assert commands(config) == [
        ("sync", "succeeded"),
        ("segment", "failed"),
        ("map", "succeeded"),
        ("notes", "succeeded"),
        ("render", "succeeded"),
    ]
    assert sorted(p.name for p in (config.output_dir / "DEMO1000").iterdir()) == [
        "index.md",
        "w1l2-map.md",
        "w1l2-notes.md",
    ]
    assert "DEMO1000 w1l1: unexpected error (RuntimeError: a bug)" in capsys.readouterr().err
    assert heard == [RUN_NOTICES[EXIT_FAILED]]


def test_a_large_run_log_is_rotated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """launchd only appends to the scheduled runs' log: past 1 MB it becomes run.log.1, and
    launchd starts a new one."""
    monkeypatch.setattr("course_triage.cli.macos_notify", lambda text: None)
    base = _scheduled_run(tmp_path, CONFIG)
    logs = tmp_path / "data" / "logs"
    logs.mkdir()
    (logs / "run.log").write_bytes(b"x" * 2_000_000)
    (logs / "run.log.1").write_bytes(b"older")
    assert main([*base, "--notify"]) == EXIT_OK
    assert not (logs / "run.log").exists()
    assert (logs / "run.log.1").stat().st_size == 2_000_000

    (logs / "run.log").write_bytes(b"small")
    assert main([*base, "--notify"]) == EXIT_OK
    assert (logs / "run.log").read_bytes() == b"small"


@pytest.mark.parametrize(
    "error",
    [
        sqlite3.OperationalError("database is locked"),
        OSError(28, "No space left on device"),
        StoreError("the database is damaged"),
    ],
    ids=["locked", "disk-full", "damaged"],
)
def test_a_database_or_disk_error_still_stops_the_step(
    config: Config, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    """A paid reply that cannot be recorded would not count against the budget: going on to
    the next lecture would pay again, unrecorded, every time."""
    calls: list[int] = []

    def cannot_record(*args: Any, **kwargs: Any) -> str:
        calls.append(args[7])
        raise error

    monkeypatch.setattr("course_triage.cli.segment_one", cannot_record)
    with pytest.raises(type(error)):
        run_all(config, {}, llm=True)
    assert len(calls) == 1
