"""`course-triage run` takes a lock: a scheduled run and a manual one must not both pay for
the same lecture."""

import errno
import fcntl
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from course_triage.cli import (
    BUSY_NOTICE,
    EXIT_FAILED,
    EXIT_OK,
    RUN_LOCK,
    main,
    offer_to_generate,
    run_all,
)
from course_triage.config import Config, Course
from course_triage.demo.build import cassette_dir, write_inbox


@pytest.fixture
def config(tmp_path: Path) -> Config:
    config = Config(
        data_dir=tmp_path / "data",
        courses=(Course("DEMO1000", "T1"),),
        output=tmp_path / "out",
        cassettes=cassette_dir(),
    )
    write_inbox(config.inbox_dir / "DEMO1000")
    return config


@contextmanager
def held(path: Path) -> Iterator[None]:
    """The lock as another run holds it (flock: a second open file conflicts, same process
    or not)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def free(path: Path) -> bool:
    with path.open("a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        return True


def test_a_run_while_another_is_going_does_nothing(
    config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    heard: list[str] = []
    with held(config.data_dir / RUN_LOCK):
        assert run_all(config, {}, llm=True, notify=heard.append) == EXIT_FAILED
    assert not config.db_path.exists()  # not even the sync ran, let alone an LLM step
    assert not config.output_dir.exists()
    assert capsys.readouterr().err == "Another run is in progress; nothing done.\n"
    assert heard == [BUSY_NOTICE]


def test_the_lock_is_let_go_when_the_run_ends(config: Config) -> None:
    assert run_all(config, {}, llm=False) == EXIT_OK
    assert free(config.data_dir / RUN_LOCK)
    assert run_all(config, {}, llm=False) == EXIT_OK


def test_the_lock_is_let_go_when_the_run_raises(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*args: object, **kwargs: object) -> int:
        raise RuntimeError("a bug in render")

    monkeypatch.setattr("course_triage.cli.run_render", fail)
    with pytest.raises(RuntimeError):
        run_all(config, {}, llm=False)
    assert free(config.data_dir / RUN_LOCK)


def test_a_lock_held_by_another_process_goes_when_that_process_is_killed(
    config: Config,
) -> None:
    """flock is the kernel's: a run that dies without cleaning up (SIGKILL) leaves no stale
    lock behind."""
    lock = config.data_dir / RUN_LOCK
    lock.parent.mkdir(parents=True, exist_ok=True)
    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import fcntl, sys\n"
            "f = open(sys.argv[1], 'a')\n"
            "fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
            "print('held', flush=True)\n"
            "sys.stdin.read()\n",
            str(lock),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout is not None
        assert holder.stdout.readline() == "held\n"
        assert run_all(config, {}, llm=False) == EXIT_FAILED
        assert not config.db_path.exists()
    finally:
        holder.kill()
        holder.wait()
    assert run_all(config, {}, llm=False) == EXIT_OK


def test_the_scheduled_run_says_it_was_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    heard: list[str] = []
    monkeypatch.setattr("course_triage.cli.macos_notify", heard.append)
    config = tmp_path / "config.toml"
    config.write_text('data_dir = "data"\n\n[[courses]]\ncode = "DEMO1000"\nterm = "T1"\n')
    args = ["--config", str(config), "--env", str(tmp_path / "none.env"), "run", "--no-llm"]
    with held(tmp_path / "data" / RUN_LOCK):
        assert main(args) == EXIT_FAILED
        assert heard == []
        assert main([*args, "--notify"]) == EXIT_FAILED
    assert heard == [BUSY_NOTICE]
    assert not (tmp_path / "data" / "triage.db").exists()


@pytest.mark.parametrize(
    "step", [["segment", "--mode", "replay"], ["map"], ["notes", "--mode", "auto"], ["sync"]]
)
def test_a_step_on_its_own_waits_for_no_run_either(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], step: list[str]
) -> None:
    """`notes --mode auto` by hand during a scheduled run would pay for the same lecture;
    `sync` would reach Ed alongside the run's own sync, at twice the rate."""
    config = tmp_path / "config.toml"
    config.write_text('data_dir = "data"\n\n[[courses]]\ncode = "DEMO1000"\nterm = "T1"\n')
    args = ["--config", str(config), "--env", str(tmp_path / "none.env"), *step]
    with held(tmp_path / "data" / RUN_LOCK):
        assert main(args) == EXIT_FAILED
    assert capsys.readouterr().err == "Another run is in progress; nothing done.\n"
    assert not (tmp_path / "data" / "triage.db").exists()


def test_add_leaves_the_import_for_later_while_a_run_is_going(
    config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    """What `add` saved stays in the inbox; neither its sync nor the generating it offers
    runs alongside the other run."""
    asked: list[str] = []

    def ask(question: str) -> str:
        asked.append(question)
        return "y"

    with held(config.data_dir / RUN_LOCK):
        assert offer_to_generate(config, {}, ask) == EXIT_FAILED
    assert asked == []
    assert not config.db_path.exists()
    assert capsys.readouterr().err == (
        "Another run is in progress: run `course-triage sync` once it ends.\n"
    )


def test_add_does_not_hold_the_lock_while_it_asks(config: Config) -> None:
    """A question left open over lunch must not skip every scheduled run meanwhile; once
    answered, the generating takes the lock without finding it taken."""
    free_when_asked: list[bool] = []

    def ask(question: str) -> str:
        free_when_asked.append(free(config.data_dir / RUN_LOCK))
        return "y"

    assert offer_to_generate(config, {}, ask) == EXIT_OK
    assert free_when_asked == [True]
    assert sorted(p.name for p in (config.output_dir / "DEMO1000").iterdir())[-1] == (
        "w1l2-notes.md"
    )


def test_a_folder_that_cannot_be_locked_does_not_stop_the_run(
    config: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Some network folders have no flock: runs went on there before the lock, and still do."""

    def unsupported(file: object, operation: int) -> None:
        raise OSError(errno.ENOTSUP, "Operation not supported")

    monkeypatch.setattr("course_triage.cli.fcntl.flock", unsupported)
    assert run_all(config, {}, llm=False) == EXIT_OK
    lock = config.data_dir / RUN_LOCK
    assert capsys.readouterr().err.startswith(
        f"Could not lock {lock} (Operation not supported); going on without it.\n"
    )
