"""Run records: one row per CLI invocation that does work."""

import signal
import sqlite3
from contextlib import closing
from pathlib import Path

from course_triage.models import RunStatus
from course_triage.store.db import StoreError, connect, utc_now

# The runs this process has started and not finished, as (database file, id): what
# ``finish_left_open`` finishes when a signal stops the process where no step can.
_left_open: set[tuple[str, int]] = set()


def start_run(conn: sqlite3.Connection, command: str) -> int:
    file = _database_file(conn)
    # SIGTERM waits until the run is on the list: a stop between the insert and the add would
    # leave it running for good (``cli.stopped_by_sigterm``).
    mask = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
    try:
        row = conn.execute(
            "INSERT INTO run (command, started_at, status) VALUES (?, ?, ?) RETURNING id",
            (command, utc_now(), RunStatus.RUNNING),
        ).fetchone()
        run_id: int = row["id"]
        _left_open.add((file, run_id))
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)
    return run_id


def finish_run(
    conn: sqlite3.Connection, run_id: int, status: RunStatus, error: str | None = None
) -> None:
    if status is RunStatus.RUNNING:
        raise ValueError("finish_run() needs a final status")
    updated = conn.execute(
        """
        UPDATE run SET status = ?, finished_at = ?, error = ?
        WHERE id = ? AND status = 'running'
        """,
        (status, utc_now(), error, run_id),
    ).rowcount
    if updated != 1:
        raise RuntimeError(f"run {run_id} does not exist or is already finished")
    if not conn.in_transaction:  # else closing conn, as a stopped step does, undoes it
        _left_open.discard((_database_file(conn), run_id))


def finish_left_open(error: str) -> int:
    """Finish as failed every run this process started and has not finished; how many.

    For a process being stopped: a step records itself as failed when stopped, but not if
    the stop comes just after ``start_run``, before the code that would. A database that
    cannot be written to does not keep the others from being: its error is raised after.
    """
    finished = 0
    problems: list[str] = []
    for file, run_id in sorted(_left_open):
        if not file:  # an in-memory database, gone with its connection
            continue
        try:
            with closing(connect(Path(file))) as conn:
                finished += conn.execute(
                    """
                    UPDATE run SET status = ?, finished_at = ?, error = ?
                    WHERE id = ? AND status = 'running'
                    """,
                    (RunStatus.FAILED, utc_now(), error, run_id),
                ).rowcount
        except (sqlite3.Error, StoreError) as exc:
            problems.append(f"run {run_id} in {file}: {exc}")
    _left_open.clear()
    if problems:
        raise StoreError("; ".join(problems))
    return finished


def _database_file(conn: sqlite3.Connection) -> str:
    """The file of ``conn``'s main database ('' in memory)."""
    file: str = conn.execute("PRAGMA database_list").fetchone()[2]
    return file
