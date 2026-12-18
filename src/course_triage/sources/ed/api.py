"""Ed API access: thread list and thread detail, nothing else.

Every path is checked against ALLOWED_PATHS before a request is made. In particular this
module can never reach lesson bodies (Ed records them as viewed) or challenge workspaces
(Ed records attempts; quizzes are assessed work). See docs/01-设计.md §9.
"""

import logging
import re
from typing import Any

import httpx

from course_triage.sources.http import ClientPolicy, ForbiddenRequest, HttpError, ReadOnlyClient

log = logging.getLogger(__name__)

ED_HOST = "edstem.org"
# The only base: ALLOWED_PATHS are checked after it, so a longer one would move them elsewhere.
ED_API_BASE = f"https://{ED_HOST}/api"
PAGE_SIZE = 100
MAX_THREADS = 5000  # far beyond one course term; guards against a paging bug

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
        """All threads of a course, newest first.

        Reads on by as many threads as each page gave, until a page brings no thread not seen
        yet: a page shorter than PAGE_SIZE is not the end, since Ed may cap pages below the
        limit asked for. Every page adds a thread or ends the list, so it cannot loop. A list
        cut short (Ed ignoring the offset) deletes nothing by itself: a full sync deletes a
        thread only when it answers 404 on its own (ADR 0029 decision 3).
        """
        threads: list[dict[str, Any]] = []
        seen: set[object] = set()
        offset = 0
        while True:
            data = self._get(
                f"/courses/{course_id}/threads",
                {"limit": PAGE_SIZE, "offset": offset, "sort": "new"},
            )
            batch = data.get("threads", [])
            # A thread posted while paging shifts the next page by one: its first entry is the
            # last one of this page again. The new thread itself comes with the next sync.
            new = []
            for thread in batch:
                if thread.get("id") not in seen:
                    seen.add(thread.get("id"))
                    new.append(thread)
            if not new:
                if batch:
                    # Normal only after a thread was posted while paging; a whole page of
                    # repeats means Ed ignored the offset and the rest was never read.
                    log.warning(
                        "Ed gave a page of threads already listed: the thread list may be "
                        "incomplete"
                    )
                return threads
            threads += new
            if len(threads) > MAX_THREADS:
                # An HttpError, so `sync` reports it and records the run as failed.
                raise HttpError(f"more than {MAX_THREADS} threads; refusing to continue")
            offset += len(batch)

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
