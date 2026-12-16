"""Why each lecture's step last failed (ADR 0029 decision 2).

Shown by ``status`` and nothing else: whether a request is sent again is the ``.failed``
marker's call, beside the cassette (ADR 0025 decision 3). Only the program's own messages
are stored, never a model reply or transcript text.
"""

import sqlite3

from course_triage.store.db import utc_now

STEPS = ("segment", "map", "notes")  # in the order they run


def record_failure(
    conn: sqlite3.Connection, transcript_id: int, step: str, run_id: int, error: str
) -> None:
    """Keep ``error`` as the latest failure of ``step`` on this transcript. Must run inside
    ``transaction()``."""
    if not conn.in_transaction:
        raise RuntimeError("record_failure() must be called inside transaction()")
    conn.execute(
        """
        INSERT INTO lecture_failure (transcript_id, step, run_id, error, failed_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT (transcript_id, step) DO UPDATE
            SET run_id = excluded.run_id, error = excluded.error, failed_at = excluded.failed_at
        """,
        (transcript_id, step, run_id, error, utc_now()),
    )


def clear_failure(conn: sqlite3.Connection, transcript_id: int, step: str) -> None:
    """The step succeeded: called by the write that stores its result, in its transaction."""
    if not conn.in_transaction:
        raise RuntimeError("clear_failure() must be called inside transaction()")
    conn.execute(
        "DELETE FROM lecture_failure WHERE transcript_id = ? AND step = ?", (transcript_id, step)
    )
