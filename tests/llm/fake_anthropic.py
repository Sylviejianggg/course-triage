"""A fake Messages API at the HTTP layer: the real SDK parses its streamed responses."""

import json
from dataclasses import dataclass, field
from typing import Any

import anthropic
import httpx2


@dataclass
class Reply:
    text: str  # what the model "writes"; JSON for structured output
    model: str = "claude-sonnet-5-5"
    stop_reason: str = "end_turn"
    input_tokens: int = 1000
    output_tokens: int = 200
    cache_read: int = 0
    cache_write: int = 0
    iterations: list[dict[str, Any]] | None = None
    stop_details: dict[str, Any] | None = None
    status: int = 200  # anything else: an API error response of that status
    error_type: str = "api_error"


def _sse(reply: Reply) -> bytes:
    usage = {
        "input_tokens": reply.input_tokens,
        "output_tokens": 1,
        "cache_read_input_tokens": reply.cache_read,
        "cache_creation_input_tokens": reply.cache_write,
    }
    final_usage: dict[str, Any] = {
        "input_tokens": reply.input_tokens,
        "output_tokens": reply.output_tokens,
        "cache_read_input_tokens": reply.cache_read,
        "cache_creation_input_tokens": reply.cache_write,
    }
    if reply.iterations is not None:
        final_usage["iterations"] = reply.iterations
    events: list[tuple[str, dict[str, Any]]] = [
        (
            "message_start",
            {
                "type": "message_start",
                "message": {
                    "id": "msg_fake",
                    "type": "message",
                    "role": "assistant",
                    "model": reply.model,
                    "content": [],
                    "stop_reason": None,
                    "stop_sequence": None,
                    "usage": usage,
                },
            },
        ),
        (
            "content_block_start",
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "text", "text": ""},
            },
        ),
        (
            "content_block_delta",
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": reply.text},
            },
        ),
        ("content_block_stop", {"type": "content_block_stop", "index": 0}),
        (
            "message_delta",
            {
                "type": "message_delta",
                "delta": {
                    "stop_reason": reply.stop_reason,
                    "stop_sequence": None,
                    "stop_details": reply.stop_details,
                },
                "usage": final_usage,
            },
        ),
        ("message_stop", {"type": "message_stop"}),
    ]
    return "".join(f"event: {e}\ndata: {json.dumps(d)}\n\n" for e, d in events).encode()


@dataclass
class FakeAnthropic:
    replies: list[Reply] = field(default_factory=list)
    requests: list[httpx2.Request] = field(default_factory=list)

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        reply = self.replies.pop(0)
        if reply.status != 200:
            return httpx2.Response(
                reply.status,
                json={"type": "error", "error": {"type": reply.error_type, "message": reply.text}},
            )
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, content=_sse(reply)
        )

    def client(self) -> anthropic.Anthropic:
        return anthropic.Anthropic(
            api_key="fake-key",
            max_retries=0,
            http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(self._handle)),
        )

    def body(self, i: int = -1) -> dict[str, Any]:
        body: dict[str, Any] = json.loads(self.requests[i].content)
        return body
