import sqlite3
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

from course_triage.sources.ed.anonymise import Anonymiser, Scrubber
from course_triage.sources.ed.api import EdApi, make_ed_api
from course_triage.sources.ed.sync import fingerprint, parse_thread, sync_ed_course, to_utc
from course_triage.sources.http import AuthError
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
