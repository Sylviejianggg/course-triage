"""Ed threads and posts."""

import sqlite3
from collections.abc import Callable, Collection

from course_triage.models import EdPost, EdThread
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


def rescrub(conn: sqlite3.Connection, course_id: int, scrub: Callable[[str], str]) -> int:
    """Apply ``scrub`` to every stored title and body of a course; return rows changed.

    Must run inside transaction().
    """
    if not conn.in_transaction:
        raise RuntimeError("rescrub() must be called inside transaction()")
    changed = 0
    for row in conn.execute(
        "SELECT id, title FROM ed_thread WHERE course_id = ?", (course_id,)
    ).fetchall():
        if (clean := scrub(row["title"])) != row["title"]:
            conn.execute("UPDATE ed_thread SET title = ? WHERE id = ?", (clean, row["id"]))
            changed += 1
    for row in conn.execute(
        """
        SELECT p.id, p.body FROM ed_post p JOIN ed_thread t ON p.thread_id = t.id
        WHERE t.course_id = ?
        """,
        (course_id,),
    ).fetchall():
        if (clean := scrub(row["body"])) != row["body"]:
            conn.execute("UPDATE ed_post SET body = ? WHERE id = ?", (clean, row["id"]))
            changed += 1
    return changed


def staff_threads(conn: sqlite3.Connection, course_id: int) -> list[EdThread]:
    """Threads with something written by staff, carrying only the staff posts (ADR 0016).

    Students' posts never leave this function: the map sends what it gets to a third-party
    API. A student's question is represented by its thread title alone.
    """
    threads = conn.execute(
        """
        SELECT t.id, t.ed_id, t.kind, t.category, t.title, t.created_at
        FROM ed_thread AS t
        WHERE t.course_id = ?
          AND EXISTS (SELECT 1 FROM ed_post AS p WHERE p.thread_id = t.id AND p.author = 'staff')
        ORDER BY t.created_at, t.ed_id
        """,
        (course_id,),
    ).fetchall()
    result = []
    for t in threads:
        posts = conn.execute(
            """
            SELECT p.ed_id, parent.ed_id AS parent_ed_id, p.kind, p.author, p.body, p.created_at
            FROM ed_post AS p
            LEFT JOIN ed_post AS parent ON parent.id = p.parent_id
            WHERE p.thread_id = ? AND p.author = 'staff'
            ORDER BY p.created_at, p.ed_id
            """,
            (t["id"],),
        ).fetchall()
        result.append(
            EdThread(
                ed_id=t["ed_id"],
                kind=t["kind"],
                category=t["category"],
                title=t["title"],
                created_at=t["created_at"],
                posts=tuple(EdPost(**dict(p)) for p in posts),
            )
        )
    return result


def delete_threads(conn: sqlite3.Connection, course_id: int, ed_ids: Collection[int]) -> int:
    """Delete these Ed threads of a course, posts and all; return how many were stored.

    For threads gone from Ed: whoever deleted one did not want it seen (ADR 0029 decision 3).
    Must run inside transaction().
    """
    if not conn.in_transaction:
        raise RuntimeError("delete_threads() must be called inside transaction()")
    deleted = 0
    for ed_id in ed_ids:
        cursor = conn.execute(
            "DELETE FROM ed_thread WHERE course_id = ? AND ed_id = ?", (course_id, ed_id)
        )
        deleted += cursor.rowcount
    return deleted
