"""Domain models shared by sources, store and pipelines."""

from dataclasses import dataclass
from enum import StrEnum


@dataclass(frozen=True, slots=True)
class Segment:
    """One caption cue."""

    start_ms: int
    end_ms: int
    text: str
    confidence: float | None = None  # 0..1 when the platform provides it

    def __post_init__(self) -> None:
        if not 0 <= self.start_ms < self.end_ms:
            raise ValueError(f"invalid segment time range {self.start_ms}..{self.end_ms}")
        if self.confidence is not None and not 0 <= self.confidence <= 1:
            raise ValueError(f"confidence out of range: {self.confidence}")


@dataclass(frozen=True, slots=True)
class Transcript:
    id: int
    lecture_id: int
    source: str
    format: str
    content_hash: str
    imported_at: str


class RunStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    LOGIN_EXPIRED = "login_expired"


THREAD_KINDS = ("announcement", "question", "post")
POST_KINDS = ("body", "answer", "comment")


@dataclass(frozen=True, slots=True)
class EdPost:
    """One post in a thread, already anonymised: ``author`` is 'staff' or 'student-<8 hex>'."""

    ed_id: int
    parent_ed_id: int | None  # only comments have a parent
    kind: str  # one of POST_KINDS
    author: str
    body: str  # markdown
    created_at: str  # ISO 8601 UTC


@dataclass(frozen=True, slots=True)
class EdThread:
    ed_id: int
    kind: str  # one of THREAD_KINDS
    category: str
    title: str
    created_at: str
    posts: tuple[EdPost, ...]  # parents always come before their children


SECTION_KINDS = ("content", "logistics", "chatter", "graded")
# The only title a 'graded' section may have (design §9): a descriptive one could carry a hint.
GRADED_TITLE = "Graded task walkthrough"


@dataclass(frozen=True, slots=True)
class Section:
    """One § of a lecture: a topic, with the time range it covers."""

    n: int  # § number, from 1
    start_ms: int
    end_ms: int
    kind: str  # one of SECTION_KINDS
    title: str

    def __post_init__(self) -> None:
        if self.n < 1:
            raise ValueError(f"section numbers start at 1, got {self.n}")
        if not 0 <= self.start_ms < self.end_ms:
            raise ValueError(f"invalid section time range {self.start_ms}..{self.end_ms}")
        if self.kind not in SECTION_KINDS:
            raise ValueError(f"section kind {self.kind!r} not in {SECTION_KINDS}")
        if not self.title.strip():
            raise ValueError("a section needs a title")
        if self.kind == "graded" and self.title != GRADED_TITLE:
            raise ValueError(f"a graded section's title must be {GRADED_TITLE!r}")


# Material kind → what it supports in the map's basis column (ADR 0016).
MATERIAL_KINDS = ("slides", "outline", "past_exam", "practice")


@dataclass(frozen=True, slots=True)
class Material:
    """Slides or a course document, as text per page (page 1 is ``pages[0]``)."""

    kind: str  # one of MATERIAL_KINDS
    name: str  # file name without extension
    week: int | None  # slides only
    seq: int | None  # slides for one lecture only
    format: str  # 'pdf' or 'md'
    content_hash: str
    pages: tuple[str, ...]

    def __post_init__(self) -> None:
        if self.kind not in MATERIAL_KINDS:
            raise ValueError(f"material kind {self.kind!r} not in {MATERIAL_KINDS}")
        if (self.kind == "slides") != (self.week is not None):
            raise ValueError("slides need a week; course documents have none")
        if self.seq is not None and self.week is None:
            raise ValueError("a lecture number needs a week")
        if not self.pages:
            raise ValueError(f"{self.name}: no pages")
