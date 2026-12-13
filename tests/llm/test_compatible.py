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
    # In the body the API gets. require_parameters: only providers that take every parameter
    # sent, so the JSON schema is never dropped in silence by one that does not know it.
    assert fake.body()["provider"] == {"data_collection": "deny", "require_parameters": True}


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
    # Nothing to replay. A reply that would come back the same is held back from auto.
    held = error is not LlmError or message == "does not match"
    left = [p.suffix for p in (tmp_path / "cassettes").rglob("*") if p.is_file()]
    assert left == ([".failed"] if held else [])


@pytest.mark.parametrize(
    ("finish_reason", "error", "message"),
    [
        ("sensitive", LlmRefused, r"the model declined \(sensitive\)"),
        (
            "model_context_window_exceeded",
            LlmError,
            r"the lecture is too long for the model's context window: choose a model",
        ),
    ],
)
def test_glms_own_finish_reasons_say_what_happened(
    conn: sqlite3.Connection,
    tmp_path: Path,
    finish_reason: str,
    error: type[LlmError],
    message: str,
) -> None:
    """GLM ends a reply its safety check stopped with "sensitive", and one that ran past the
    context window with "model_context_window_exceeded": a refusal and a lecture too long for
    the model, not an unexplained ending."""
    fake = FakeOpenAI([Completion(None, finish_reason=finish_reason)])
    with pytest.raises(error, match=message):
        llm(conn, tmp_path, fake).call(request())
    assert len(calls(conn)) == 1
    left = [p.suffix for p in (tmp_path / "cassettes").rglob("*") if p.is_file()]
    assert left == ([".failed"] if error is LlmRefused else [])  # a refusal is held back


def test_eos_is_a_normal_end(conn: sqlite3.Connection, tmp_path: Path) -> None:
    """SiliconFlow lists "eos" beside "stop" as a finish reason: a finished answer, already paid
    for, is used rather than thrown away."""
    fake = FakeOpenAI([Completion(ANSWER, finish_reason="eos")])
    assert llm(conn, tmp_path, fake).call(request()).output.level == "red"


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


# ---------------------------------------------------------------- a free tier running out


@pytest.mark.parametrize(
    ("status", "body", "cause", "advice"),
    [
        (429, "Rate limit reached for requests", "too many requests", "wait a minute"),
        (402, "Insufficient Balance", "out of credit", "top up"),
        (404, "The model `nope-1` does not exist", "no such model", "--model"),
        (400, "Model Not Exist", "no such model", "--model"),
        (
            400,
            "This model's maximum context length is 65536 tokens",
            "too long for the model's context window",
            "longer context",
        ),
    ],
)
def test_a_refused_request_says_which_provider_why_and_what_to_do(
    conn: sqlite3.Connection,
    tmp_path: Path,
    status: int,
    body: str,
    cause: str,
    advice: str,
) -> None:
    """A free tier's rate limit, an empty balance, a model name the service does not know and a
    lecture longer than the model's context each fail the call with the service's own words,
    which service said it, what it means and what to do; nothing is billed or saved."""
    fake = FakeOpenAI([Completion(body, status=status)])
    with pytest.raises(LlmError) as raised:
        llm(conn, tmp_path, fake).call(request())
    message = str(raised.value)
    assert message.startswith(f"map: deepseek (https://api.deepseek.com) API error {status}: ")
    assert body in message and cause in message and advice in message
    assert "Error code:" not in message  # the service's words, not the SDK's dump of its body
    assert calls(conn) == [] and not (tmp_path / "cassettes").exists()


GLM = replace(DEEPSEEK, provider="glm", base_url="https://api.z.ai/api/paas/v4")
QWEN = replace(
    DEEPSEEK, provider="qwen", base_url="https://dashscope.aliyuncs.com/compatible-mode/v1"
)
SILICONFLOW = replace(DEEPSEEK, provider="siliconflow", base_url="https://api.siliconflow.com/v1")


@pytest.mark.parametrize(
    ("endpoint", "body", "said"),
    [
        (
            GLM,
            {"error": {"code": "1301", "message": "Content may be unsafe or sensitive."}},
            "Content may be unsafe or sensitive. (code 1301)",
        ),
        (
            QWEN,
            {
                "error": {
                    "code": "data_inspection_failed",
                    "message": "Input or output data may contain inappropriate content.",
                    "type": "data_inspection_failed",
                    "param": None,
                }
            },
            "Input or output data may contain inappropriate content.",
        ),
        (
            DEEPSEEK,
            {"error": {"message": "Content Exists Risk", "type": "invalid_request_error"}},
            "Content Exists Risk",
        ),
    ],
    ids=["glm-1301", "qwen-data-inspection", "deepseek-content-risk"],
)
def test_a_request_the_content_check_stopped_is_a_refusal(
    conn: sqlite3.Connection,
    tmp_path: Path,
    endpoint: Endpoint,
    body: dict[str, object],
    said: str,
) -> None:
    """GLM, Alibaba and DeepSeek answer a transcript their content check stops with a 400, not a
    finish reason: it is a refusal, said as one, and not blamed on response_format."""
    fake = FakeOpenAI([Completion(None, status=400, error_body=body)])
    with pytest.raises(LlmRefused) as raised:
        llm(conn, tmp_path, fake, endpoint=endpoint).call(request())
    message = str(raised.value)
    assert message.startswith(f"map: {endpoint.provider} ({endpoint.base_url}) API error 400: ")
    assert said in message
    assert "content check" in message and "response_format" not in message
    assert calls(conn) == [] and not (tmp_path / "cassettes").exists()


