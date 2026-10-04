"""Courses and lectures."""

import sqlite3


def ensure_course(conn: sqlite3.Connection, code: str, term: str, title: str = "") -> int:
    """Return the course id, creating the course if needed. A non-empty title updates it."""
    row = conn.execute(
        """
        INSERT INTO course (code, term, title) VALUES (?, ?, ?)
        ON CONFLICT (code, term) DO UPDATE
            SET title = CASE WHEN excluded.title <> '' THEN excluded.title ELSE course.title END
        RETURNING id
        """,
        (code, term, title),
    ).fetchone()
    course_id: int = row["id"]
    return course_id


def ensure_lecture(
    conn: sqlite3.Connection,
    course_id: int,
    week: int,
    seq: int,
    title: str = "",
    starts_at: str | None = None,
) -> int:
    """Return the lecture id, creating the lecture if needed. Non-empty fields update it."""
    row = conn.execute(
        """
        INSERT INTO lecture (course_id, week, seq, title, starts_at) VALUES (?, ?, ?, ?, ?)
        ON CONFLICT (course_id, week, seq) DO UPDATE
            SET title = CASE WHEN excluded.title <> '' THEN excluded.title ELSE lecture.title END,
                starts_at = coalesce(excluded.starts_at, lecture.starts_at)
        RETURNING id
        """,
        (course_id, week, seq, title, starts_at),
    ).fetchone()
    lecture_id: int = row["id"]
    return lecture_id
