"""The knowledge-point index of a course (ADR 0015): built from stored notes, no LLM.

One entry per knowledge point: where it was taught (lecture and §), its level (from the map, as
the reader corrected it), where to study it (slides and pages) and related course documents.
Searching is left to the reader's tools (Obsidian's search over the rendered index); at a few
thousand entries a semester, nothing more is needed (no embeddings, no RAG).
"""

import sqlite3
from dataclasses import dataclass

from course_triage.models import DEFAULT_LANGUAGE
from course_triage.pipelines.labels import corrected
from course_triage.pipelines.notes import level_of
from course_triage.store.labels import labels_of
from course_triage.store.maps import map_of
from course_triage.store.notes import noted_transcripts, notes_of
from course_triage.store.sections import output_language_of


@dataclass(frozen=True)
class IndexEntry:
    title: str
    topic: str
    week: int
    seq: int
    first_section: int
    last_section: int
    level: str
    slides: str | None
    pages: tuple[int, ...]
    related: tuple[str, ...]
    verified: bool  # every reference of the point checked out
    # Of the lecture's notes, whose headings the index links to (ADR 0023): a lecture keeps
    # the language it was segmented in, whatever the index itself is written in.
    language: str = DEFAULT_LANGUAGE


def knowledge_index(conn: sqlite3.Connection, course_id: int) -> list[IndexEntry]:
    entries = []
    for transcript_id, week, seq in noted_transcripts(conn, course_id):
        mapped, noted = map_of(conn, transcript_id), notes_of(conn, transcript_id)
        assert mapped is not None and noted is not None  # notes need a map (schema FK)
        rows, (_, points) = corrected(mapped[0], labels_of(conn, transcript_id)), noted
        language = output_language_of(conn, transcript_id)
        entries += [
            IndexEntry(
                title=p.title,
                topic=p.topic,
                week=week,
                seq=seq,
                first_section=p.first_section,
                last_section=p.last_section,
                level=level_of(p, rows),
                slides=p.slides,
                pages=p.pages,
                related=p.related,
                verified=not p.problems,
                language=language,
            )
            for p in points
        ]
    return entries
