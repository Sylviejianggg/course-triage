from collections.abc import Callable

import httpx
import pytest

from course_triage.sources.http import (
    USER_AGENT,
    AuthError,
    ClientPolicy,
    ForbiddenRequest,
    HttpError,
    ReadOnlyClient,
)

HOST = "api.example.test"
BASE = f"https://{HOST}"
TOKEN = "secret-token-value"


class FakeClock:
    """Time only moves when the client sleeps, so tests are instant and exact."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


Handler = Callable[[httpx.Request], httpx.Response]


def make_client(
    handler: Handler, clock: FakeClock | None = None, **policy: object
) -> tuple[ReadOnlyClient, FakeClock, list[httpx.Request]]:
    clock = clock or FakeClock()
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    settings: dict[str, object] = {
        "allowed_hosts": frozenset({HOST}),
        "min_interval_s": 1.0,
        "extra_headers": {"Authorization": f"Bearer {TOKEN}"},
        **policy,
    }
    client = ReadOnlyClient(
        ClientPolicy(**settings),  # type: ignore[arg-type]
        transport=httpx.MockTransport(record),
        clock=clock,
        sleep=clock.sleep,
    )
    return client, clock, seen


def ok(_: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"ok": True})


def test_get_json_sends_user_agent_and_auth() -> None:
    client, _, seen = make_client(ok)
    assert client.get_json(f"{BASE}/threads", {"limit": 30}) == {"ok": True}
    request = seen[0]
    assert request.method == "GET"
    assert request.headers["User-Agent"] == USER_AGENT
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert request.url.params["limit"] == "30"


def test_has_no_write_methods() -> None:
    client, _, _ = make_client(ok)
    for name in ("post", "put", "patch", "delete", "request", "send"):
        assert not hasattr(client, name)


def test_non_get_is_blocked_even_on_the_underlying_client() -> None:
    client, _, seen = make_client(ok)
    with pytest.raises(ForbiddenRequest, match="read-only"):
        client._client.post(f"{BASE}/threads")
    assert seen == []


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("https://evil.example.test/x", "allowlist"),
        (f"http://{HOST}/x", "https"),
    ],
)
def test_disallowed_urls_never_reach_the_network(url: str, message: str) -> None:
    client, clock, seen = make_client(ok)
    with pytest.raises(ForbiddenRequest, match=message):
        client.get(url)
    assert seen == []
    assert clock.sleeps == []


def test_redirect_to_disallowed_host_is_blocked() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == HOST:
            return httpx.Response(302, headers={"Location": "https://elsewhere.test/x"})
        return httpx.Response(200)

    client, _, seen = make_client(handler)
    with pytest.raises(ForbiddenRequest, match="allowlist"):
        client.get(f"{BASE}/start")
    assert [r.url.host for r in seen] == [HOST]


def test_redirect_within_allowlist_is_followed() -> None:
    other = "files.example.test"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == HOST:
            return httpx.Response(302, headers={"Location": f"https://{other}/f"})
        return httpx.Response(200, text="file")

    client, _, _ = make_client(handler, allowed_hosts=frozenset({HOST, other}))
    assert client.get(f"{BASE}/start").text == "file"


def test_requests_are_spaced_by_min_interval() -> None:
    client, clock, _ = make_client(ok, min_interval_s=2.5)
    client.get(f"{BASE}/a")
    client.get(f"{BASE}/b")
    clock.now += 1.0  # time passes between calls on its own
    client.get(f"{BASE}/c")
    assert clock.sleeps == [2.5, 1.5]


def test_redirect_hops_are_spaced_by_min_interval() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        hops = int(request.url.path.rsplit("/", 1)[1])
        if hops == 0:
            return httpx.Response(200)
        return httpx.Response(302, headers={"Location": f"{BASE}/r/{hops - 1}"})

    client, clock, seen = make_client(handler, min_interval_s=2.0)
    client.get(f"{BASE}/r/3")
    assert len(seen) == 4
    assert clock.sleeps == [2.0, 2.0, 2.0]


def test_retries_429_honouring_retry_after() -> None:
    responses = iter([httpx.Response(429, headers={"Retry-After": "7"}), httpx.Response(200)])
    client, clock, seen = make_client(lambda _: next(responses), min_interval_s=0)
    assert client.get(f"{BASE}/x").status_code == 200
    assert len(seen) == 2
    assert clock.sleeps == [7.0]


def test_retry_after_is_capped() -> None:
    responses = iter([httpx.Response(503, headers={"Retry-After": "99999"}), httpx.Response(200)])
    client, clock, _ = make_client(lambda _: next(responses), min_interval_s=0)
    client.get(f"{BASE}/x")
    assert clock.sleeps == [120.0]


def test_exponential_backoff_then_give_up() -> None:
    client, clock, seen = make_client(
        lambda _: httpx.Response(503), min_interval_s=0, max_retries=3, backoff_base_s=2.0
    )
    with pytest.raises(HttpError, match="503"):
        client.get(f"{BASE}/x")
    assert len(seen) == 4
    assert clock.sleeps == [2.0, 4.0, 8.0]


def test_transport_errors_are_retried() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ConnectTimeout("timed out", request=request)
        return httpx.Response(200)

    client, _, _ = make_client(handler, min_interval_s=0)
    assert client.get(f"{BASE}/x").status_code == 200
    assert calls == 2


@pytest.mark.parametrize("status", [401, 403])
def test_auth_failures_are_not_retried(status: int) -> None:
    client, clock, seen = make_client(lambda _: httpx.Response(status), min_interval_s=0)
    with pytest.raises(AuthError, match="no longer valid"):
        client.get(f"{BASE}/x")
    assert len(seen) == 1
    assert clock.sleeps == []


def test_client_errors_are_not_retried() -> None:
    client, _, seen = make_client(lambda _: httpx.Response(404), min_interval_s=0)
    with pytest.raises(HttpError, match="404"):
        client.get(f"{BASE}/x")
    assert len(seen) == 1


def test_error_messages_leak_neither_headers_nor_query() -> None:
    client, _, _ = make_client(lambda _: httpx.Response(500), min_interval_s=0)
    with pytest.raises(HttpError) as exc:
        client.get(f"{BASE}/x", {"token": "query-secret"})
    message = str(exc.value)
    assert TOKEN not in message
    assert "query-secret" not in message
    assert f"{BASE}/x" in message


def test_invalid_json_is_reported() -> None:
    client, _, _ = make_client(lambda _: httpx.Response(200, text="<html>"))
    with pytest.raises(HttpError, match="invalid JSON"):
        client.get_json(f"{BASE}/x")


def test_policy_validation() -> None:
    with pytest.raises(ValueError, match="allowed_hosts"):
        ClientPolicy(allowed_hosts=frozenset())
