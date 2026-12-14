"""Parse caption files into segments.

Two formats, both as Echo360 serves them:

- **JSON** ``{"data": {"contentJSON": {"cues": [...]}}}``; each cue has ``startMs``, ``endMs``,
  ``content`` and ``confidence.average`` (0-100). Preferred: it always has confidences.
- **WebVTT**, optionally with a ``NOTE CONF {"raw": [...]}`` block after a cue holding its
  per-word confidences (0-100). Plain VTT from elsewhere works too, without confidences.

Confidence is stored as 0-1. Speaker labels are dropped: nothing downstream uses them yet.
"""

import html
import json
import re
from typing import Any

from course_triage.models import Segment

_TIMING = re.compile(
    r"^((?:\d+:)?\d{2}:\d{2}\.\d{3})\s+-->\s+((?:\d+:)?\d{2}:\d{2}\.\d{3})(?:\s.*)?$"
)
_TAG = re.compile(r"<[^>]*>")


def _confidence(percent: float | None) -> float | None:
    return None if percent is None else percent / 100


def parse_echo360_json(text: str) -> list[Segment]:
    try:
        cues: list[dict[str, Any]] = json.loads(text)["data"]["contentJSON"]["cues"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise ValueError(f"not an Echo360 transcript JSON ({type(exc).__name__})") from exc
    segments = []
    for i, cue in enumerate(cues):
        try:
            conf = cue.get("confidence") or {}
            segments.append(
                Segment(
                    start_ms=int(cue["startMs"]),
                    end_ms=int(cue["endMs"]),
                    text=" ".join(str(cue["content"]).split()),
                    confidence=_confidence(conf.get("average")),
                )
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"cue {i}: {exc}") from exc
    return segments


def _vtt_ms(timestamp: str) -> int:
    *hours, minutes, seconds = timestamp.split(":")
    secs, millis = seconds.split(".")
    h = int(hours[0]) if hours else 0
    return ((h * 60 + int(minutes)) * 60 + int(secs)) * 1000 + int(millis)


def parse_vtt(text: str) -> list[Segment]:
    text = text.removeprefix("\ufeff").replace("\r\n", "\n")
    # A blank line may hold spaces or tabs: it still ends the block.
    blocks = [b for b in re.split(r"\n(?:[ \t]*\n)+", text.strip()) if b.strip()]
    if not blocks or not blocks[0].startswith("WEBVTT"):
        raise ValueError("not a WebVTT file (no WEBVTT header)")

    segments: list[Segment] = []
    last_was_cue = False
    for n, block in enumerate(blocks[1:], start=1):
        lines = block.strip().split("\n")
        if lines[0].startswith("NOTE CONF ") and last_was_cue:
            try:
                raw = json.loads(lines[0].removeprefix("NOTE CONF "))["raw"]
            except (ValueError, KeyError, TypeError) as exc:
                raise ValueError(f"block {n}: bad NOTE CONF ({type(exc).__name__})") from exc
            if raw:
                prev = segments[-1]
                segments[-1] = Segment(
                    prev.start_ms, prev.end_ms, prev.text, _confidence(sum(raw) / len(raw))
                )
            last_was_cue = False
            continue
        if lines[0].startswith(("NOTE", "STYLE", "REGION")):
            last_was_cue = False
            continue
        # An optional cue identifier comes before the timing line.
        if "-->" not in lines[0]:
            lines = lines[1:]
        match = _TIMING.match(lines[0]) if lines else None
        if match is None:
            raise ValueError(f"block {n}: no cue timing line")
        cue_text = " ".join(_TAG.sub("", line) for line in lines[1:])
        segments.append(
            Segment(
                _vtt_ms(match.group(1)),
                _vtt_ms(match.group(2)),
                html.unescape(" ".join(cue_text.split())),
            )
        )
        last_was_cue = True
    return segments
