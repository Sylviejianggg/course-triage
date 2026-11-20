"""SQLite connection, schema migrations and transactions.

Migrations are numbered ``.sql`` files in ``migrations/``. The applied version is kept in
SQLite's built-in ``PRAGMA user_version``, so no bookkeeping table is needed. Each migration
runs in its own transaction: it applies completely or not at all.

Connections use ``autocommit=True`` (Python 3.12+), which turns off the sqlite3 module's
implicit transactions; every transaction in this codebase is an explicit ``transaction()``.
"""

import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path

_MIGRATION_NAME = re.compile(r"^(\d{3})_[a-z0-9_]+\.sql$")


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str


def utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_migrations() -> list[Migration]:
    migrations = []
    for entry in files("course_triage.store").joinpath("migrations").iterdir():
        match = _MIGRATION_NAME.match(entry.name)
        if match:
            migrations.append(Migration(int(match.group(1)), entry.name, entry.read_text("utf-8")))
    migrations.sort(key=lambda m: m.version)
    expected = list(range(1, len(migrations) + 1))
    if [m.version for m in migrations] != expected:
        raise RuntimeError(f"migrations must be numbered 001..{len(migrations):03d} with no gaps")
    return migrations


def schema_version(conn: sqlite3.Connection) -> int:
    version: int = conn.execute("PRAGMA user_version").fetchone()[0]
    return version


def latest_version() -> int:
    return len(load_migrations())


def connect_readonly(path: Path) -> sqlite3.Connection:
    """Open an existing database read-only, as it is: no migration runs, nothing is written."""
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, autocommit=True)
    conn.row_factory = sqlite3.Row
    return conn


def interrupted_write(exc: sqlite3.Error) -> bool:
    """A read-only connection met a write that stopped halfway (the process was killed, or the
    Mac lost power). Only a read-write connection can roll it back: the next ``connect()``."""
    return exc.sqlite_errorname == "SQLITE_READONLY_ROLLBACK"


def peek_schema_version(path: Path) -> int:
    """The schema version of an existing database, opened read-only: no migration runs."""
    conn = connect_readonly(path)
    try:
        return schema_version(conn)
    finally:
        conn.close()


def migrate(conn: sqlite3.Connection) -> int:
    """Apply pending migrations; return the resulting schema version."""
    current = schema_version(conn)
    migrations = load_migrations()
    if current > len(migrations):
        raise RuntimeError(
            f"database schema v{current} is newer than this code (v{len(migrations)})"
        )
    for migration in migrations[current:]:
        # executescript() runs the whole file; BEGIN/COMMIT around it makes it atomic.
        try:
            conn.executescript(
                f"BEGIN;\n{migration.sql}\nPRAGMA user_version = {migration.version};\nCOMMIT;"
            )
        except sqlite3.Error:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    return schema_version(conn)


def connect(path: Path | str) -> sqlite3.Connection:
    """Open the database, enable foreign keys and bring the schema up to date."""
    conn = sqlite3.connect(path, autocommit=True)
    conn.row_factory = sqlite3.Row
    # Off by default in SQLite, per connection. Without this, REFERENCES clauses are ignored.
    conn.execute("PRAGMA foreign_keys = ON")
    migrate(conn)
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Commit on success, roll back on any exception.

    BEGIN IMMEDIATE takes the write lock up front, so a second process (e.g. a manual run
    while the scheduled sync is going) waits instead of failing halfway through.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
