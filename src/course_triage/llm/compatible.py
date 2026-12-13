"""OpenAI-compatible Chat Completions (ADR 0025): the request, its hash, and reading the reply.

Only what differs from Claude lives here; ``LlmClient`` keeps one flow for both (budget, call,
record the cost, check how it ended, validate, save the cassette). Whatever the service
promises about JSON, the response is validated by us: a service that guarantees nothing gets
more output rejected, never worse output accepted.
"""

import hashlib
import json
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import anthropic

from course_triage.llm.providers import CUSTOM, Prices, Structured

if TYPE_CHECKING:
    from openai.types.chat import ChatCompletion

    from course_triage.llm.client import LlmRequest

# Appended to the system prompt when the service does not enforce the schema itself.
SCHEMA_INSTRUCTION = "Reply with one JSON object that matches this schema."

# A model on this machine may silently drop what does not fit its context (Ollama: 4k tokens
# by default). English runs about four characters a token and Chinese fewer, so characters / 4
# does not overestimate a prompt; a service reporting under half of that read only part of it
# (decision 4).
CHARS_PER_TOKEN = 4
SHORTFALL = 0.5


@dataclass(frozen=True)
class Endpoint:
    """Where and how to call one OpenAI-compatible service, from the [llm] config."""

    provider: str
    base_url: str
    key_env: str | None  # None: no key (a model on this machine)
    structured: Structured
    prices: Prices | None = None  # None: only an evaluated model can be called

    @property
    def cassette_folder(self) -> str:
        """Cassettes of each service apart: ``custom`` ones by host."""
        if self.provider == CUSTOM:
            return urlsplit(self.base_url).hostname or CUSTOM
        return self.provider


def params(request: "LlmRequest[Any]", endpoint: Endpoint) -> dict[str, Any]:
    """The Chat Completions request. The schema is the same strict one Claude gets: every
    field required, no extra properties (checked against OpenAI's strict subset)."""
    schema = anthropic.transform_schema(request.output_type)
    system = request.system
    if endpoint.structured != "json_schema":
        system += f"\n\n{SCHEMA_INSTRUCTION}\n{json.dumps(schema, ensure_ascii=False, indent=2)}"
    params: dict[str, Any] = {
        "model": request.model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": request.prompt},
        ],
        "max_completion_tokens": request.max_tokens,
    }
    if endpoint.structured == "json_schema":
        params["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": request.output_type.__name__, "strict": True, "schema": schema},
        }
    elif endpoint.structured == "json_object":
        params["response_format"] = {"type": "json_object"}
    if request.effort is not None:
        params["reasoning_effort"] = request.effort  # values differ; the service may refuse
    if endpoint.provider == "openrouter":
        # OpenRouter passes requests on to other providers: only to those that keep no data
        # and do not train on it (decision 11), and that take every parameter sent (the
        # schema, an effort): one that does not know response_format would drop the schema in
        # silence.
        params["extra_body"] = {"provider": {"data_collection": "deny", "require_parameters": True}}
    return params


