"""The schema's CHECK constraints: invalid data cannot get into the database at all."""

import sqlite3

import pytest

from tests.store.conftest import HASH_A


@pytest.fixture
def lecture_and_thread(conn: sqlite3.Connection) -> sqlite3.Connection:
    conn.executescript(
        f"""
        INSERT INTO course (id, code, term) VALUES (1, 'DEMO1000', 'T1');
        INSERT INTO lecture (id, course_id, week, seq) VALUES (1, 1, 1, 1);
        INSERT INTO transcript (id, lecture_id, source, format, content_hash, imported_at)
            VALUES (1, 1, 'folder_import', 'vtt', '{HASH_A}', '2026-10-04T00:00:00Z');
        INSERT INTO ed_thread (id, course_id, ed_id, kind, title, created_at, content_hash,
                               synced_at)
            VALUES (1, 1, 100, 'question', 't', '2026-10-04T00:00:00Z', '{HASH_A}',
                    '2026-10-04T00:00:00Z');
        """
    )
    return conn


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO course (code, term) VALUES ('', 'T1')",
        "INSERT INTO lecture (course_id, week, seq) VALUES (1, 21, 1)",
        "INSERT INTO lecture (course_id, week, seq) VALUES (1, 2, 0)",
        "INSERT INTO transcript (lecture_id, source, format, content_hash, imported_at)"
        " VALUES (1, 'x', 'srt', 'c', 'now')",
        "INSERT INTO segment VALUES (1, 0, 5000, 5000, 'empty range', NULL)",
        "INSERT INTO segment VALUES (1, 0, -1, 10, 'negative start', NULL)",
        "INSERT INTO segment VALUES (1, 0, 0, 10, 'bad confidence', 1.5)",
        "INSERT INTO ed_thread (course_id, ed_id, kind, title, created_at, content_hash,"
        " synced_at) VALUES (1, 1, 'poll', 't', 'now', 'h', 'now')",
        "INSERT INTO run (command, started_at, status) VALUES ('sync', 'now', 'succeeded')",
        "INSERT INTO run (command, started_at, finished_at, status)"
        " VALUES ('sync', 'now', 'now', 'running')",
        "INSERT INTO section VALUES (1, 0, 0, 10, 'content', 'numbered from 1')",
        "INSERT INTO section VALUES (1, 1, 10, 10, 'content', 'empty range')",
        "INSERT INTO section VALUES (1, 1, 0, 10, 'lecture', 'unknown kind')",
        "INSERT INTO section VALUES (1, 1, 0, 10, 'content', '')",
        f"INSERT INTO material (course_id, kind, name, format, content_hash, imported_at)"
        f" VALUES (1, 'slides', 'no week', 'pdf', '{HASH_A}', 'now')",
        f"INSERT INTO material (course_id, kind, name, week, format, content_hash, imported_at)"
        f" VALUES (1, 'outline', 'a week', 3, 'pdf', '{HASH_A}', 'now')",
        f"INSERT INTO material (course_id, kind, name, week, format, content_hash, imported_at)"
        f" VALUES (1, 'lecture_notes', 'x', 3, 'pdf', '{HASH_A}', 'now')",
        f"INSERT INTO material (course_id, kind, name, week, format, content_hash, imported_at)"
        f" VALUES (1, 'slides', 'x', 3, 'docx', '{HASH_A}', 'now')",
    ],
)
def test_invalid_rows_are_rejected(lecture_and_thread: sqlite3.Connection, sql: str) -> None:
    with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
        lecture_and_thread.execute(sql)


def insert_post(
    conn: sqlite3.Connection, author: str, kind: str = "answer", parent: int | None = None
) -> None:
    conn.execute(
        "INSERT INTO ed_post (thread_id, ed_id, parent_id, kind, author, body, created_at)"
        " VALUES (1, (SELECT coalesce(max(ed_id), 0) + 1 FROM ed_post), ?, ?, ?, 'b', 'now')",
        (parent, kind, author),
    )


@pytest.mark.parametrize("author", ["staff", "student-0a1b2c3d"])
def test_anonymous_authors_are_accepted(
    lecture_and_thread: sqlite3.Connection, author: str
) -> None:
    insert_post(lecture_and_thread, author)


@pytest.mark.parametrize(
    "author", ["Alice Smith", "student-", "student-0A1B2C3D", "student-0a1b2c3d9", "Staff"]
)
def test_anything_but_an_anonymous_tag_is_rejected(
    lecture_and_thread: sqlite3.Connection, author: str
) -> None:
    with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
        insert_post(lecture_and_thread, author)


def test_only_comments_have_a_parent_post(lecture_and_thread: sqlite3.Connection) -> None:
    insert_post(lecture_and_thread, "staff", kind="answer")
    insert_post(lecture_and_thread, "staff", kind="comment", parent=1)
    with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
        insert_post(lecture_and_thread, "staff", kind="answer", parent=1)


def test_a_graded_section_cannot_have_a_descriptive_title(
    lecture_and_thread: sqlite3.Connection,
) -> None:
    """Red line (design §9), enforced by the schema as well as by the pipeline."""
    conn = lecture_and_thread
    with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
        conn.execute("INSERT INTO section VALUES (1, 1, 0, 10, 'graded', 'Drop duplicates first')")
    conn.execute("INSERT INTO section VALUES (1, 1, 0, 10, 'graded', 'Graded task walkthrough')")
