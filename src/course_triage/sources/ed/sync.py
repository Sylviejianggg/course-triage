"""Incremental Ed sync: list threads, fetch detail only for new or changed ones.

A thread's *fingerprint* is a hash of the list-view fields that change when the thread is
edited or gets a reply. Unchanged fingerprints mean no detail request, so a second run costs
only the list pages. Each thread is written in its own transaction: an interrupted sync keeps
what it finished and the next run picks up the rest.
"""

import hashlib
import json
import logging
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from course_triage.models import THREAD_KINDS, EdPost, EdThread
from course_triage.sources.ed.anonymise import Anonymiser, Scrubber
from course_triage.sources.ed.api import EdApi
from course_triage.sources.ed.convert import ed_to_markdown
from course_triage.sources.http import (
    RETRYABLE_STATUS,
    AccessDenied,
    NotFound,
    StatusError,
)
from course_triage.store import transaction
from course_triage.store.ed import delete_threads, replace_thread, rescrub, thread_fingerprints

log = logging.getLogger(__name__)

# List-view fields whose change means the thread detail must be fetched again.
FINGERPRINT_FIELDS = (
    "title",
    "type",
    "category",
    "subcategory",
    "content",
    "updated_at",
    "reply_count",
)


@dataclass
class EdSyncResult:
    new: int = 0
    updated: int = 0
    unchanged: int = 0
    rescrubbed: int = 0
    skipped: int = 0  # new and gone or hidden when fetched, or a lookup that failed
    deleted: int = 0  # stored, and answered 404 or 403 on its own (ADR 0029 decision 3)
    held_back: int = 0  # gone or hidden, but too many at once to delete (MANY_GONE)
    empty_list: bool = False  # a full sync got no threads at all, so deleted none


# More threads gone at once than this many, and than this share of those stored, or every one of
# them, is more likely the student's access (a lost enrolment, an archived course) than posts
# deleted one by one.
MANY_GONE = 5
MANY_GONE_SHARE = 0.1


def too_many_gone(gone: int, stored: int) -> bool:
    return gone >= stored or (gone > MANY_GONE and gone > MANY_GONE_SHARE * stored)


def fingerprint(thread: Mapping[str, Any]) -> str:
    fields = {key: thread.get(key) for key in FINGERPRINT_FIELDS}
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def to_utc(timestamp: str | None) -> str:
    if not timestamp:
        return "1970-01-01T00:00:00Z"
    parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_thread(
    raw: Mapping[str, Any],
    users: Sequence[Mapping[str, Any]],
    anonymiser: Anonymiser,
    scrub: Callable[[str], str],
) -> EdThread:
    """Turn Ed's thread JSON into an anonymised EdThread. Names never leave this function."""
    by_id = {u["id"]: u for u in users}

    def author(item: Mapping[str, Any]) -> str:
        return anonymiser.tag(
            by_id.get(item.get("user_id")),
            anonymous=bool(item.get("is_anonymous")),
            post_key=str(item["id"]),
        )

    def body(item: Mapping[str, Any]) -> str:
        text = ed_to_markdown(item.get("content") or item.get("document"))
        return scrub(text)

    posts = [EdPost(raw["id"], None, "body", author(raw), body(raw), to_utc(raw.get("created_at")))]

    def walk(items: Sequence[Mapping[str, Any]] | None, parent: int | None) -> None:
        for item in items or []:
            kind = "answer" if item.get("type") == "answer" and parent is None else "comment"
            posts.append(
                EdPost(
                    item["id"],
                    parent if kind == "comment" else None,
                    kind,
                    author(item),
                    body(item),
                    to_utc(item.get("created_at")),
                )
            )
            walk(item.get("comments"), item["id"])

    walk(raw.get("answers"), None)
    walk(raw.get("comments"), None)

    kind = raw.get("type", "post")
    if kind not in THREAD_KINDS:
        log.warning("unknown Ed thread type %r, storing as 'post'", kind)
        kind = "post"
    category = " / ".join(c for c in (raw.get("category"), raw.get("subcategory")) if c)
    return EdThread(
        ed_id=raw["id"],
        kind=kind,
        category=category,
        title=scrub(raw.get("title") or ""),
        created_at=to_utc(raw.get("created_at")),
        posts=tuple(posts),
    )


