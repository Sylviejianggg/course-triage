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
from course_triage.sources.http import AccessDenied, NotFound
from course_triage.store import transaction
from course_triage.store.ed import replace_thread, rescrub, thread_fingerprints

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
    skipped: int = 0  # listed, then gone (deleted) or hidden (private) when fetched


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


def sync_ed_course(
    conn: sqlite3.Connection,
    api: EdApi,
    course_db_id: int,
    ed_course_id: int,
    anonymiser: Anonymiser,
    people: dict[str, str],
    *,
    full: bool = False,
) -> EdSyncResult:
    """Sync one course. ``people`` is the course-wide name directory; it is updated in place
    and the caller saves it. ``full`` re-fetches every thread, e.g. after scrubbing rules
    change."""
    result = EdSyncResult()
    known = thread_fingerprints(conn, course_db_id)
    for item in api.list_threads(ed_course_id):
        fp = fingerprint(item)
        previous = known.get(item["id"])
        if previous == fp and not full:
            result.unchanged += 1
            continue
        try:
            raw, users = api.get_thread(item["id"])
        except (NotFound, AccessDenied):
            # Deleted since the list was read, or made private: the list itself answered, so
            # the token is fine. Not stored, so the next sync looks again.
            result.skipped += 1
            continue
        people.update(anonymiser.people(users))
        thread = parse_thread(raw, users, anonymiser, Scrubber(people))
        with transaction(conn):
            replace_thread(conn, course_db_id, thread, fp)
        if previous is None:
            result.new += 1
        else:
            result.updated += 1
    # A name learnt in this run may already sit in threads stored earlier: scrub them again.
    with transaction(conn):
        result.rescrubbed = rescrub(conn, course_db_id, Scrubber(people))
    return result
