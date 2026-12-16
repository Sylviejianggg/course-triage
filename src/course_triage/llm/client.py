"""LlmClient: one structured LLM call, with cassette, cost record and budget check.

Claude goes through its own API; any other provider through OpenAI-compatible Chat
Completions (ADR 0025, ``compatible``). Only building, sending and reading the request differ.
"""

import hashlib
import json
import os
import sqlite3
import sys
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

import anthropic
import openai
from pydantic import BaseModel, ValidationError

from course_triage.llm import compatible
from course_triage.llm.compatible import Endpoint
from course_triage.llm.models import Effort, cost_usd, model_info
from course_triage.llm.providers import ANTHROPIC, prices_for
from course_triage.store import transaction, utc_now
from course_triage.store.llm_calls import LlmCall, add_llm_call, live_spend

Mode = Literal["replay", "record", "auto"]
FALLBACK_BETA = "server-side-fallback-2026-07-01"
DEFAULT_MONTHLY_BUDGET_USD = 30.0
# A model on a laptop can take this long to write a lecture's notes (the SDK default is 10 min).
COMPATIBLE_TIMEOUT_S = 1800.0


class LlmError(Exception):
    """``kept``: what ``status`` may show for it instead of the message (ADR 0029 decision 2),
    when the message has words the program did not write: a service's own, which can quote the
    request. None: the message is the program's own."""

    def __init__(self, *args: object, kept: str | None = None) -> None:
        super().__init__(*args)
        self.kept = kept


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