def _store(
    conn: sqlite3.Connection,
    course_db_id: int,
    raw: Mapping[str, Any],
    users: Sequence[Mapping[str, Any]],
    fp: str,
    anonymiser: Anonymiser,
    people: dict[str, str],
) -> None:
    people.update(anonymiser.people(users))
    thread = parse_thread(raw, users, anonymiser, Scrubber(people))
    with transaction(conn):
        replace_thread(conn, course_db_id, thread, fp)


def sync_ed_course(
    conn: sqlite3.Connection,
    api: EdApi,
    course_db_id: int,
    ed_course_id: int,
    anonymiser: Anonymiser,
    people: dict[str, str],
    *,
    full: bool = False,
    allow_many_deletions: bool = False,
) -> EdSyncResult:
    """Sync one course. ``people`` is the course-wide name directory; it is updated in place
    and the caller saves it. ``full`` re-fetches every thread, e.g. after scrubbing rules
    change, and looks up the stored threads the list no longer has.

    In a full sync only, a stored thread is deleted, posts and all, when Ed answers 404 or 403
    for it on its own:
    whoever deleted it or made it private did not want it seen (ADR 0029 decision 3). Not for
    being left out of the list, which can skip a live thread when another is deleted while it
    is paged. When too many answer so at once (too_many_gone), none is deleted unless
    ``allow_many_deletions``: that is more likely the student's access than the posts."""
    result = EdSyncResult()
    gone: list[int] = []  # stored threads that answered 404 or 403, deleted at the end
    known = thread_fingerprints(conn, course_db_id)
    listed = api.list_threads(ed_course_id)
    for item in listed:
        fp = fingerprint(item)
        previous = known.get(item["id"])
        if previous == fp and not full:
            result.unchanged += 1
            continue
        try:
            raw, users = api.get_thread(item["id"])
        except (NotFound, AccessDenied):
            # Deleted or made private since the list was read. Only a full sync deletes: a plain
            # one sees too few threads to tell that from the student's access lost. Kept or not
            # stored, it is looked at again next time.
            if full and previous is not None:
                gone.append(item["id"])
            else:
                result.skipped += 1
            continue
        _store(conn, course_db_id, raw, users, fp, anonymiser, people)
        if previous is None:
            result.new += 1
        else:
            result.updated += 1
    if full and known:
        # Only a list read to the end says what is gone. An empty one is more likely Ed hiding
        # the course than every thread deleted: keep them, and say so.
        if not listed:
            result.empty_list = True
        else:
            # Left out of the list: deleted, or a live thread that fell between two pages.
            # Each is asked for on its own.
            for ed_id in sorted(known.keys() - {item["id"] for item in listed}):
                try:
                    raw, users = api.get_thread(ed_id)
                except (NotFound, AccessDenied):
                    gone.append(ed_id)
                    continue
                except StatusError as error:
                    if error.status >= 500 or error.status in RETRYABLE_STATUS:
                        # Ed down or rate-limiting, as for a listed thread: the course's sync
                        # fails rather than keep asking.
                        raise
                    if error.status == 410:  # Gone: deleted, as a 404 says
                        gone.append(ed_id)
                        continue
                    # An unexpected answer about this thread only: kept, and the sync goes on,
                    # or one odd thread would fail every later full sync. Logged, so a thread
                    # kept on every run shows up. A network failure, a rejected token or a
                    # red-line guard are not caught: they fail the sync.
                    log.warning("%s: kept", error)
                    result.skipped += 1
                    continue
                # Still on Ed: refreshed like the listed ones. Its stored fingerprint stays, so
                # the next plain sync compares it with the list as before.
                _store(conn, course_db_id, raw, users, known[ed_id], anonymiser, people)
                result.updated += 1
    if gone and too_many_gone(len(gone), len(known)) and not allow_many_deletions:
        result.held_back = len(gone)
    elif gone:
        with transaction(conn):
            result.deleted = delete_threads(conn, course_db_id, gone)
    # A name learnt in this run may already sit in threads stored earlier: scrub them again.
    with transaction(conn):
        result.rescrubbed = rescrub(conn, course_db_id, Scrubber(people))
    return result