def request_hash(params: dict[str, Any], endpoint: Endpoint) -> str:
    """Names the cassette. The same request to another service is another response."""
    canonical = json.dumps(
        {"provider": endpoint.provider, "base_url": endpoint.base_url, "request": params},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


@dataclass(frozen=True)
class Tokens:
    prompt: int  # everything the service read, cached or not
    cached: int
    cache_write: int
    output: int  # reasoning included

    @property
    def uncached(self) -> int:
        return max(self.prompt - self.cached - self.cache_write, 0)


# Finish reasons of a complete answer: SiliconFlow also says "eos" (end of sequence).
FINISHED = ("stop", "eos")
# Of an answer the service's safety check stopped: GLM says "sensitive".
DECLINED = ("content_filter", "sensitive")
# Of a prompt and answer that outgrew the context window (GLM).
OUTGREW = ("model_context_window_exceeded",)
TOO_LONG_ADVICE = (
    "the lecture is too long for the model's context window: choose a model with a longer context"
)


@dataclass(frozen=True)
class Reply:
    served_model: str
    finish_reason: str  # "" when the service gave none
    refused: bool
    text: str
    tokens: Tokens | None  # None: the service reported no usage
    # An error in a 200 response: OpenRouter fails that way once the headers went out, with
    # the error at the top (no choices) or in the choice (finish_reason "error").
    error: dict[str, Any] | None = None


def read_reply(completion: "ChatCompletion", requested_model: str) -> Reply:
    choices = getattr(completion, "choices", None)
    choice = choices[0] if choices else None
    message = choice.message if choice is not None else None
    error = (completion.model_extra or {}).get("error")
    if error is None and choice is not None:
        error = (choice.model_extra or {}).get("error")
    return Reply(
        served_model=completion.model or requested_model,
        finish_reason=(choice.finish_reason if choice is not None else None) or "",
        refused=bool(message is not None and message.refusal),
        text=(message.content if message is not None else None) or "",
        tokens=_tokens(completion),
        error=error if isinstance(error, dict) else None,
    )


def _tokens(completion: "ChatCompletion") -> Tokens | None:
    usage = completion.usage
    if usage is None:
        return None
    details = usage.prompt_tokens_details
    extra = usage.model_extra or {}
    # Cache hits: OpenAI and most others in prompt_tokens_details; DeepSeek reports
    # prompt_cache_hit_tokens, Kimi a top-level cached_tokens.
    cached = (
        (details.cached_tokens if details is not None else None)
        or extra.get("prompt_cache_hit_tokens")
        or extra.get("cached_tokens")
        or 0
    )
    write = (details.cache_write_tokens if details is not None else None) or 0
    return Tokens(usage.prompt_tokens, int(cached), int(write), usage.completion_tokens)


# What the service's own words say went wrong, when the status alone does not: services answer
# an unknown model or a prompt longer than the context with a plain 400 as often as not.
_UNKNOWN_MODEL = re.compile(
    r"model\b.*\b(not exist|does not exist|not found|not supported|unknown|invalid)"
    r"|\b(unknown|invalid|no such) model",
    re.IGNORECASE,
)
_TOO_LONG = re.compile(
    r"context|too long|too large|maximum.*tokens|token limit|range of input length", re.IGNORECASE
)
# Codes that say it when the words may not (GLM's China site answers in Chinese): an unknown
# model (GLM 1211, SiliconFlow 20012), a prompt too long (GLM 1261), an empty balance (GLM 1113,
# sent as a 429 though waiting will not help).
_UNKNOWN_MODEL_CODES = ("1211", "20012")
_TOO_LONG_CODES = ("1261",)
# An output cap below what is asked for: its message says max_tokens or context_window too,
# but a longer context would not help.
_OUTPUT_LIMIT = re.compile(
    r"max_(completion_)?tokens\b.*\b(less than|at most|must be|exceed)", re.IGNORECASE
)
# OpenRouter, when no provider meets the routing asked for: none that keeps no data
# (data_collection), or none that takes every parameter sent (require_parameters).
_NO_ROUTE_DATA = re.compile(r"data policy", re.IGNORECASE)
_NO_ROUTE_PARAMETERS = re.compile(r"requested parameters|routing requirements", re.IGNORECASE)
_NO_CREDIT_CODES = ("1113", "Arrearage")  # Alibaba sends an overdue account a 403
_FREE_TIER_ONLY = "AllocationQuota.FreeTierOnly"  # Alibaba, set to stop at the free quota


# A transcript the service's content check stopped, answered with a 400 rather than a finish
# reason: GLM's code 1301, Alibaba's data_inspection_failed, DeepSeek's "Content Exists Risk".
_CONTENT_CHECK_CODES = ("1301", "data_inspection_failed", "datainspectionfailed")
_CONTENT_CHECK_WORDS = re.compile(r"content exists risk", re.IGNORECASE)


# OpenRouter answers a flagged input with a 403 and says so in the metadata (its error docs:
# moderation metadata, or a content_policy_violation / refusal error_type).
_FLAGGED_KEYS = ("reasons", "flagged_input")
_FLAGGED_TYPES = ("content_policy_violation", "refusal")


def content_check(status: int, body: object) -> bool:
    """Whether the service refused the request for what is in it."""
    if not isinstance(body, dict):
        return False
    if status == 403:
        metadata = body.get("metadata")
        return isinstance(metadata, dict) and (
            any(key in metadata for key in _FLAGGED_KEYS)
            or metadata.get("error_type") in _FLAGGED_TYPES
        )
    if status != 400:
        return False
    code = str(body.get("code") or "").lower()
    return code in _CONTENT_CHECK_CODES or bool(
        _CONTENT_CHECK_WORDS.search(str(body.get("message") or ""))
    )


def out_of_credit(status: int, body: object) -> bool:
    """Whether the service says the account has no credit left (a 402, GLM's 1113 sent as a
    429, Alibaba's Arrearage sent as a 403)."""
    code = str(body.get("code") or "") if isinstance(body, dict) else ""
    return status == 402 or code in _NO_CREDIT_CODES


def refused(purpose: str, endpoint: Endpoint, status: int, body: object, fallback: str) -> str:
    """The error for a request the service refused: which service, its own words, and what it
    most likely means and what to do. A free tier runs out in all of these ways (429, an empty
    balance, a model it does not serve, a context too small), and the user needs to tell them
    apart without reading the provider's docs."""
    said = fallback
    if isinstance(body, dict) and isinstance(body.get("message"), str) and body["message"].strip():
        said = body["message"].strip()
        code = body.get("code")
        if code not in (None, "") and str(code) not in said:
            said += f" (code {code})"
    who = endpoint.provider
    hint = ""
    if content_check(status, body):
        return (
            f"{purpose}: {who} ({endpoint.base_url}) API error {status}: {said} ({who}'s content"
            " check refused this lecture: run it with another model or provider)"
        )
    code = str(body.get("code") or "") if isinstance(body, dict) else ""
    if out_of_credit(status, body):
        hint = f" (out of credit: top up your balance with {who}, or use another provider)"
    elif code == _FREE_TIER_ONLY:
        hint = (
            f" (this model's free quota is used up and {who} is set to stop there: turn off"
            " free-tier-only in its console to pay for more, or use another model)"
        )
    elif _NO_ROUTE_DATA.search(said):
        hint = (
            f" (no provider at {who} that keeps no data serves this model, and course-triage"
            " asks for one: choose another model)"
        )
    elif _NO_ROUTE_PARAMETERS.search(said):
        hint = (
            f" (no provider at {who} serves this model with every parameter course-triage"
            ' sends: choose another model, set [llm] structured = "prompt" so that no schema is'
            " sent, or run without an effort)"
        )
    elif status == 403:
        hint = (
            f" (not allowed: {who} may require identity verification for this model, or the"
            f" account may not be cleared to use it: check your account with {who})"
        )
    elif status == 429:
        hint = (
            " (too many requests, or the free quota is used up: wait a minute and run again;"
            f" if it keeps happening, check your usage and limits with {who})"
        )
    elif (
        status == 404
        or code in _UNKNOWN_MODEL_CODES
        or (status in (400, 422) and _UNKNOWN_MODEL.search(said))
    ):
        hint = (
            f" (no such model at {who}: check [llm] models or --model against its model"
            " list, and base_url)"
        )
    elif status in (400, 422) and _OUTPUT_LIMIT.search(said):
        hint = (
            f" (this model's output limit at {who} is below what course-triage asks for:"
            " choose a model that can write longer answers)"
        )
    elif code in _TOO_LONG_CODES or (status in (400, 413, 422) and _TOO_LONG.search(said)):
        hint = f" ({TOO_LONG_ADVICE})"
    if status == 400 and endpoint.structured != "prompt":
        # A 400 can be anything (a transcript too long, say); only the message knows.
        hint += (
            f" (if this is about response_format, {who} may not accept"
            f' structured = "{endpoint.structured}": set [llm] structured = "prompt")'
        )
    return f"{purpose}: {who} ({endpoint.base_url}) API error {status}: {said}{hint}"


def reported(purpose: str, endpoint: Endpoint, error: dict[str, Any]) -> str:
    """The error for one the service reported inside a 200 response. Its code is the HTTP
    status it would have sent (OpenRouter), so it gets the same reading as one."""
    code = error.get("code")
    if isinstance(code, int) and not isinstance(code, bool):
        return refused(purpose, endpoint, code, error, "(no message)")
    said = str(error.get("message") or error)
    return f"{purpose}: {endpoint.provider} ({endpoint.base_url}) reported an error: {said}"


def input_shortfall(purpose: str, params: dict[str, Any], prompt_tokens: int) -> str | None:
    """Why the service seems to have read only part of the prompt, or None."""
    chars = sum(len(m["content"]) for m in params["messages"])
    estimate = chars // CHARS_PER_TOKEN
    if prompt_tokens >= estimate * SHORTFALL:
        return None
    return (
        f"{purpose}: the service read {prompt_tokens:,} prompt tokens of about {estimate:,}: "
        "its context window is probably too small and the rest was cut off "
        "(for Ollama, raise num_ctx)"
    )
