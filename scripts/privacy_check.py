"""Block commits that would leak private information into the repository.

Run by pre-commit on staged files and by CI on every file. Rules:

- paths: real course data, private notes and course-material file types may not be committed
  (except fake data under FAKE_DATA_DIRS);
- content: student IDs, home-directory paths and UUIDs (real platform ids are UUIDs; fake
  ones must start with 00000000-);
- denylist: exact strings from a local, gitignored file (course ids, names, ...). Only
  available on the author's machine, so CI runs the generic rules only.

A line containing the marker ``privacy-check: ignore`` is skipped.
Matches are printed masked so the check itself never echoes private data.
"""

import re
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

IGNORE_MARKER = "privacy-check: ignore"
DENYLIST_FILE = Path("private/denylist.txt")

BLOCKED_PREFIXES = ("data/", "private/", "evals/reference/", "docs/00-", "config.local.toml")
BLOCKED_SUFFIXES = (".vtt", ".srt", ".pdf", ".pptx", ".ipynb", ".zip")
FAKE_DATA_DIRS = ("tests/fixtures/", "src/course_triage/demo/")

CONTENT_RULES: dict[str, re.Pattern[str]] = {
    "student-id": re.compile(r"\bz\d{7}\b", re.IGNORECASE),
    "home-path": re.compile(r"/(?:Users|home)/[A-Za-z0-9._-]+"),
    "uuid": re.compile(
        r"\b(?!00000000-)[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
        re.IGNORECASE,
    ),
}


@dataclass(frozen=True)
class Finding:
    path: str
    line: int  # 0 = the path itself
    rule: str
    match: str

    def __str__(self) -> str:
        where = self.path if self.line == 0 else f"{self.path}:{self.line}"
        return f"{where}: [{self.rule}] {mask(self.match)}"


def mask(text: str) -> str:
    if len(text) < 8:
        return "*" * len(text)
    return f"{text[:2]}{'*' * (len(text) - 4)}{text[-2:]}"


def load_denylist(path: Path = DENYLIST_FILE) -> list[str]:
    if not path.is_file():
        return []
    entries = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        entry = raw.strip()
        if entry and not entry.startswith("#"):
            entries.append(entry)
    return entries


def check_path(path: str) -> list[Finding]:
    if path.startswith(FAKE_DATA_DIRS):
        return []
    if path.startswith(BLOCKED_PREFIXES):
        return [Finding(path, 0, "blocked-path", path)]
    if path.lower().endswith(BLOCKED_SUFFIXES):
        return [Finding(path, 0, "blocked-file-type", path)]
    return []


def denylist_patterns(denylist: Sequence[str]) -> list[re.Pattern[str]]:
    """Whole-token, case-insensitive: '12345' must not match inside a hex hash."""
    return [
        re.compile(rf"(?<![0-9A-Za-z]){re.escape(entry)}(?![0-9A-Za-z])", re.IGNORECASE)
        for entry in denylist
    ]


def check_text(path: str, text: str, denylist: Sequence[str]) -> list[Finding]:
    denied = denylist_patterns(denylist)
    findings = [Finding(path, 0, "denylist", m.group()) for p in denied if (m := p.search(path))]
    for lineno, line in enumerate(text.splitlines(), start=1):
        if IGNORE_MARKER in line:
            continue
        for rule, pattern in CONTENT_RULES.items():
            findings.extend(Finding(path, lineno, rule, m.group()) for m in pattern.finditer(line))
        findings.extend(
            Finding(path, lineno, "denylist", m.group()) for p in denied if (m := p.search(line))
        )
    return findings


def read_text(path: Path) -> str | None:
    """Return the file's text, or None for binary or unreadable files."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if b"\0" in data[:8192]:
        return None
    return data.decode("utf-8", errors="replace")


def check_files(paths: Iterable[str], denylist: Sequence[str]) -> list[Finding]:
    findings: list[Finding] = []
    for path in paths:
        findings.extend(check_path(path))
        text = read_text(Path(path))
        if text is not None:
            findings.extend(check_text(path, text, denylist))
    return findings


def main(argv: Sequence[str] | None = None) -> int:
    paths = list(sys.argv[1:] if argv is None else argv)
    findings = check_files(paths, load_denylist())
    for finding in findings:
        print(finding)
    if findings:
        print(
            f"\nprivacy-check: {len(findings)} finding(s). Remove them, or add "
            f"'{IGNORE_MARKER}' to a line that is a known false positive."
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
