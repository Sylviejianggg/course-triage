import json
import re
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Literal

import pytest
from pydantic import BaseModel

from course_triage.llm import (
    BudgetExceeded,
    CassetteMissing,
    LlmAuthError,
    LlmClient,
    LlmError,
    LlmRefused,
    LlmRequest,
    LlmTruncated,
    Mode,
)
from course_triage.llm.client import FALLBACK_BETA
from course_triage.llm.models import cost_usd
from course_triage.store import connect, transaction, utc_now
from course_triage.store.llm_calls import LlmCall, Spend, add_llm_call, live_spend, spend_by_purpose
from tests.llm.fake_anthropic import FakeAnthropic, Reply


class Verdict(BaseModel):
    level: Literal["red", "yellow", "white"]
    reason: str


ANSWER = '{"level": "red", "reason": "lecturer said it will be on the final"}'


def request(**overrides: object) -> LlmRequest[Verdict]:
    fields: dict[str, object] = {
        "purpose": "map",
        "model": "claude-sonnet-5-5",
        "system": "You rate lecture sections.",
        "prompt": "Section 1: ...",
        "output_type": Verdict,
        "effort": "medium",
    }
    fields.update(overrides)
    return LlmRequest(**fields)  # type: ignore[arg-type]


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    conn = connect(tmp_path / "triage.db")
    yield conn
    conn.close()


@pytest.fixture
def fake() -> FakeAnthropic:
    return FakeAnthropic()


def llm(
    conn: sqlite3.Connection, tmp_path: Path, fake: FakeAnthropic | None, mode: Mode
) -> LlmClient:
    return LlmClient(
        conn,
        mode=mode,
        cassette_dir=tmp_path / "cassettes",
        anthropic_client=fake.client() if fake else None,
    )


