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


def test_list_threads_pages_until_an_empty_page() -> None:
    base = demo_threads()[501]
    threads = {i: {**base, "id": i} for i in range(1, 2 * PAGE_SIZE + 51)}
    fake = FakeEd(threads)
    listed = make_api(fake).list_threads(COURSE_ID)
    assert len(listed) == 2 * PAGE_SIZE + 50
    offsets = [int(r.url.params["offset"]) for r in fake.requests]
    assert offsets == [0, PAGE_SIZE, 2 * PAGE_SIZE, 2 * PAGE_SIZE + 50]


def test_list_threads_reads_on_when_ed_gives_fewer_than_asked() -> None:
    """A page shorter than the limit is not the end: Ed may cap pages below it. Stopping there
    would leave threads out, and a full sync deletes what the list leaves out (ADR 0029)."""
    fake = FakeEd({i: {"id": i, "title": f"t{i}", "type": "post"} for i in range(1, 76)})

    def capped(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        if "limit" in params:
            params["limit"] = str(min(int(params["limit"]), 30))
        return fake.handle(
            request.__class__("GET", request.url.copy_with(params=params), headers=request.headers)
        )

    api, client = make_ed_api("fake-token", transport=httpx.MockTransport(capped), min_interval_s=0)
    with client:
        ids = [t["id"] for t in api.list_threads(COURSE_ID)]
    assert sorted(ids) == list(range(1, 76))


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


def test_list_threads_ends_when_a_page_brings_nothing_new(caplog: pytest.LogCaptureFixture) -> None:
    """Ed ignoring the offset, or giving the last page again past the end, ends the list instead
    of looping. A list cut short deletes nothing by itself: a full sync deletes a thread only
    when it answers 404 on its own (ADR 0029 decision 3)."""
    fake = FakeEd({i: {"id": i, "title": f"t{i}", "type": "post"} for i in range(1, 11)})

    def same_page(request: httpx.Request) -> httpx.Response:
        return fake.handle(
            request.__class__(
                "GET",
                request.url.copy_remove_param("offset").copy_add_param("offset", "0"),
                headers=request.headers,
            )
        )

    api, client = make_ed_api(
        "fake-token", transport=httpx.MockTransport(same_page), min_interval_s=0
    )
    with client:
        assert len(api.list_threads(COURSE_ID)) == 10
    assert len(fake.requests) == 2
    assert "the thread list may be incomplete" in caplog.text  # said, not silent


def test_list_threads_ends_on_reshuffled_repeats() -> None:
    """Pages of threads already seen, in a different order each time, must not loop forever."""
    fake = FakeEd({i: {"id": i, "title": f"t{i}", "type": "post"} for i in range(1, 11)})
    calls = 0

    def shuffled(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls > 50:
            raise AssertionError("still paging")
        response = fake.handle(request)
        if int(request.url.params["offset"]) == 0:
            return response
        page = sorted(fake.threads.values(), key=lambda t: (t["id"] * calls) % 7)
        return httpx.Response(200, json={"threads": page})

    api, client = make_ed_api(
        "fake-token", transport=httpx.MockTransport(shuffled), min_interval_s=0
    )
    with client:
        assert len(api.list_threads(COURSE_ID)) == 10


def test_a_page_of_only_repeats_after_a_new_thread_is_not_an_error() -> None:
    # 100 threads exactly; one is posted after the first page, so the second page holds only
    # the first page's last thread again.
    fake = FakeEd({i: {"id": i, "title": f"t{i}", "type": "post"} for i in range(1, PAGE_SIZE + 1)})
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
    assert sorted(ids) == list(range(1, PAGE_SIZE + 1))


def test_a_thread_listed_twice_on_one_page_is_listed_once() -> None:
    fake = FakeEd({i: {"id": i, "title": f"t{i}", "type": "post"} for i in range(1, 4)})

    def doubled(request: httpx.Request) -> httpx.Response:
        response = fake.handle(request)
        page = response.json()["threads"]
        return httpx.Response(200, json={"threads": page + page[:1]})

    api, client = make_ed_api(
        "fake-token", transport=httpx.MockTransport(doubled), min_interval_s=0
    )
    with client:
        assert sorted(t["id"] for t in api.list_threads(COURSE_ID)) == [1, 2, 3]
