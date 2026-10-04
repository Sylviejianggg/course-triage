"""Transcript sources: the plugin interface (ADR 0003).

A source turns one place transcripts come from into ``FetchedTranscript``s. The built-in
``folder_import`` reads files the user exported; other sources live in separate packages and
register under the entry point group ``course_triage.transcript_sources``:

    [project.entry-points."course_triage.transcript_sources"]
    my_source = "my_package:MySource"

The entry point names a factory (usually the class) called with the ``Config``. This interface
is public API: an incompatible change bumps ``API_VERSION``, and sources built for another
version are refused instead of half-working.

A source that needs a login must raise ``AuthError`` when the login has expired. That stops
the run and tells the user to log in again; it must never look like "no new transcripts".
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from typing import Protocol

from course_triage.config import Config, Course
from course_triage.models import Segment

API_VERSION = 1
ENTRY_POINT_GROUP = "course_triage.transcript_sources"
FORMATS = ("json", "vtt")


@dataclass(frozen=True)
class FetchedTranscript:
    """One transcript for one lecture, parsed and ready to store."""

    week: int
    seq: int  # 1st, 2nd... lecture of that week
    format: str  # one of FORMATS
    content_hash: str  # hex SHA-256 of the raw file; the same file is imported only once
    segments: tuple[Segment, ...]
    title: str = ""
    starts_at: str | None = None  # ISO 8601 UTC, if the source knows it

    def __post_init__(self) -> None:
        # Same limits as the lecture table, checked here so a bad file is reported, not fatal.
        if not 0 <= self.week <= 20 or self.seq < 1:
            raise ValueError(f"week {self.week} lecture {self.seq} is out of range")
        if self.format not in FORMATS:
            raise ValueError(f"format {self.format!r} not in {FORMATS}")
        if not self.segments:
            raise ValueError("a transcript needs at least one segment")


@dataclass(frozen=True)
class FetchResult:
    transcripts: list[FetchedTranscript] = field(default_factory=list)
    # Things the user should know about, e.g. a file that could not be read. Never content.
    skipped: list[str] = field(default_factory=list)


class TranscriptSource(Protocol):
    name: str  # stored as transcript.source
    api_version: int

    def fetch(self, course: Course) -> FetchResult: ...


SourceFactory = Callable[[Config], TranscriptSource]


def load_sources(config: Config) -> list[TranscriptSource]:
    """Instantiate every registered source, built-in ones included, in name order."""
    sources = []
    for ep in sorted(entry_points(group=ENTRY_POINT_GROUP), key=lambda ep: ep.name):
        factory: SourceFactory = ep.load()
        source = factory(config)
        if source.api_version != API_VERSION:
            raise RuntimeError(
                f"transcript source {ep.name!r} implements API v{source.api_version}, "
                f"this version of course-triage needs v{API_VERSION}"
            )
        sources.append(source)
    return sources
