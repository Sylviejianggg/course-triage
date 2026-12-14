"""Scheduling from the timetable (ADR 0013): run times, the launchd agent, and asking to spend.

launchctl is faked and the agent goes to a temporary folder: no test touches the real system.
"""

import os
import plistlib
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from course_triage.cli import EXIT_CONFIG, EXIT_FAILED, EXIT_OK, run_schedule, spend_question
from course_triage.config import Config, Course, LectureTime, parse_llm
from course_triage.schedule import (
    LABEL,
    ScheduleError,
    agent,
    agent_path,
    install,
    installed,
    run_times,
    uninstall,
    week_clock,
)

WED = LectureTime(2, 14 * 60, 16 * 60)  # Wed 14:00-16:00
SUN = LectureTime(6, 20 * 60, 22 * 60)  # Sun 20:00-22:00: its second run is on Monday


class FakeLaunchctl:
    def __init__(self, fail: str | None = None) -> None:
        self.calls: list[list[str]] = []
        self.fail = fail

    def __call__(self, arguments: list[str]) -> int:
        self.calls.append(arguments)
        return 1 if arguments[0] == self.fail else 0


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return Config(
        data_dir=tmp_path / "data",
        courses=(Course("DEMO1000", "T1", timetable=(WED, SUN)),),
    )


def test_two_runs_after_each_lecture_across_midnight(config: Config) -> None:
    assert {week_clock(at): reasons for at, reasons in run_times(config.courses).items()} == {
        "Mon 02:00": ["DEMO1000 Sun 20:00\u201322:00 + 4h00"],
        "Wed 17:30": ["DEMO1000 Wed 14:00\u201316:00 + 1h30"],
        "Wed 20:00": ["DEMO1000 Wed 14:00\u201316:00 + 4h00"],
        "Sun 23:30": ["DEMO1000 Sun 20:00\u201322:00 + 1h30"],
    }


def test_lectures_ending_together_share_a_run() -> None:
    courses = (Course("A", "T1", timetable=(WED,)), Course("B", "T1", timetable=(WED,)))
    runs = run_times(courses)
    assert len(runs) == 2
    assert all(len(reasons) == 2 for reasons in runs.values())


def test_the_agent(config: Config, tmp_path: Path) -> None:
    spec = agent(config, Path("config.toml"), Path(".env"), llm=True, python="/venv/bin/python")
    assert spec["Label"] == LABEL
    args = spec["ProgramArguments"]
    assert args[:3] == ["/venv/bin/python", "-m", "course_triage"]
    assert args[-2:] == ["run", "--notify"]
    assert all(Path(a).is_absolute() for a in (args[4], args[6], spec["WorkingDirectory"]))
    # launchd counts weekdays from Sunday = 0
    assert spec["StartCalendarInterval"] == [
        {"Weekday": 1, "Hour": 2, "Minute": 0},
        {"Weekday": 3, "Hour": 17, "Minute": 30},
        {"Weekday": 3, "Hour": 20, "Minute": 0},
        {"Weekday": 0, "Hour": 23, "Minute": 30},
    ]
    assert spec["StandardOutPath"] == str(tmp_path / "data" / "logs" / "run.log")
    no_llm = agent(config, Path("config.toml"), Path(".env"), llm=False)
    assert no_llm["ProgramArguments"][-3:] == ["run", "--notify", "--no-llm"]


def test_install_replaces_then_loads(config: Config, tmp_path: Path) -> None:
    launchctl = FakeLaunchctl()
    spec = agent(config, Path("config.toml"), Path(".env"), llm=False)
    path = install(spec, tmp_path / "agents", launchctl)
    assert path == agent_path(tmp_path / "agents")
    assert plistlib.loads(path.read_bytes()) == spec
    assert [c[0] for c in launchctl.calls] == ["bootout", "bootstrap"]
    assert launchctl.calls[1][-1] == str(path)
    assert (tmp_path / "data" / "logs").is_dir()


