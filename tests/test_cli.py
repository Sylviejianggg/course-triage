import sqlite3
from pathlib import Path

import pytest

from course_triage import __version__
from course_triage.cli import (
    EXIT_CONFIG,
    EXIT_FAILED,
    EXIT_LOGIN_EXPIRED,
    EXIT_OK,
    main,
    run_sync,
)
from course_triage.config import Config, Course, EdCourse
from course_triage.demo.build import write_course
from tests.sources.ed.fake_ed import COURSE_ID, FakeEd

TOKEN = {"ED_API_TOKEN": "fake-token"}


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_no_args_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == EXIT_OK
    assert "usage: course-triage" in capsys.readouterr().out


def test_sync_without_config_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--config", str(tmp_path / "missing.toml"), "sync"]) == EXIT_CONFIG
    assert "config.example.toml" in capsys.readouterr().err


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return Config(
        data_dir=tmp_path / "data",
        courses=(Course("DEMO1000", "T1", ed=EdCourse(COURSE_ID)),),
        ed_min_interval_s=0,
    )


def runs(config: Config) -> list[tuple[str, str | None]]:
    conn = sqlite3.connect(config.db_path)
    rows = conn.execute("SELECT status, error FROM run ORDER BY id").fetchall()
    conn.close()
    return rows


def test_sync_end_to_end(config: Config, capsys: pytest.CaptureFixture[str]) -> None:
    assert run_sync(config, TOKEN, ed_transport=FakeEd().transport) == EXIT_OK
    assert "Ed DEMO1000: 3 new, 0 updated, 0 unchanged" in capsys.readouterr().out
    assert run_sync(config, TOKEN, ed_transport=FakeEd().transport) == EXIT_OK
    assert "0 new, 0 updated, 3 unchanged" in capsys.readouterr().out
    assert runs(config) == [("succeeded", None), ("succeeded", None)]
    assert (config.data_dir / "anon.salt").is_file()


def test_expired_token_is_its_own_exit_code(
    config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    code = run_sync(config, {"ED_API_TOKEN": "revoked"}, ed_transport=FakeEd().transport)
    assert code == EXIT_LOGIN_EXPIRED
    assert "Update ED_API_TOKEN" in capsys.readouterr().err
    [(status, error)] = runs(config)
    assert status == "login_expired"
    assert error is not None
    assert "revoked" not in error


def test_missing_token_is_a_config_error(config: Config) -> None:
    assert run_sync(config, {}, ed_transport=FakeEd().transport) == EXIT_CONFIG
    assert runs(config)[0][0] == "failed"


def test_server_errors_fail_the_run(config: Config) -> None:
    fake = FakeEd()
    fake.status = 404
    assert run_sync(config, TOKEN, ed_transport=fake.transport) == EXIT_FAILED
    assert runs(config)[0][0] == "failed"


def test_sync_imports_transcripts_from_the_inbox(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = Config(data_dir=tmp_path / "data", courses=(Course("DEMO1000", "T1"),))
    write_course(tmp_path / "demo")
    inbox = config.inbox_dir / "DEMO1000"
    inbox.mkdir(parents=True)
    for name in ("w1l1.json", "w1l2.vtt"):
        (inbox / name).write_bytes((tmp_path / "demo" / "transcripts" / name).read_bytes())
    (inbox / "notes.txt").write_text("x")

    # No Ed course configured, so no token is needed.
    assert run_sync(config, {}) == EXIT_OK
    out, err = capsys.readouterr()
    assert "Transcripts DEMO1000 (folder_import): 2 new, 0 already imported" in out
    assert "skipped DEMO1000/notes.txt" in err
    assert run_sync(config, {}) == EXIT_OK
    assert "0 new, 2 already imported" in capsys.readouterr().out
