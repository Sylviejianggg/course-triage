import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from course_triage.store import connect

HASH_A = "a" * 64
HASH_B = "b" * 64


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "triage.db"


@pytest.fixture
def conn(db_path: Path) -> Iterator[sqlite3.Connection]:
    conn = connect(db_path)
    yield conn
    conn.close()
