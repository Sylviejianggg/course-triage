"""course-triage doctor: every check is local and read-only, and secrets are never printed.

Config and .env are written to a temporary folder; launchd agents go to a temporary folder too.
"""

import os
import plistlib
import sqlite3
import sys
from pathlib import Path

import pytest

from course_triage.cli import EXIT_CONFIG, EXIT_OK, main
from course_triage.config import load_config
from course_triage.doctor import doctor
from course_triage.schedule import agent, agent_path
from course_triage.store import connect
from course_triage.store.db import latest_version
from tests.test_status import leave_a_write_halfway

KEY = "sk-fake-never-printed"  # privacy-check: ignore
VTT = "WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nhello\n"
COURSE = """
[[courses]]
code = "COMP1234"
term = "T1"
"""
TIMETABLE = """
[[courses.timetable]]
day = "Wed"
start = "14:00"
end = "16:00"
"""


@pytest.fixture(autouse=True)
def no_real_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("ANTHROPIC_API_KEY", "ED_API_TOKEN"):
        monkeypatch.delenv(name, raising=False)


class Setup:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.config = root / "config.local.toml"
        self.env = root / ".env"
        self.agents = root / "LaunchAgents"
        self.write(COURSE)
        self.env.write_text(f"ANTHROPIC_API_KEY={KEY}\n")
        self.inbox = root / "data" / "inbox"
        (self.inbox / "COMP1234").mkdir(parents=True)
        (self.inbox / "COMP1234" / "w1l1.vtt").write_text(VTT)

    def write(self, body: str) -> None:
        self.config.write_text('data_dir = "data"\n' + body)

    def run(self, platform: str = "darwin") -> tuple[bool, str]:
        lines: list[str] = []
        passed = doctor(
            self.config, self.env, agents_dir=self.agents, platform=platform, out=lines.append
        )
        return passed, "\n".join(lines)


@pytest.fixture
def setup(tmp_path: Path) -> Setup:
    return Setup(tmp_path)


def statuses(output: str, status: str) -> list[str]:
    return [line.strip() for line in output.splitlines() if line.strip().startswith(status)]


def test_a_good_setup_passes(setup: Setup) -> None:
    passed, output = setup.run()
    assert passed
    assert statuses(output, "warn") == statuses(output, "FAIL") == []
    assert "COMP1234: 1 lecture(s) in the inbox" in output
    assert "database: none yet" in output
    assert output.endswith("0 failed, 0 warning(s).")


def test_a_secret_is_never_printed(setup: Setup) -> None:
    _, output = setup.run()
    assert "ANTHROPIC_API_KEY has a value" in output
    assert KEY not in output


def test_a_missing_config_fails_without_the_other_checks(setup: Setup) -> None:
    setup.config.unlink()
    passed, output = setup.run()
    assert not passed
    assert "not found" in output
    assert "Secrets" not in output


def test_a_config_that_is_not_toml_fails(setup: Setup) -> None:
    setup.config.write_text("courses = [")
    passed, output = setup.run()
    assert not passed
    assert len(statuses(output, "FAIL")) == 1


def test_the_example_course_is_a_warning(setup: Setup) -> None:
    setup.write(COURSE.replace("COMP1234", "DEMO1000"))
    _, output = setup.run()
    assert any("example course" in line for line in statuses(output, "warn"))


def test_no_api_key_is_a_warning_not_a_failure(setup: Setup) -> None:
    setup.env.write_text("ANTHROPIC_API_KEY=\n")
    passed, output = setup.run()
    assert passed
    assert any("ANTHROPIC_API_KEY is empty" in line for line in statuses(output, "warn"))


def test_an_ed_course_without_a_token_fails(setup: Setup) -> None:
    setup.write(COURSE + "\n[courses.ed]\ncourse_id = 1\n")
    passed, output = setup.run()
    assert not passed
    assert any("ED_API_TOKEN is empty" in line for line in statuses(output, "FAIL"))


def test_what_the_inbox_would_pass_over(setup: Setup) -> None:
    setup.write(COURSE + COURSE.replace("COMP1234", "COMP9999"))
    (setup.inbox / "COMP1243").mkdir()  # a typo
    (setup.inbox / "COMP1234" / "lecture 2.vtt").write_text(VTT)
    passed, output = setup.run()
    assert passed
    warnings = "\n".join(statuses(output, "warn"))
    assert "COMP1243/: no course with this code" in warnings
    assert "lecture 2.vtt: name is not" in warnings
    assert "COMP9999: no lectures in the inbox yet" in warnings


