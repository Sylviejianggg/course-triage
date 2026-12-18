import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest

from course_triage.sources.ed.anonymise import Anonymiser, Scrubber
from course_triage.sources.ed.api import EdApi, ed_policy, make_ed_api
from course_triage.sources.ed.sync import fingerprint, parse_thread, sync_ed_course, to_utc
from course_triage.sources.http import AuthError, HttpError, ReadOnlyClient
from course_triage.store import connect
from course_triage.store.courses import ensure_course
from tests.sources.ed.fake_ed import (
    COURSE_ID,
    EMAIL,
    REAL_NAMES,
    USERS,
    FakeEd,
    demo_threads,
    doc,
)

ANON = Anonymiser(b"s" * 32)


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    conn = connect(tmp_path / "t.db")
    yield conn
    conn.close()


@pytest.fixture
def course_id(conn: sqlite3.Connection) -> int:
    return ensure_course(conn, "DEMO1000", "T1")


def api_for(fake: FakeEd) -> EdApi:
    api, _ = make_ed_api("fake-token", transport=fake.transport, min_interval_s=0)
    return api


def sync(
    conn: sqlite3.Connection, course_id: int, fake: FakeEd, people: dict[str, str] | None = None
) -> tuple[int, int, int]:
    people = {} if people is None else people
    r = sync_ed_course(conn, api_for(fake), course_id, COURSE_ID, ANON, people)
    return r.new, r.updated, r.unchanged


def stored_text(conn: sqlite3.Connection) -> str:
    return " ".join(
        str(value)
        for table in ("ed_thread", "ed_post")
        for row in conn.execute(f"SELECT * FROM {table}").fetchall()
        for value in row
    )


def test_first_sync_stores_every_thread_and_post(conn: sqlite3.Connection, course_id: int) -> None:
    assert sync(conn, course_id, FakeEd()) == (3, 0, 0)
    assert conn.execute("SELECT count(*) FROM ed_thread").fetchone()[0] == 3
    kinds = conn.execute(
        "SELECT kind, count(*) FROM ed_post GROUP BY kind ORDER BY kind"
    ).fetchall()
    assert [tuple(r) for r in kinds] == [("answer", 1), ("body", 3), ("comment", 2)]


def test_comment_on_an_answer_points_to_it(conn: sqlite3.Connection, course_id: int) -> None:
    sync(conn, course_id, FakeEd())
    row = conn.execute(
        """
        SELECT parent.ed_id FROM ed_post child JOIN ed_post parent ON child.parent_id = parent.id
        WHERE child.ed_id = 9002
        """
    ).fetchone()
    assert row[0] == 9001


def test_second_sync_fetches_no_details(conn: sqlite3.Connection, course_id: int) -> None:
    sync(conn, course_id, FakeEd())
    fake = FakeEd()
    assert sync(conn, course_id, fake) == (0, 0, 3)
    assert fake.detail_requests() == []


def test_new_reply_triggers_refetch_and_replaces_posts(
    conn: sqlite3.Connection, course_id: int
) -> None:
    sync(conn, course_id, FakeEd())
    threads = demo_threads()
    threads[501]["reply_count"] = 1
    threads[501]["comments"] = [
        {
            "id": 9201,
            "type": "comment",
            "user_id": 12,
            "is_anonymous": False,
            "created_at": "2026-09-17T08:00:00+10:00",
            "content": "Got it",
            "comments": [],
        }
    ]
    fake = FakeEd(threads)
    assert sync(conn, course_id, fake) == (0, 1, 2)
    assert fake.detail_requests() == [501]
    count = conn.execute(
        "SELECT count(*) FROM ed_post p JOIN ed_thread t ON p.thread_id = t.id WHERE t.ed_id = 501"
    ).fetchone()[0]
    assert count == 2


def test_no_name_or_email_reaches_the_database(conn: sqlite3.Connection, course_id: int) -> None:
    sync(conn, course_id, FakeEd())
    stored = stored_text(conn)
    for name in REAL_NAMES:
        assert name.lower() not in stored.lower(), name
    assert EMAIL not in stored


