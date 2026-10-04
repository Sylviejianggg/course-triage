"""Store what a transcript source fetched: one transaction per transcript."""

import sqlite3
from dataclasses import dataclass, field

from course_triage.config import Course
from course_triage.sources.transcripts import TranscriptSource
from course_triage.store import transaction
from course_triage.store.courses import ensure_lecture
from course_triage.store.transcripts import add_transcript


@dataclass
class TranscriptSyncResult:
    new: int = 0
    existing: int = 0
    skipped: list[str] = field(default_factory=list)


def sync_transcripts(
    conn: sqlite3.Connection, source: TranscriptSource, course_id: int, course: Course
) -> TranscriptSyncResult:
    fetched = source.fetch(course)
    result = TranscriptSyncResult(skipped=list(fetched.skipped))
    for t in fetched.transcripts:
        # The lecture is created in the same transaction, so a failed import leaves nothing.
        with transaction(conn):
            lecture_id = ensure_lecture(conn, course_id, t.week, t.seq, t.title, t.starts_at)
            added = add_transcript(
                conn, lecture_id, source.name, t.format, t.content_hash, t.segments
            )
        if added is None:
            result.existing += 1
        else:
            result.new += 1
    return result
