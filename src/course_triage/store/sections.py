"""§ sections of a transcript."""

import sqlite3
from collections.abc import Sequence

from course_triage.models import DEFAULT_LANGUAGE, Section
from course_triage.store.failures import clear_failure


def add_sections(
    conn: sqlite3.Connection, transcript_id: int, sections: Sequence[Section], language: str
) -> None:
    """Store a transcript's sections and the language they were written in (ADR 0023).

    Must run inside ``transaction()``: all or none. The sections must be numbered 1..N in order
    and cover the transcript without overlap.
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
    conn.execute(
        "INSERT INTO output_language (transcript_id, language) VALUES (?, ?)",
        (transcript_id, language),
    )
    clear_failure(conn, transcript_id, "segment")


def output_language_of(conn: sqlite3.Connection, transcript_id: int) -> str:
    """The language a transcript's output is written in: the one it was segmented in.

    A transcript not segmented yet has none recorded; it gets the default, which only matters
    to callers that go on to find it has no sections.
    """
    row = conn.execute(
        "SELECT language FROM output_language WHERE transcript_id = ?", (transcript_id,)
    ).fetchone()
    return DEFAULT_LANGUAGE if row is None else str(row["language"])


def unsegmented_transcripts(conn: sqlite3.Connection, course_id: int) -> list[tuple[int, int, int]]:
    """(transcript id, week, seq) of each lecture whose newest transcript has no sections yet."""
    rows = conn.execute(
        """
        SELECT t.id AS transcript_id, l.week, l.seq
        FROM lecture AS l
        JOIN transcript AS t ON t.id = (
            SELECT id FROM transcript
            WHERE lecture_id = l.id
            ORDER BY imported_at DESC, id DESC
            LIMIT 1
        )
        WHERE l.course_id = ?
          AND NOT EXISTS (SELECT 1 FROM section AS s WHERE s.transcript_id = t.id)
        ORDER BY l.week, l.seq
        """,
        (course_id,),
    ).fetchall()
    return [(row["transcript_id"], row["week"], row["seq"]) for row in rows]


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
