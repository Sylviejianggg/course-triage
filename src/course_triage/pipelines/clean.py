"""Transcript cleaning, deterministic part: ASR correction rules (ADR 0014).

Two kinds of rule, kept in ``data/asr_corrections.toml``:

- ``replace``: safe to fix everywhere. Whole-word, case-insensitive, longest rule first, in one
  pass, so a replacement is never matched again.
- ``hint``: a known mishearing that is also a real word (``lock`` for ``loc``). Never replaced;
  a segment containing it is marked suspicious however confident the recogniser was.

A segment is suspicious when its confidence is low or a hint matches. Suspicious segments are
what the LLM step looks at; everything else is final after this step.

    [[rule]]
    heard = "group buy"
    meant = "groupby"
    mode = "replace"
    courses = ["DEMO1000"]   # optional; omitted means every course
"""

import re
import tomllib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from course_triage.models import Segment

MODES = ("replace", "hint")
LOW_CONFIDENCE = 0.70  # Echo360 flags cues below 70% as needsWork
_KEYS = {"heard", "meant", "mode", "courses"}


@dataclass(frozen=True)
class Rule:
    heard: str
    meant: str
    mode: str  # one of MODES
    courses: tuple[str, ...] = ()  # empty: every course

    def applies_to(self, course_code: str) -> bool:
        return not self.courses or course_code in self.courses


def parse_rules(text: str) -> list[Rule]:
    raw = tomllib.loads(text)
    unknown_top = set(raw) - {"rule"}
    if unknown_top:
        raise ValueError(f"unknown top-level keys: {sorted(unknown_top)}")
    rules = []
    for i, entry in enumerate(raw.get("rule", [])):
        where = f"rule[{i}]"
        if unknown := set(entry) - _KEYS:
            raise ValueError(f"{where}: unknown keys {sorted(unknown)}")
        heard, meant, mode = entry.get("heard"), entry.get("meant"), entry.get("mode")
        courses = entry.get("courses", [])
        if not isinstance(heard, str) or not heard.strip():
            raise ValueError(f"{where}: heard must be a non-empty string")
        if not isinstance(meant, str) or not meant.strip():
            raise ValueError(f"{where}: meant must be a non-empty string")
        if mode not in MODES:
            raise ValueError(f"{where}: mode must be one of {MODES}")
        if not isinstance(courses, list) or not all(isinstance(c, str) for c in courses):
            raise ValueError(f"{where}: courses must be a list of course codes")
        rules.append(Rule(" ".join(heard.split()), meant, mode, tuple(courses)))
    _check_conflicts(rules)
    return rules


def _check_conflicts(rules: Sequence[Rule]) -> None:
    """Two replace rules for the same words in the same course would make the result
    depend on file order."""
    seen: dict[str, list[Rule]] = {}
    for rule in rules:
        if rule.mode != "replace":
            continue
        key = rule.heard.lower()
        for other in seen.get(key, []):
            overlap = (
                not rule.courses or not other.courses or set(rule.courses) & set(other.courses)
            )
            if overlap and other.meant != rule.meant:
                raise ValueError(f"conflicting replace rules for {rule.heard!r}")
        seen.setdefault(key, []).append(rule)


def load_rules(path: Path) -> list[Rule]:
    """The rules file is optional: without it, cleaning only flags low confidence."""
    if not path.is_file():
        return []
    try:
        return parse_rules(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, ValueError) as exc:
        raise ValueError(f"{path.name}: {exc}") from exc
    except OSError as exc:  # a configuration error too: the steps that need the rules say so
        raise ValueError(f"{path.name}: cannot read it ({exc.strerror})") from exc


def _pattern(heard: str) -> str:
    body = r"\s+".join(re.escape(word) for word in heard.split())
    # Word boundaries only where the rule starts/ends with a word character: a rule for a
    # symbol such as ">>>" must still match next to letters.
    start = r"(?<!\w)" if re.match(r"\w", heard) else ""
    end = r"(?!\w)" if re.search(r"\w$", heard) else ""
    return start + body + end


@dataclass(frozen=True)
class CleanedSegment:
    raw: Segment
    text: str  # after replace rules
    replaced: tuple[Rule, ...]
    hints: tuple[Rule, ...]

    @property
    def low_confidence(self) -> bool:
        return self.raw.confidence is not None and self.raw.confidence < LOW_CONFIDENCE

    @property
    def suspicious(self) -> bool:
        return self.low_confidence or bool(self.hints)


class Cleaner:
    """The rules for one course, compiled once."""

    def __init__(self, rules: Iterable[Rule], course_code: str) -> None:
        active = [r for r in rules if r.applies_to(course_code)]
        replace = sorted((r for r in active if r.mode == "replace"), key=lambda r: -len(r.heard))
        self._by_heard = {r.heard.lower(): r for r in replace}
        self._replace = (
            re.compile("|".join(_pattern(r.heard) for r in replace), re.IGNORECASE)
            if replace
            else None
        )
        self._hints = [
            (r, re.compile(_pattern(r.heard), re.IGNORECASE)) for r in active if r.mode == "hint"
        ]

    def clean_one(self, segment: Segment) -> CleanedSegment:
        replaced: list[Rule] = []

        def substitute(match: re.Match[str]) -> str:
            rule = self._by_heard[" ".join(match.group().split()).lower()]
            replaced.append(rule)
            return rule.meant

        text = self._replace.sub(substitute, segment.text) if self._replace else segment.text
        hints = tuple(rule for rule, pattern in self._hints if pattern.search(text))
        return CleanedSegment(segment, text, tuple(replaced), hints)

    def clean(self, segments: Iterable[Segment]) -> list[CleanedSegment]:
        return [self.clean_one(s) for s in segments]