def calls(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM llm_call ORDER BY id").fetchall()


def test_record_then_replay_without_network_or_key(
    conn: sqlite3.Connection, tmp_path: Path, fake: FakeAnthropic
) -> None:
    fake.replies.append(Reply(ANSWER, input_tokens=45_000, output_tokens=15_000))
    live = llm(conn, tmp_path, fake, "auto").call(request())
    assert live.output == Verdict(level="red", reason="lecturer said it will be on the final")
    assert len(fake.requests) == 1

    replayed = llm(conn, tmp_path, None, "replay").call(request())  # no client, no key
    assert replayed.output == live.output
    rows = calls(conn)
    assert [r["mode"] for r in rows] == ["live", "replay"]
    # The design's estimate for one lecture: 45k in + 15k out on Sonnet = $0.24.
    assert rows[0]["cost_usd"] == pytest.approx(0.24)
    assert rows[1]["cost_usd"] == rows[0]["cost_usd"]
    assert live_spend(conn, utc_now()[:7]) == pytest.approx(0.24)  # replays are free
    # What the responses cost, replayed or not: the demo's cost table.
    assert spend_by_purpose(conn) == [Spend("map", 2, 90_000, 30_000, pytest.approx(0.48))]


def test_cassette_is_readable_json(
    conn: sqlite3.Connection, tmp_path: Path, fake: FakeAnthropic
) -> None:
    fake.replies.append(Reply(ANSWER))
    req = request()
    llm(conn, tmp_path, fake, "record").call(req)
    saved = json.loads((tmp_path / "cassettes" / f"{req.hash()}.json").read_text())
    assert saved["request"]["messages"] == [{"role": "user", "content": "Section 1: ..."}]
    assert saved["response"]["output"]["level"] == "red"
    assert saved["response"]["usage"][0]["model"] == "claude-sonnet-5-5"


def test_request_shape(conn: sqlite3.Connection, tmp_path: Path, fake: FakeAnthropic) -> None:
    fake.replies += [Reply(ANSWER), Reply(ANSWER, model="claude-haiku-4-5")]
    client = llm(conn, tmp_path, fake, "record")
    client.call(request())
    body, headers = fake.body(0), fake.requests[0].headers
    assert body["model"] == "claude-sonnet-5-5"
    assert body["fallbacks"] == "default"
    assert FALLBACK_BETA in headers["anthropic-beta"]
    assert body["output_config"]["effort"] == "medium"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["stream"] is True

    client.call(request(model="claude-haiku-4-5", effort=None))
    body, headers = fake.body(1), fake.requests[1].headers
    assert "fallbacks" not in body and "anthropic-beta" not in headers
    assert "effort" not in body["output_config"]


@pytest.mark.parametrize(
    "damage",
    [
        lambda text: text[: len(text) // 2],  # cut off: not JSON
        lambda text: text.replace('"red"', '"crimson"'),  # breaks the schema
        lambda text: text.replace('"usage"', '"usage_gone"'),  # a field is missing
        lambda text: "[]",  # not an object
        lambda text: text.replace('"served_model"', '"served_gone"'),  # read when recording
        lambda text: re.sub(r'"stop_reason": *"[a-z_]*"', '"stop_reason": 7', text),
        lambda text: re.sub(r'"output_tokens": (\d+)', r'"output_tokens": "\1"', text),
        lambda text: re.sub(r'"input_tokens": \d+', '"input_tokens": -5', text),
    ],
)
def test_a_damaged_cassette_is_an_llm_error(
    conn: sqlite3.Connection, tmp_path: Path, fake: FakeAnthropic, damage: Callable[[str], str]
) -> None:
    # An LlmError fails this lecture alone; anything else stopped every lecture after it.
    fake.replies.append(Reply(ANSWER))
    req = request()
    llm(conn, tmp_path, fake, "record").call(req)
    path = tmp_path / "cassettes" / f"{req.hash()}.json"
    path.write_text(damage(path.read_text(encoding="utf-8")), encoding="utf-8")
    with pytest.raises(LlmError, match=f"map: cassette {req.hash()[:12]} cannot be read"):
        llm(conn, tmp_path, None, "replay").call(req)
    assert [r["mode"] for r in calls(conn)] == ["live"]  # nothing recorded for the replay


def test_replay_mode_never_calls_the_api(conn: sqlite3.Connection, tmp_path: Path) -> None:
    with pytest.raises(CassetteMissing, match="map request"):
        llm(conn, tmp_path, None, "replay").call(request())
    assert calls(conn) == []


def test_record_mode_ignores_an_existing_cassette(
    conn: sqlite3.Connection, tmp_path: Path, fake: FakeAnthropic
) -> None:
    fake.replies += [Reply(ANSWER), Reply('{"level": "white", "reason": "chit-chat"}')]
    llm(conn, tmp_path, fake, "auto").call(request())
    assert llm(conn, tmp_path, fake, "record").call(request()).output.level == "white"
    assert llm(conn, tmp_path, None, "replay").call(request()).output.level == "white"


def test_budget_stops_live_calls(
    conn: sqlite3.Connection, tmp_path: Path, fake: FakeAnthropic
) -> None:
    def spent(cost: float, started_at: str, mode: str = "live") -> None:
        with transaction(conn):
            add_llm_call(
                conn,
                LlmCall(
                    None,
                    "map",
                    "m",
                    "m",
                    mode,
                    "0" * 64,
                    "end_turn",
                    0,
                    0,
                    0,
                    0,
                    cost,
                    started_at,
                    0,
                ),
            )

    spent(25.0, "1999-01-15T00:00:00Z")  # another month
    spent(100.0, utc_now(), mode="replay")  # replays cost nothing
    spent(29.999, utc_now())
    fake.replies.append(Reply(ANSWER))  # costs $0.004
    llm(conn, tmp_path, fake, "auto").call(request())  # $29.999 < $30: allowed

    with pytest.raises(BudgetExceeded, match=r"\$30\.00"):
        llm(conn, tmp_path, fake, "record").call(request(prompt="another section"))
    assert len(fake.requests) == 1
    # A replay is still fine over budget.
    assert llm(conn, tmp_path, None, "replay").call(request()).output.level == "red"


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        (
            Reply("", stop_reason="refusal", stop_details={"type": "refusal", "category": "cyber"}),
            LlmRefused,
        ),
        (Reply('{"level": "re', stop_reason="max_tokens"), LlmTruncated),
    ],
)
def test_incomplete_responses_are_recorded_but_not_saved(
    conn: sqlite3.Connection,
    tmp_path: Path,
    fake: FakeAnthropic,
    reply: Reply,
    error: type[Exception],
) -> None:
    fake.replies.append(reply)
    with pytest.raises(error):
        llm(conn, tmp_path, fake, "auto").call(request())
    assert [r["stop_reason"] for r in calls(conn)] == [reply.stop_reason]  # it was billed
    assert [p.suffix for p in (tmp_path / "cassettes").iterdir()] == [".failed"]


