"""LlmClient: one structured Claude call, with cassette, cost record and budget check."""

import hashlib
import json
import os
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import anthropic
from pydantic import BaseModel, ValidationError

from course_triage.llm.models import Effort, cost_usd, model_info
from course_triage.store import transaction, utc_now
from course_triage.store.llm_calls import LlmCall, add_llm_call, live_spend

Mode = Literal["replay", "record", "auto"]
FALLBACK_BETA = "server-side-fallback-2026-07-01"
DEFAULT_MONTHLY_BUDGET_USD = 30.0


class LlmError(Exception):
    pass


class CassetteMissing(LlmError):
    pass


class BudgetExceeded(LlmError):
    pass


class LlmRefused(LlmError):
    pass


class LlmTruncated(LlmError):
    pass


class LlmAuthError(LlmError):
    """The API key was rejected. Every further call would fail the same way."""


@dataclass(frozen=True)
class LlmRequest[T: BaseModel]:
    purpose: str  # recorded with the cost, e.g. 'clean' or 'map'
    model: str
    system: str
    prompt: str
    output_type: type[T]
    max_tokens: int = 16000
    effort: Effort | None = None  # None: the model's default

    def params(self) -> dict[str, Any]:
        """The full request. The output schema goes in as plain JSON schema and the response
        is validated here, not by the SDK: the SDK's parsing raises on a truncated or refused
        response before we could record what it cost."""
        info = model_info(self.model)
        output_config: dict[str, Any] = {
            "format": {
                "type": "json_schema",
                "schema": anthropic.transform_schema(self.output_type),
            }
        }
        if self.effort is not None:
            if not info.effort:
                raise ValueError(f"{self.model} does not accept an effort setting")
            output_config["effort"] = self.effort
        params: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": self.system,
            "messages": [{"role": "user", "content": self.prompt}],
            "output_config": output_config,
        }
        if info.fallbacks:
            params["betas"] = [FALLBACK_BETA]
            params["fallbacks"] = "default"
        return params

    def hash(self) -> str:
        """Everything that can change the response, hashed. It names the cassette."""
        canonical = json.dumps(self.params(), sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(canonical.encode()).hexdigest()


@dataclass(frozen=True)
class Usage:
    """Token counts of one model attempt. A fallback adds a second attempt."""

    model: str
    input_tokens: int
    output_tokens: int
    cache_read: int
    cache_write: int

    def cost(self) -> float:
        return cost_usd(
            self.model, self.input_tokens, self.output_tokens, self.cache_read, self.cache_write
        )


@dataclass(frozen=True)
class LlmResult[T: BaseModel]:
    output: T
    call: LlmCall


class LlmClient:
    def __init__(
        self,
        conn: sqlite3.Connection,
        *,
        mode: Mode,
        cassette_dir: Path,
        api_key: str | None = None,
        monthly_budget_usd: float = DEFAULT_MONTHLY_BUDGET_USD,
        run_id: int | None = None,
        anthropic_client: anthropic.Anthropic | None = None,
    ) -> None:
        self.conn = conn
        self.mode = mode
        self.cassette_dir = cassette_dir
        self.monthly_budget_usd = monthly_budget_usd
        self.run_id = run_id
        self._api_key = api_key
        self._client = anthropic_client  # created on first live call: replay needs no key

    def call[T: BaseModel](self, request: LlmRequest[T]) -> LlmResult[T]:
        request_hash = request.hash()
        path = self.cassette_dir / f"{request_hash}.json"
        if self.mode != "record" and path.is_file():
            return self._replay(request, request_hash, path)
        if self.mode == "replay":
            raise CassetteMissing(
                f"no cassette for this {request.purpose} request ({request_hash[:12]}); "
                "record it with mode 'record' or 'auto'"
            )
        return self._live(request, request_hash, path)

    # ------------------------------------------------------------------ replay

    def _replay[T: BaseModel](
        self, request: LlmRequest[T], request_hash: str, path: Path
    ) -> LlmResult[T]:
        saved = json.loads(path.read_text(encoding="utf-8"))
        response = saved["response"]
        output = request.output_type.model_validate(response["output"])
        usages = [Usage(**u) for u in response["usage"]]
        call = self._record(request, request_hash, "replay", response, usages, 0)
        return LlmResult(output, call)

    # ------------------------------------------------------------------ live

    def _live[T: BaseModel](
        self, request: LlmRequest[T], request_hash: str, path: Path
    ) -> LlmResult[T]:
        model_info(request.model)  # refuse unknown models before spending anything
        spent = live_spend(self.conn, utc_now()[:7])
        if spent >= self.monthly_budget_usd:
            raise BudgetExceeded(
                f"live LLM spend this month is ${spent:.2f}, "
                f"the budget is ${self.monthly_budget_usd:.2f}"
            )
        started = time.monotonic()
        try:
            with self._anthropic().beta.messages.stream(**request.params()) as stream:
                message = stream.get_final_message()
        except anthropic.AuthenticationError as exc:
            raise LlmAuthError(
                "the API rejected ANTHROPIC_API_KEY (expired or revoked?); put a new key in .env"
            ) from exc
        except anthropic.APIStatusError as exc:
            # e.g. 400 "credit balance is too low", 429 after the SDK's retries, 5xx
            raise LlmError(
                f"{request.purpose}: API error {exc.status_code}: {exc.message}"
            ) from exc
        except anthropic.APIConnectionError as exc:
            raise LlmError(f"{request.purpose}: could not reach the API: {exc}") from exc
        duration_ms = round((time.monotonic() - started) * 1000)

        usages = _usages(message)
        response: dict[str, Any] = {
            "served_model": message.model,
            "stop_reason": message.stop_reason or "",
            "usage": [u.__dict__ for u in usages],
        }
        # Billed whatever happens next, so recorded before any check.
        call = self._record(request, request_hash, "live", response, usages, duration_ms)

        if message.stop_reason == "refusal":
            details = message.stop_details
            category = details.category if details is not None else None
            raise LlmRefused(f"{request.purpose}: the model declined (category {category})")
        if message.stop_reason == "max_tokens":
            raise LlmTruncated(
                f"{request.purpose}: output cut off at max_tokens={request.max_tokens}"
            )
        text = "".join(block.text for block in message.content if block.type == "text")
        try:
            output = request.output_type.model_validate_json(text)
        except ValidationError as exc:
            raise LlmError(f"{request.purpose}: response does not match the schema") from exc

        response["output"] = output.model_dump(mode="json")
        _write_cassette(path, {"request": request.params(), "response": response})
        return LlmResult(output, call)

    def _anthropic(self) -> anthropic.Anthropic:
        if self._client is None:
            if not self._api_key:
                raise LlmError("ANTHROPIC_API_KEY is not set; add it to .env")
            self._client = anthropic.Anthropic(api_key=self._api_key)
        return self._client

    # ------------------------------------------------------------------ records

    def _record(
        self,
        request: LlmRequest[Any],
        request_hash: str,
        mode: str,
        response: dict[str, Any],
        usages: list[Usage],
        duration_ms: int,
    ) -> LlmCall:
        call = LlmCall(
            run_id=self.run_id,
            purpose=request.purpose,
            requested_model=request.model,
            served_model=response["served_model"],
            mode=mode,
            request_hash=request_hash,
            stop_reason=response["stop_reason"],
            input_tokens=sum(u.input_tokens for u in usages),
            output_tokens=sum(u.output_tokens for u in usages),
            cache_read_tokens=sum(u.cache_read for u in usages),
            cache_write_tokens=sum(u.cache_write for u in usages),
            cost_usd=sum(u.cost() for u in usages),
            started_at=utc_now(),
            duration_ms=duration_ms,
        )
        with transaction(self.conn):
            add_llm_call(self.conn, call)
        return call


def _usages(message: Any) -> list[Usage]:
    """Per-attempt usage. With a fallback, ``usage.iterations`` lists each model that ran;
    top-level ``usage`` covers only the attempt that produced the message."""
    usage = message.usage
    iterations = [
        it for it in (usage.iterations or []) if it.type in ("message", "fallback_message")
    ]
    if not iterations:
        iterations = [usage]
    return [
        Usage(
            model=getattr(it, "model", None) or message.model,
            input_tokens=it.input_tokens,
            output_tokens=it.output_tokens,
            cache_read=it.cache_read_input_tokens or 0,
            cache_write=it.cache_creation_input_tokens or 0,
        )
        for it in iterations
    ]


def _write_cassette(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    os.replace(tmp, path)  # never leave a half-written cassette behind
