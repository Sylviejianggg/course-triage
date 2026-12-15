"""Transcripts and their caption segments."""

import sqlite3
from collections.abc import Sequence
from itertools import pairwise

from course_triage.models import Segment, Transcript
from course_triage.store.db import utc_now


def add_transcript(
    conn: sqlite3.Connection,
    lecture_id: int,
    source: str,
    fmt: str,
    content_hash: str,
    segments: Sequence[Segment],
) -> int | None:
    """Store a transcript and its segments. Return its id, or None if already imported.

    Must run inside ``transaction()``: the transcript row and its segments are written
    together or not at all.
    """
    if not conn.in_transaction:
        raise RuntimeError("add_transcript() must be called inside transaction()")
    if not segments:
        raise ValueError("a transcript needs at least one segment")

    row = conn.execute(
        """
        INSERT INTO transcript (lecture_id, source, format, content_hash, imported_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT (content_hash) DO NOTHING
        RETURNING id
        """,
        (lecture_id, source, fmt, content_hash, utc_now()),
    ).fetchone()
    if row is None:
        return None

    transcript_id: int = row["id"]
    conn.executemany(
        """
        INSERT INTO segment (transcript_id, idx, start_ms, end_ms, text, confidence)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        [
            (transcript_id, idx, s.start_ms, s.end_ms, s.text, s.confidence)
            for idx, s in enumerate(segments)
        ],
    )
    return transcript_id


def latest_transcript(conn: sqlite3.Connection, lecture_id: int) -> Transcript | None:
    row = conn.execute(
        """
        SELECT id, lecture_id, source, format, content_hash, imported_at
        FROM transcript
        WHERE lecture_id = ?
        ORDER BY imported_at DESC, id DESC
        LIMIT 1
        """,
        (lecture_id,),
    ).fetchone()
    return None if row is None else Transcript(**dict(row))


def segments_of(conn: sqlite3.Connection, transcript_id: int) -> list[Segment]:
    """The transcript's caption cues, each ending no later than the next one starts.

    Rolling captions end a second or so after the next cue begins; read as stored, sections
    built from them would overlap in time. So a cue that runs past the next one's start is
    read as ending there: only the time changes, never the words, and the stored times stay as
    the platform gave them. Cues that start before the previous one are left as they are:
    segmenting reports them.
    """
    rows = conn.execute(
        """
        SELECT start_ms, end_ms, text, confidence
        FROM segment
        WHERE transcript_id = ?
        ORDER BY idx
        """,
        (transcript_id,),
    ).fetchall()
    stored = [Segment(**dict(row)) for row in rows]
    return [
        Segment(cur.start_ms, nxt.start_ms, cur.text, cur.confidence)
        if cur.start_ms < nxt.start_ms < cur.end_ms
        else cur
        for cur, nxt in pairwise(stored)
    ] + stored[-1:]
