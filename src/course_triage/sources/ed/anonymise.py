"""Replace Ed identities with stable anonymous tags before anything is stored (ADR 0007).

- staff (any course role other than student) → ``staff``
- students → ``student-<8 hex>``: an HMAC of the Ed user id under a local secret salt, so the
  same person gets the same tag everywhere, but tags cannot be mapped back to people without
  the salt (which never leaves the data directory)
- anonymous posts → a tag derived from the post id, so they cannot be linked to anyone
- every name in the course-wide directory, and email addresses, are scrubbed from titles and
  bodies. The directory (name → tag) lives in the data directory with owner-only permissions;
  it is used for scrubbing only and never stored in the database or sent anywhere.
"""

import hashlib
import hmac
import json
import os
import re
import secrets
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

STUDENT_ROLE = "student"
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
_MIN_FIRST_NAME = 3


def load_or_create_salt(path: Path) -> bytes:
    if path.is_file():
        salt = path.read_bytes()
        if len(salt) < 16:
            raise ValueError(f"{path} is too short to be a salt")
        return salt
    path.parent.mkdir(parents=True, exist_ok=True)
    salt = secrets.token_bytes(32)
    # Create with owner-only permissions from the start.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(salt)
    return salt


class Anonymiser:
    def __init__(self, salt: bytes) -> None:
        self._salt = salt

    def _student_tag(self, key: str) -> str:
        digest = hmac.new(self._salt, key.encode(), hashlib.sha256).hexdigest()
        return f"student-{digest[:8]}"

    def tag(self, user: Mapping[str, Any] | None, *, anonymous: bool, post_key: str) -> str:
        if anonymous or user is None:
            return self._student_tag(f"anonymous:{post_key}")
        role = user.get("course_role") or user.get("role") or STUDENT_ROLE
        if role != STUDENT_ROLE:
            return "staff"
        return self._student_tag(f"user:{user['id']}")

    def people(self, users: Iterable[Mapping[str, Any]]) -> dict[str, str]:
        """Name → tag for every named user, to extend the course-wide directory."""
        return {
            name: self.tag(user, anonymous=False, post_key="")
            for user in users
            if (name := (user.get("name") or "").strip())
        }


class Scrubber:
    """Replace every known name with its tag and drop email addresses. Best effort (ADR 0007).

    Built from the course-wide directory, not just the current thread's users: people are
    often mentioned in threads they never posted in ("see Ada's notes").
    """

    def __init__(self, people: Mapping[str, str]) -> None:
        self._full: list[tuple[re.Pattern[str], str]] = []
        self._first: list[tuple[re.Pattern[str], str]] = []
        first_names: dict[str, str] = {}
        # Longest first, so "Ada Lovelace" is replaced before "Ada".
        for name in sorted(people, key=len, reverse=True):
            self._full.append((_word(name, re.IGNORECASE), people[name]))
            first = name.split()[0]
            if len(first) >= _MIN_FIRST_NAME and first != name:
                first_names.setdefault(first, people[name])
        for first in sorted(first_names, key=len, reverse=True):
            # Case-sensitive for first names alone: avoids hitting ordinary words like "will".
            self._first.append((_word(first, 0), first_names[first]))

    def __call__(self, text: str) -> str:
        text = _EMAIL.sub("[email]", text)
        for pattern, tag in self._full + self._first:
            text = pattern.sub(tag, text)
        return text


def _word(text: str, flags: int) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w){re.escape(text)}(?!\w)", flags)


def load_people(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
        raise ValueError(f"{path} is not a name → tag mapping")
    return data


def save_people(path: Path, people: Mapping[str, str]) -> None:
    """Write atomically with owner-only permissions: this file holds real names."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(dict(sorted(people.items())), f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
