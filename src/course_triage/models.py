"""Domain models shared by sources, store and pipelines."""

import unicodedata
from dataclasses import dataclass
from enum import StrEnum


def is_blank(text: str) -> bool:
    """True when nothing in the text can be seen: spaces of any kind (category Zs, tabs,
    newlines) and format characters such as the zero-width space (category Cf). The pipelines
    refuse model text that is blank this way, as they refuse empty text."""
    return all(c.isspace() or unicodedata.category(c) in ("Zs", "Cf") for c in text)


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
# Languages the output can be written in (ADR 0023); the renderers have fixed text for each.
LANGUAGES = ("en", "zh")
DEFAULT_LANGUAGE = "en"
# How links point at headings (ADR 0024): Obsidian finds a heading by its text, GitHub by the
# anchor it generates. Real output is read in Obsidian (or as HTML); examples/ is read on GitHub.
LINK_STYLES = ("obsidian", "github")
DEFAULT_LINKS = "obsidian"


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
        # Only what the database also refuses: a title saved before segmenting refused
        # invisible ones must still load. Segmenting checks with is_blank.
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
    format: str  # 'pdf', 'md' or 'ipynb'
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


LEVELS = ("red", "yellow", "white")  # 🔴 key · 🟡 know · ⚪ low priority (ADR 0004)
BASES = (
    "lecturer_quote",
    "assessment_info",
    "past_exam",
    "practice_lab",
    "ed_staff",
    "inferred",
)
WHERE_KINDS = ("slides", "this_row", "transcript", "none")
KEY_POINT_KINDS = ("formula", "mistake", "forget")  # formulas · ⚠️ mistakes · 🫥 easy to forget


@dataclass(frozen=True, slots=True)
class MapRow:
    """One § of the lecture map. ``problems`` lists what the program could not verify."""

    section: int
    level: str
    basis: str
    basis_source: str | None  # document or slides name, or 'ed:<id>'; None for quote/inferred
    summary: str
    where_kind: str
    where_material: str | None
    where_pages: tuple[int, ...]
    evidence_quote: str | None  # None only for the graded row the program writes
    evidence_ms: int | None  # start of the cited line
    problems: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.level not in LEVELS:
            raise ValueError(f"level {self.level!r} not in {LEVELS}")
        if self.basis not in BASES:
            raise ValueError(f"basis {self.basis!r} not in {BASES}")
        if self.where_kind not in WHERE_KINDS:
            raise ValueError(f"where {self.where_kind!r} not in {WHERE_KINDS}")


@dataclass(frozen=True, slots=True)
class KeyPoint:
    """One entry of 📌 key points, with where it comes from: a § or a page of a material."""

    kind: str
    text: str
    section: int | None
    material: str | None
    page: int | None
    problems: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.kind not in KEY_POINT_KINDS:
            raise ValueError(f"key point kind {self.kind!r} not in {KEY_POINT_KINDS}")
        if not self.text.strip():
            raise ValueError("a key point needs text")


@dataclass(frozen=True, slots=True)
class LogisticsNote:
    """One line of the notes' "Course logistics & assessment" part, from the § it was said in."""

    text: str
    section: int
    problems: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class KnowledgePoint:
    """One knowledge point of the lecture notes (ADR 0015). Its level is not stored: it is the
    highest map level among the § it covers."""

    topic: str
    title: str
    first_section: int
    last_section: int
    slides: str | None
    pages: tuple[int, ...]
    body: str  # markdown
    evidence_quote: str
    evidence_ms: int | None
    related: tuple[str, ...]  # names of course documents
    problems: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not 1 <= self.first_section <= self.last_section:
            raise ValueError(f"invalid § range {self.first_section}..{self.last_section}")
        # As for Section: notes check with is_blank, rows saved before must still load.
        if not self.title.strip() or not self.body.strip():
            raise ValueError("a knowledge point needs a title and a body")


LABEL_KINDS = ("correction", "examined")


@dataclass(frozen=True, slots=True)
class Label:
    """What the user wrote on a map row (M4): a corrected level, or "this § was examined"."""

    section: int
    kind: str  # one of LABEL_KINDS
    level: str | None = None  # correction: the level the user set
    assessment: str = ""  # examined: the assessment's name, if given

    def __post_init__(self) -> None:
        if self.kind not in LABEL_KINDS:
            raise ValueError(f"label kind {self.kind!r} not in {LABEL_KINDS}")
        if (self.kind == "correction") != (self.level in LEVELS):
            raise ValueError("a correction, and only a correction, has a level")
        if self.kind == "correction" and self.assessment:
            raise ValueError("only an examined label names an assessment")


@dataclass(frozen=True, slots=True)
class RowMarks:
    """What the reader left in one Level cell of a rendered map (read back by the renderer)."""

    level: str | None  # None: no single level symbol to read
    examined: bool
    assessment: str
    other: str = ""  # text before 📝 that is not a mark: a rewrite drops it


@dataclass(frozen=True, slots=True)
class SheetPoint:
    """A 📌 key point as the cheat sheet sees it (ADR 0022): which lecture it is from, and the
    kind and level of its §. ``section_kind`` is None when the point names no § or a § that
    does not exist; ``level`` is the corrected one (ADR 0018), None when the § has no map row."""

    week: int
    seq: int
    idx: int  # its place among the lecture's 📌, from 0
    kind: str  # one of KEY_POINT_KINDS
    text: str
    section: int | None
    section_kind: str | None
    level: str | None