def test_an_output_dir_that_cannot_be_written_fails(setup: Setup) -> None:
    locked = setup.root / "locked"
    locked.mkdir()
    setup.write(f'output_dir = "{locked}/vault"\n' + COURSE)
    locked.chmod(0o500)
    try:
        passed, output = setup.run()
    finally:
        locked.chmod(0o700)
    assert not passed
    assert any("cannot write there" in line for line in statuses(output, "FAIL"))


@pytest.mark.parametrize("output_dir", ["out.md", "out.md/vault"], ids=["is", "is inside"])
def test_an_output_dir_that_is_a_file_fails(setup: Setup, output_dir: str) -> None:
    (setup.root / "out.md").write_text("a note, not a folder")
    setup.write(f'output_dir = "{output_dir}"\n' + COURSE)
    passed, output = setup.run()
    assert not passed
    assert any("is a file, not a folder" in line for line in statuses(output, "FAIL"))


def run_without_access(setup: Setup, path: Path) -> tuple[bool, str]:
    path.chmod(0)
    try:
        return setup.run()
    finally:
        path.chmod(0o700)


def test_an_inbox_that_cannot_be_read_fails(setup: Setup) -> None:
    passed, output = run_without_access(setup, setup.inbox)
    assert not passed
    assert any("cannot read it" in line for line in statuses(output, "FAIL"))
    assert "Database" in output  # the later checks still ran


def test_a_course_folder_that_cannot_be_read_fails(setup: Setup) -> None:
    passed, output = run_without_access(setup, setup.inbox / "COMP1234")
    assert not passed
    assert any("COMP1234: cannot read" in line for line in statuses(output, "FAIL"))


def test_asr_rules_that_cannot_be_read_fail(setup: Setup) -> None:
    rules = setup.root / "data" / "asr_corrections.toml"
    rules.write_text('[[replace]]\nheard = "a"\nmeant = "b"\n')
    passed, output = run_without_access(setup, rules)
    assert not passed
    assert any("asr_corrections.toml: cannot read it" in line for line in statuses(output, "FAIL"))


def test_broken_asr_rules_fail(setup: Setup) -> None:
    (setup.root / "data" / "asr_corrections.toml").write_text("[[replace")
    passed, output = setup.run()
    assert not passed
    assert any("ASR corrections" in line for line in statuses(output, "FAIL"))


def set_version(path: Path, version: int) -> None:
    conn = sqlite3.connect(path)
    conn.execute(f"PRAGMA user_version = {version}")
    conn.close()


def version_of(path: Path) -> int:
    conn = sqlite3.connect(path)
    version: int = conn.execute("PRAGMA user_version").fetchone()[0]
    conn.close()
    return version


def test_an_older_database_is_reported_and_left_alone(setup: Setup) -> None:
    db = setup.root / "data" / "triage.db"
    set_version(db, 3)
    passed, output = setup.run()
    assert passed
    assert any(f"upgrades it to v{latest_version()}" in line for line in statuses(output, "warn"))
    assert version_of(db) == 3  # doctor does not migrate


def test_a_newer_database_fails(setup: Setup) -> None:
    set_version(setup.root / "data" / "triage.db", latest_version() + 1)
    passed, output = setup.run()
    assert not passed
    assert any("newer than this code" in line for line in statuses(output, "FAIL"))


def test_a_file_that_is_not_a_database_fails(setup: Setup) -> None:
    (setup.root / "data" / "triage.db").write_text("not sqlite " * 20)
    passed, output = setup.run()
    assert not passed
    assert any("cannot read it" in line for line in statuses(output, "FAIL"))


def test_a_write_left_halfway_is_a_warning(setup: Setup) -> None:
    db = setup.root / "data" / "triage.db"
    connect(db).close()
    leave_a_write_halfway(db)
    passed, output = setup.run()
    assert passed
    assert any("no need to restore a backup" in line for line in statuses(output, "warn"))


def install_agent(
    setup: Setup, *, llm: bool, python: str = sys.executable, env: Path | None = None
) -> Path:
    config = load_config(setup.config)
    spec = agent(config, setup.config, env or setup.env, llm=llm, python=python)
    path = agent_path(setup.agents)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(plistlib.dumps(spec))
    return path


def test_an_installed_schedule_that_matches(setup: Setup) -> None:
    setup.write(COURSE + TIMETABLE)
    install_agent(setup, llm=True)
    passed, output = setup.run()
    assert passed
    assert "schedule: installed, every step" in output
    assert statuses(output, "warn") == []


def test_a_schedule_whose_python_is_gone_fails(setup: Setup) -> None:
    setup.write(COURSE + TIMETABLE)
    install_agent(setup, llm=False, python=str(setup.root / "old-venv" / "bin" / "python"))
    passed, output = setup.run()
    assert not passed
    assert any("no longer exists" in line for line in statuses(output, "FAIL"))