def test_install_reports_a_failed_load(config: Config, tmp_path: Path) -> None:
    spec = agent(config, Path("config.toml"), Path(".env"), llm=False)
    with pytest.raises(ScheduleError, match="could not load"):
        install(spec, tmp_path / "agents", FakeLaunchctl(fail="bootstrap"))


def test_uninstall(config: Config, tmp_path: Path) -> None:
    launchctl = FakeLaunchctl()
    spec = agent(config, Path("config.toml"), Path(".env"), llm=False)
    path = install(spec, tmp_path / "agents", launchctl)
    assert uninstall(tmp_path / "agents", launchctl) is True
    assert not path.exists()
    assert launchctl.calls[-1][0] == "bootout"
    assert uninstall(tmp_path / "agents", launchctl) is False


# ------------------------------------------------------------------ the command


def schedule(config: Config, tmp_path: Path, action: str, **kwargs: object) -> int:
    kwargs.setdefault("launchctl", FakeLaunchctl())
    kwargs.setdefault("platform", "darwin")
    return run_schedule(
        config,
        tmp_path / "config.toml",
        tmp_path / ".env",
        action,
        agents_dir=tmp_path / "agents",
        **kwargs,  # type: ignore[arg-type]
    )


def args_of(tmp_path: Path) -> list[str]:
    spec = plistlib.loads(agent_path(tmp_path / "agents").read_bytes())
    arguments: list[str] = spec["ProgramArguments"]
    return arguments


@pytest.mark.parametrize(("answer", "llm"), [("y", True), ("Yes", True), ("", False), ("n", False)])
def test_install_asks_before_letting_runs_spend(
    config: Config, tmp_path: Path, answer: str, llm: bool
) -> None:
    asked: list[str] = []

    def ask(question: str) -> str:
        asked.append(question)
        return answer

    assert schedule(config, tmp_path, "install", ask=ask) == EXIT_OK
    assert asked == [spend_question(config.llm)]
    assert ("--no-llm" not in args_of(tmp_path)) is llm


def test_the_question_gives_the_configured_budget(config: Config, tmp_path: Path) -> None:
    asked: list[str] = []
    richer = replace(config, monthly_budget_usd=60.0)
    assert schedule(richer, tmp_path, "install", ask=lambda q: asked.append(q) or "n") == EXIT_OK
    assert "$60.00 a month" in " ".join(asked[0].split())


def test_the_question_says_where_lectures_go_and_what_it_may_cost() -> None:
    asked = spend_question(parse_llm(None))
    question = " ".join(asked.split())  # wrapped for the terminal
    assert "Anthropic's Claude API (api.anthropic.com), using your key" in question
    assert "$0.50-0.60" in question
    assert "$30.00 a month" in question
    # Checked before each call, so the last call may go past it.
    assert "stops once the local budget of $30.00 a month is reached" in question
    assert "never more than" not in question
    assert asked.endswith("\nAllow scheduled runs to call the API? [y/N] ")  # no is the default
    assert all(len(line) <= 88 for line in asked.splitlines())

    # ADR 0025: the provider and its address; no estimate where none was measured.
    def asked_with(llm: dict[str, object]) -> str:
        return " ".join(spend_question(parse_llm(llm)).split())

    deepseek = asked_with({"provider": "deepseek"})
    assert "to deepseek (api.deepseek.com), using your key" in deepseek
    assert "$0.50" not in deepseek and "Cost: not measured for these models" in deepseek
    assert "ollama, a model on this Mac (localhost:11434)" in asked_with({"provider": "ollama"})
    assert "not measured" in asked_with({"models": {"map": "claude-haiku-5-5"}})


def test_a_flag_answers_without_asking(config: Config, tmp_path: Path) -> None:
    def ask(question: str) -> str:
        raise AssertionError("asked")

    assert schedule(config, tmp_path, "install", llm=True, ask=ask) == EXIT_OK
    assert "--no-llm" not in args_of(tmp_path)


