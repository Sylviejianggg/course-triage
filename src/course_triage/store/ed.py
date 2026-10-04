"""Ed threads and posts."""

import sqlite3

from course_triage.models import EdThread
from course_triage.store.db import utc_now


def thread_fingerprints(conn: sqlite3.Connection, course_id: int) -> dict[int, str]:
    rows = conn.execute(
        "SELECT ed_id, content_hash FROM ed_thread WHERE course_id = ?", (course_id,)
    ).fetchall()
    return {row["ed_id"]: row["content_hash"] for row in rows}


def replace_thread(
    conn: sqlite3.Connection, course_id: int, thread: EdThread, fingerprint: str
) -> int:
    """Insert or update a thread and replace all of its posts. Must run inside transaction()."""
    if not conn.in_transaction:
        raise RuntimeError("replace_thread() must be called inside transaction()")

    row = conn.execute(
        """
        INSERT INTO ed_thread
            (course_id, ed_id, kind, category, title, created_at, content_hash, synced_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (course_id, ed_id) DO UPDATE SET
            kind = excluded.kind,
            category = excluded.category,
            title = excluded.title,
            content_hash = excluded.content_hash,
            synced_at = excluded.synced_at
        RETURNING id
        """,
        (
            course_id,
            thread.ed_id,
            thread.kind,
            thread.category,
            thread.title,
            thread.created_at,
            fingerprint,
            utc_now(),
        ),
    ).fetchone()
    thread_id: int = row["id"]

    conn.execute("DELETE FROM ed_post WHERE thread_id = ?", (thread_id,))
    db_ids: dict[int, int] = {}
    for post in thread.posts:
        parent = db_ids[post.parent_ed_id] if post.parent_ed_id is not None else None
        post_row = conn.execute(
            """
            INSERT INTO ed_post (thread_id, ed_id, parent_id, kind, author, body, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            RETURNING id
            """,
            (thread_id, post.ed_id, parent, post.kind, post.author, post.body, post.created_at),
        ).fetchone()
        db_ids[post.ed_id] = post_row["id"]
    return thread_id
