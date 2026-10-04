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
