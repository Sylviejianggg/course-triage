"""Labels the user wrote on the rendered maps (migration 007): layer-2 evaluation, M4."""

import sqlite3
from collections.abc import Sequence

from course_triage.models import Label
from course_triage.store.db import utc_now


def replace_labels(conn: sqlite3.Connection, transcript_id: int, labels: Sequence[Label]) -> None:
    """Make a lecture's labels exactly ``labels``: the map file is the source of truth.

    Must run inside ``transaction()``. A label for a graded § is refused (007's trigger).
    """
    if not conn.in_transaction:
        raise RuntimeError("replace_labels() must be called inside transaction()")
    # A label the file still shows keeps the time it was first recorded.
    since = {
        (r["section"], r["kind"], r["level"], r["assessment"]): r["recorded_at"]
        for r in conn.execute("SELECT * FROM label WHERE transcript_id = ?", (transcript_id,))
    }
    conn.execute("DELETE FROM label WHERE transcript_id = ?", (transcript_id,))
    now = utc_now()
    conn.executemany(
        """
        INSERT INTO label (transcript_id, section, kind, level, assessment, recorded_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        [
            (
                transcript_id,
                b.section,
                b.kind,
                b.level,
                b.assessment,
                since.get((b.section, b.kind, b.level, b.assessment), now),
            )
            for b in labels
        ],
    )


def labels_of(conn: sqlite3.Connection, transcript_id: int) -> list[Label]:
    """A lecture's labels, by § (correction before examined)."""
    rows = conn.execute(
        """
        SELECT section, kind, level, assessment
        FROM label
        WHERE transcript_id = ?
        ORDER BY section, kind
        """,
        (transcript_id,),
    ).fetchall()
    return [Label(**dict(row)) for row in rows]