def test_fingerprint_ignores_volatile_fields() -> None:
    item = {"id": 1, "title": "t", "reply_count": 0, "view_count": 5}
    assert fingerprint(item) == fingerprint({**item, "view_count": 99})
    assert fingerprint(item) != fingerprint({**item, "reply_count": 1})


def test_parse_thread_maps_kinds_and_anonymises() -> None:
    raw = demo_threads()[502]
    thread = parse_thread(raw, USERS, ANON, Scrubber(ANON.people(USERS)))
    assert thread.kind == "question"
    assert thread.category == "Lectures / Week 1"
    assert [(p.ed_id, p.kind, p.parent_ed_id) for p in thread.posts] == [
        (502, "body", None),
        (9001, "answer", None),
        (9002, "comment", 9001),
    ]
    assert thread.posts[1].author == "staff"
    assert thread.posts[0].author == thread.posts[2].author  # same student both times
    assert "`df.dropna()`" in thread.posts[0].body


def test_unknown_thread_type_is_stored_as_post() -> None:
    raw = {**demo_threads()[501], "type": "poll"}
    assert parse_thread(raw, USERS, ANON, Scrubber({})).kind == "post"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2026-09-15T20:15:00.000000+10:00", "2026-09-15T10:15:00Z"),
        ("2026-09-15T10:15:00Z", "2026-09-15T10:15:00Z"),
        ("2026-09-15T10:15:00", "2026-09-15T10:15:00Z"),
    ],
)
def test_to_utc(value: str, expected: str) -> None:
    assert to_utc(value) == expected


def test_names_of_people_who_never_posted_in_the_thread_are_scrubbed(
    conn: sqlite3.Connection, course_id: int
) -> None:
    """Regression: a real thread said "see <lecturer>'s notes" without the lecturer posting."""
    threads = demo_threads()
    threads[503]["content"] = doc("Please refer to Ada's course notes.")  # Ada is not in 503
    fake = FakeEd(threads, users_per_thread=True)
    sync(conn, course_id, fake)
    assert "Ada" not in stored_text(conn)


def test_names_learnt_later_are_scrubbed_from_threads_stored_earlier(
    conn: sqlite3.Connection, course_id: int
) -> None:
    threads = demo_threads()
    threads[503]["content"] = doc("Please refer to Ada's course notes.")
    only_503 = {503: threads[503]}
    people: dict[str, str] = {}
    sync(conn, course_id, FakeEd(only_503, users_per_thread=True), people)
    assert "Ada" in stored_text(conn)  # nobody has told us who Ada is yet

    r = sync_ed_course(
        conn, api_for(FakeEd(threads, users_per_thread=True)), course_id, COURSE_ID, ANON, people
    )
    assert r.rescrubbed >= 1
    assert "Ada" not in stored_text(conn)
    assert "Ada Lovelace" in people


def test_full_sync_refetches_everything(conn: sqlite3.Connection, course_id: int) -> None:
    sync(conn, course_id, FakeEd())
    fake = FakeEd()
    r = sync_ed_course(conn, api_for(fake), course_id, COURSE_ID, ANON, {}, full=True)
    assert (r.new, r.updated, r.unchanged) == (0, 3, 0)
    assert sorted(fake.detail_requests()) == [501, 502, 503]


