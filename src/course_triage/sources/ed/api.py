"""Ed API access: thread list and thread detail, nothing else.

Every path is checked against ALLOWED_PATHS before a request is made. In particular this
module can never reach lesson bodies (Ed records them as viewed) or challenge workspaces
(Ed records attempts; quizzes are assessed work). See docs/01-设计.md §9.
"""

import re
from typing import Any

import httpx

from course_triage.sources.http import ClientPolicy, ForbiddenRequest, HttpError, ReadOnlyClient

ED_HOST = "edstem.org"
# The only base: ALLOWED_PATHS are checked after it, so a longer one would move them elsewhere.
ED_API_BASE = f"https://{ED_HOST}/api"
PAGE_SIZE = 100
MAX_PAGES = 50  # 5000 threads; far beyond one course term, guards against a paging bug

ALLOWED_PATHS = (
    re.compile(r"^/courses/\d+/threads$"),
    re.compile(r"^/threads/\d+$"),
)


def ed_policy(token: str, min_interval_s: float = 1.0) -> ClientPolicy:
    return ClientPolicy(
        allowed_hosts=frozenset({ED_HOST}),
        min_interval_s=min_interval_s,
        extra_headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        # ALLOWED_PATHS is checked before the request only: a redirect to a lesson body would
        # otherwise be followed, and Ed records lessons as viewed.
        follow_redirects=False,
    )


class EdApi:
    def __init__(self, client: ReadOnlyClient, base_url: str = ED_API_BASE) -> None:
        self._client = client
        self._base = base_url.rstrip("/")

    def _get(self, path: str, params: dict[str, str | int] | None = None) -> Any:
        if not any(pattern.match(path) for pattern in ALLOWED_PATHS):
            raise ForbiddenRequest(f"Ed path not allowed: {path}")
        return self._client.get_json(f"{self._base}{path}", params)

    def list_threads(self, course_id: int) -> list[dict[str, Any]]:
        """All threads of a course, newest first."""
        threads: list[dict[str, Any]] = []
        seen: set[object] = set()
        for page in range(MAX_PAGES):
            data = self._get(
                f"/courses/{course_id}/threads",
                {"limit": PAGE_SIZE, "offset": page * PAGE_SIZE, "sort": "new"},
            )
            batch = data.get("threads", [])
            # A thread posted while paging shifts the next page by one: its first entry is the
            # last one of this page again. The new thread itself comes with the next sync.
            for thread in batch:
                if thread.get("id") not in seen:
                    seen.add(thread.get("id"))
                    threads.append(thread)
            if len(batch) < PAGE_SIZE:
                return threads
        # An HttpError, so `sync` reports it and records the run as failed, without a traceback.
        raise HttpError(f"more than {MAX_PAGES} pages of threads; refusing to continue")

    def get_thread(self, thread_id: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Thread detail (with answers and comments) and the users it mentions."""
        data = self._get(f"/threads/{thread_id}")
        users = [u for u in data.get("users", []) if isinstance(u, dict) and "id" in u]
        return data["thread"], users


def make_ed_api(
    token: str,
    base_url: str = ED_API_BASE,
    *,
    transport: httpx.BaseTransport | None = None,
    min_interval_s: float = 1.0,
) -> tuple[EdApi, ReadOnlyClient]:
    client = ReadOnlyClient(ed_policy(token, min_interval_s), transport=transport)
    return EdApi(client, base_url), client
