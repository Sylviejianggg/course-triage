"""Check that the real Ed API returns the fields this project relies on.

Prints field NAMES and a few enum values (thread types, course roles) only, never any
content, title or name. Makes one paged list request per 100 threads plus one detail request.

    uv run python scripts/ed_probe.py
"""

from collections import Counter
from typing import Any

from course_triage.config import load_config, load_env, require_secret
from course_triage.sources.ed.api import make_ed_api
from course_triage.sources.ed.sync import FINGERPRINT_FIELDS

DETAIL_FIELDS_USED = (
    "id",
    "type",
    "title",
    "category",
    "subcategory",
    "created_at",
    "user_id",
    "is_anonymous",
    "content",
    "answers",
    "comments",
)
POST_FIELDS_USED = ("id", "type", "user_id", "is_anonymous", "created_at", "content", "comments")
USER_FIELDS_USED = ("id", "name", "course_role")


def report(label: str, obj: dict[str, Any], used: tuple[str, ...]) -> None:
    missing = [f for f in used if f not in obj]
    print(f"{label}: {len(obj)} fields; used fields missing: {missing or 'none'}")


def main() -> None:
    config = load_config()
    token = require_secret(load_env(), "ED_API_TOKEN")
    course = next(c for c in config.courses if c.ed is not None)
    assert course.ed is not None
    api, client = make_ed_api(token, config.ed_api_base, min_interval_s=config.ed_min_interval_s)
    with client:
        threads = api.list_threads(course.ed.course_id)
        print(f"threads: {len(threads)}")
        print(f"thread types: {dict(Counter(t.get('type') for t in threads))}")
        missing = [f for f in FINGERPRINT_FIELDS if f not in threads[0]]
        print(f"fingerprint fields missing from list view: {missing or 'none'}")

        sample = max(threads, key=lambda t: t.get("reply_count") or 0)
        thread, users = api.get_thread(sample["id"])
    report("thread detail", thread, DETAIL_FIELDS_USED)
    posts = (thread.get("answers") or []) + (thread.get("comments") or [])
    if posts:
        report("answer/comment", posts[0], POST_FIELDS_USED)
        print(f"post types: {dict(Counter(p.get('type') for p in posts))}")
    if users:
        report("user", users[0], USER_FIELDS_USED)
        print(f"course roles: {dict(Counter(u.get('course_role') for u in users))}")


if __name__ == "__main__":
    main()
