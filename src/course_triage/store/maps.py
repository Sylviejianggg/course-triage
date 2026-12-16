"""Lecture maps: one row per §, and 📌 key points."""

import json
import sqlite3
from collections.abc import Sequence

from course_triage.models import KeyPoint, MapRow
from course_triage.store.db import utc_now
from course_triage.store.failures import clear_failure


def add_map(
    conn: sqlite3.Connection,
    transcript_id: int,
    model: str,
    rows: Sequence[MapRow],
    key_points: Sequence[KeyPoint],
) -> None:
    """Store a lecture's map. Must run inside ``transaction()``: all of it or none."""
    if not conn.in_transaction:
        raise RuntimeError("add_map() must be called inside transaction()")
    conn.execute(
        "INSERT INTO lecture_map (transcript_id, model, created_at) VALUES (?, ?, ?)",
        (transcript_id, model, utc_now()),
    )
    conn.executemany(
        """
        INSERT INTO map_row (
            transcript_id, section, level, basis, basis_source, summary, where_kind,
            where_material, where_pages, evidence_quote, evidence_ms, problems
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                transcript_id,
                r.section,
                r.level,
                r.basis,
                r.basis_source,
                r.summary,
                r.where_kind,
                r.where_material,
                json.dumps(list(r.where_pages)),
                r.evidence_quote,
                r.evidence_ms,
                json.dumps(list(r.problems)),
            )
            for r in rows
        ],
    )
    conn.executemany(
        """
        INSERT INTO key_point (transcript_id, idx, kind, text, section, material, page, problems)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                transcript_id,
                i,
                k.kind,
                k.text,
                k.section,
                k.material,
                k.page,
                json.dumps(list(k.problems)),
            )
            for i, k in enumerate(key_points)
        ],
    )
    clear_failure(conn, transcript_id, "map")


def map_of(
    conn: sqlite3.Connection, transcript_id: int
) -> tuple[list[MapRow], list[KeyPoint]] | None:
    if (
        conn.execute(
            "SELECT 1 FROM lecture_map WHERE transcript_id = ?", (transcript_id,)
        ).fetchone()
        is None
    ):
        return None
    rows = [
        MapRow(
            section=r["section"],
            level=r["level"],
            basis=r["basis"],
            basis_source=r["basis_source"],
            summary=r["summary"],
            where_kind=r["where_kind"],
            where_material=r["where_material"],
            where_pages=tuple(json.loads(r["where_pages"])),
            evidence_quote=r["evidence_quote"],
            evidence_ms=r["evidence_ms"],
            problems=tuple(json.loads(r["problems"])),
        )
        for r in conn.execute(
            "SELECT * FROM map_row WHERE transcript_id = ? ORDER BY section", (transcript_id,)
        )
    ]
    key_points = [
        KeyPoint(
            kind=k["kind"],
            text=k["text"],
            section=k["section"],
            material=k["material"],
            page=k["page"],
            problems=tuple(json.loads(k["problems"])),
        )
        for k in conn.execute(
            "SELECT * FROM key_point WHERE transcript_id = ? ORDER BY idx", (transcript_id,)
        )
    ]
    return rows, key_points


def unmapped_transcripts(conn: sqlite3.Connection, course_id: int) -> list[tuple[int, int, int]]:
    """(transcript id, week, seq) of each lecture whose newest transcript is segmented but
    has no map yet."""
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
          AND EXISTS (SELECT 1 FROM section AS s WHERE s.transcript_id = t.id)
          AND NOT EXISTS (SELECT 1 FROM lecture_map AS m WHERE m.transcript_id = t.id)
        ORDER BY l.week, l.seq
        """,
        (course_id,),
    ).fetchall()
    return [(row["transcript_id"], row["week"], row["seq"]) for row in rows]


def mapped_lectures(conn: sqlite3.Connection, course_id: int) -> list[tuple[int, int, int, str]]:
    """(transcript id, week, seq, title) of each lecture whose newest transcript has a map."""
    rows = conn.execute(
        """
        SELECT t.id AS transcript_id, l.week, l.seq, l.title
        FROM lecture AS l
        JOIN transcript AS t ON t.id = (
            SELECT id FROM transcript
            WHERE lecture_id = l.id
            ORDER BY imported_at DESC, id DESC
            LIMIT 1
        )
        WHERE l.course_id = ?
          AND EXISTS (SELECT 1 FROM lecture_map AS m WHERE m.transcript_id = t.id)
        ORDER BY l.week, l.seq
        """,
        (course_id,),
    ).fetchall()
    return [(r["transcript_id"], r["week"], r["seq"], r["title"]) for r in rows]
