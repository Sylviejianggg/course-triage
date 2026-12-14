"""Run every step after each lecture, from the timetable (ADR 0013): one launchd agent.

launchd rather than cron: a run missed while the Mac sleeps happens when it wakes (ADR 0002).
Times are this Mac's local time, as launchd reads them. Each lecture gets two runs: 90 minutes
after it ends, when the recording is usually out, and again after 4 hours in case it was late.
Runs are idempotent, so the second costs nothing when the first did the work.
"""

import os
import plistlib
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any
from xml.parsers.expat import ExpatError

from course_triage.config import DAYS, Config, Course

LABEL = "local.course-triage.run"
LAUNCH_AGENTS = Path.home() / "Library" / "LaunchAgents"
RUN_AFTER_MIN = (90, 240)
LOG_LIMIT_BYTES = 1_000_000
DAY = 24 * 60
WEEK = 7 * DAY

Launchctl = Callable[[list[str]], int]  # arguments → exit code


class ScheduleError(Exception):
    pass


def run_times(courses: Sequence[Course]) -> dict[int, list[str]]:
    """Minute of the week (0 = Monday 00:00) → why it runs, for every scheduled run."""
    runs: dict[int, list[str]] = {}
    for course in courses:
        for lecture in course.timetable:
            for after in RUN_AFTER_MIN:
                at = (lecture.day * DAY + lecture.end + after) % WEEK
                reason = f"{course.code} {lecture} + {after // 60}h{after % 60:02}"
                runs.setdefault(at, []).append(reason)
    return dict(sorted(runs.items()))


def week_clock(at: int) -> str:
    return f"{DAYS[at // DAY]} {at % DAY // 60:02}:{at % 60:02}"


def agent_path(agents_dir: Path) -> Path:
    return agents_dir / f"{LABEL}.plist"


def run_log(config: Config) -> Path:
    """Where launchd writes the scheduled runs' output."""
    return (config.data_dir / "logs" / "run.log").resolve()


def rotate_log(path: Path, limit: int = LOG_LIMIT_BYTES) -> None:
    """launchd only appends: past ``limit``, the log becomes ``run.log.1`` (replacing the one
    before) and launchd starts a new one at the next run. The run going on still writes to the
    old file, which launchd opened before starting it."""
    try:
        if path.stat().st_size > limit:
            path.replace(path.with_name(path.name + ".1"))
    except FileNotFoundError:
        return
    except OSError as exc:  # a log is not worth failing a run for
        print(f"Could not rotate {path}: {exc}", file=sys.stderr)


def agent(
    config: Config, config_path: Path, env_path: Path, *, llm: bool, python: str = sys.executable
) -> dict[str, Any]:
    """The launchd agent: ``course-triage run --notify`` at every run time."""
    arguments = [python, "-m", "course_triage", "--config", str(config_path.resolve())]
    arguments += ["--env", str(env_path.resolve()), "run", "--notify"]
    if not llm:
        arguments.append("--no-llm")
    log = str(run_log(config))
    return {
        "Label": LABEL,
        "ProgramArguments": arguments,
        "WorkingDirectory": str(config_path.resolve().parent),
        "StartCalendarInterval": [
            # launchd counts weekdays from Sunday = 0
            {"Weekday": (at // DAY + 1) % 7, "Hour": at % DAY // 60, "Minute": at % 60}
            for at in run_times(config.courses)
        ],
        "StandardOutPath": log,
        "StandardErrorPath": log,
    }


def installed(agents_dir: Path) -> dict[str, Any] | None:
    """The installed agent, or None. ScheduleError if launchd could not run it as written:
    a broken file is reported (install replaces it without reading it)."""
    path = agent_path(agents_dir)
    if not path.is_file():
        return None
    try:
        with path.open("rb") as f:
            loaded = plistlib.load(f)
    except (OSError, ValueError, ExpatError) as exc:  # a binary plist's errors are ValueErrors
        raise ScheduleError(f"{path} is broken ({exc})") from exc
    problem = _problem(loaded)
    if problem:
        raise ScheduleError(f"{path} is broken ({problem})")
    agent: dict[str, Any] = loaded
    return agent


def _problem(loaded: object) -> str | None:
    if not isinstance(loaded, dict):
        return "not an agent"
    arguments = loaded.get("ProgramArguments")
    if not isinstance(arguments, list) or not arguments:
        return "no command"
    if not all(isinstance(a, str) for a in arguments):
        return "a command that is not text"
    if not isinstance(loaded.get("StartCalendarInterval"), list):
        return "no run times"
    for option in ("--config", "--env"):
        if option in arguments and arguments.index(option) == len(arguments) - 1:
            return f"{option} without a path"
    return None


def run_launchctl(arguments: list[str]) -> int:
    return subprocess.run(["launchctl", *arguments], capture_output=True, check=False).returncode


def _domain() -> str:
    return f"gui/{os.getuid()}"


def install(spec: dict[str, Any], agents_dir: Path, launchctl: Launchctl = run_launchctl) -> Path:
    """Write the agent and load it, replacing any earlier one."""
    if not spec["StartCalendarInterval"]:
        raise ScheduleError("no lecture times: add [[courses.timetable]] to the config")
    # Every file first: if one cannot be written, the old agent is still loaded.
    Path(spec["StandardOutPath"]).parent.mkdir(parents=True, exist_ok=True)
    path = agent_path(agents_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(plistlib.dumps(spec))
    os.chmod(tmp, 0o644)  # whatever the umask: only its owner may change what launchd runs
    old = path.read_bytes() if path.is_file() else None
    launchctl(["bootout", f"{_domain()}/{LABEL}"])  # fails harmlessly when none is loaded
    try:
        tmp.replace(path)
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        raise ScheduleError(_put_back(path, old, launchctl, f"cannot write {path}: {exc}")) from exc
    if launchctl(["bootstrap", _domain(), str(path)]) != 0:
        raise ScheduleError(_put_back(path, old, launchctl, f"launchctl could not load {path}"))
    return path


def _put_back(path: Path, old: bytes | None, launchctl: Launchctl, failure: str) -> str:
    """After a failed install: load the previous agent again, and say what is installed now.
    No file is left that does not load: launchd would load it at the next login, despite
    "Install failed"."""
    if old is not None:
        try:
            path.write_bytes(old)
            if launchctl(["bootstrap", _domain(), str(path)]) == 0:
                return f"{failure}; the previous schedule is still installed"
        except OSError:
            pass
    path.unlink(missing_ok=True)
    if old is None:
        return failure
    return f"{failure}; the previous schedule could not be loaded again: nothing is installed"


def uninstall(agents_dir: Path, launchctl: Launchctl = run_launchctl) -> bool:
    """Unload and delete the agent; False if there was none. ScheduleError if launchctl could
    not unload it: the file is gone, but the job may run until the next login."""
    path = agent_path(agents_dir)
    code = launchctl(["bootout", f"{_domain()}/{LABEL}"])
    if not path.is_file():
        return False  # bootout fails when nothing is loaded: nothing to say
    path.unlink()
    # bootout also fails when launchd never loaded the file (turned off in System Settings):
    # ask whether the job is there rather than read meaning into bootout's exit codes.
    if code != 0 and launchctl(["print", f"{_domain()}/{LABEL}"]) == 0:
        raise ScheduleError(
            f"deleted {path}, but `launchctl bootout` exited {code}: the job may still be"
            " loaded until you log out"
        )
    return True
