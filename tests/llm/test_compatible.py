"""OpenAI-compatible providers through LlmClient (ADR 0025), against a fake API."""

import json
import sqlite3
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Literal

import anthropic
import pytest
from pydantic import BaseModel

from course_triage.llm import (
    CassetteMissing,
    LlmAuthError,
    LlmClient,
    LlmError,
    LlmRefused,
    LlmRequest,
    LlmTruncated,
    Mode,
)
from course_triage.llm import providers as providers_module
from course_triage.llm.compatible import SCHEMA_INSTRUCTION, Endpoint, params, request_hash
from course_triage.llm.providers import Prices
from course_triage.store import connect
from tests.llm.fake_openai import Completion, FakeOpenAI


class Verdict(BaseModel):
    level: Literal["red", "yellow", "white"]
    reason: str | None


ANSWER = '{"level": "red", "reason": "lecturer said it will be on the final"}'
SYSTEM = "You rate lecture sections."
PRICES = Prices(input=0.5, cached_input=0.05, output=2.0)
DEEPSEEK = Endpoint(
    "deepseek", "https://api.deepseek.com", "DEEPSEEK_API_KEY", "json_object", PRICES
)


def request(**overrides: object) -> LlmRequest[Verdict]:
    fields: dict[str, object] = {
        "purpose": "map",
        "model": "deepseek-v4-pro",
        "system": SYSTEM,
        "prompt": "Section 1: ...",
        "output_type": Verdict,
    }
    fields.update(overrides)
    return LlmRequest(**fields)  # type: ignore[arg-type]


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    conn = connect(tmp_path / "triage.db")
    yield conn
    conn.close()


def llm(
    conn: sqlite3.Connection,
    tmp_path: Path,
    fake: FakeOpenAI | None,
    mode: Mode = "auto",
    endpoint: Endpoint = DEEPSEEK,
) -> LlmClient:
    return LlmClient(
        conn,
        mode=mode,
        cassette_dir=tmp_path / "cassettes",
        endpoint=endpoint,
        openai_client=fake.client() if fake else None,
    )


