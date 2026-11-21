"""What ``course-triage cheatsheet`` reads (ADR 0022): a course's 📌 key points over a range of
weeks, with the kind of their § and its level after the reader's corrections (ADR 0018)."""

import sqlite3

from course_triage.models import DEFAULT_LANGUAGE, SheetPoint


def sheet_points(
    conn: sqlite3.Connection, course_id: int, first_week: int, last_week: int
) -> list[SheetPoint]:
    """The 📌 of each mapped lecture in weeks ``first_week``..``last_week`` (newest transcript,
    as every step uses), in lecture order, then in the order the map lists them."""
    rows = conn.execute(
        """
        SELECT l.week, l.seq, k.idx, k.kind, k.text, k.section,
               s.kind AS section_kind,
               COALESCE(c.level, m.level) AS level
        FROM lecture AS l
        JOIN transcript AS t ON t.id = (
            SELECT id FROM transcript
            WHERE lecture_id = l.id
            ORDER BY imported_at DESC, id DESC
            LIMIT 1
        )
        JOIN key_point AS k ON k.transcript_id = t.id
        LEFT JOIN section AS s ON s.transcript_id = t.id AND s.n = k.section
        LEFT JOIN map_row AS m ON m.transcript_id = t.id AND m.section = s.n
        LEFT JOIN label AS c
            ON c.transcript_id = t.id AND c.section = s.n AND c.kind = 'correction'
        WHERE l.course_id = ? AND l.week BETWEEN ? AND ?
        ORDER BY l.week, l.seq, k.idx
        """,
        (course_id, first_week, last_week),
    ).fetchall()
    return [
        SheetPoint(
            week=r["week"],
            seq=r["seq"],
            idx=r["idx"],
            kind=r["kind"],
            text=r["text"],
            section=r["section"],
            section_kind=r["section_kind"],
            level=r["level"],
        )
        for r in rows
    ]


def mapped_lecture_languages(
    conn: sqlite3.Connection, course_id: int
) -> list[tuple[int, int, str]]:
    """``(week, seq, language)`` of each lecture whose newest transcript has a map, in lecture
    order: which weeks a cheat sheet can cover, and the language each was written in."""
    rows = conn.execute(
        """
        SELECT l.week, l.seq, COALESCE(o.language, ?) AS language
        FROM lecture AS l
        JOIN transcript AS t ON t.id = (
            SELECT id FROM transcript
            WHERE lecture_id = l.id
            ORDER BY imported_at DESC, id DESC
            LIMIT 1
        )
        JOIN lecture_map AS m ON m.transcript_id = t.id
        LEFT JOIN output_language AS o ON o.transcript_id = t.id
        WHERE l.course_id = ?
        ORDER BY l.week, l.seq
        """,
        (DEFAULT_LANGUAGE, course_id),
    ).fetchall()
    return [(r["week"], r["seq"], r["language"]) for r in rows]
