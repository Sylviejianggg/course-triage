"""OpenAI-compatible Chat Completions (ADR 0025): the request, its hash, and reading the reply.

Only what differs from Claude lives here; ``LlmClient`` keeps one flow for both (budget, call,
record the cost, check how it ended, validate, save the cassette). Whatever the service
promises about JSON, the response is validated by us: a service that guarantees nothing gets
more output rejected, never worse output accepted.
"""

import hashlib
import json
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
        # and do not train on it (decision 11).
        params["extra_body"] = {"provider": {"data_collection": "deny"}}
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


@dataclass(frozen=True)
class Reply:
    served_model: str
    finish_reason: str  # "" when the service gave none
    refused: bool
    text: str
    tokens: Tokens | None  # None: the service reported no usage


def read_reply(completion: "ChatCompletion", requested_model: str) -> Reply:
    choice = completion.choices[0] if completion.choices else None
    message = choice.message if choice is not None else None
    return Reply(
        served_model=completion.model or requested_model,
        finish_reason=(choice.finish_reason if choice is not None else None) or "",
        refused=bool(message is not None and message.refusal),
        text=(message.content if message is not None else None) or "",
        tokens=_tokens(completion),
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