@pytest.mark.parametrize(
    ("endpoint", "status", "body", "cause", "advice"),
    [
        (
            GLM,
            400,
            {"error": {"code": "1211", "message": "模型不存在"}},
            "no such model",
            "--model",
        ),
        (
            SILICONFLOW,
            400,
            {"code": 20012, "message": "Model does not exist. Please check it carefully."},
            "no such model",
            "--model",
        ),
        (
            GLM,
            400,
            {"error": {"code": "1261", "message": "Prompt 超长"}},
            "too long for the model's context window",
            "longer context",
        ),
        (
            QWEN,
            400,
            {
                "error": {
                    "code": "InternalError.Algo.InvalidParameter",
                    "message": "Range of input length should be [1, 98304]",
                }
            },
            "too long for the model's context window",
            "longer context",
        ),
        (
            GLM,
            429,
            {
                "error": {
                    "code": "1113",
                    "message": "Insufficient balance or no resource package. Please recharge.",
                }
            },
            "out of credit",
            "top up",
        ),
    ],
    ids=["glm-1211", "siliconflow-20012", "glm-1261", "qwen-input-length", "glm-1113"],
)
def test_a_services_own_error_code_says_what_went_wrong(
    conn: sqlite3.Connection,
    tmp_path: Path,
    endpoint: Endpoint,
    status: int,
    body: dict[str, object],
    cause: str,
    advice: str,
) -> None:
    """GLM's China site answers in Chinese and Alibaba in its own words, so the code tells an
    unknown model, a lecture too long and an empty balance apart: GLM sends the last as a 429,
    which "wait a minute" would not fix."""
    fake = FakeOpenAI([Completion(None, status=status, error_body=body)])
    with pytest.raises(LlmError) as raised:
        llm(conn, tmp_path, fake, endpoint=endpoint).call(request())
    message = str(raised.value)
    assert message.startswith(f"map: {endpoint.provider} ({endpoint.base_url}) API error {status}")
    assert cause in message and advice in message
    assert "wait a minute" not in message
    assert calls(conn) == [] and not (tmp_path / "cassettes").exists()


@pytest.mark.parametrize(
    ("endpoint", "body", "cause", "advice"),
    [
        (
            SILICONFLOW,
            {"message": "Permission denied", "data": None},  # the FAQ gives no code or words
            "not allowed",
            "identity verification",
        ),
        (
            QWEN,
            {
                "error": {
                    "code": "Arrearage",
                    "message": "Access denied, please make sure your account is in good standing.",
                }
            },
            "out of credit",
            "top up",
        ),
        (
            QWEN,
            {
                "error": {
                    "code": "AllocationQuota.FreeTierOnly",
                    "message": "The free tier of the model has been exhausted.",
                }
            },
            "free quota",
            "free-tier-only",
        ),
    ],
    ids=["siliconflow-verification", "qwen-arrearage", "qwen-free-tier-only"],
)
def test_a_forbidden_request_says_what_the_account_needs(
    conn: sqlite3.Connection,
    tmp_path: Path,
    endpoint: Endpoint,
    body: dict[str, object],
    cause: str,
    advice: str,
) -> None:
    """A 403 is about the account, not the request: SiliconFlow wants identity verification for
    some models, Alibaba refuses an overdue account or one set to stop at the free tier."""
    fake = FakeOpenAI([Completion(None, status=403, error_body=body)])
    with pytest.raises(LlmError) as raised:
        llm(conn, tmp_path, fake, endpoint=endpoint).call(request())
    message = str(raised.value)
    assert message.startswith(f"map: {endpoint.provider} ({endpoint.base_url}) API error 403")
    assert cause in message and advice in message
    assert calls(conn) == [] and not (tmp_path / "cassettes").exists()


OPENROUTER = replace(DEEPSEEK, provider="openrouter", base_url="https://openrouter.ai/api/v1")
FREE_MODELS_PER_DAY = {"code": 429, "message": "Rate limit exceeded: free-models-per-day"}


