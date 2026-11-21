"""A database the code cannot use: every command says which file, which version, and what to do.

Before, ``render`` (and every command that writes) stopped with a traceback on a database a
newer version wrote or on a file that is not a database; the read-only commands named the
problem but sent the reader on to ``doctor``.
"""

import sqlite3
from pathlib import Path

import pytest

from course_triage.cli import EXIT_CONFIG, EXIT_FAILED, EXIT_OK, main
from course_triage.store import connect
from course_triage.store.db import StoreError, latest_version

COMMANDS = [["render"], ["status"], ["cheatsheet", "COMP1234", "--weeks", "1"], ["doctor"]]


@pytest.fixture
def config(tmp_path: Path) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(
        f'data_dir = "{tmp_path / "data"}"\noutput_dir = "{tmp_path / "vault"}"\n'
        '[[courses]]\ncode = "COMP1234"\nterm = "T1"\n'
    )
    (tmp_path / "data").mkdir()
    connect(tmp_path / "data" / "triage.db").close()
    return path


def db_of(config: Path) -> Path:
    return config.parent / "data" / "triage.db"


def set_version(path: Path, version: int) -> None:
    conn = sqlite3.connect(path)
    conn.execute(f"PRAGMA user_version = {version}")
    conn.close()


def run(config: Path, command: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = main([*command, "--config", str(config), "--env", str(config.parent / "none.env")])
    captured = capsys.readouterr()
    output = captured.out + captured.err
    assert "Traceback" not in output
    return code, output


@pytest.mark.parametrize("command", COMMANDS, ids=lambda c: c[0])
def test_a_newer_database(
    config: Path, command: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    newer = latest_version() + 1
    set_version(db_of(config), newer)
    code, output = run(config, command, capsys)
    assert code in (EXIT_CONFIG, EXIT_FAILED)
    assert str(db_of(config)) in output
    assert f"schema v{newer}, newer than this code (v{latest_version()})" in output
    assert "`git pull`, then `uv sync`" in output


@pytest.mark.parametrize("command", COMMANDS, ids=lambda c: c[0])
def test_a_file_that_is_not_a_database(
    config: Path, command: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    db_of(config).write_bytes(b"not sqlite " * 100)
    code, output = run(config, command, capsys)
    assert code in (EXIT_CONFIG, EXIT_FAILED)
    assert f"Cannot read the database {db_of(config)} (file is not a database)" in output
    assert "restore a backup" in output and "move it aside" in output


# Only the read-only commands: render and cheatsheet write, so they upgrade it.
READ_ONLY = [c for c in COMMANDS if c[0] in ("status", "doctor")]


@pytest.mark.parametrize("command", READ_ONLY, ids=lambda c: c[0])
def test_an_older_database_names_the_command_that_upgrades_it(
    config: Path, command: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    older = latest_version() - 1
    set_version(db_of(config), older)
    code, output = run(config, command, capsys)
    assert f"schema v{older}; this code reads v{latest_version()}" in output
    assert f"`course-triage render` upgrades it to v{latest_version()}" in output
    assert code == (EXIT_OK if command == ["doctor"] else EXIT_CONFIG)  # doctor: a warning
    conn = sqlite3.connect(db_of(config))
    assert conn.execute("PRAGMA user_version").fetchone()[0] == older  # read-only: left alone
    conn.close()


def test_connect_refuses_before_writing(tmp_path: Path) -> None:
    path = tmp_path / "triage.db"
    connect(path).close()
    set_version(path, latest_version() + 1)
    before = path.read_bytes()
    with pytest.raises(StoreError, match="newer than this code"):
        connect(path)
    assert path.read_bytes() == before