def test_fallback_is_billed_per_model(
    conn: sqlite3.Connection, tmp_path: Path, fake: FakeAnthropic
) -> None:
    fake.replies.append(
        Reply(
            ANSWER,
            model="claude-sonnet-5",
            iterations=[
                {
                    "type": "message",
                    "model": "claude-sonnet-5-5",
                    "input_tokens": 1000,
                    "output_tokens": 50,
                },
                {
                    "type": "fallback_message",
                    "model": "claude-sonnet-5",
                    "input_tokens": 1000,
                    "output_tokens": 200,
                },
            ],
        )
    )
    llm(conn, tmp_path, fake, "auto").call(request())
    row = calls(conn)[0]
    assert (row["requested_model"], row["served_model"]) == ("claude-sonnet-5-5", "claude-sonnet-5")
    assert (row["input_tokens"], row["output_tokens"]) == (2000, 250)
    assert row["cost_usd"] == pytest.approx(
        cost_usd("claude-sonnet-5-5", 1000, 50, 0, 0) + cost_usd("claude-sonnet-5", 1000, 200, 0, 0)
    )


def test_unknown_models_and_options_are_refused_before_any_request(
    conn: sqlite3.Connection, tmp_path: Path, fake: FakeAnthropic
) -> None:
    client = llm(conn, tmp_path, fake, "auto")
    with pytest.raises(ValueError, match="unknown model"):
        client.call(request(model="claude-imaginary-9"))
    with pytest.raises(ValueError, match="does not accept an effort"):
        client.call(request(model="claude-haiku-4-5", effort="high"))
    assert fake.requests == []


def test_live_call_needs_a_key(conn: sqlite3.Connection, tmp_path: Path) -> None:
    with pytest.raises(LlmError, match="ANTHROPIC_API_KEY"):
        llm(conn, tmp_path, None, "auto").call(request())


def test_request_hash() -> None:
    assert request().hash() == request().hash()
    assert request(prompt="other").hash() != request().hash()
    assert request(effort="high").hash() != request().hash()

    class OtherVerdict(BaseModel):
        level: str

    assert request(output_type=OtherVerdict).hash() != request().hash()


def test_cost_math() -> None:
    assert cost_usd("claude-sonnet-5-5", 1_000_000, 1_000_000, 0, 0) == pytest.approx(12.0)
    assert cost_usd("claude-haiku-4-5", 0, 0, 1_000_000, 1_000_000) == pytest.approx(0.10 + 1.25)


def test_output_that_breaks_the_schema_is_an_error(
    conn: sqlite3.Connection, tmp_path: Path, fake: FakeAnthropic
) -> None:
    fake.replies.append(Reply('{"level": "purple", "reason": "?"}'))
    with pytest.raises(LlmError, match="does not match the schema"):
        llm(conn, tmp_path, fake, "auto").call(request())
    assert len(calls(conn)) == 1
    assert [p.suffix for p in (tmp_path / "cassettes").iterdir()] == [".failed"]


def test_a_rejected_key_is_its_own_error(conn: sqlite3.Connection, tmp_path: Path) -> None:
    fake = FakeAnthropic(
        [Reply("invalid x-api-key", status=401, error_type="authentication_error")]
    )
    with pytest.raises(LlmAuthError, match=r"put a new key in \.env"):
        llm(conn, tmp_path, fake, "record").call(request())
    assert calls(conn) == []  # nothing was billed


def test_other_api_errors_are_llm_errors(conn: sqlite3.Connection, tmp_path: Path) -> None:
    fake = FakeAnthropic(
        [Reply("Your credit balance is too low", status=400, error_type="invalid_request_error")]
    )
    with pytest.raises(LlmError, match=r"API error 400: .*credit balance is too low"):
        llm(conn, tmp_path, fake, "record").call(request())


# ------------------------------------------------------------------ prices