@pytest.mark.parametrize(
    "completion",
    [
        Completion(None, error=FREE_MODELS_PER_DAY, usage=False),
        Completion(None, error=FREE_MODELS_PER_DAY),
        Completion('{"level": "re', finish_reason="error", choice_error=FREE_MODELS_PER_DAY),
    ],
    ids=["no-choices-no-usage", "no-choices", "in-the-choice"],
)
def test_an_error_reported_with_status_200_is_the_services_error(
    conn: sqlite3.Connection, tmp_path: Path, completion: Completion
) -> None:
    """OpenRouter answers 200 when a request fails after the headers went out, with the error in
    the body: what went wrong is in the service's own words, not "no token usage" or "ended
    with 'error'", and nothing is saved."""
    with pytest.raises(LlmError) as raised:
        llm(conn, tmp_path, FakeOpenAI([completion]), endpoint=OPENROUTER).call(request())
    message = str(raised.value)
    assert message.startswith("map: openrouter (https://openrouter.ai/api/v1) ")
    assert "Rate limit exceeded: free-models-per-day" in message
    assert "wait a minute" in message
    assert not (tmp_path / "cassettes").exists()


# ---------------------------------------------------------------- keys


def test_a_rejected_key_may_belong_to_another_site(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    """SiliconFlow's .cn and .com, GLM's bigmodel.cn and z.ai and each Alibaba region issue their
    own keys: a valid key sent to the other site is rejected, so the error says where it went."""
    fake = FakeOpenAI([Completion(None, status=401, error_body={"message": "Invalid token"})])
    with pytest.raises(LlmAuthError) as raised:
        llm(conn, tmp_path, fake, endpoint=SILICONFLOW).call(request())
    message = str(raised.value)
    assert "siliconflow (https://api.siliconflow.com/v1)" in message
    assert "another site or region" in message and "base_url" in message
    assert "DEEPSEEK_API_KEY" in message  # the fixture's key variable
    assert calls(conn) == []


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


GROQ = replace(DEEPSEEK, provider="groq", base_url="https://api.groq.com/openai/v1")


def test_an_output_limit_above_the_models_is_not_blamed_on_the_lecture(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    """The words a service uses for an output cap ("max_tokens", "context_window") are not a
    transcript too long: a longer-context model would not help."""
    body = {
        "error": {
            "message": "max_tokens must be less than or equal to 8192, the maximum value for"
            " max_tokens is less than the context_window for this model",
            "type": "invalid_request_error",
        }
    }
    fake = FakeOpenAI([Completion(None, status=400, error_body=body)])
    with pytest.raises(LlmError) as raised:
        llm(conn, tmp_path, fake, endpoint=GROQ).call(request())
    message = str(raised.value)
    assert "longer context" not in message
    assert "output limit" in message


def test_no_openrouter_provider_under_the_data_policy_is_not_an_unknown_model(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    """course-triage asks OpenRouter for providers that keep no data; when none serves the
    model, the model name is right and changing it in the config would not help."""
    body = {
        "error": {
            "code": 404,
            "message": "No endpoints found matching your data policy (Free model publication)."
            " Configure: https://openrouter.ai/settings/privacy",
        }
    }
    fake = FakeOpenAI([Completion(None, status=404, error_body=body)])
    with pytest.raises(LlmError) as raised:
        llm(conn, tmp_path, fake, endpoint=OPENROUTER).call(request())
    message = str(raised.value)
    assert "no such model" not in message
    assert "keeps no data" in message
    assert "structured" not in message  # would not help: the data policy is the cause


def test_no_openrouter_provider_for_the_parameters_says_which_ones(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    """require_parameters: no provider takes everything sent. The schema or the effort is the
    cause, and either can be left out."""
    body = {
        "error": {
            "code": 404,
            "message": "No endpoints found that can handle the requested parameters.",
        }
    }
    fake = FakeOpenAI([Completion(None, status=404, error_body=body)])
    with pytest.raises(LlmError) as raised:
        llm(conn, tmp_path, fake, endpoint=OPENROUTER).call(request())
    message = str(raised.value)
    assert "no such model" not in message
    assert 'structured = "prompt"' in message
    assert "effort" in message


@pytest.mark.parametrize(
    "metadata",
    [
        {
            "reasons": ["violence"],
            "flagged_input": "...",
            "provider_name": "X",
            "model_slug": "m",
        },
        {"error_type": "content_policy_violation", "provider_name": "X"},
        {"error_type": "refusal"},
    ],
    ids=["moderation", "content-policy", "refusal"],
)
def test_an_openrouter_moderation_block_is_a_refusal(
    conn: sqlite3.Connection, tmp_path: Path, metadata: dict[str, object]
) -> None:
    """OpenRouter sends a flagged input as a 403 (its error docs): the lecture was refused, the
    account is fine."""
    body = {"error": {"code": 403, "message": "Your input was flagged", "metadata": metadata}}
    fake = FakeOpenAI([Completion(None, status=403, error_body=body)])
    with pytest.raises(LlmRefused) as raised:
        llm(conn, tmp_path, fake, endpoint=OPENROUTER).call(request())
    message = str(raised.value)
    assert "content check" in message
    assert "identity verification" not in message
