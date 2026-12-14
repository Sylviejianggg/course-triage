"""``course-triage status``: how far each lecture got, the latest runs, and this month's spend.

Scheduled runs and the generation ``add`` offers run unattended; this shows what they did
without reading the log. Read-only, like ``doctor``: the database is opened as it is, so one
from an older version is reported instead of upgraded. Counts and states only.
"""

import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime

from course_triage.config import Config
from course_triage.store.db import (
    connect_readonly,
    damaged,
    damaged_text,
    interrupted_write,
    latest_version,
    schema_version,
    version_text,
)
from course_triage.store.llm_calls import live_spend
from course_triage.store.status import (
    LectureProgress,
    RunRecord,
    course_id_of,
    courses_in_store,
    latest_failure,
    lecture_progress,
    recent_runs,
)

RUNS_SHOWN = 5
ERROR_WIDTH = 70
HEADER = ("lecture", "§", "map", "notes", "lang", "corrected", "examined", "to check")


def local_time(utc: str) -> str:
    moment = datetime.strptime(utc, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    return moment.astimezone().strftime("%Y-%m-%d %H:%M")


def lecture_cells(p: LectureProgress) -> tuple[str, ...]:
    name = f"w{p.week}l{p.seq}"
    if not p.sections:
        return (name, *["-"] * (len(HEADER) - 1))
    return (
        name,
        str(p.sections),
        "yes" if p.mapped else "-",
        "yes" if p.noted else "-",
        p.language or "-",
        str(p.corrected),
        str(p.examined),
        str(p.unchecked),
    )


def table(rows: list[tuple[str, ...]]) -> list[str]:
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    return [
        "  ".join(cell.ljust(w) for cell, w in zip(row, widths, strict=True)).rstrip()
        for row in rows
    ]


def short_error(error: str) -> str:
    """One line of at most ERROR_WIDTH. A list of failed lectures says how many it leaves out."""
    error = " ".join(error.split())
    if len(error) <= ERROR_WIDTH:
        return error
    head, colon, rest = error.partition(": ")
    prefix = f"{head}: " if colon and ", " not in head else ""
    items = (rest if prefix else error).split(", ")
    shown: list[str] = []
    for item in items:
        more = f", …(+{len(items) - len(shown) - 1} more)"
        if len(prefix + ", ".join([*shown, item]) + more) > ERROR_WIDTH:
            break
        shown.append(item)
    if len(items) > 1 and shown:
        return f"{prefix}{', '.join(shown)}, …(+{len(items) - len(shown)} more)"
    return error[: ERROR_WIDTH - 1] + "…"


def run_line(run: RunRecord) -> str:
    line = f"{local_time(run.started_at)}  {run.command:<8} {run.status}"
    if run.error:
        # A step's error starts with what its status already says: "failed: COMP1234 w1l1".
        error = run.error.removeprefix(f"{run.status}: ")
        line += ": " + short_error(error)
    return line


def waiting(lectures: list[LectureProgress]) -> dict[str, int]:
    """Lectures waiting for each LLM step, in the order the steps run."""
    counts = {
        "segment": sum(not p.sections for p in lectures),
        "map": sum(bool(p.sections) and not p.mapped for p in lectures),
        "notes": sum(p.mapped and not p.noted for p in lectures),
    }
    return {step: n for step, n in counts.items() if n}


def show_status(
    conn: sqlite3.Connection,
    config: Config,
    out: Callable[[str], None],
    now: datetime,
) -> bool:
    """Print it all; return True if any lecture waits for an LLM step."""
    any_waiting = False
    for course in config.courses:
        course_id = course_id_of(conn, course.code, course.term)
        lectures = [] if course_id is None else lecture_progress(conn, course_id)
        if not lectures:
            out(f"{course.code} {course.term}: no lectures imported yet")
            continue
        out(f"{course.code} {course.term}: {len(lectures)} lecture(s)")
        for line in table([HEADER, *map(lecture_cells, lectures)]):
            out(f"  {line}")
        steps = waiting(lectures)
        if steps:
            any_waiting = True
            out("  waiting: " + ", ".join(f"{n} to {step}" for step, n in steps.items()))
    configured = {(c.code, c.term) for c in config.courses}
    for code, term in courses_in_store(conn):
        if (code, term) not in configured:
            out(f"The database also has {code} {term}, not in the config.")
    runs = recent_runs(conn, RUNS_SHOWN)
    out("")
    out("Latest runs (local time):" if runs else "No runs yet.")
    for run in runs:
        out(f"  {run_line(run)}")
    failure = latest_failure(conn)
    if failure is not None and failure not in runs:  # older than the runs shown
        out(f"Latest failure: {run_line(failure)}")
    spent = live_spend(conn, now.astimezone(UTC).strftime("%Y-%m"))
    out(f"API spend this month: ${spent:.2f} of the ${config.monthly_budget_usd:.2f} budget.")
    return any_waiting


def status(
    config: Config, *, out: Callable[[str], None] = print, now: datetime | None = None
) -> bool:
    """Return False if the database cannot be shown as it is."""
    path = config.db_path
    if not path.is_file():
        out(f"No database yet at {path}: `course-triage sync` imports the first lectures.")
        return True
    conn = connect_readonly(path)
    try:
        if problem := version_text(path, schema_version(conn), latest_version()):
            out(problem + ".")
            return False
        if show_status(conn, config, out, now or datetime.now(UTC)):
            out("`course-triage run` generates what is waiting (calls the API).")
    except sqlite3.Error as exc:
        if interrupted_write(exc):
            out(
                "A run stopped in the middle of a write to the database. The next run, or "
                "`course-triage render` (no API calls), undoes it; then status works again."
            )
        elif damaged(exc):
            out(damaged_text(path, exc) + ".")
        else:
            out(f"Cannot read the database {path}: {exc}")
        return False
    finally:
        conn.close()
    return True