def test_haiku_5_5_is_priced_by_prompt_length() -> None:
    # Up to 100k prompt tokens: $0.10 in, $0.50 out per MTok.
    assert cost_usd("claude-haiku-5-5", 100_000, 10_000, 0, 0) == pytest.approx(0.015)
    # Over it, the whole request pays $0.50 / $2.50.
    assert cost_usd("claude-haiku-5-5", 100_001, 10_000, 0, 0) == pytest.approx(0.0750005)
    # Cache reads and writes count towards the prompt length.
    short = cost_usd("claude-haiku-5-5", 60_000, 0, 30_000, 0)
    long = cost_usd("claude-haiku-5-5", 60_000, 0, 30_000, 20_000)
    assert short == pytest.approx(0.006 + 0.0003)
    assert long == pytest.approx(0.03 + 0.0015 + 20_000 * 0.625 / 1e6)


def test_sonnet_5_5_cache_hits_are_a_twentieth_of_input() -> None:
    assert cost_usd("claude-sonnet-5-5", 0, 0, 1_000_000, 0) == pytest.approx(0.10)


@pytest.mark.parametrize(
    ("reply", "why"),
    [
        (Reply('{"level": "re', stop_reason="max_tokens"), "cut off"),
        (
            Reply("", stop_reason="refusal", stop_details={"type": "refusal", "category": "cyber"}),
            "declined",
        ),
        (Reply('{"level": "crimson", "reason": "x"}'), "schema"),
    ],
    ids=["truncated", "refused", "bad-json"],
)
def test_a_paid_reply_that_failed_is_not_paid_for_again_in_auto(
    conn: sqlite3.Connection, tmp_path: Path, fake: FakeAnthropic, reply: Reply, why: str
) -> None:
    """A truncated, refused or invalid reply was billed and left no cassette, so the next
    scheduled run (auto) sent the same request and paid again, every run until the budget ran
    out. Paying again is the user's call: record."""
    fake.replies += [reply, Reply(ANSWER)]
    with pytest.raises(LlmError):
        llm(conn, tmp_path, fake, "auto").call(request())
    with pytest.raises(LlmError, match=f"{why}.*mode 'record'"):
        llm(conn, tmp_path, fake, "auto").call(request())
    assert len(fake.requests) == 1  # not sent again
    assert llm(conn, tmp_path, fake, "record").call(request()).output.level == "red"
    assert len(fake.requests) == 2
    # Answered now: auto replays it.
    assert llm(conn, tmp_path, None, "auto").call(request()).output.level == "red"


def test_a_fallback_to_a_model_without_prices_is_still_billed(
    conn: sqlite3.Connection,
    tmp_path: Path,
    fake: FakeAnthropic,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A fallback model missing from the price table raised after the call was paid for:
    nothing recorded, no cassette, and the next run paid again. It is
    priced as the model asked for, with a warning."""
    fake.replies.append(Reply(ANSWER, model="claude-unlisted-fallback"))
    result = llm(conn, tmp_path, fake, "auto").call(request())
    row = calls(conn)[0]
    assert row["served_model"] == "claude-unlisted-fallback"
    assert row["cost_usd"] > 0
    assert "claude-unlisted-fallback" in capsys.readouterr().err
    assert result.output.level == "red"
    assert llm(conn, tmp_path, None, "replay").call(request()).output.level == "red"


def test_a_cassette_deleted_to_ask_again_is_asked_again_in_auto(
    conn: sqlite3.Connection, tmp_path: Path, fake: FakeAnthropic
) -> None:
    """Only a failed reply is held back: a good answer whose cassette was deleted is asked for
    again, as before."""
    fake.replies += [Reply(ANSWER), Reply(ANSWER)]
    req = request()
    llm(conn, tmp_path, fake, "auto").call(req)
    (tmp_path / "cassettes" / f"{req.hash()}.json").unlink()
    assert llm(conn, tmp_path, fake, "auto").call(req).output.level == "red"
    assert len(fake.requests) == 2
    assert list((tmp_path / "cassettes").glob("*.failed")) == []


def test_a_failed_reply_that_cannot_be_noted_is_still_its_own_error(
    conn: sqlite3.Connection,
    tmp_path: Path,
    fake: FakeAnthropic,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A full disk or read-only folder must not turn one lecture's truncation into an OSError
    that stops the step for every other lecture."""
    fake.replies.append(Reply('{"level": "re', stop_reason="max_tokens"))

    def full(*args: object, **kwargs: object) -> int:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "write_text", full)
    with pytest.raises(LlmTruncated):
        llm(conn, tmp_path, fake, "auto").call(request())
    assert "No space left on device" in capsys.readouterr().err