class LlmOutOfCredit(LlmError):
    """The account has no credit left. It does not come back in seconds: every further call
    would fail the same way."""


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
        """The full Claude request. The output schema goes in as plain JSON schema and the response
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
        endpoint: Endpoint | None = None,
        anthropic_client: anthropic.Anthropic | None = None,
        openai_client: openai.OpenAI | None = None,
    ) -> None:
        self.conn = conn
        self.endpoint = endpoint  # None: Claude
        self.provider = endpoint.provider if endpoint is not None else ANTHROPIC
        self.mode = mode
        self.cassette_dir = cassette_dir
        self.monthly_budget_usd = monthly_budget_usd
        self.run_id = run_id
        self._api_key = api_key
        self._client = anthropic_client  # created on first live call: replay needs no key
        self._openai_client = openai_client

    def call[T: BaseModel](self, request: LlmRequest[T]) -> LlmResult[T]:
        params, request_hash, path = self._prepare(request)
        if self.mode != "record" and path.is_file():
            return self._replay(request, request_hash, path)
        if self.mode == "replay":
            raise CassetteMissing(
                f"no cassette for this {request.purpose} request ({request_hash[:12]}); "
                "record it with mode 'record' or 'auto'"
            )
        failed = _failed_marker(path)
        if self.mode == "auto" and failed.is_file():
            # Its reply was paid for and could not be used (cut off, refused, not valid). Sent
            # again it would most likely fail again, paid every scheduled run: whether to pay
            # again is the user's call (ADR 0025 decision 3).
            reason = _read_marker(failed)
            raise LlmError(
                f"{request.purpose}: this request was paid for once and its reply could not "
                f"be used ({reason}); not sent again: run with mode 'record' to "
                "pay for another try",
                kept=f"held back ({reason}); --mode record pays again",
            )
        return self._live(request, params, request_hash, path)

    def _prepare(self, request: LlmRequest[Any]) -> tuple[dict[str, Any], str, Path]:
        """The request, its hash, and its cassette. Claude's are exactly what they were before
        other providers existed, so every recorded cassette still replays."""
        if self.endpoint is None:
            request_hash = request.hash()
            return request.params(), request_hash, self.cassette_dir / f"{request_hash}.json"
        params = compatible.params(request, self.endpoint)
        request_hash = compatible.request_hash(params, self.endpoint)
        folder = self.cassette_dir / self.endpoint.cassette_folder
        return params, request_hash, folder / f"{request_hash}.json"

    # ------------------------------------------------------------------ replay

    def _replay[T: BaseModel](
        self, request: LlmRequest[T], request_hash: str, path: Path
    ) -> LlmResult[T]:
        # A damaged cassette fails this request alone, like any other LlmError: anything else
        # would stop every lecture after it. Only the error's type is shown: its message can
        # quote the cassette, which is course content.
        # Everything the record below reads is checked here too, so nothing after this point
        # can raise on a damaged cassette.
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            response = saved["response"]
            output = request.output_type.model_validate(response["output"])
            usages = [Usage(**u) for u in response["usage"]]
            for name in ("served_model", "stop_reason"):
                if not isinstance(response[name], str):
                    raise TypeError(name)
            for usage in usages:
                counts = (
                    usage.input_tokens,
                    usage.output_tokens,
                    usage.cache_read,
                    usage.cache_write,
                )
                if not isinstance(usage.model, str) or not all(_is_count(n) for n in counts):
                    raise TypeError("usage")
            # Another service's cassette carries what the call cost (ADR 0025), so a replay
            # needs no prices: it spends nothing. Older ones without it are priced as before.
            cost = response.get("cost_usd") if self.endpoint is not None else None
            if cost is None:
                cost = sum(self._cost(request, u) for u in usages)
            elif isinstance(cost, bool) or not isinstance(cost, (int, float)) or cost < 0:
                raise TypeError("cost_usd")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise LlmError(
                f"{request.purpose}: cassette {request_hash[:12]} cannot be read "
                f"({type(exc).__name__}); delete it, or run with mode 'record' to ask again"
            ) from exc
        call = self._record(request, request_hash, "replay", response, usages, 0, float(cost))
        return LlmResult(output, call)

    # ------------------------------------------------------------------ live

    def _live[T: BaseModel](
        self, request: LlmRequest[T], params: dict[str, Any], request_hash: str, path: Path
    ) -> LlmResult[T]:
        self._prices_known(request)  # refuse unpriced models before spending anything
        spent = live_spend(self.conn, utc_now()[:7])
        if spent >= self.monthly_budget_usd:
            raise BudgetExceeded(
                f"live LLM spend this month is ${spent:.2f}, "
                f"the budget is ${self.monthly_budget_usd:.2f}"
            )
        started = time.monotonic()
        if self.endpoint is None:
            response, usages, text, failure = self._send_claude(request, params)
        else:
            response, usages, text, failure = self._send_compatible(request, params, self.endpoint)
        duration_ms = round((time.monotonic() - started) * 1000)
        # Billed whatever happens next, so recorded before any check.
        call = self._record(request, request_hash, "live", response, usages, duration_ms)
        failed = _failed_marker(path)
        if failure is not None:
            # Only a reply that would most likely come back the same is held back: an error
            # the service reports, or a prompt a local model only partly read, may pass next
            # time (a limit resets, a setting changes), so it is asked again.
            if isinstance(failure, LlmRefused):
                _write_marker(failed, "the model declined")
            elif isinstance(failure, LlmTruncated):
                _write_marker(failed, "it was cut off")
            raise failure
        try:
            output = request.output_type.model_validate_json(text)
        except ValidationError as exc:
            _write_marker(failed, "it does not match the schema")
            raise LlmError(f"{request.purpose}: response does not match the schema") from exc
        failed.unlink(missing_ok=True)

        response["output"] = output.model_dump(mode="json")
        cassette: dict[str, Any] = {"request": params, "response": response}
        if self.endpoint is not None:
            response["cost_usd"] = call.cost_usd
            cassette |= {"provider": self.endpoint.provider, "base_url": self.endpoint.base_url}
        _write_cassette(path, cassette)
        return LlmResult(output, call)

    def _send_claude(
        self, request: LlmRequest[Any], params: dict[str, Any]
    ) -> tuple[dict[str, Any], list[Usage], str, LlmError | None]:
        """The response to record, its usage, its text, and why it cannot be used (raised
        only after the cost is recorded)."""
        try:
            with self._anthropic().beta.messages.stream(**params) as stream:
                message = stream.get_final_message()
        except anthropic.AuthenticationError as exc:
            raise LlmAuthError(
                "the API rejected ANTHROPIC_API_KEY (expired or revoked?); put a new key in .env"
            ) from exc
        except anthropic.APIStatusError as exc:
            said = f"{request.purpose}: API error {exc.status_code}: {exc.message}"
            if exc.status_code == 400 and "credit balance" in exc.message.lower():
                raise LlmOutOfCredit(
                    f"{said} (out of credit: add credit to your Anthropic account, then run again)"
                ) from exc
            # e.g. 429 after the SDK's retries, 5xx
            raise LlmError(said, kept=f"{request.purpose}: API error {exc.status_code}") from exc
        except anthropic.APIConnectionError as exc:
            raise LlmError(f"{request.purpose}: could not reach the API: {exc}") from exc

        usages = _usages(message)
        response: dict[str, Any] = {
            "served_model": message.model,
            "stop_reason": message.stop_reason or "",
            "usage": [u.__dict__ for u in usages],
        }
        failure: LlmError | None = None
        if message.stop_reason == "refusal":
            details = message.stop_details
            category = details.category if details is not None else None
            failure = LlmRefused(f"{request.purpose}: the model declined (category {category})")
        elif message.stop_reason == "max_tokens":
            failure = LlmTruncated(
                f"{request.purpose}: output cut off at max_tokens={request.max_tokens}"
            )
        text = "".join(block.text for block in message.content if block.type == "text")
        return response, usages, text, failure

    def _send_compatible(
        self, request: LlmRequest[Any], params: dict[str, Any], endpoint: Endpoint
    ) -> tuple[dict[str, Any], list[Usage], str, LlmError | None]:
        """As ``_send_claude``, for an OpenAI-compatible service. No retry on a bad response:
        it was billed, and whether to pay again is the user's call (decision 3)."""
        try:
            completion = self._openai(endpoint).chat.completions.create(**params)
        except openai.AuthenticationError as exc:
            # Sites and regions of one service issue their own keys (SiliconFlow .cn / .com,
            # GLM bigmodel.cn / z.ai, each Alibaba region): a good key at the other is refused.
            raise LlmAuthError(
                f"{endpoint.provider} ({endpoint.base_url}) rejected {endpoint.key_env}"
                " (expired or revoked, or a key from another site or region of the service?);"
                " put a new key in .env, or set [llm] base_url to the site that issued it"
            ) from exc
        except openai.APIStatusError as exc:
            said = compatible.refused(
                request.purpose, endpoint, exc.status_code, exc.body, exc.message
            )
            kept = f"{request.purpose}: {endpoint.provider} API error {exc.status_code}"
            if compatible.content_check(exc.status_code, exc.body):
                raise LlmRefused(said, kept=kept) from exc
            if compatible.out_of_credit(exc.status_code, exc.body):
                raise LlmOutOfCredit(said) from exc
            raise LlmError(said, kept=kept) from exc
        except openai.APIConnectionError as exc:
            raise LlmError(
                f"{request.purpose}: could not reach {endpoint.base_url}: {exc}"
            ) from exc

        reply = compatible.read_reply(completion, request.model)
        tokens = reply.tokens
        usages = [
            Usage(
                model=reply.served_model,
                input_tokens=tokens.uncached if tokens else 0,
                output_tokens=tokens.output if tokens else 0,
                cache_read=tokens.cached if tokens else 0,
                cache_write=tokens.cache_write if tokens else 0,
            )
        ]
        response: dict[str, Any] = {
            "served_model": reply.served_model,
            "stop_reason": reply.finish_reason,
            "usage": [u.__dict__ for u in usages],
        }
        purpose = request.purpose
        failure: LlmError | None = None
        if reply.error is not None:
            said = compatible.reported(purpose, endpoint, reply.error)
            code = reply.error.get("code")
            failure = (
                LlmOutOfCredit(said)
                if isinstance(code, int) and compatible.out_of_credit(code, reply.error)
                else LlmError(said, kept=f"{purpose}: {endpoint.provider} reported an error")
            )
        elif tokens is None:
            failure = LlmError(
                f"{purpose}: the service reported no token usage, so its cost cannot be "
                "recorded or checked against the budget"
            )
        elif shortfall := compatible.input_shortfall(purpose, params, tokens.prompt):
            failure = LlmError(shortfall)
        elif reply.refused or reply.finish_reason in compatible.DECLINED:
            failure = LlmRefused(f"{purpose}: the model declined ({reply.finish_reason})")
        elif reply.finish_reason in compatible.OUTGREW:
            failure = LlmError(
                f"{purpose}: the response ended with {reply.finish_reason!r}: "
                f"{compatible.TOO_LONG_ADVICE}"
            )
        elif reply.finish_reason == "length":
            failure = LlmTruncated(
                f"{purpose}: output cut off at max_completion_tokens={request.max_tokens}"
            )
        elif reply.finish_reason not in compatible.FINISHED:
            failure = LlmError(f"{purpose}: the response ended with {reply.finish_reason!r}")
        elif not reply.text.strip():
            failure = LlmError(f"{purpose}: the response is empty")
        return response, usages, reply.text, failure

    def _anthropic(self) -> anthropic.Anthropic:
        if self._client is None:
            if not self._api_key:
                raise LlmError("ANTHROPIC_API_KEY is not set; add it to .env")
            self._client = anthropic.Anthropic(api_key=self._api_key)
        return self._client

    def _openai(self, endpoint: Endpoint) -> openai.OpenAI:
        if self._openai_client is None:
            if endpoint.key_env is None:
                key = "none"  # a model on this machine takes no key; the SDK wants one
            elif self._api_key:
                key = self._api_key
            else:
                raise LlmError(f"{endpoint.key_env} is not set; add it to .env")
            self._openai_client = openai.OpenAI(
                api_key=key, base_url=endpoint.base_url, timeout=COMPATIBLE_TIMEOUT_S
            )
        return self._openai_client

    # ------------------------------------------------------------------ prices

    def _prices_known(self, request: LlmRequest[Any]) -> None:
        if self.endpoint is None:
            model_info(request.model)
        else:
            prices_for(self.endpoint.provider, request.model, self.endpoint.prices)

    def _cost(self, request: LlmRequest[Any], usage: Usage) -> float:
        """Claude prices each model that ran (a fallback is another model). Elsewhere the
        requested model is priced: a service may answer with a dated name for it."""
        if self.endpoint is None:
            try:
                return usage.cost()
            except ValueError:
                # A fallback to a model the price table does not know: the call was paid for,
                # so it is recorded at the requested model's prices rather than not at all.
                print(
                    f"Warning: no prices for {usage.model}, which answered; "
                    f"billed at {request.model}'s",
                    file=sys.stderr,
                )
                return replace(usage, model=request.model).cost()
        prices = prices_for(self.endpoint.provider, request.model, self.endpoint.prices)
        return prices.cost(
            usage.input_tokens + usage.cache_write, usage.cache_read, usage.output_tokens
        )

    # ------------------------------------------------------------------ records

    def _record(
        self,
        request: LlmRequest[Any],
        request_hash: str,
        mode: str,
        response: dict[str, Any],
        usages: list[Usage],
        duration_ms: int,
        cost_usd: float | None = None,
    ) -> LlmCall:
        if cost_usd is None:
            cost_usd = sum(self._cost(request, u) for u in usages)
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
            cost_usd=cost_usd,
            started_at=utc_now(),
            duration_ms=duration_ms,
            provider=self.provider,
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


def _is_count(value: object) -> bool:
    """A token count as a cassette must hold it: a non-negative int, not a bool."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _failed_marker(cassette: Path) -> Path:
    """Beside a cassette: a reply to this request was paid for and could not be used."""
    return cassette.with_suffix(".failed")


def _write_marker(path: Path, why: str) -> None:
    """Only why it failed and when: never the reply, which can quote course content. A marker
    that cannot be written is said, not raised: the failure being reported comes first."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"why": why, "at": utc_now()}) + "\n", encoding="utf-8")
    except OSError as exc:
        print(
            f"Warning: could not note the failed reply ({exc}); auto may ask again", file=sys.stderr
        )


def _read_marker(path: Path) -> str:
    try:
        why = json.loads(path.read_text(encoding="utf-8")).get("why")
    except (OSError, ValueError, AttributeError):
        why = None
    return why if isinstance(why, str) else "see the earlier run"
