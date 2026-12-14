"""Find transcripts downloaded from the platform, for ``course-triage add`` (ADR 0021).

A download's name only says which course it is: downloads of different lectures can have the
same name, and a transcript holds no date. So the lecture is proposed from the order of the
downloads, and the user confirms it. Files the user named themselves (``week9.1-raw.json``) say
the lecture too, and then that is what is proposed. Nothing here reads the platform or changes
the folder it looks in.
"""

import os
import re
import shutil
import tempfile
import textwrap
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from course_triage.config import Course
from course_triage.sources.transcripts.folder_import import LECTURE_FILE, PARSERS

_LECTURE = re.compile(r"^w(\d{1,2})l(\d{1,2})$")
# A lecture in a name the user gave the file: w9l1, week9.1, week 9-1, week_9_1. A letter or
# digit right before it (show1l1, 2week1.1) or a digit right after it means it is not one.
_LECTURE_IN_NAME = re.compile(
    r"(?<![a-z0-9])(?:w(\d{1,2})l(\d{1,2})|week[ _-]?(\d{1,2})[ ._-](\d{1,2}))(?!\d)",
    re.IGNORECASE,
)
OPENING_WIDTH = 80

LectureId = tuple[int, int]  # week, seq
Cues = tuple[str, ...]


@dataclass(frozen=True)
class Download:
    path: Path
    course: Course
    cues: Cues
    downloaded_at: float  # the file's modification time
    minutes: int
    file_format: str  # "vtt" or "json", as the inbox names it
    named: LectureId | None = None  # the lecture the file's name gives, if any

    @property
    def opening(self) -> str:
        """The first words, so the user can tell which lecture this is."""
        return textwrap.shorten(" ".join(self.cues[:6]), OPENING_WIDTH, placeholder="...")


@dataclass
class Scan:
    downloads: list[Download] = field(default_factory=list)  # oldest first
    skipped: list[str] = field(default_factory=list)


@dataclass
class Inbox:
    taken: set[LectureId] = field(default_factory=set)
    cues: dict[Cues, LectureId] = field(default_factory=dict)


def scan_downloads(folder: Path, courses: Sequence[Course], course: Course | None = None) -> Scan:
    """Every transcript directly in the folder: ``.vtt``, or Echo360's ``.json`` export.

    Without ``course``, a file belongs to the configured course its name holds. A ``.vtt`` that
    names none is reported; a ``.json`` is not, since a downloads folder holds many other JSON
    files. With ``course``, every file is that course's, unless its name holds another course.

    Files whose names give the lecture come first, in lecture order, JSON before VTT; the rest
    by download time.
    """
    scan = Scan()
    paths = []
    # not dotfiles: macOS leaves ._name copies of every file on some drives
    for p in folder.iterdir():
        if not p.is_file() or p.name.startswith("."):
            continue
        if p.suffix.lower() in SUFFIXES:
            paths.append(p)
        elif p.suffix.lower() in OTHER_CAPTIONS and course_in_name(p.name, courses):
            scan.skipped.append(f"{p.name}: only .vtt and Echo360 .json transcripts are read")
    found: list[Download] = []
    for path in paths:
        fmt = SUFFIXES[path.suffix.lower()]
        named_course = course_in_name(path.name, courses)
        if course is not None and named_course not in (None, course):
            scan.skipped.append(f"{path.name}: its name is another course's ({named_course.code})")
            continue
        owner = course or named_course
        if owner is None:
            if fmt == "vtt":
                scan.skipped.append(f"{path.name}: its name has no configured course code")
            continue
        try:
            segments = PARSERS[fmt](path.read_bytes().decode("utf-8"))
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            scan.skipped.append(f"{path.name}: {exc}")
            continue
        if not segments:
            scan.skipped.append(f"{path.name}: no captions")
            continue
        found.append(
            Download(
                path=path,
                course=owner,
                cues=tuple(s.text for s in segments),
                downloaded_at=path.stat().st_mtime,
                minutes=round(segments[-1].end_ms / 60_000),
                file_format=fmt,
                named=lecture_in_name(path.name),
            )
        )
    scan.downloads = sorted(
        found,
        # JSON before VTT of the same lecture: only JSON carries per-cue confidences (folder_import)
        key=lambda d: (
            d.named is None,
            d.named or (0, 0),
            d.named is not None and d.file_format != "json",
            d.downloaded_at,
            d.path.name,
        ),
    )
    return scan


SUFFIXES = {".vtt": "vtt", ".json": "json"}
# Caption and transcript formats `add` does not read: said when the name has a course code.
OTHER_CAPTIONS = frozenset({".srt", ".txt", ".sbv", ".ttml", ".dfxp", ".docx"})


def course_in_name(name: str, courses: Sequence[Course]) -> Course | None:
    """The configured course whose code the name holds; the longest code wins, so COMP12345
    is not taken for COMP1234."""
    holding = [c for c in courses if c.code.casefold() in name.casefold()]
    return max(holding, key=lambda c: len(c.code), default=None)


def lecture_in_name(name: str) -> LectureId | None:
    """The lecture a file's name gives (``week9.1-raw.json``: week 9, lecture 1), if any."""
    match = _LECTURE_IN_NAME.search(name)
    if match is None:
        return None
    week, seq = (int(g) for g in match.groups() if g is not None)
    return (week, seq) if week >= 1 and seq >= 1 else None


def read_inbox(folder: Path) -> Inbox:
    """The course's lectures so far, and their text: the same lecture can arrive as JSON and VTT,
    with different bytes and the same words."""
    inbox = Inbox()
    if not folder.is_dir():
        return inbox
    for path in sorted(folder.iterdir()):
        match = LECTURE_FILE.match(path.name)
        if match is None or not path.is_file():
            continue
        lecture = int(match.group(1)), int(match.group(2))
        inbox.taken.add(lecture)
        try:
            segments = PARSERS[match.group(3).lower()](path.read_bytes().decode("utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            continue  # sync reports this file; its lecture still counts as taken
        inbox.cues[tuple(s.text for s in segments)] = lecture
    return inbox


def next_lecture(
    taken: set[LectureId], per_week: int, weeks_off: Collection[int] = ()
) -> LectureId:
    """The lecture after the latest one; ``per_week`` 0 means the timetable does not say.

    A new week skips the weeks off (such as a flexibility week).
    """
    if not taken:
        week, seq = 0, per_week
    else:
        week, seq = max(taken)
        if not (per_week and seq >= per_week):
            return week, seq + 1
    week += 1
    while week in weeks_off:
        week += 1
    return week, 1


def parse_lecture(text: str) -> LectureId | None:
    match = _LECTURE.match(text)
    return None if match is None else (int(match.group(1)), int(match.group(2)))


def save_to_inbox(download: Download, folder: Path, lecture: LectureId) -> Path:
    """Copy, so the user's file stays where it was. The caller has checked that the lecture is
    free.

    The copy goes to a hidden file first, then takes the lecture's name in one step: an
    interrupted copy leaves no half lecture for sync to import, and a link left at the name
    is replaced, not written through to wherever it points.
    """
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"{lecture_name(lecture)}.{download.file_format}"
    fd, name = tempfile.mkstemp(dir=folder, prefix=f".{dest.name}.", suffix=".part")
    os.close(fd)
    part = Path(name)
    try:
        shutil.copyfile(download.path, part)
        part.replace(dest)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return dest


def lecture_name(lecture: LectureId) -> str:
    return f"w{lecture[0]}l{lecture[1]}"
