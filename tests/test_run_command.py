"""`course-triage run`: every step in order, what the schedule runs (ADR 0013)."""

import sqlite3
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from course_triage import notify as notify_module
from course_triage.cli import (
    EXIT_CONFIG,
    EXIT_FAILED,
    EXIT_LOGIN_EXPIRED,
    EXIT_OK,
    RUN_NOTICES,
    main,
    run_all,
)
from course_triage.config import Config, Course, EdCourse
from course_triage.demo.build import cassette_dir, write_inbox
from tests.llm.fake_anthropic import FakeAnthropic, Reply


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


def test_a_configuration_error_stops_the_run(config: Config) -> None:
    heard: list[str] = []
    with_ed = replace(config, courses=(Course("DEMO1000", "T1", ed=EdCourse(1000)),))
    # No ED_API_TOKEN: stopped before any request is made.
    assert run_all(with_ed, {}, llm=True, notify=heard.append) == EXIT_CONFIG
    assert commands(with_ed) == [("sync", "failed")]
    assert heard == [RUN_NOTICES[EXIT_CONFIG]]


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
