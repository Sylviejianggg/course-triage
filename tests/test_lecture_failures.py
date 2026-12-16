"""A lecture a step fails on says why, until that step succeeds on it (ADR 0029 decision 2)."""

import json
import sqlite3
from dataclasses import replace

import pytest

from course_triage import cli
from course_triage.cli import EXIT_FAILED, EXIT_OK, run_map, run_segment
from course_triage.config import Config, parse_llm
from tests.llm.fake_anthropic import FakeAnthropic, Reply
from tests.llm.fake_openai import Completion, FakeOpenAI
from tests.pipelines.test_segment import reference
from tests.test_cli import demo_config, segmented

__all__ = ["demo_config"]  # the fixture


def stored(config: Config) -> list[tuple[int, str, int | None, str]]:
    """(transcript, step, run, error) of every recorded failure."""
    conn = sqlite3.connect(config.db_path)
    rows = conn.execute(
        "SELECT transcript_id, step, run_id, error FROM lecture_failure"
        " ORDER BY transcript_id, step"
    ).fetchall()
    conn.close()
    return rows


def last_run_id(config: Config) -> int:
    conn = sqlite3.connect(config.db_path)
    run_id: int = conn.execute("SELECT max(id) FROM run").fetchone()[0]
    conn.close()
    return run_id


def good_segments() -> list[Reply]:
    return [Reply(json.dumps(reference(k).model_dump())) for k in ("w1l1", "w1l2")]


def test_a_failed_lecture_is_recorded_with_its_step_and_run(demo_config: Config) -> None:
    assert run_segment(demo_config, {}, mode="replay") == EXIT_FAILED
    run_id = last_run_id(demo_config)
    rows = stored(demo_config)
    assert [(t, step, run) for t, step, run, _ in rows] == [
        (1, "segment", run_id),
        (2, "segment", run_id),
    ]
    assert all(error.startswith("no cassette for this segment request") for *_, error in rows)


def test_the_next_failure_replaces_the_last_and_a_success_clears_it(
    demo_config: Config,
) -> None:
    assert run_segment(demo_config, {}, mode="replay") == EXIT_FAILED
    broken = FakeAnthropic([Reply("not json"), *good_segments()[1:]])
    assert run_segment(demo_config, {}, mode="auto", anthropic_client=broken.client()) == (
        EXIT_FAILED
    )
    assert stored(demo_config) == [
        (1, "segment", last_run_id(demo_config), "segment: response does not match the schema")
    ]
    fixed = FakeAnthropic(good_segments()[:1])
    assert run_segment(demo_config, {}, mode="record", anthropic_client=fixed.client()) == EXIT_OK
    assert stored(demo_config) == []


def test_a_lecture_held_back_by_its_marker_says_how_to_pay_again(demo_config: Config) -> None:
    """The marker decides that nothing is sent; the table only says so (ADR 0029)."""
    broken = FakeAnthropic([Reply("not json"), *good_segments()[1:]])
    assert run_segment(demo_config, {}, mode="auto", anthropic_client=broken.client()) == (
        EXIT_FAILED
    )
    unused = FakeAnthropic([])
    assert run_segment(demo_config, {}, mode="auto", anthropic_client=unused.client()) == (
        EXIT_FAILED
    )
    assert unused.requests == []
    [(_, step, _, error)] = stored(demo_config)
    assert step == "segment"
    assert error == "held back (it does not match the schema); --mode record pays again"


def test_an_unexpected_error_is_recorded_by_its_type_only(
    demo_config: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Its message can quote anything, course content too: the terminal shows it, the database
    keeps only what kind of error it was."""

    def boom(*_: object, **__: object) -> str:
        raise KeyError("a line of the transcript")

    monkeypatch.setattr(cli, "segment_one", boom)
    assert run_segment(demo_config, {}, mode="replay") == EXIT_FAILED
    assert "a line of the transcript" in capsys.readouterr().err
    assert {error for *_, error in stored(demo_config)} == {"unexpected error (KeyError)"}


def test_each_step_keeps_its_own_failure(demo_config: Config) -> None:
    segmented(demo_config)
    assert run_map(demo_config, {}, mode="replay") == EXIT_FAILED
    assert [(t, step) for t, step, *_ in stored(demo_config)] == [(1, "map"), (2, "map")]


def test_a_step_whose_result_was_stored_is_not_recorded_as_failed(
    demo_config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An error after the step's own write (its summary for the terminal) fails the run, but
    the lecture has its result and is not tried again: a failure kept for it would never go."""

    def boom(*_: object) -> list[int]:
        raise IndexError("after the sections were stored")

    monkeypatch.setattr(cli, "possible_graded", boom)
    fake = FakeAnthropic(good_segments())
    assert run_segment(demo_config, {}, mode="auto", anthropic_client=fake.client()) == (
        EXIT_FAILED
    )
    assert stored(demo_config) == []


ECHO = "a line of the transcript"  # what a service might quote back from the request


def test_what_a_service_said_is_shown_but_not_stored(
    demo_config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    """Its words can quote the request: the terminal shows them, the database keeps only the
    program's own (ADR 0029 decision 2)."""
    fake = FakeAnthropic([Reply(f"bad request: {ECHO}", status=400)] * 2)
    assert run_segment(demo_config, {}, mode="auto", anthropic_client=fake.client()) == (
        EXIT_FAILED
    )
    assert ECHO in capsys.readouterr().err
    assert {error for *_, error in stored(demo_config)} == {"segment: API error 400"}


def test_what_another_provider_said_is_shown_but_not_stored(
    demo_config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    llm = parse_llm(
        {
            "provider": "deepseek",
            "models": {"segment": "deepseek-v4-pro"},
            "prices": {"input": 0.5, "output": 2.0},
        }
    )
    config = replace(demo_config, llm=llm)
    env = {"DEEPSEEK_API_KEY": "fake"}
    refused = Completion(f"content check: {ECHO}", status=400)
    reported = Completion(None, error={"message": f"upstream failed on {ECHO}"})
    fake = FakeOpenAI([refused, reported])
    assert run_segment(config, env, mode="auto", openai_client=fake.client()) == EXIT_FAILED
    assert capsys.readouterr().err.count(ECHO) == 2
    assert [error for *_, error in stored(config)] == [
        "segment: deepseek API error 400",
        "segment: deepseek reported an error",
    ]


def test_a_failure_that_cannot_be_stored_stops_the_run(
    demo_config: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """As any error of the database: the next lecture's paid reply could not be recorded
    either. The lecture's own error is said before."""

    def full(*_: object) -> None:
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(cli, "record_failure", full)
    with pytest.raises(sqlite3.OperationalError):
        run_segment(demo_config, {}, mode="replay")
    err = capsys.readouterr().err
    assert "DEMO1000 w1l1: no cassette" in err
    assert "w1l2" not in err
    conn = sqlite3.connect(demo_config.db_path)
    last = conn.execute("SELECT status, error FROM run ORDER BY id DESC LIMIT 1").fetchone()
    conn.close()
    assert last == ("failed", "unexpected error")
