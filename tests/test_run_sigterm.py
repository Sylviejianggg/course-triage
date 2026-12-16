"""launchd stops a scheduled run with SIGTERM: the run's records must still be finished, or
`status` shows it running for ever."""

import os
import signal
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from course_triage.cli import EXIT_OK, main
from course_triage.demo.build import write_inbox

# Runs `course-triage` with one step replaced by one that hangs, as a slow sync or a long
# model call would. Nothing leaves the machine: the step that would is the one replaced.
# What else goes wrong once the run is stopped (argv[2]):
# - "again": a second SIGTERM while the step records itself as failed, as when both the run
#   and a wrapper around it (`uv run`) are sent one
# - "locked": recording the step as failed fails (another process holds the database)
# - "in-transaction": the stop came just after a transaction began, before it could roll back
DRIVER = """
import os, signal, sqlite3, sys, time
import course_triage.cli as cli

then = sys.argv[2]
hung = []

def hang(*args, **kwargs):
    hung.append(True)
    if then == "in-transaction":
        args[0].execute("BEGIN IMMEDIATE")
    print("ready", flush=True)
    time.sleep(60)

finish_run = cli.finish_run

def finish_run_then(*args, **kwargs):
    if hung and then == "again":
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(0.2)
    if hung and then == "locked":
        raise sqlite3.OperationalError("database is locked")
    finish_run(*args, **kwargs)

setattr(cli, sys.argv[1], hang)
cli.finish_run = finish_run_then
sys.exit(cli.main(sys.argv[3:]))
"""


def stopped_run(
    tmp_path: Path, hang: str, *run_args: str, then: str = "nothing"
) -> tuple[int, list[tuple[str, str]]]:
    """Start a run, SIGTERM it once ``hang`` is reached; its exit code and its run rows."""
    config = tmp_path / "config.toml"
    config.write_text('data_dir = "data"\n\n[[courses]]\ncode = "DEMO1000"\nterm = "T1"\n')
    write_inbox(tmp_path / "data" / "inbox" / "DEMO1000")
    args = ["--config", str(config), "--env", str(tmp_path / "none.env"), "run", *run_args]
    env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}
    child = subprocess.Popen(
        [sys.executable, "-c", DRIVER, hang, then, *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        env=env,
    )
    try:
        assert child.stdout is not None
        for line in child.stdout:
            if line == "ready\n":
                break
        else:
            pytest.fail("the run ended before reaching the step that hangs")
        child.send_signal(signal.SIGTERM)
        code = child.wait(timeout=30)
    finally:
        child.kill()
        child.wait()
    conn = sqlite3.connect(tmp_path / "data" / "triage.db")
    rows = conn.execute("SELECT command, status FROM run ORDER BY id").fetchall()
    unfinished = conn.execute("SELECT count(*) FROM run WHERE finished_at IS NULL").fetchone()
    conn.close()
    assert unfinished == (0,)
    return code, rows


def test_a_run_stopped_during_the_sync_is_recorded_as_failed(tmp_path: Path) -> None:
    code, rows = stopped_run(tmp_path, "sync_sources", "--no-llm")
    assert code == 128 + signal.SIGTERM
    assert rows == [("sync", "failed")]  # and no later step started


def test_a_run_stopped_during_a_model_call_is_recorded_as_failed(tmp_path: Path) -> None:
    code, rows = stopped_run(tmp_path, "segment_one")
    assert code == 128 + signal.SIGTERM
    assert rows == [("sync", "succeeded"), ("segment", "failed")]


@pytest.mark.parametrize("then", ["again", "locked", "in-transaction"])
def test_a_stopped_run_is_recorded_whatever_else_goes_wrong(tmp_path: Path, then: str) -> None:
    code, rows = stopped_run(tmp_path, "segment_one", then=then)
    assert code == 128 + signal.SIGTERM
    assert rows == [("sync", "succeeded"), ("segment", "failed")]


def test_a_run_stopped_before_its_step_can_catch_it_is_recorded_as_failed(
    tmp_path: Path,
) -> None:
    """Between recording a step as started and the code that records it as failed (here,
    setting up the LLM client), a SystemExit would pass by: the run entry finishes it."""
    code, rows = stopped_run(tmp_path, "LlmClient")
    assert code == 128 + signal.SIGTERM
    assert rows == [("sync", "succeeded"), ("segment", "failed")]


def test_the_handler_is_put_back_after_the_run(tmp_path: Path) -> None:
    """Only a run is stopped this way; whatever handled SIGTERM before handles it again."""
    config = tmp_path / "config.toml"
    config.write_text('data_dir = "data"\n\n[[courses]]\ncode = "DEMO1000"\nterm = "T1"\n')
    before = signal.getsignal(signal.SIGTERM)
    args = ["--config", str(config), "--env", str(tmp_path / "none.env"), "run", "--no-llm"]
    assert main(args) == EXIT_OK
    assert signal.getsignal(signal.SIGTERM) is before
