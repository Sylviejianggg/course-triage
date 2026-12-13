import httpx
import pytest

from course_triage.sources.ed.api import PAGE_SIZE, EdApi, make_ed_api
from course_triage.sources.http import ForbiddenRequest, HttpError
from tests.sources.ed.fake_ed import COURSE_ID, FakeEd, demo_threads


def make_api(fake: FakeEd) -> EdApi:
    api, _ = make_ed_api("fake-token", transport=fake.transport, min_interval_s=0)
    return api


@pytest.mark.parametrize(
    "path",
    [
        "/lessons/42",  # Ed marks lessons as viewed
        "/challenges/7",  # workspaces create attempt records
        f"/courses/{COURSE_ID}/lessons",
        "/threads/1/comments",
        "/user",
        "/threads/../lessons/1",
    ],
)
def test_only_thread_paths_are_reachable(path: str) -> None:
    fake = FakeEd()
    with pytest.raises(ForbiddenRequest, match="not allowed"):
        make_api(fake)._get(path)
    assert fake.requests == []


def test_a_redirect_cannot_leave_the_thread_paths() -> None:
    hits: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        hits.append(request.url.path)
        if request.url.path == "/api/threads/5":
            return httpx.Response(302, headers={"Location": "https://edstem.org/api/lessons/9"})
        return httpx.Response(200, json={"thread": {"id": 5}, "users": []})

    api, client = make_ed_api("t", transport=httpx.MockTransport(handle), min_interval_s=0)
    with client, pytest.raises(HttpError) as raised:
        api.get_thread(5)
    assert hits == ["/api/threads/5"]
    # Say why the sync stopped and where Ed pointed, not just "-> 302".
    message = str(raised.value)
    assert "302" in message
    assert "redirect" in message
    assert "https://edstem.org/api/lessons/9" in message


def test_a_relative_redirect_names_the_full_target() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(301, headers={"Location": "/api/threads/5/?token=secret"})

    api, client = make_ed_api("t", transport=httpx.MockTransport(handle), min_interval_s=0)
    with client, pytest.raises(HttpError) as raised:
        api.get_thread(5)
    message = str(raised.value)
    assert "https://edstem.org/api/threads/5/" in message
    assert "secret" not in message  # query strings are never printed


def test_list_threads_pages_until_a_short_page() -> None:
    base = demo_threads()[501]
    threads = {i: {**base, "id": i} for i in range(1, 2 * PAGE_SIZE + 51)}
    fake = FakeEd(threads)
    listed = make_api(fake).list_threads(COURSE_ID)
    assert len(listed) == 2 * PAGE_SIZE + 50
    offsets = [int(r.url.params["offset"]) for r in fake.requests]
    assert offsets == [0, PAGE_SIZE, 2 * PAGE_SIZE]


def test_a_thread_posted_while_listing_does_not_list_another_twice() -> None:
    # Offset paging over newest first: a new thread shifts the next page down by one.
    fake = FakeEd({i: {"id": i, "title": f"t{i}", "type": "post"} for i in range(1, 151)})
    listed = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal listed
        response = fake.handle(request)
        listed += 1
        if listed == 1:
            fake.threads[1000] = {"id": 1000, "title": "new", "type": "post"}
        return response

    api, client = make_ed_api("fake-token", transport=httpx.MockTransport(handle), min_interval_s=0)
    with client:
        ids = [t["id"] for t in api.list_threads(COURSE_ID)]
    assert sorted(ids) == list(range(1, 151))


def test_requests_carry_token_user_agent_and_accept() -> None:
    fake = FakeEd()
    make_api(fake).list_threads(COURSE_ID)
    headers = fake.requests[0].headers
    assert headers["Authorization"] == "Bearer fake-token"
    assert headers["Accept"] == "application/json"
    assert headers["User-Agent"].startswith("course-triage/")


def test_get_thread_returns_detail_and_users() -> None:
    thread, users = make_api(FakeEd()).get_thread(502)
    assert thread["title"].startswith("Does dropna()")
    assert {u["id"] for u in users} == {1, 2, 11, 12}
