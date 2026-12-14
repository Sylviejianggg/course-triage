"""``course-triage doctor``: check the setup before a run fails on it.

Every check is local and read-only: no network, no LLM, nothing written. The database is
opened read-only, so a pending migration is reported, not applied. Secrets are only checked
for having a value; they are never printed.

Each check says ok, warn (works, but probably not as you meant) or fail (a run will fail).
"""

import os
import sqlite3
import sys
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from course_triage.config import DEFAULT_ENV, Config, ConfigError, load_config, load_env
from course_triage.pipelines.clean import load_rules
from course_triage.schedule import ScheduleError, agent, installed
from course_triage.sources.materials import scan_materials
from course_triage.sources.transcripts.folder_import import FolderImport
from course_triage.store.db import (
    connect_readonly,
    damaged,
    damaged_text,
    interrupted_write,
    latest_version,
    peek_schema_version,
    version_text,
)
from course_triage.store.status import failed_since

DEMO_CODE = "DEMO1000"  # the fake course in config.example.toml


class Status(StrEnum):
    OK = "ok"
    WARN = "warn"
    FAIL = "FAIL"


@dataclass(frozen=True)
class Check:
    status: Status
    text: str


def ok(text: str) -> Check:
    return Check(Status.OK, text)


def warn(text: str) -> Check:
    return Check(Status.WARN, text)


def fail(text: str) -> Check:
    return Check(Status.FAIL, text)


def unknown_inbox_folders(config: Config) -> list[str]:
    """Inbox folders no configured course reads: a typo would leave their lectures unread.

    casefold: on macOS, comp1234/ is the folder that COMP1234 reads.
    """
    codes = {course.code.casefold() for course in config.courses}
    return [
        path.name
        for path in sorted(config.inbox_dir.iterdir())
        if path.is_dir() and not path.name.startswith(".") and path.name.casefold() not in codes
    ]


def check_courses(config: Config, config_path: Path) -> list[Check]:
    if not config.courses:
        return [fail(f"{config_path.name}: no [[courses]]")]
    codes = ", ".join(course.code for course in config.courses)
    checks = [ok(f"{config_path.name}: {len(config.courses)} course(s): {codes}")]
    if any(course.code == DEMO_CODE for course in config.courses):
        checks.append(warn(f"{DEMO_CODE} is the example course: replace it with your own courses"))
    checks.append(ok(f"output language: {config.language}; links: {config.links}"))
    return checks


def check_secrets(config: Config, env_path: Path, env: Mapping[str, str]) -> list[Check]:
    checks = [] if env_path.is_file() else [warn(f"no {env_path}: copy .env.example to it")]
    key = config.llm.key_env  # the provider's key variable; None for a model on this machine
    if key is None:
        checks.append(ok(f"{config.llm.provider} needs no key"))
    elif env.get(key):
        checks.append(ok(f"{key} has a value"))
    else:
        checks.append(
            warn(
                f"{key} is empty: segment, map and notes will fail; render works."
                f" Put the key in {env_path}"
            )
        )
    ed_courses = [course.code for course in config.courses if course.ed is not None]
    if ed_courses and not env.get("ED_API_TOKEN"):
        checks.append(
            fail(
                f"ED_API_TOKEN is empty, but {', '.join(ed_courses)} use(s) Ed:"
                f" put an Ed API token in {env_path}, or delete the course's"
                " [courses.ed] block from the config if you don't use Ed"
            )
        )
    elif ed_courses:
        checks.append(ok("ED_API_TOKEN has a value"))
    return checks


def _nearest_existing(path: Path) -> Path:
    """``path`` or its nearest parent that exists: what render's mkdir starts from.

    A dangling link counts as existing: mkdir cannot replace it either.
    """
    for folder in (path, *path.parents):
        if folder.exists(follow_symlinks=False):
            return folder
    return Path(path.anchor)


def check_inbox(config: Config) -> list[Check]:
    """A folder sync cannot list fails the sync (macOS can refuse ~/Downloads, for one)."""
    inbox = config.inbox_dir
    if not inbox.is_dir():
        return [warn(f"no inbox at {inbox}: exported lectures go in <COURSE>/ there")]
    try:
        unknown = unknown_inbox_folders(config)
    except OSError as exc:
        return [fail(f"inbox {inbox}: cannot read it ({exc.strerror})")]
    checks = [ok(f"inbox: {inbox}")]
    for name in unknown:
        checks.append(
            warn(
                f"inbox {name}/: no course with this code in the config:"
                " rename the folder to a course code, or add the course to [[courses]]"
            )
        )
    source = FolderImport(config)
    for course in config.courses:
        if not (inbox / course.code).is_dir():
            checks.append(warn(f"{course.code}: no lectures in the inbox yet"))
            continue
        try:
            result = source.fetch(course)
            materials = scan_materials(inbox / course.code, read=False)  # names sync passes over
        except OSError as exc:
            checks.append(fail(f"{course.code}: cannot read its inbox folder ({exc.strerror})"))
            continue
        checks.append(ok(f"{course.code}: {len(result.transcripts)} lecture(s) in the inbox"))
        checks.extend(warn(message) for message in result.skipped + materials.skipped)
    return checks


