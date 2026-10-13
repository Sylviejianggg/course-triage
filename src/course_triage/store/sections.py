"""§ sections of a transcript."""

import sqlite3
from collections.abc import Sequence

from course_triage.models import Section


def add_sections(conn: sqlite3.Connection, transcript_id: int, sections: Sequence[Section]) -> None:
    """Store a transcript's sections. Must run inside ``transaction()``: all or none.

    The sections must be numbered 1..N in order and cover the transcript without overlap.
    """
    if not conn.in_transaction:
        raise RuntimeError("add_sections() must be called inside transaction()")
    if not sections:
        raise ValueError("a transcript needs at least one section")
    for i, s in enumerate(sections, start=1):
        if s.n != i:
            raise ValueError(f"sections must be numbered 1..N in order, got §{s.n} at {i}")
        if i > 1 and s.start_ms < sections[i - 2].end_ms:
            raise ValueError(f"§{s.n} starts before §{s.n - 1} ends")
    conn.executemany(
        """
        INSERT INTO section (transcript_id, n, start_ms, end_ms, kind, title)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        [(transcript_id, s.n, s.start_ms, s.end_ms, s.kind, s.title) for s in sections],
    )


def sections_of(conn: sqlite3.Connection, transcript_id: int) -> list[Section]:
    rows = conn.execute(
        """
        SELECT n, start_ms, end_ms, kind, title
        FROM section
        WHERE transcript_id = ?
        ORDER BY n
        """,
        (transcript_id,),
    ).fetchall()
    return [Section(**dict(row)) for row in rows]