def test_a_schedule_behind_the_timetable_warns(setup: Setup) -> None:
    setup.write(COURSE + TIMETABLE)
    install_agent(setup, llm=False)
    setup.write(COURSE + TIMETABLE.replace("Wed", "Thu"))
    _, output = setup.run()
    assert any("timetable changed" in line for line in statuses(output, "warn"))


def test_a_schedule_that_may_spend_needs_the_key(setup: Setup) -> None:
    setup.write(COURSE + TIMETABLE)
    install_agent(setup, llm=True)
    setup.env.write_text("")
    passed, output = setup.run()
    assert not passed
    assert any("ANTHROPIC_API_KEY is empty" in line for line in statuses(output, "FAIL"))


def test_the_schedule_is_checked_against_its_own_env_file(setup: Setup) -> None:
    setup.write(COURSE + TIMETABLE)
    scheduled_env = setup.root / "scheduled.env"
    scheduled_env.write_text("ANTHROPIC_API_KEY=\n")
    install_agent(setup, llm=True, env=scheduled_env)
    passed, output = setup.run()  # doctor's own .env has the key
    assert not passed
    assert any("another .env" in line for line in statuses(output, "warn"))
    assert [line for line in statuses(output, "FAIL") if "scheduled runs read" in line] == [
        f"FAIL  ANTHROPIC_API_KEY is empty in {scheduled_env.resolve()}, which scheduled runs read"
    ]


def test_a_key_only_in_the_shell_does_not_reach_the_schedule(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup.write(COURSE + TIMETABLE + "\n[courses.ed]\ncourse_id = 1\n")
    setup.env.write_text("")
    install_agent(setup, llm=False)  # an Ed course needs the token even without the LLM
    monkeypatch.setenv("ED_API_TOKEN", KEY)
    passed, output = setup.run()
    assert "ED_API_TOKEN has a value" in output  # for runs from this shell
    assert not passed
    assert any("launchd does not see it" in line for line in statuses(output, "FAIL"))
    assert KEY not in output


def test_a_broken_schedule_fails(setup: Setup) -> None:
    path = agent_path(setup.agents)  # every way to break it: tests/test_schedule.py
    path.parent.mkdir(parents=True)
    path.write_bytes(b"<plist>not closed")
    passed, output = setup.run()
    assert not passed
    assert any("run `schedule install` again" in line for line in statuses(output, "FAIL"))


def test_the_schedule_is_not_checked_off_macos(setup: Setup) -> None:
    install_agent(setup, llm=True, python="/gone/python")
    passed, output = setup.run(platform="linux")
    assert passed
    assert "needs macOS" in output


def test_the_command_exit_codes(
    setup: Setup, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("course_triage.cli.LAUNCH_AGENTS", setup.agents)  # not the real one
    args = ["--config", str(setup.config), "--env", str(setup.env), "doctor"]
    assert main(args) == EXIT_OK
    setup.config.unlink()
    assert main(args) == EXIT_CONFIG
    assert "FAIL" in capsys.readouterr().out
    assert not os.path.exists(setup.root / "data" / "triage.db")  # nothing was created


DEEPSEEK = """
[llm]
provider = "deepseek"
models = { segment = "deepseek-v4-pro", map = "deepseek-v4-pro", notes = "deepseek-v4-pro" }
prices = { input = 0.30, cached_input = 0.006, output = 1.20 }
"""


def test_another_provider_needs_its_own_key(setup: Setup, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    setup.write(DEEPSEEK + COURSE)
    passed, output = setup.run()
    assert passed
    assert any("DEEPSEEK_API_KEY is empty" in line for line in statuses(output, "warn"))
    setup.env.write_text(f"DEEPSEEK_API_KEY={KEY}\n")
    _, output = setup.run()
    assert "DEEPSEEK_API_KEY has a value" in output
    assert "ANTHROPIC_API_KEY" not in output
    assert KEY not in output


def test_a_model_on_this_mac_needs_no_key(setup: Setup) -> None:
    setup.write(
        '[llm]\nprovider = "ollama"\nmodels = { segment = "m", map = "m", notes = "m" }\n'
        + COURSE
        + TIMETABLE
    )
    setup.env.write_text("")
    install_agent(setup, llm=True)
    passed, output = setup.run()
    assert passed
    assert "ollama needs no key" in output
    assert statuses(output, "FAIL") == []


def test_a_schedule_that_may_spend_needs_the_providers_key(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    setup.write(DEEPSEEK + COURSE + TIMETABLE)
    install_agent(setup, llm=True)  # .env has only the Anthropic key
    passed, output = setup.run()
    assert not passed
    assert any("DEEPSEEK_API_KEY is empty in" in line for line in statuses(output, "FAIL"))