def calls(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM llm_call ORDER BY id").fetchall()


# ---------------------------------------------------------------- the request


def test_json_schema_mode_lets_the_service_enforce_the_schema() -> None:
    body = params(request(), replace(DEEPSEEK, structured="json_schema"))
    assert body["messages"] == [
        {"role": "system", "content": SYSTEM},  # the prompt Claude gets, unchanged
        {"role": "user", "content": "Section 1: ..."},
    ]
    assert body["response_format"] == {
        "type": "json_schema",
        "json_schema": {
            "name": "Verdict",
            "strict": True,
            "schema": anthropic.transform_schema(Verdict),
        },
    }
    schema = body["response_format"]["json_schema"]["schema"]
    assert schema["additionalProperties"] is False
    assert schema["required"] == ["level", "reason"]  # strict: optional fields too
    assert body["max_completion_tokens"] == 16000
    assert "max_tokens" not in body and "store" not in body and "reasoning_effort" not in body


@pytest.mark.parametrize("structured", ["json_object", "prompt"])
def test_other_modes_put_the_schema_after_the_system_prompt(
    structured: Literal["json_object", "prompt"],
) -> None:
    body = params(request(), replace(DEEPSEEK, structured=structured))
    system = body["messages"][0]["content"]
    schema = json.dumps(anthropic.transform_schema(Verdict), ensure_ascii=False, indent=2)
    assert system == f"{SYSTEM}\n\n{SCHEMA_INSTRUCTION}\n{schema}"
    if structured == "json_object":
        assert body["response_format"] == {"type": "json_object"}
    else:
        assert "response_format" not in body


def test_effort_is_passed_through_as_it_is() -> None:
    assert params(request(effort="max"), DEEPSEEK)["reasoning_effort"] == "max"


def test_openrouter_only_passes_requests_to_providers_that_keep_no_data(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    openrouter = replace(DEEPSEEK, provider="openrouter", base_url="https://openrouter.ai/api/v1")
    assert "extra_body" not in params(request(), DEEPSEEK)
    fake = FakeOpenAI([Completion(ANSWER)])
    llm(conn, tmp_path, fake, endpoint=openrouter).call(request())
    assert fake.body()["provider"] == {"data_collection": "deny"}  # in the body the API gets


def test_the_hash_names_the_service() -> None:
    body = params(request(), DEEPSEEK)
    assert request_hash(body, DEEPSEEK) == request_hash(body, DEEPSEEK)
    other_host = replace(DEEPSEEK, base_url="https://example.com/v1")
    assert request_hash(body, other_host) != request_hash(body, DEEPSEEK)
    assert request_hash(body, replace(DEEPSEEK, provider="custom")) != request_hash(body, DEEPSEEK)


# ---------------------------------------------------------------- record, replay, cost


def test_record_then_replay_without_network_or_key(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    fake = FakeOpenAI(
        [Completion(ANSWER, prompt_tokens=1000, prompt_tokens_details={"cached_tokens": 200})]
    )
    result = llm(conn, tmp_path, fake, "record").call(request())
    assert result.output.level == "red"

    [path] = (tmp_path / "cassettes" / "deepseek").glob("*.json")
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["provider"] == "deepseek"
    assert saved["base_url"] == "https://api.deepseek.com"
    assert saved["request"] == fake.body()
    assert path.stem == request_hash(fake.body(), DEEPSEEK)

    replayed = llm(conn, tmp_path, None, "replay").call(request())
    assert replayed.output == result.output

    live, replay = calls(conn)
    assert live["provider"] == replay["provider"] == "deepseek"
    assert live["mode"] == "live" and replay["mode"] == "replay"
    assert (live["input_tokens"], live["cache_read_tokens"], live["output_tokens"]) == (
        800,
        200,
        200,
    )
    expected = (800 * 0.5 + 200 * 0.05 + 200 * 2.0) / 1_000_000
    assert live["cost_usd"] == pytest.approx(expected)
    assert replay["cost_usd"] == pytest.approx(expected)


def test_a_replay_needs_no_prices(conn: sqlite3.Connection, tmp_path: Path) -> None:
    """The cassette keeps what the call cost, so prices taken out of the config later do not
    stop a free replay, and the replay still reports the recorded cost."""
    fake = FakeOpenAI([Completion(ANSWER, prompt_tokens=1000)])
    llm(conn, tmp_path, fake, "record").call(request())
    replay = llm(conn, tmp_path, None, "replay", replace(DEEPSEEK, prices=None))
    assert replay.call(request()).output.level == "red"
    live, replayed = calls(conn)
    assert replayed["cost_usd"] == pytest.approx(live["cost_usd"]) and live["cost_usd"] > 0


def test_replay_needs_its_own_providers_cassette(conn: sqlite3.Connection, tmp_path: Path) -> None:
    fake = FakeOpenAI([Completion(ANSWER)])
    llm(conn, tmp_path, fake, "record").call(request())
    kimi = Endpoint("kimi", "https://api.moonshot.ai/v1", "MOONSHOT_API_KEY", "json_object", PRICES)
    with pytest.raises(CassetteMissing):
        llm(conn, tmp_path, None, "replay", kimi).call(request())


def test_custom_cassettes_are_kept_by_host(conn: sqlite3.Connection, tmp_path: Path) -> None:
    custom = Endpoint("custom", "https://llm.example.org/v1", "LLM_API_KEY", "prompt", PRICES)
    llm(conn, tmp_path, FakeOpenAI([Completion(ANSWER)]), "record", custom).call(request())
    assert len(list((tmp_path / "cassettes" / "llm.example.org").glob("*.json"))) == 1


@pytest.mark.parametrize(
    ("usage", "expected"),
    [
        ({"prompt_tokens_details": {"cached_tokens": 300}}, (700, 300, 0)),
        ({"usage_extra": {"prompt_cache_hit_tokens": 300}}, (700, 300, 0)),  # DeepSeek
        ({"usage_extra": {"cached_tokens": 300}}, (700, 300, 0)),  # Kimi
        ({"prompt_tokens_details": {"cache_write_tokens": 400}}, (600, 0, 400)),
        ({}, (1000, 0, 0)),
    ],
)
def test_cache_fields_of_each_service(
    conn: sqlite3.Connection,
    tmp_path: Path,
    usage: dict[str, object],
    expected: tuple[int, int, int],
) -> None:
    fake = FakeOpenAI([Completion(ANSWER, prompt_tokens=1000, **usage)])  # type: ignore[arg-type]
    llm(conn, tmp_path, fake).call(request())
    [row] = calls(conn)
    assert (row["input_tokens"], row["cache_read_tokens"], row["cache_write_tokens"]) == expected
    uncached, cached, written = expected
    # A cache write pays the input price: Chat Completions names no separate fee.
    cost = ((uncached + written) * 0.5 + cached * 0.05 + 200 * 2.0) / 1_000_000
    assert row["cost_usd"] == pytest.approx(cost)


def test_a_model_without_prices_is_refused_before_any_request(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    fake = FakeOpenAI([Completion(ANSWER)])
    client = llm(conn, tmp_path, fake, endpoint=replace(DEEPSEEK, prices=None))
    with pytest.raises(ValueError, match=r"no prices for 'deepseek-v4-pro' on 'deepseek'"):
        client.call(request())
    assert fake.requests == [] and calls(conn) == []


def test_evaluated_prices_are_used_unless_the_config_gives_its_own(
    conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    evaluated = Prices(input=1.0, cached_input=0.1, output=4.0)
    monkeypatch.setitem(providers_module.EVALUATED, ("deepseek", "deepseek-v4-pro"), evaluated)
    fake = FakeOpenAI([Completion(ANSWER), Completion(ANSWER)])
    llm(conn, tmp_path, fake, "record", replace(DEEPSEEK, prices=None)).call(request())
    llm(conn, tmp_path, fake, "record").call(request())
    by_table, by_config = calls(conn)
    assert by_table["cost_usd"] == pytest.approx((1000 * 1.0 + 200 * 4.0) / 1_000_000)
    assert by_config["cost_usd"] == pytest.approx((1000 * 0.5 + 200 * 2.0) / 1_000_000)


def test_the_requested_model_is_priced_when_the_service_names_a_version(
    conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(providers_module.EVALUATED, ("deepseek", "deepseek-v4-pro"), PRICES)
    fake = FakeOpenAI([Completion(ANSWER, model="deepseek-v4-pro-2026-11-01")])
    llm(conn, tmp_path, fake, endpoint=replace(DEEPSEEK, prices=None)).call(request())
    [row] = calls(conn)
    assert row["served_model"] == "deepseek-v4-pro-2026-11-01"
    assert row["cost_usd"] > 0


# ---------------------------------------------------------------- responses that cannot be used


@pytest.mark.parametrize(
    ("completion", "error", "message"),
    [
        (Completion(ANSWER, finish_reason="length"), LlmTruncated, "max_completion_tokens=16000"),
        (Completion(None, finish_reason="content_filter"), LlmRefused, "declined"),
        (Completion(None, refusal="I can't help with that."), LlmRefused, "declined"),
        (Completion(ANSWER, finish_reason="tool_calls"), LlmError, "ended with 'tool_calls'"),
        (Completion(ANSWER, finish_reason=None), LlmError, "ended with ''"),
        (Completion("  "), LlmError, "the response is empty"),
        (Completion('{"level": "purple", "reason": null}'), LlmError, "does not match"),
        (Completion("```json\n" + ANSWER + "\n```"), LlmError, "does not match"),
        (Completion(ANSWER, usage=False), LlmError, "reported no token usage"),
    ],
)
def test_unusable_responses_are_recorded_but_not_saved(
    conn: sqlite3.Connection,
    tmp_path: Path,
    completion: Completion,
    error: type[LlmError],
    message: str,
) -> None:
    with pytest.raises(error, match=message):
        llm(conn, tmp_path, FakeOpenAI([completion])).call(request())
    [row] = calls(conn)  # billed, so recorded
    assert row["provider"] == "deepseek" and row["mode"] == "live"
    assert not (tmp_path / "cassettes").exists()  # nothing to replay


def test_a_prompt_the_service_only_partly_read_is_an_error(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    """Ollama keeps the first 4k tokens of a long prompt and says nothing (decision 4)."""
    transcript = "and so the lecturer explains the next idea in more detail. " * 2000
    body = params(request(prompt=transcript), DEEPSEEK)
    chars = sum(len(m["content"]) for m in body["messages"])
    fake = FakeOpenAI([Completion(ANSWER, prompt_tokens=4096)])
    with pytest.raises(LlmError, match=r"read 4,096 prompt tokens of about .*raise num_ctx"):
        llm(conn, tmp_path, fake).call(request(prompt=transcript))
    assert len(calls(conn)) == 1

    # A tokenizer reading English at up to 8 characters a token is not mistaken for it.
    fake = FakeOpenAI([Completion(ANSWER, prompt_tokens=chars // 8 + 1)])
    assert llm(conn, tmp_path, fake).call(request(prompt=transcript)).output.level == "red"


def test_a_rejected_key_names_its_variable(conn: sqlite3.Connection, tmp_path: Path) -> None:
    fake = FakeOpenAI([Completion("invalid api key", status=401)])
    with pytest.raises(LlmAuthError, match="DEEPSEEK_API_KEY"):
        llm(conn, tmp_path, fake).call(request())
    assert calls(conn) == []  # nothing billed


def test_a_bad_request_suggests_the_prompt_mode(conn: sqlite3.Connection, tmp_path: Path) -> None:
    fake = FakeOpenAI([Completion("response_format is not supported", status=400)])
    with pytest.raises(LlmError, match=r'API error 400: .*set \[llm\] structured = "prompt"'):
        llm(conn, tmp_path, fake).call(request())
    # Any 400 gets the hint, so it says when it applies: the cause may be something else.
    fake = FakeOpenAI([Completion("context length exceeded", status=400)])
    with pytest.raises(LlmError, match=r"\(if this is about response_format, "):
        llm(conn, tmp_path, fake).call(request())

    fake = FakeOpenAI([Completion("bad request", status=400), Completion("down", status=503)])
    prompt_mode = replace(DEEPSEEK, structured="prompt")
    with pytest.raises(LlmError) as raised:
        llm(conn, tmp_path, fake, endpoint=prompt_mode).call(request())
    assert "structured" not in str(raised.value)
    with pytest.raises(LlmError, match="API error 503"):
        llm(conn, tmp_path, fake, endpoint=prompt_mode).call(request())


# ---------------------------------------------------------------- keys


def test_a_missing_key_names_its_variable(conn: sqlite3.Connection, tmp_path: Path) -> None:
    with pytest.raises(LlmError, match="DEEPSEEK_API_KEY is not set"):
        llm(conn, tmp_path, None).call(request())


def test_the_client_goes_to_the_configured_address(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    keyed = LlmClient(
        conn, mode="auto", cassette_dir=tmp_path, api_key="k", endpoint=DEEPSEEK
    )._openai(DEEPSEEK)
    assert str(keyed.base_url).rstrip("/") == "https://api.deepseek.com"
    assert keyed.api_key == "k"

    ollama = Endpoint("ollama", "http://localhost:11434/v1", None, "prompt", Prices(0, 0, 0))
    local = LlmClient(conn, mode="auto", cassette_dir=tmp_path, endpoint=ollama)._openai(ollama)
    assert str(local.base_url).rstrip("/") == "http://localhost:11434/v1"