def test_no_terminal_and_no_flag_installs_nothing(
    config: Config, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert schedule(config, tmp_path, "install", ask=None) == EXIT_CONFIG
    assert "--allow-llm or --no-llm" in capsys.readouterr().err
    assert not agent_path(tmp_path / "agents").exists()


@pytest.mark.parametrize("stop", [EOFError, KeyboardInterrupt])
def test_no_answer_to_the_question_installs_nothing(
    config: Config, tmp_path: Path, capsys: pytest.CaptureFixture[str], stop: type[BaseException]
) -> None:
    """Ctrl-D or Ctrl-C at the question: like no terminal and no flag, not a traceback."""

    def ask(question: str) -> str:
        raise stop

    assert schedule(config, tmp_path, "install", ask=ask) == EXIT_CONFIG
    assert "Nothing installed." in capsys.readouterr().out
    assert not agent_path(tmp_path / "agents").exists()


def test_install_needs_a_timetable_and_macos(config: Config, tmp_path: Path) -> None:
    empty = Config(data_dir=tmp_path / "data", courses=(Course("DEMO1000", "T1"),))
    assert schedule(empty, tmp_path, "install", llm=False) == EXIT_CONFIG
    assert schedule(config, tmp_path, "install", llm=False, platform="linux") == EXIT_CONFIG
    assert not agent_path(tmp_path / "agents").exists()


def test_a_failed_load_fails_the_command(config: Config, tmp_path: Path) -> None:
    launchctl = FakeLaunchctl(fail="bootstrap")
    assert schedule(config, tmp_path, "install", llm=False, launchctl=launchctl) == EXIT_FAILED


def test_a_failed_load_leaves_no_agent_behind(
    config: Config, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """launchd loads every agent in LaunchAgents at the next login: one left behind after
    "Install failed" would start running, maybe allowed to spend, without the user knowing."""
    launchctl = FakeLaunchctl(fail="bootstrap")
    assert schedule(config, tmp_path, "install", llm=True, launchctl=launchctl) == EXIT_FAILED
    assert not agent_path(tmp_path / "agents").exists()
    capsys.readouterr()
    assert schedule(config, tmp_path, "show") == EXIT_OK
    assert "Not installed." in capsys.readouterr().out


def test_a_folder_that_cannot_be_written_fails_the_command_and_keeps_the_old_agent(
    config: Config, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The old agent stays loaded until the new one is written; no traceback either way."""
    agents = tmp_path / "agents"
    agents.mkdir()
    agents.chmod(0o500)
    launchctl = FakeLaunchctl()
    try:
        code = schedule(config, tmp_path, "install", llm=False, launchctl=launchctl)
    finally:
        agents.chmod(0o700)
    assert code == EXIT_FAILED
    assert launchctl.calls == []
    assert "Install failed:" in capsys.readouterr().err
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    unwritable_logs = Config(data_dir=locked / "data", courses=config.courses)
    try:
        assert schedule(unwritable_logs, tmp_path, "install", llm=False) == EXIT_FAILED
    finally:
        locked.chmod(0o700)


def test_show(config: Config, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert schedule(config, tmp_path, "show") == EXIT_OK
    out = capsys.readouterr().out
    assert "  Wed 17:30  DEMO1000 Wed 14:00\u201316:00 + 1h30" in out
    assert out.endswith("Not installed.\n")

    schedule(config, tmp_path, "install", llm=False)
    capsys.readouterr()
    schedule(config, tmp_path, "show")
    assert "Installed: sync and render only." in capsys.readouterr().out

    changed = Config(config.data_dir, (Course("DEMO1000", "T1", timetable=(WED,)),))
    schedule(changed, tmp_path, "show")
    assert "The timetable changed since" in capsys.readouterr().out


BROKEN_AGENTS = {
    "not a plist": b"<plist>not closed",
    "not an agent": plistlib.dumps(["a list"]),
    "no command": plistlib.dumps({"Label": LABEL, "StartCalendarInterval": []}),
    "--config without a path": plistlib.dumps(
        {"ProgramArguments": [sys.executable, "--config"], "StartCalendarInterval": []}
    ),
}


def write_broken(tmp_path: Path, plist: bytes) -> Path:
    path = agent_path(tmp_path / "agents")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(plist)
    return path


@pytest.mark.parametrize("plist", BROKEN_AGENTS.values(), ids=BROKEN_AGENTS.keys())
def test_a_broken_agent_is_reported(tmp_path: Path, plist: bytes) -> None:
    write_broken(tmp_path, plist)
    with pytest.raises(ScheduleError, match="is broken"):
        installed(tmp_path / "agents")


def test_show_reports_a_broken_agent(
    config: Config, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_broken(tmp_path, BROKEN_AGENTS["not a plist"])
    assert schedule(config, tmp_path, "show") == EXIT_CONFIG
    assert "run `schedule install` again" in capsys.readouterr().out


def test_install_and_uninstall_replace_a_broken_agent(config: Config, tmp_path: Path) -> None:
    write_broken(tmp_path, BROKEN_AGENTS["not a plist"])
    assert schedule(config, tmp_path, "install", llm=False) == EXIT_OK
    assert "--no-llm" in args_of(tmp_path)
    write_broken(tmp_path, BROKEN_AGENTS["not a plist"])
    assert schedule(config, tmp_path, "uninstall") == EXIT_OK
    assert not agent_path(tmp_path / "agents").exists()


def test_uninstall_command(
    config: Config, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    schedule(config, tmp_path, "install", llm=True)
    assert schedule(config, tmp_path, "uninstall") == EXIT_OK
    assert "Uninstalled." in capsys.readouterr().out
    assert not agent_path(tmp_path / "agents").exists()


def test_the_agent_can_call_the_cli() -> None:
    # ProgramArguments use `python -m course_triage`.
    done = subprocess.run(
        [sys.executable, "-m", "course_triage", "--version"], capture_output=True, text=True
    )
    assert done.returncode == 0
    assert done.stdout.startswith("course-triage ")


class FailFirstBootstrap(FakeLaunchctl):
    """The new agent cannot be loaded; loading the old one again works (or not)."""

    def __init__(self, reload_works: bool) -> None:
        super().__init__()
        self.reload_works = reload_works

    def __call__(self, arguments: list[str]) -> int:
        self.calls.append(arguments)
        if arguments[0] != "bootstrap":
            return 0
        first = sum(1 for call in self.calls if call[0] == "bootstrap") == 1
        return 1 if first or not self.reload_works else 0


def test_a_reinstall_that_cannot_load_puts_the_old_schedule_back(
    config: Config, tmp_path: Path
) -> None:
    agents = tmp_path / "agents"
    old = install(agent(config, Path("c.toml"), Path(".env"), llm=False), agents, FakeLaunchctl())
    before = old.read_bytes()
    launchctl = FailFirstBootstrap(reload_works=True)
    new = agent(config, Path("c.toml"), Path(".env"), llm=True)
    with pytest.raises(ScheduleError, match="previous schedule is still installed"):
        install(new, agents, launchctl)
    assert old.read_bytes() == before
    assert [call[0] for call in launchctl.calls] == ["bootout", "bootstrap", "bootstrap"]
    assert not old.with_suffix(".tmp").exists()


def test_a_reinstall_that_cannot_load_either_says_nothing_is_installed(
    config: Config, tmp_path: Path
) -> None:
    agents = tmp_path / "agents"
    old = install(agent(config, Path("c.toml"), Path(".env"), llm=False), agents, FakeLaunchctl())
    with pytest.raises(ScheduleError, match="nothing is installed"):
        install(
            agent(config, Path("c.toml"), Path(".env"), llm=True),
            agents,
            FailFirstBootstrap(reload_works=False),
        )
    assert not old.exists()  # launchd would load it at the next login


def test_a_new_agent_that_cannot_be_moved_in_keeps_the_old_one_loaded(
    config: Config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agents = tmp_path / "agents"
    old = install(agent(config, Path("c.toml"), Path(".env"), llm=False), agents, FakeLaunchctl())
    before = old.read_bytes()

    def cannot_replace(self: Path, target: Path) -> Path:
        raise OSError(13, "Permission denied")

    monkeypatch.setattr(Path, "replace", cannot_replace)
    launchctl = FakeLaunchctl()
    with pytest.raises(ScheduleError, match="previous schedule is still installed"):
        install(agent(config, Path("c.toml"), Path(".env"), llm=True), agents, launchctl)
    assert old.read_bytes() == before
    assert [call[0] for call in launchctl.calls] == ["bootout", "bootstrap"]
    assert not old.with_suffix(".tmp").exists()


# ------------------------------------------------------------------ small things


def test_an_uninstall_launchctl_refuses_says_the_job_may_still_run(
    config: Config, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    schedule(config, tmp_path, "install", llm=False)
    capsys.readouterr()
    code = schedule(config, tmp_path, "uninstall", launchctl=FakeLaunchctl(fail="bootout"))
    assert code == EXIT_FAILED
    assert not agent_path(tmp_path / "agents").exists()
    captured = capsys.readouterr()
    assert "Uninstalled." not in captured.out
    assert "may still be loaded until you log out" in captured.err


def test_uninstall_with_nothing_installed_ignores_launchctl(
    config: Config, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # bootout fails when nothing is loaded: that is not worth a word.
    code = schedule(config, tmp_path, "uninstall", launchctl=FakeLaunchctl(fail="bootout"))
    assert code == EXIT_OK
    assert capsys.readouterr().out == "Nothing was installed.\n"


def test_the_agent_file_is_not_writable_by_others(
    config: Config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = os.umask(0o002)  # a group-writable default must not reach the agent
    try:
        schedule(config, tmp_path, "install", llm=False)
    finally:
        os.umask(old)
    assert agent_path(tmp_path / "agents").stat().st_mode & 0o777 == 0o644


def test_show_says_when_the_agent_uses_another_config(
    config: Config, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    schedule(config, tmp_path, "install", llm=False)
    capsys.readouterr()
    schedule(config, tmp_path, "show")
    assert "another config" not in capsys.readouterr().out
    run_schedule(
        config, tmp_path / "new.toml", tmp_path / ".env", "show", agents_dir=tmp_path / "agents"
    )
    out = capsys.readouterr().out
    assert "Installed: sync and render only." in out
    assert "another config, .env or Python" in out
    assert "run `schedule install` again" in out


def test_show_names_the_courses_without_a_timetable(
    config: Config, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    two = replace(config, courses=(*config.courses, Course("NOTIME", "T1")))
    schedule(two, tmp_path, "show")
    out = capsys.readouterr().out
    assert "NOTIME has no [[courses.timetable]]: its lectures are done in the runs above" in out


class NotLoaded(FakeLaunchctl):
    """The agent file is there, but launchd has not loaded it (turned off in System Settings,
    or booted out by hand): bootout fails, and so does asking for the job."""

    def __call__(self, arguments: list[str]) -> int:
        self.calls.append(arguments)
        return 0 if arguments[0] == "bootstrap" else 3


def test_uninstall_of_an_agent_launchd_had_not_loaded_is_not_a_failure(
    config: Config, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    schedule(config, tmp_path, "install", llm=False)
    capsys.readouterr()
    assert schedule(config, tmp_path, "uninstall", launchctl=NotLoaded()) == EXIT_OK
    assert capsys.readouterr().out == "Uninstalled.\n"
    assert not agent_path(tmp_path / "agents").exists()
