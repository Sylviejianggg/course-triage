"""A fake Chat Completions API at the HTTP layer: the real openai SDK parses its responses."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx2
import openai


@dataclass
class Completion:
    text: str | None  # message.content; JSON for structured output
    model: str = "deepseek-v4-pro"
    finish_reason: str | None = "stop"
    refusal: str | None = None
    prompt_tokens: int = 1000
    completion_tokens: int = 200
    # Usage as the service reports it: None leaves the field out.
    usage: bool = True
    prompt_tokens_details: dict[str, Any] | None = None
    usage_extra: dict[str, Any] = field(default_factory=dict)  # e.g. DeepSeek's cache fields
    status: int = 200  # anything else: an API error response of that status


def _body(c: Completion) -> dict[str, Any]:
    body: dict[str, Any] = {
        "id": "chatcmpl-fake",
        "object": "chat.completion",
        "created": 0,
        "model": c.model,
        "choices": [
            {
                "index": 0,
                "finish_reason": c.finish_reason,
                "message": {"role": "assistant", "content": c.text, "refusal": c.refusal},
            }
        ],
    }
    if c.usage:
        usage: dict[str, Any] = {
            "prompt_tokens": c.prompt_tokens,
            "completion_tokens": c.completion_tokens,
            "total_tokens": c.prompt_tokens + c.completion_tokens,
            **c.usage_extra,
        }
        if c.prompt_tokens_details is not None:
            usage["prompt_tokens_details"] = c.prompt_tokens_details
        body["usage"] = usage
    return body


@dataclass
class FakeOpenAI:
    completions: list[Completion] = field(default_factory=list)
    requests: list[httpx2.Request] = field(default_factory=list)
    # Answers from the request body instead of the list, when given.
    answer: Callable[[dict[str, Any]], Completion] | None = None

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.answer is not None:
            c = self.answer(json.loads(request.content))
        else:
            c = self.completions.pop(0)
        if c.status != 200:
            return httpx2.Response(
                c.status, json={"error": {"message": c.text, "type": "error", "code": None}}
            )
        return httpx2.Response(200, json=_body(c))

    def client(self, base_url: str = "https://api.example.com/v1") -> openai.OpenAI:
        return openai.OpenAI(
            api_key="fake-key",
            base_url=base_url,
            max_retries=0,
            http_client=openai.DefaultHttpxClient(transport=httpx2.MockTransport(self._handle)),
        )

    def body(self, i: int = -1) -> dict[str, Any]:
        body: dict[str, Any] = json.loads(self.requests[i].content)
        return body
