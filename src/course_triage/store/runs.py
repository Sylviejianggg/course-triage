"""Run records: one row per CLI invocation that does work."""

import sqlite3

from course_triage.models import RunStatus
from course_triage.store.db import utc_now


def start_run(conn: sqlite3.Connection, command: str) -> int:
    row = conn.execute(
        "INSERT INTO run (command, started_at, status) VALUES (?, ?, ?) RETURNING id",
        (command, utc_now(), RunStatus.RUNNING),
    ).fetchone()
    run_id: int = row["id"]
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