def check_folders(config: Config) -> list[Check]:
    checks = check_inbox(config)

    output = config.output_dir
    nearest = _nearest_existing(output)
    if not nearest.is_dir():
        checks.append(fail(f"output_dir {output}: {nearest} is a file, not a folder"))
    elif not os.access(nearest, os.W_OK | os.X_OK):
        checks.append(fail(f"output_dir {output}: cannot write there"))
    elif nearest == output:
        checks.append(ok(f"output_dir: {output}"))
    else:
        checks.append(ok(f"output_dir: {output} (created on the first render)"))

    try:
        rules = load_rules(config.asr_rules_path)
    except ValueError as exc:
        checks.append(fail(f"ASR corrections: {exc}"))
    else:
        if rules:
            checks.append(ok(f"ASR corrections: {len(rules)} rule(s)"))
    return checks


def check_database(config: Config) -> list[Check]:
    path, latest = config.db_path, latest_version()
    if not path.is_file():
        return [ok(f"database: none yet at {path}; the first run creates it")]
    try:
        version = peek_schema_version(path)
    except sqlite3.Error as exc:
        if interrupted_write(exc):
            return [
                warn(
                    "database: a run stopped in the middle of a write; the next run, or "
                    "`course-triage render`, undoes it (no need to restore a backup)"
                )
            ]
        if damaged(exc):
            return [fail(damaged_text(path, exc))]
        return [fail(f"database {path}: cannot read it ({exc})")]
    problem = version_text(path, version, latest)
    if version > latest:
        return [fail(str(problem))]
    if version < latest:  # the next run upgrades it too
        return [warn(str(problem))]
    checks = [ok(f"database: schema v{version}, up to date")]
    conn = connect_readonly(path)
    try:
        failed = failed_since(conn)
    except sqlite3.Error:
        failed = []  # the version could be read: what else is wrong, status says
    finally:
        conn.close()
    if failed:
        checks.append(
            warn(
                f"{', '.join(failed)} failed in {'its' if len(failed) == 1 else 'their'}"
                " last run: see `course-triage status`"
            )
        )
    return checks


def check_schedule(
    config: Config,
    config_path: Path,
    env_path: Path,
    agents_dir: Path,
    platform: str,
) -> list[Check]:
    if platform != "darwin":
        return [ok("schedule: needs macOS (launchd); not checked")]
    try:
        current = installed(agents_dir)
    except ScheduleError as exc:
        return [fail(f"schedule: {exc}: run `schedule install` again")]
    if current is None:
        return [ok("schedule: not installed")]
    arguments: list[str] = current["ProgramArguments"]
    llm = "--no-llm" not in arguments
    checks = [ok("schedule: installed, " + ("every step" if llm else "sync and render only"))]
    if not Path(arguments[0]).is_file():
        checks.append(fail(f"schedule runs {arguments[0]}, which no longer exists: reinstall"))
    if "--config" in arguments:
        scheduled = Path(arguments[arguments.index("--config") + 1])
        if scheduled != config_path.resolve():
            checks.append(warn(f"schedule reads another config: {scheduled}"))
    expected = agent(config, config_path, env_path, llm=llm)["StartCalendarInterval"]
    if current["StartCalendarInterval"] != expected:
        checks.append(warn("the timetable changed since: run `schedule install` again"))
    checks += check_scheduled_secrets(config, current, arguments, env_path, llm=llm)
    return checks


def check_scheduled_secrets(
    config: Config, current: dict[str, Any], arguments: list[str], env_path: Path, *, llm: bool
) -> list[Check]:
    """The secrets a scheduled run gets: its own --env file, and none of your shell's variables
    (launchd does not pass them on)."""
    env_file = Path(
        arguments[arguments.index("--env") + 1] if "--env" in arguments else DEFAULT_ENV
    )
    if not env_file.is_absolute():
        env_file = Path(current.get("WorkingDirectory", "/")) / env_file
    checks: list[Check] = []
    if env_file != env_path.resolve():
        checks.append(warn(f"schedule reads another .env: {env_file}"))
    key = config.llm.key_env
    scheduled = load_env(env_file, extra=[key] if key else [], environ={})
    ed = any(course.ed is not None for course in config.courses)
    for name, needed in ((key, llm), ("ED_API_TOKEN", ed)):
        if name is not None and needed and not scheduled.get(name):
            text = f"{name} is empty in {env_file}, which scheduled runs read"
            if os.environ.get(name):
                text += "; your shell has it, but launchd does not see it"
            checks.append(fail(text))
    return checks


def doctor(
    config_path: Path,
    env_path: Path,
    *,
    agents_dir: Path,
    platform: str = sys.platform,
    out: Callable[[str], None] = print,
) -> bool:
    """Print every check, grouped; return False if any failed."""
    groups: list[tuple[str, Iterable[Check]]]
    try:
        config = load_config(config_path)
    except (ConfigError, ValueError) as exc:  # tomllib's errors are ValueErrors
        groups = [("Config", [fail(str(exc))])]
    else:
        env = load_env(env_path, extra=[config.llm.key_env] if config.llm.key_env else [])
        groups = [
            ("Config", check_courses(config, config_path)),
            ("Secrets", check_secrets(config, env_path, env)),
            ("Folders", check_folders(config)),
            ("Database", check_database(config)),
            ("Schedule", check_schedule(config, config_path, env_path, agents_dir, platform)),
        ]
    counts = dict.fromkeys(Status, 0)
    for title, checks in groups:
        out(title)
        for check in checks:
            counts[check.status] += 1
            out(f"  {check.status.value:<4}  {check.text}")
    out(f"{counts[Status.FAIL]} failed, {counts[Status.WARN]} warning(s).")
    return counts[Status.FAIL] == 0
