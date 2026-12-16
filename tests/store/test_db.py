import sqlite3
from pathlib import Path

import pytest

from course_triage.store import connect, migrate, schema_version, transaction
from course_triage.store import db as db_module
from course_triage.store.db import Migration, load_migrations
from tests.store.conftest import HASH_A


def table_names(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_schema WHERE type = 'table'").fetchall()
    return {row["name"] for row in rows}


def test_connect_applies_all_migrations(conn: sqlite3.Connection) -> None:
    assert schema_version(conn) == len(load_migrations())
    assert {
        "course",
        "lecture",
        "transcript",
        "segment",
        "ed_thread",
        "ed_post",
        "run",
        "lecture_failure",
    } <= table_names(conn)


def test_reconnecting_is_a_no_op(db_path: Path) -> None:
    connect(db_path).close()
    conn = connect(db_path)
    assert schema_version(conn) == len(load_migrations())


def test_foreign_keys_are_enforced(conn: sqlite3.Connection) -> None:
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        conn.execute("INSERT INTO lecture (course_id, week, seq) VALUES (999, 1, 1)")


def test_strict_tables_reject_wrong_types(conn: sqlite3.Connection) -> None:
    conn.execute("INSERT INTO course (code, term) VALUES ('DEMO1000', 'T1')")
    with pytest.raises(sqlite3.IntegrityError, match="cannot store TEXT value in INTEGER"):
        conn.execute("INSERT INTO lecture (course_id, week, seq) VALUES (1, 'one', 1)")


def test_refuses_database_newer_than_code(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA user_version = 999")
    with pytest.raises(RuntimeError, match="newer than this code"):
        migrate(conn)


def test_failed_migration_rolls_back_completely(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken = [
        Migration(1, "001_broken.sql", "CREATE TABLE good (x INTEGER);\nNOT VALID SQL;"),
    ]
    monkeypatch.setattr(db_module, "load_migrations", lambda: broken)
    conn = sqlite3.connect(tmp_path / "broken.db", autocommit=True)
    conn.row_factory = sqlite3.Row
    with pytest.raises(sqlite3.OperationalError):
        migrate(conn)
    assert schema_version(conn) == 0
    assert "good" not in table_names(conn)
    assert not conn.in_transaction


def test_transaction_commits(conn: sqlite3.Connection) -> None:
    with transaction(conn):
        conn.execute("INSERT INTO course (code, term) VALUES ('DEMO1000', 'T1')")
    assert conn.execute("SELECT count(*) FROM course").fetchone()[0] == 1


def test_transaction_rolls_back_on_error(conn: sqlite3.Connection) -> None:
    with pytest.raises(ZeroDivisionError), transaction(conn):
        conn.execute("INSERT INTO course (code, term) VALUES ('DEMO1000', 'T1')")
        _ = 1 / 0
    assert conn.execute("SELECT count(*) FROM course").fetchone()[0] == 0
    assert not conn.in_transaction


def test_rebuilding_material_keeps_its_pages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Migration 008 rebuilds material; with foreign keys on, a careless rebuild drops pages."""
    real = load_migrations()
    monkeypatch.setattr(db_module, "load_migrations", lambda: real[:7])
    conn = connect(tmp_path / "v7.db")
    conn.executescript(
        f"""
        INSERT INTO course (code, term) VALUES ('DEMO1000', 'T1');
        INSERT INTO material (course_id, kind, name, week, format, content_hash, imported_at)
            VALUES (1, 'slides', 'w1', 1, 'pdf', '{HASH_A}', 'now');
        INSERT INTO material_page VALUES (1, 1, 'one'), (1, 2, 'two');
        """
    )
    monkeypatch.setattr(db_module, "load_migrations", lambda: real)
    assert migrate(conn) == len(real)

    rows = conn.execute("SELECT material_id, page, text FROM material_page").fetchall()
    assert [tuple(r) for r in rows] == [(1, 1, "one"), (1, 2, "two")]
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    conn.execute(
        "INSERT INTO material (course_id, kind, name, week, format, content_hash, imported_at)"
        f" VALUES (1, 'slides', 'w2', 2, 'ipynb', '{HASH_A}', 'now')"
    )
    conn.execute("DELETE FROM material WHERE id = 1")  # pages still follow their material
    assert conn.execute("SELECT count(*) FROM material_page").fetchone()[0] == 0


def test_lectures_segmented_before_009_are_english(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Migration 009: English was the only output language before it (ADR 0023)."""
    real = load_migrations()
    monkeypatch.setattr(db_module, "load_migrations", lambda: real[:8])
    conn = connect(tmp_path / "v8.db")
    conn.executescript(
        f"""
        INSERT INTO course (code, term) VALUES ('DEMO1000', 'T1');
        INSERT INTO lecture (course_id, week, seq) VALUES (1, 1, 1), (1, 1, 2);
        INSERT INTO transcript (lecture_id, source, format, content_hash, imported_at)
            VALUES (1, 'folder_import', 'vtt', '{HASH_A}', 'now'),
                   (2, 'folder_import', 'vtt', '{"b" * 64}', 'now');
        INSERT INTO section (transcript_id, n, start_ms, end_ms, kind, title)
            VALUES (1, 1, 0, 10, 'content', 'One'), (1, 2, 10, 20, 'content', 'Two');
        """
    )
    monkeypatch.setattr(db_module, "load_migrations", lambda: real)
    assert migrate(conn) == len(real)
    rows = conn.execute("SELECT transcript_id, language FROM output_language").fetchall()
    assert [tuple(r) for r in rows] == [(1, "en")]  # one row per segmented transcript only


def test_calls_recorded_before_010_went_to_claude(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Migration 010: the Claude API was the only provider before it (ADR 0025)."""
    real = load_migrations()
    monkeypatch.setattr(db_module, "load_migrations", lambda: real[:9])
    conn = connect(tmp_path / "v9.db")
    conn.execute(
        """
        INSERT INTO llm_call (
            purpose, requested_model, served_model, mode, request_hash, stop_reason,
            input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, cost_usd,
            started_at, duration_ms
        ) VALUES ('map', 'claude-sonnet-5-5', 'claude-sonnet-5-5', 'live', ?, 'end_turn',
                  1, 1, 0, 0, 0.01, '2026-11-14T00:00:00Z', 5)
        """,
        (HASH_A,),
    )
    monkeypatch.setattr(db_module, "load_migrations", lambda: real)
    assert migrate(conn) == len(real)
    assert conn.execute("SELECT provider FROM llm_call").fetchone()[0] == "anthropic"
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        conn.execute("UPDATE llm_call SET provider = ''")


def test_lecture_failure_is_added_to_a_database_with_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Migration 011 only adds a table (ADR 0029): what is there stays, the new table is empty."""
    real = load_migrations()
    monkeypatch.setattr(db_module, "load_migrations", lambda: real[:10])
    conn = connect(tmp_path / "v10.db")
    conn.executescript(
        f"""
        INSERT INTO course (code, term) VALUES ('DEMO1000', 'T1');
        INSERT INTO lecture (course_id, week, seq) VALUES (1, 1, 1);
        INSERT INTO transcript (lecture_id, source, format, content_hash, imported_at)
            VALUES (1, 'folder_import', 'vtt', '{HASH_A}', 'now');
        INSERT INTO segment (transcript_id, idx, start_ms, end_ms, text) VALUES (1, 0, 0, 10, 'x');
        INSERT INTO section (transcript_id, n, start_ms, end_ms, kind, title)
            VALUES (1, 1, 0, 10, 'content', 'One');
        INSERT INTO run (command, started_at, finished_at, status, error)
            VALUES ('segment', 'then', 'later', 'failed', 'failed: DEMO1000 w1l1');
        """
    )
    before = {t: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in table_names(conn)}
    assert "lecture_failure" not in before

    monkeypatch.setattr(db_module, "load_migrations", lambda: real)
    assert migrate(conn) == len(real)
    after = {t: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in table_names(conn)}
    assert after == before | {"lecture_failure": 0}
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

    conn.execute(
        "INSERT INTO lecture_failure (transcript_id, step, run_id, error, failed_at)"
        " VALUES (1, 'map', 1, 'invalid map', '2026-12-16T00:00:00Z')"
    )
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        conn.execute(
            "INSERT INTO lecture_failure (transcript_id, step, run_id, error, failed_at)"
            " VALUES (2, 'map', 1, 'x', '2026-12-16T00:00:00Z')"
        )
    with pytest.raises(sqlite3.IntegrityError, match="cannot store"):
        conn.execute(
            "INSERT INTO lecture_failure (transcript_id, step, run_id, error, failed_at)"
            " VALUES (1, 'notes', 'one', 'x', '2026-12-16T00:00:00Z')"
        )
    conn.execute("DELETE FROM run")  # the reason stays; only the run it came from is gone
    assert conn.execute("SELECT run_id, error FROM lecture_failure").fetchone()[:] == (
        None,
        "invalid map",
    )
