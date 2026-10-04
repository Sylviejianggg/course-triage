import pytest

from course_triage.sources.ed.api import PAGE_SIZE, EdApi, make_ed_api
from course_triage.sources.http import ForbiddenRequest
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


def test_list_threads_pages_until_a_short_page() -> None:
    base = demo_threads()[501]
    threads = {i: {**base, "id": i} for i in range(1, 2 * PAGE_SIZE + 51)}
    fake = FakeEd(threads)
    listed = make_api(fake).list_threads(COURSE_ID)
    assert len(listed) == 2 * PAGE_SIZE + 50
    offsets = [int(r.url.params["offset"]) for r in fake.requests]
    assert offsets == [0, PAGE_SIZE, 2 * PAGE_SIZE]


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
