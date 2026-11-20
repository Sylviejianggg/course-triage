"""Find transcripts downloaded from the platform, for ``course-triage add`` (ADR 0021).

A file only says which course it is: downloads of different lectures can have the same name, and
a transcript holds no date. So the lecture is proposed from the order of the downloads, and the
user confirms it. Nothing here reads the platform or changes the downloads folder.
"""

import re
import shutil
import textwrap
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from course_triage.config import Course
from course_triage.sources.transcripts.folder_import import LECTURE_FILE, PARSERS
from course_triage.sources.transcripts.formats import parse_vtt

_LECTURE = re.compile(r"^w(\d{1,2})l(\d{1,2})$")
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


def scan_downloads(folder: Path, courses: Sequence[Course]) -> Scan:
    """Every ``.vtt`` directly in the folder whose name holds a configured course code."""
    scan = Scan()
    paths = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".vtt"]
    for path in sorted(paths, key=lambda p: (p.stat().st_mtime, p.name)):
        course = next((c for c in courses if c.code.casefold() in path.name.casefold()), None)
        if course is None:
            scan.skipped.append(f"{path.name}: its name has no configured course code")
            continue
        try:
            segments = parse_vtt(path.read_bytes().decode("utf-8"))
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            scan.skipped.append(f"{path.name}: {exc}")
            continue
        if not segments:
            scan.skipped.append(f"{path.name}: no captions")
            continue
        scan.downloads.append(
            Download(
                path=path,
                course=course,
                cues=tuple(s.text for s in segments),
                downloaded_at=path.stat().st_mtime,
                minutes=round(segments[-1].end_ms / 60_000),
            )
        )
    return scan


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
    free."""
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"{lecture_name(lecture)}.vtt"
    shutil.copyfile(download.path, dest)
    return dest


def lecture_name(lecture: LectureId) -> str:
    return f"w{lecture[0]}l{lecture[1]}"
