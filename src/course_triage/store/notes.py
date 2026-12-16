"""Lecture notes: logistics lines and knowledge points."""

import json
import sqlite3
from collections.abc import Sequence

from course_triage.models import KnowledgePoint, LogisticsNote
from course_triage.store.db import utc_now
from course_triage.store.failures import clear_failure


def add_notes(
    conn: sqlite3.Connection,
    transcript_id: int,
    model: str,
    logistics: Sequence[LogisticsNote],
    points: Sequence[KnowledgePoint],
) -> None:
    """Store a lecture's notes. Must run inside ``transaction()``: all of it or none."""
    if not conn.in_transaction:
        raise RuntimeError("add_notes() must be called inside transaction()")
    conn.execute(
        "INSERT INTO lecture_notes (transcript_id, model, created_at) VALUES (?, ?, ?)",
        (transcript_id, model, utc_now()),
    )
    conn.executemany(
        """
        INSERT INTO notes_logistics (transcript_id, idx, text, section, problems)
        VALUES (?, ?, ?, ?, ?)
        """,
        [
            (transcript_id, i, n.text, n.section, json.dumps(list(n.problems)))
            for i, n in enumerate(logistics)
        ],
    )
    conn.executemany(
        """
        INSERT INTO knowledge_point (
            transcript_id, idx, topic, title, first_section, last_section, slides, pages,
            body, evidence_quote, evidence_ms, related, problems
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                transcript_id,
                i,
                p.topic,
                p.title,
                p.first_section,
                p.last_section,
                p.slides,
                json.dumps(list(p.pages)),
                p.body,
                p.evidence_quote,
                p.evidence_ms,
                json.dumps(list(p.related)),
                json.dumps(list(p.problems)),
            )
            for i, p in enumerate(points)
        ],
    )
    clear_failure(conn, transcript_id, "notes")


def notes_of(
    conn: sqlite3.Connection, transcript_id: int
) -> tuple[list[LogisticsNote], list[KnowledgePoint]] | None:
    if (
        conn.execute(
            "SELECT 1 FROM lecture_notes WHERE transcript_id = ?", (transcript_id,)
        ).fetchone()
        is None
    ):
        return None
    logistics = [
        LogisticsNote(r["text"], r["section"], tuple(json.loads(r["problems"])))
        for r in conn.execute(
            "SELECT * FROM notes_logistics WHERE transcript_id = ? ORDER BY idx", (transcript_id,)
        )
    ]
    points = [
        KnowledgePoint(
            topic=r["topic"],
            title=r["title"],
            first_section=r["first_section"],
            last_section=r["last_section"],
            slides=r["slides"],
            pages=tuple(json.loads(r["pages"])),
            body=r["body"],
            evidence_quote=r["evidence_quote"],
            evidence_ms=r["evidence_ms"],
            related=tuple(json.loads(r["related"])),
            problems=tuple(json.loads(r["problems"])),
        )
        for r in conn.execute(
            "SELECT * FROM knowledge_point WHERE transcript_id = ? ORDER BY idx", (transcript_id,)
        )
    ]
    return logistics, points


def unnoted_transcripts(conn: sqlite3.Connection, course_id: int) -> list[tuple[int, int, int]]:
    """(transcript id, week, seq) of each lecture whose newest transcript is mapped but has
    no notes yet."""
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
          AND EXISTS (SELECT 1 FROM lecture_map AS m WHERE m.transcript_id = t.id)
          AND NOT EXISTS (SELECT 1 FROM lecture_notes AS n WHERE n.transcript_id = t.id)
        ORDER BY l.week, l.seq
        """,
        (course_id,),
    ).fetchall()
    return [(row["transcript_id"], row["week"], row["seq"]) for row in rows]


def noted_transcripts(conn: sqlite3.Connection, course_id: int) -> list[tuple[int, int, int]]:
    """(transcript id, week, seq) of each lecture whose newest transcript has notes."""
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
          AND EXISTS (SELECT 1 FROM lecture_notes AS n WHERE n.transcript_id = t.id)
        ORDER BY l.week, l.seq
        """,
        (course_id,),
    ).fetchall()
    return [(row["transcript_id"], row["week"], row["seq"]) for row in rows]
