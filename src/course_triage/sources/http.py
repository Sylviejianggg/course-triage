"""The only way any source talks to the network.

Red lines enforced here (docs/01-设计.md §9):

- read-only: the client exposes ``get()`` and nothing else, and a request hook rejects any
  non-GET request that reaches the underlying transport anyway;
- allowed hosts: https only, host must be on the source's allowlist, checked again on every
  redirect hop;
- rate limit: requests are serial, with a minimum interval between them;
- identification: every request carries a User-Agent;
- credentials: error messages never include headers or query strings.

Transient failures (429, 502-504, timeouts, connection errors) are retried with backoff,
honouring ``Retry-After``. 401/403 are not retried: they mean the token or session is no
longer valid, and the caller should stop and tell the user.
"""

import logging
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

import httpx

from course_triage import __version__

log = logging.getLogger(__name__)

USER_AGENT = f"course-triage/{__version__} (personal study tool; read-only)"
RETRYABLE_STATUS = frozenset({429, 502, 503, 504})
MAX_RETRY_AFTER_S = 120.0


class HttpError(Exception):
    """A request failed. The message never contains headers or query parameters."""


class ForbiddenRequest(HttpError):
    """The request would break a red line (non-GET, non-https, host not allowed)."""


class AuthError(HttpError):
    """401/403: the token or session is no longer valid."""


class AccessDenied(AuthError):
    """403: this token may not see this page. On a list it is the token; on one Ed thread,
    that thread (made private or hidden)."""


class NotFound(HttpError):
    """404: nothing at this address (an Ed thread deleted since the list was read)."""


class StatusError(HttpError):
    """The server answered with an error status, after any retries: unlike a network failure,
    it is about this address."""

    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class ClientPolicy:
    allowed_hosts: frozenset[str]
    min_interval_s: float = 1.0
    timeout_s: float = 30.0
    max_retries: int = 3
    backoff_base_s: float = 2.0
    extra_headers: Mapping[str, str] = field(default_factory=dict)
    # False for a source that limits its paths: the hook sees hosts, not each source's paths.
    follow_redirects: bool = True

    def __post_init__(self) -> None:
        if not self.allowed_hosts:
            raise ValueError("allowed_hosts must not be empty")
        if self.min_interval_s < 0 or self.max_retries < 0:
            raise ValueError("min_interval_s and max_retries must be non-negative")


def describe(url: httpx.URL) -> str:
    """URL for messages and logs: scheme, host and path only."""
    return f"{url.scheme}://{url.host}{url.path}"


def check_allowed(request: httpx.Request, allowed_hosts: frozenset[str]) -> None:
    if request.method != "GET":
        raise ForbiddenRequest(f"{request.method} is not allowed: this client is read-only")
    if request.url.scheme != "https":
        raise ForbiddenRequest(f"only https is allowed: {describe(request.url)}")
    if request.url.host not in allowed_hosts:
        raise ForbiddenRequest(f"host not on the allowlist: {request.url.host}")


class ReadOnlyClient:
    def __init__(
        self,
        policy: ClientPolicy,
        *,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._policy = policy
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._last_request_at: float | None = None
        self._client = httpx.Client(
            headers={**policy.extra_headers, "User-Agent": USER_AGENT},
            timeout=policy.timeout_s,
            follow_redirects=policy.follow_redirects,
            transport=transport,
            # Runs for the first request and for every redirect hop: each hop is checked, then
            # waits for its slot like any other request.
            event_hooks={
                "request": [
                    lambda r: check_allowed(r, policy.allowed_hosts),
                    lambda _: self._wait_for_slot(),
                ]
            },
        )

    def __enter__(self) -> "ReadOnlyClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def get(self, url: str, params: Mapping[str, str | int] | None = None) -> httpx.Response:
        target = httpx.URL(url)
        # Check before waiting or sending anything; the hook checks again (and on redirects).
        check_allowed(httpx.Request("GET", target), self._policy.allowed_hosts)
        with self._lock:
            return self._get_with_retries(target, params)

    def get_json(self, url: str, params: Mapping[str, str | int] | None = None) -> Any:
        response = self.get(url, params)
        try:
            return response.json()
        except ValueError as exc:
            raise HttpError(f"invalid JSON from {describe(response.url)}") from exc

    def _get_with_retries(
        self, url: httpx.URL, params: Mapping[str, str | int] | None
    ) -> httpx.Response:
        attempt = 0
        while True:
            started = self._clock()
            try:
                response = self._client.get(url, params=params)
            except ForbiddenRequest:
                raise
            except httpx.TransportError as exc:
                if attempt >= self._policy.max_retries:
                    raise HttpError(f"GET {describe(url)} failed: {type(exc).__name__}") from None
                delay = self._backoff(attempt, None)
            else:
                log.info(
                    "GET %s -> %d (%.0f ms)",
                    describe(response.url),
                    response.status_code,
                    (self._clock() - started) * 1000,
                )
                if response.is_success:
                    return response
                if response.is_redirect:  # only reached when the policy does not follow them
                    target = response.url.join(response.headers["Location"])
                    raise HttpError(
                        f"GET {describe(response.url)} -> {response.status_code}: "
                        f"redirected to {describe(target)}, not followed "
                        "(this source reads only its own paths)"
                    )
                if response.status_code in (401, 403):
                    error = AccessDenied if response.status_code == 403 else AuthError
                    raise error(
                        f"GET {describe(response.url)} -> {response.status_code}: "
                        "token or session is no longer valid"
                    )
                if response.status_code == 404:
                    raise NotFound(f"GET {describe(response.url)} -> 404")
                if (
                    response.status_code not in RETRYABLE_STATUS
                    or attempt >= self._policy.max_retries
                ):
                    raise StatusError(
                        f"GET {describe(response.url)} -> {response.status_code}",
                        response.status_code,
                    )
                delay = self._backoff(attempt, response.headers.get("Retry-After"))
            attempt += 1
            log.warning("retrying GET %s in %.1f s (attempt %d)", describe(url), delay, attempt)
            self._sleep(delay)

    def _wait_for_slot(self) -> None:
        now = self._clock()
        if self._last_request_at is not None:
            remaining = self._policy.min_interval_s - (now - self._last_request_at)
            if remaining > 0:
                self._sleep(remaining)
                now = self._clock()
        self._last_request_at = now

    def _backoff(self, attempt: int, retry_after: str | None) -> float:
        if retry_after is not None:
            try:
                return min(max(float(retry_after), 0.0), MAX_RETRY_AFTER_S)
            except ValueError:
                pass  # HTTP-date form: fall back to exponential backoff
        delay: float = self._policy.backoff_base_s * 2**attempt
        return delay
