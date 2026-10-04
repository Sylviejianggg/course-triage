"""A fake Ed API for tests. All content is invented for the DEMO1000 course.

The response shapes follow what the real API returns for the endpoints we use:
``GET /api/courses/{id}/threads`` (paged list) and ``GET /api/threads/{id}`` (detail + users).
"""

import copy
import re
from typing import Any

import httpx

COURSE_ID = 1000

STAFF = {"id": 1, "name": "Ada Lovelace", "course_role": "admin"}
TUTOR = {"id": 2, "name": "Charles Babbage", "course_role": "tutor"}
GRACE = {"id": 11, "name": "Grace Hopper", "course_role": "student"}
ALAN = {"id": 12, "name": "Alan Turing", "course_role": "student"}
USERS = [STAFF, TUTOR, GRACE, ALAN]
REAL_NAMES = ["Ada", "Lovelace", "Charles", "Babbage", "Grace", "Hopper", "Alan", "Turing"]
EMAIL = "grace.hopper@example.edu"


def doc(*paragraphs: str) -> str:
    body = "".join(f"<paragraph>{p}</paragraph>" for p in paragraphs)
    return f'<document version="2.0">{body}</document>'


def demo_threads() -> dict[int, dict[str, Any]]:
    return {
        501: {
            "id": 501,
            "number": 1,
            "type": "announcement",
            "title": "Week 1: lab times and quiz deadline",
            "category": "General",
            "subcategory": "",
            "user_id": 1,
            "is_anonymous": False,
            "created_at": "2026-09-14T09:00:00.000000+10:00",
            "updated_at": "2026-09-14T09:00:00.000000+10:00",
            "reply_count": 0,
            "content": doc("Quizzes close <bold>Wednesday 11:59 am</bold>. No extensions."),
            "answers": [],
            "comments": [],
        },
        502: {
            "id": 502,
            "number": 2,
            "type": "question",
            "title": "Does dropna() modify the frame in place?",
            "category": "Lectures",
            "subcategory": "Week 1",
            "user_id": 11,
            "is_anonymous": False,
            "created_at": "2026-09-15T20:15:00.000000+10:00",
            "updated_at": "2026-09-15T20:15:00.000000+10:00",
            "reply_count": 2,
            "content": doc(
                "I tried <code>df.dropna()</code> and nothing changed.",
                f"Grace Hopper here, reach me at {EMAIL}",
            ),
            "answers": [
                {
                    "id": 9001,
                    "type": "answer",
                    "user_id": 2,
                    "is_anonymous": False,
                    "created_at": "2026-09-15T21:00:00.000000+10:00",
                    "content": doc("Good question Grace! It returns a new frame."),
                    "comments": [
                        {
                            "id": 9002,
                            "type": "comment",
                            "user_id": 11,
                            "is_anonymous": False,
                            "created_at": "2026-09-15T21:05:00.000000+10:00",
                            "content": doc("Thanks Charles, that fixed it."),
                            "comments": [],
                        }
                    ],
                }
            ],
            "comments": [],
        },
        503: {
            "id": 503,
            "number": 3,
            "type": "post",
            "title": "Study group?",
            "category": "Social",
            "subcategory": "",
            "user_id": 0,
            "is_anonymous": True,
            "created_at": "2026-09-16T12:00:00.000000+10:00",
            "updated_at": "2026-09-16T12:00:00.000000+10:00",
            "reply_count": 1,
            "content": doc("Anyone keen to revise together? Alan said he might come."),
            "answers": [],
            "comments": [
                {
                    "id": 9101,
                    "type": "comment",
                    "user_id": 12,
                    "is_anonymous": False,
                    "created_at": "2026-09-16T13:00:00.000000+10:00",
                    "content": doc("I will!"),
                    "comments": [],
                }
            ],
        },
    }


LIST_FIELDS = (
    "id",
    "number",
    "type",
    "title",
    "category",
    "subcategory",
    "user_id",
    "is_anonymous",
    "created_at",
    "updated_at",
    "reply_count",
    "content",
    "view_count",  # volatile in the real API; must not affect the fingerprint
)


class FakeEd:
    def __init__(
        self, threads: dict[int, dict[str, Any]] | None = None, *, users_per_thread: bool = False
    ) -> None:
        self.threads = threads if threads is not None else demo_threads()
        self.users_per_thread = users_per_thread
        self.requests: list[httpx.Request] = []
        self.status = 200
        self.view_count = 0

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def detail_requests(self) -> list[int]:
        return [
            int(r.url.path.rsplit("/", 1)[1])
            for r in self.requests
            if re.fullmatch(r"/api/threads/\d+", r.url.path)
        ]

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status != 200:
            return httpx.Response(self.status)
        if request.headers.get("Authorization") != "Bearer fake-token":
            return httpx.Response(401)

        path = request.url.path
        if match := re.fullmatch(r"/api/courses/(\d+)/threads", path):
            if int(match.group(1)) != COURSE_ID:
                return httpx.Response(404)
            limit = int(request.url.params["limit"])
            offset = int(request.url.params["offset"])
            self.view_count += 1
            ordered = sorted(self.threads.values(), key=lambda t: t["id"], reverse=True)
            page = [
                {**{k: t.get(k) for k in LIST_FIELDS}, "view_count": self.view_count}
                for t in ordered[offset : offset + limit]
            ]
            return httpx.Response(200, json={"threads": page})
        if match := re.fullmatch(r"/api/threads/(\d+)", path):
            thread = self.threads.get(int(match.group(1)))
            if thread is None:
                return httpx.Response(404)
            users = participants(thread) if self.users_per_thread else USERS
            return httpx.Response(200, json={"thread": copy.deepcopy(thread), "users": users})
        return httpx.Response(404)


def participants(thread: dict[str, Any]) -> list[dict[str, Any]]:
    """The users who posted in a thread: what the real API returns alongside it."""
    ids: set[int] = set()

    def walk(item: dict[str, Any]) -> None:
        ids.add(item.get("user_id", 0))
        for child in item.get("answers", []) + item.get("comments", []):
            walk(child)

    walk(thread)
    return [u for u in USERS if u["id"] in ids]