def test_a_thread_deleted_after_the_list_was_read_is_skipped(
    conn: sqlite3.Connection, course_id: int
) -> None:
    """Ed lists a thread, then answers 404 for it: it was deleted in between. The threads after
    it are still stored, and the next sync tries it again."""
    fake = FakeEd()

    def deleted_502(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/threads/502":
            return httpx.Response(404)
        return fake.handle(request)

    api, _ = make_ed_api("fake-token", transport=httpx.MockTransport(deleted_502), min_interval_s=0)
    result = sync_ed_course(conn, api, course_id, COURSE_ID, ANON, {})
    assert (result.new, result.skipped) == (2, 1)
    stored = conn.execute("SELECT ed_id FROM ed_thread ORDER BY ed_id").fetchall()
    assert [r[0] for r in stored] == [501, 503]
    assert sync(conn, course_id, fake) == (1, 0, 2)


def test_a_thread_ed_will_not_show_is_skipped(conn: sqlite3.Connection, course_id: int) -> None:
    """403 on one thread (made private, or hidden by staff) is about that thread, not the
    token: the list answered. Skipped like a deleted one."""
    fake = FakeEd()

    def private_502(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/threads/502":
            return httpx.Response(403)
        return fake.handle(request)

    api, _ = make_ed_api("fake-token", transport=httpx.MockTransport(private_502), min_interval_s=0)
    result = sync_ed_course(conn, api, course_id, COURSE_ID, ANON, {})
    assert (result.new, result.skipped) == (2, 1)


def test_a_rejected_token_on_one_thread_still_stops_the_sync(
    conn: sqlite3.Connection, course_id: int
) -> None:
    fake = FakeEd()

    def expired_at_502(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/threads/502":
            return httpx.Response(401)
        return fake.handle(request)

    api, _ = make_ed_api(
        "fake-token", transport=httpx.MockTransport(expired_at_502), min_interval_s=0
    )
    with pytest.raises(AuthError):
        sync_ed_course(conn, api, course_id, COURSE_ID, ANON, {})


def stored_ids(conn: sqlite3.Connection) -> list[int]:
    return [r[0] for r in conn.execute("SELECT ed_id FROM ed_thread ORDER BY ed_id").fetchall()]


def test_a_full_sync_deletes_threads_gone_from_ed(conn: sqlite3.Connection, course_id: int) -> None:
    """Whoever deleted a post did not want it seen (ADR 0029 decision 3): no copy is kept."""
    sync(conn, course_id, FakeEd())
    fake = FakeEd()
    del fake.threads[502]
    r = sync_ed_course(conn, api_for(fake), course_id, COURSE_ID, ANON, {}, full=True)
    assert r.deleted == 1 and stored_ids(conn) == [501, 503]
    assert "dropna" not in stored_text(conn)  # its posts went with it


def test_a_plain_sync_keeps_threads_missing_from_the_list(
    conn: sqlite3.Connection, course_id: int
) -> None:
    sync(conn, course_id, FakeEd())
    fake = FakeEd()
    del fake.threads[502]
    r = sync_ed_course(conn, api_for(fake), course_id, COURSE_ID, ANON, {})
    assert r.deleted == 0 and stored_ids(conn) == [501, 502, 503]


def test_an_empty_list_deletes_nothing(conn: sqlite3.Connection, course_id: int) -> None:
    """An empty list is more likely Ed hiding the course than every post deleted."""
    sync(conn, course_id, FakeEd())
    r = sync_ed_course(conn, api_for(FakeEd({})), course_id, COURSE_ID, ANON, {}, full=True)
    assert (r.deleted, r.empty_list) == (0, True) and stored_ids(conn) == [501, 502, 503]


def changed_502_answering(status: int) -> httpx.MockTransport:
    """Ed lists thread 502 as changed, then answers ``status`` for its detail."""
    fake = FakeEd()
    fake.threads[502]["reply_count"] = 3  # changed, so its detail is fetched again

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/threads/502":
            return httpx.Response(status)
        return fake.handle(request)

    return httpx.MockTransport(handle)


@pytest.mark.parametrize("status", [404, 403])
def test_a_full_sync_deletes_a_stored_thread_that_answers_404_or_403(
    conn: sqlite3.Connection, course_id: int, status: int
) -> None:
    """Deleted, or made private: whoever did it does not want it seen (ADR 0029 decision 3)."""
    sync(conn, course_id, FakeEd())
    transport = changed_502_answering(status)
    api, _ = make_ed_api("fake-token", transport=transport, min_interval_s=0)
    r = sync_ed_course(conn, api, course_id, COURSE_ID, ANON, {}, full=True)
    assert (r.deleted, r.skipped) == (1, 0) and stored_ids(conn) == [501, 503]


@pytest.mark.parametrize("status", [404, 403])
def test_a_plain_sync_keeps_a_stored_thread_that_answers_404_or_403(
    conn: sqlite3.Connection, course_id: int, status: int
) -> None:
    """A plain sync sees only the few threads that changed, too few to tell posts deleted one
    by one from the student's access lost: only a full sync deletes."""
    sync(conn, course_id, FakeEd())
    transport = changed_502_answering(status)
    api, _ = make_ed_api("fake-token", transport=transport, min_interval_s=0)
    r = sync_ed_course(conn, api, course_id, COURSE_ID, ANON, {})
    assert (r.deleted, r.skipped) == (0, 1) and stored_ids(conn) == [501, 502, 503]


def test_a_full_sync_keeps_a_thread_the_list_left_out_but_ed_still_shows(
    conn: sqlite3.Connection, course_id: int
) -> None:
    """A thread deleted while the list is paged moves every later one back a place, so one
    live thread can fall between two pages. It is asked for on its own before being deleted."""
    sync(conn, course_id, FakeEd())
    fake = FakeEd()

    def list_without_502(request: httpx.Request) -> httpx.Response:
        response = fake.handle(request)
        if request.url.path.endswith("/threads") and "courses" in request.url.path:
            page = [t for t in response.json()["threads"] if t["id"] != 502]
            return httpx.Response(200, json={"threads": page})
        return response

    api, _ = make_ed_api(
        "fake-token", transport=httpx.MockTransport(list_without_502), min_interval_s=0
    )
    r = sync_ed_course(conn, api, course_id, COURSE_ID, ANON, {}, full=True)
    assert r.deleted == 0 and stored_ids(conn) == [501, 502, 503]


def test_a_full_sync_refreshes_a_thread_the_list_left_out(
    conn: sqlite3.Connection, course_id: int
) -> None:
    sync(conn, course_id, FakeEd())
    fake = FakeEd()
    fake.threads[502]["title"] = "Does dropna() change the frame? (edited)"

    def list_without_502(request: httpx.Request) -> httpx.Response:
        response = fake.handle(request)
        if request.url.path == f"/api/courses/{COURSE_ID}/threads":
            page = [t for t in response.json()["threads"] if t["id"] != 502]
            return httpx.Response(200, json={"threads": page})
        return response

    api, _ = make_ed_api(
        "fake-token", transport=httpx.MockTransport(list_without_502), min_interval_s=0
    )
    r = sync_ed_course(conn, api, course_id, COURSE_ID, ANON, {}, full=True)
    assert (r.updated, r.deleted) == (3, 0) and "(edited)" in stored_text(conn)


def left_out_502_503(answer_503: Callable[[], httpx.Response]) -> httpx.MockTransport:
    """502 deleted on Ed; 503 left out of the list too, and looked up with ``answer_503``."""
    fake = FakeEd()
    del fake.threads[502], fake.threads[503]

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/threads/503":
            return answer_503()
        return fake.handle(request)

    return httpx.MockTransport(handle)


def test_a_full_sync_keeps_a_left_out_thread_with_an_odd_answer(
    conn: sqlite3.Connection, course_id: int, caplog: pytest.LogCaptureFixture
) -> None:
    """One thread answering an unexpected 4xx must not fail every later full sync, and the
    answer is logged so a thread kept on every run shows up."""
    sync(conn, course_id, FakeEd())
    transport = left_out_502_503(lambda: httpx.Response(400))
    api, _ = make_ed_api("fake-token", transport=transport, min_interval_s=0)
    r = sync_ed_course(conn, api, course_id, COURSE_ID, ANON, {}, full=True)
    assert (r.deleted, r.skipped) == (1, 1) and stored_ids(conn) == [501, 503]
    assert "-> 400" in caplog.text


def test_a_full_sync_deletes_a_left_out_thread_that_answers_410(
    conn: sqlite3.Connection, course_id: int
) -> None:
    sync(conn, course_id, FakeEd())
    transport = left_out_502_503(lambda: httpx.Response(410))
    api, _ = make_ed_api("fake-token", transport=transport, min_interval_s=0)
    r = sync_ed_course(conn, api, course_id, COURSE_ID, ANON, {}, full=True)
    assert (r.deleted, r.skipped) == (2, 0) and stored_ids(conn) == [501]


def refuse() -> httpx.Response:
    raise httpx.ConnectError("no network")


@pytest.mark.parametrize(
    "answer",
    [lambda: httpx.Response(500), lambda: httpx.Response(429), refuse],
    ids=["server error", "rate limited", "no network"],
)
def test_a_full_sync_fails_on_a_server_or_network_error_and_deletes_nothing(
    conn: sqlite3.Connection, course_id: int, answer: Callable[[], httpx.Response]
) -> None:
    """Ed down or the network gone is not about one thread: the course's sync fails, as it does
    for a listed thread, instead of skipping every lookup and reporting success."""
    sync(conn, course_id, FakeEd())
    client = ReadOnlyClient(
        ed_policy("fake-token", 0), transport=left_out_502_503(answer), sleep=lambda _: None
    )
    with pytest.raises(HttpError):
        sync_ed_course(conn, EdApi(client), course_id, COURSE_ID, ANON, {}, full=True)
    assert stored_ids(conn) == [501, 502, 503]


def many_threads() -> dict[int, dict[str, object]]:
    base = demo_threads()[501]
    return {i: {**base, "id": i, "title": f"Thread {i}"} for i in range(1, 21)}


def access_lost(status: int) -> httpx.MockTransport:
    """After an access change: the list holds two pinned threads, the rest answer ``status``."""
    fake = FakeEd(many_threads())

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == f"/api/courses/{COURSE_ID}/threads":
            page = [t for t in fake.handle(request).json()["threads"] if t["id"] <= 2]
            return httpx.Response(200, json={"threads": page})
        if request.url.path.startswith("/api/threads/") and int(request.url.path[13:]) > 2:
            return httpx.Response(status)
        return fake.handle(request)

    return httpx.MockTransport(handle)


@pytest.mark.parametrize("status", [404, 403])
def test_more_than_a_tenth_gone_at_once_deletes_none(
    conn: sqlite3.Connection, course_id: int, status: int
) -> None:
    """More than a tenth of the stored threads, and more than five, is likely the student's
    access, not posts deleted one by one: nothing is deleted, and the sync says so."""
    sync(conn, course_id, FakeEd(many_threads()))
    api, _ = make_ed_api("fake-token", transport=access_lost(status), min_interval_s=0)
    r = sync_ed_course(conn, api, course_id, COURSE_ID, ANON, {}, full=True)
    assert (r.deleted, r.held_back) == (0, 18) and len(stored_ids(conn)) == 20


def test_many_gone_are_deleted_when_allowed(conn: sqlite3.Connection, course_id: int) -> None:
    sync(conn, course_id, FakeEd(many_threads()))
    api, _ = make_ed_api("fake-token", transport=access_lost(404), min_interval_s=0)
    r = sync_ed_course(
        conn, api, course_id, COURSE_ID, ANON, {}, full=True, allow_many_deletions=True
    )
    assert (r.deleted, r.held_back) == (18, 0) and stored_ids(conn) == [1, 2]


def test_a_few_gone_out_of_many_are_deleted(conn: sqlite3.Connection, course_id: int) -> None:
    sync(conn, course_id, FakeEd(many_threads()))
    fake = FakeEd(many_threads())
    for i in range(1, 6):  # five: not more than five
        del fake.threads[i]
    r = sync_ed_course(conn, api_for(fake), course_id, COURSE_ID, ANON, {}, full=True)
    assert (r.deleted, r.held_back) == (5, 0) and len(stored_ids(conn)) == 15


def test_every_stored_thread_gone_at_once_deletes_none(
    conn: sqlite3.Connection, course_id: int
) -> None:
    """A small course: three threads is not more than five, but all of them at once is the
    student's access, not the posts."""
    sync(conn, course_id, FakeEd())
    fake = FakeEd()

    def all_hidden(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/api/threads/"):
            return httpx.Response(403)
        return fake.handle(request)

    api, _ = make_ed_api("fake-token", transport=httpx.MockTransport(all_hidden), min_interval_s=0)
    r = sync_ed_course(conn, api, course_id, COURSE_ID, ANON, {}, full=True)
    assert (r.deleted, r.held_back) == (0, 3) and stored_ids(conn) == [501, 502, 503]
