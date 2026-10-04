"""Replace Ed identities with stable anonymous tags before anything is stored (ADR 0007).

- staff (any course role other than student) → ``staff``
- students → ``student-<8 hex>``: an HMAC of the Ed user id under a local secret salt, so the
  same person gets the same tag everywhere, but tags cannot be mapped back to people without
  the salt (which never leaves the data directory)
- anonymous posts → a tag derived from the post id, so they cannot be linked to anyone
- names of users who appear in the thread, and email addresses, are scrubbed from bodies
"""

import hashlib
import hmac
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

    def scrub(self, text: str, users: Iterable[Mapping[str, Any]]) -> str:
        """Replace known names with tags and drop email addresses. Best effort (ADR 0007)."""
        replacements: dict[str, str] = {}
        first_names: dict[str, str] = {}
        for user in users:
            name = (user.get("name") or "").strip()
            if not name:
                continue
            tag = self.tag(user, anonymous=False, post_key="")
            replacements[name] = tag
            first = name.split()[0]
            if len(first) >= _MIN_FIRST_NAME and first != name:
                first_names[first] = tag

        text = _EMAIL.sub("[email]", text)
        # Longest first, so "Ada Lovelace" is replaced before "Ada".
        for name in sorted(replacements, key=len, reverse=True):
            text = re.sub(
                rf"(?<!\w){re.escape(name)}(?!\w)", replacements[name], text, flags=re.IGNORECASE
            )
        for first in sorted(first_names, key=len, reverse=True):
            # Case-sensitive for first names alone: avoids hitting ordinary words like "will".
            text = re.sub(rf"(?<!\w){re.escape(first)}(?!\w)", first_names[first], text)
        return text
