"""Course materials: slides and course documents, as text per page (ADR 0016)."""

import sqlite3

from course_triage.models import Material
from course_triage.store.db import utc_now


def add_material(conn: sqlite3.Connection, course_id: int, material: Material) -> int | None:
    """Store a material and its pages. Return its id, or None if this version is already stored.

    Must run inside ``transaction()``: the material and its pages are written together.
    """
    if not conn.in_transaction:
        raise RuntimeError("add_material() must be called inside transaction()")
    m = material
    row = conn.execute(
        """
        INSERT INTO material (course_id, kind, name, week, seq, format, content_hash, imported_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (course_id, kind, name, content_hash) DO NOTHING
        RETURNING id
        """,
        (course_id, m.kind, m.name, m.week, m.seq, m.format, m.content_hash, utc_now()),
    ).fetchone()
    if row is None:
        return None
    material_id: int = row["id"]
    conn.executemany(
        "INSERT INTO material_page (material_id, page, text) VALUES (?, ?, ?)",
        [(material_id, n, text) for n, text in enumerate(m.pages, start=1)],
    )
    return material_id


# The newest version of each file name; a file renamed without changes (e.g. to narrow it from
# a whole week to one lecture) keeps only its newest name.
_NEWEST = """
    WITH newest AS (
        SELECT *, row_number() OVER (
            PARTITION BY kind, name ORDER BY imported_at DESC, id DESC
        ) AS rn
        FROM material
        WHERE course_id = :course_id
    ),
    current AS (
        SELECT *, row_number() OVER (
            PARTITION BY content_hash ORDER BY imported_at DESC, id DESC
        ) AS dup
        FROM newest
        WHERE rn = 1
    )
    SELECT id, kind, name, week, seq, format, content_hash
    FROM current
    WHERE dup = 1 AND {where}
    ORDER BY kind, week, seq, name
"""


def _load(conn: sqlite3.Connection, sql: str, params: dict[str, object]) -> list[Material]:
    materials = []
    for row in conn.execute(sql, params).fetchall():
        pages = conn.execute(
            "SELECT text FROM material_page WHERE material_id = ? ORDER BY page", (row["id"],)
        ).fetchall()
        fields = {k: row[k] for k in ("kind", "name", "week", "seq", "format", "content_hash")}
        materials.append(Material(**fields, pages=tuple(p["text"] for p in pages)))
    return materials


def lecture_slides(conn: sqlite3.Connection, course_id: int, week: int, seq: int) -> list[Material]:
    """Slides for one lecture: those for its whole week and those for this lecture only."""
    where = "kind = 'slides' AND week = :week AND (seq IS NULL OR seq = :seq)"
    return _load(
        conn, _NEWEST.format(where=where), {"course_id": course_id, "week": week, "seq": seq}
    )


def course_documents(conn: sqlite3.Connection, course_id: int) -> list[Material]:
    """Outline, past exams, practice and lab tasks."""
    return _load(conn, _NEWEST.format(where="kind <> 'slides'"), {"course_id": course_id})
