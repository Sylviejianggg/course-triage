"""The built-in transcript source: files the user exported into the inbox.

Layout: ``<data_dir>/inbox/<COURSE CODE>/w<week>l<seq>.json|vtt``, e.g. ``COMP1234/w3l2.json``
for the 2nd lecture of week 3. Files stay where they are after import: the content hash makes
importing the same file again a no-op. A file whose name does not follow the pattern is
reported, never silently ignored. If a lecture has both JSON and VTT, only the JSON is used:
it always carries per-cue confidences.
"""

import hashlib
import re
from collections.abc import Callable
from pathlib import Path

from course_triage.config import Config, Course
from course_triage.models import Segment
from course_triage.sources.transcripts import API_VERSION, FetchedTranscript, FetchResult
from course_triage.sources.transcripts.formats import parse_echo360_json, parse_vtt

LECTURE_FILE = re.compile(r"^w(\d{1,2})l(\d{1,2})\.(json|vtt)$", re.IGNORECASE)
PARSERS: dict[str, Callable[[str], list[Segment]]] = {
    "json": parse_echo360_json,
    "vtt": parse_vtt,
}


class FolderImport:
    name = "folder_import"
    api_version = API_VERSION

    def __init__(self, config: Config) -> None:
        self.inbox = config.inbox_dir

    def fetch(self, course: Course) -> FetchResult:
        result = FetchResult()
        folder = self.inbox / course.code
        if not folder.is_dir():
            return result

        found: dict[tuple[int, int], dict[str, Path]] = {}
        for path in sorted(folder.iterdir()):
            if path.name.startswith(".") or not path.is_file():
                continue
            rel = f"{course.code}/{path.name}"
            match = LECTURE_FILE.match(path.name)
            if match is None:
                result.skipped.append(
                    f"{rel}: name is not w<week>l<seq>.json|vtt;"
                    " rename it like w3l2.vtt (week 3, lecture 2)"
                )
                continue
            week, seq, fmt = int(match.group(1)), int(match.group(2)), match.group(3).lower()
            by_format = found.setdefault((week, seq), {})
            if fmt in by_format:
                # w01l1.vtt and w1l1.vtt name the same lecture: the later one is used, as before,
                # and the other is reported rather than dropped without a word.
                result.skipped.append(
                    f"{course.code}/{by_format[fmt].name}: {path.name} is also"
                    f" week {week} lecture {seq}; using it"
                )
            by_format[fmt] = path

        for (week, seq), by_format in sorted(found.items()):
            fmt = "json" if "json" in by_format else "vtt"
            if "json" in by_format and "vtt" in by_format:
                result.skipped.append(
                    f"{course.code}/{by_format['vtt'].name}: using the JSON for this lecture"
                )
            path = by_format[fmt]
            try:
                raw = path.read_bytes()
                segments = PARSERS[fmt](raw.decode("utf-8"))
                result.transcripts.append(
                    FetchedTranscript(
                        week=week,
                        seq=seq,
                        format=fmt,
                        content_hash=hashlib.sha256(raw).hexdigest(),
                        segments=tuple(segments),
                    )
                )
            except (OSError, UnicodeDecodeError, ValueError) as exc:
                result.skipped.append(f"{course.code}/{path.name}: {exc}")
        return result
