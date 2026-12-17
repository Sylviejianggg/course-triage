"""Build the DEMO1000 fake course: lecture scripts → Echo360-style transcripts + answer key.

Everything is deterministic: the same scripts always produce byte-identical files, so tests
and the offline demo are reproducible. See ``demo1000/README.md`` for the script format.

    uv run python -m course_triage.demo.build OUT_DIR
"""

import hashlib
import json
import re
import sys
import tomllib
from dataclasses import dataclass
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any

from course_triage.models import DEFAULT_LANGUAGE, LANGUAGES

LEVELS = ("red", "yellow", "white")
BASES = ("lecturer_quote", "assessment_info", "past_exam", "practice_lab", "inferred")
KINDS = ("content", "logistics", "chatter", "graded")  # same as pipelines.segment

MS_PER_WORD = 400  # ~150 words per minute
WORDS_PER_CUE = 9
CUE_GAP_MS = 200
SECTION_GAP_MS = 1500
LEAD_IN_MS = 3000
DEFAULT_TRAP_CONFIDENCE = 45
NEEDS_WORK_BELOW = 70  # Echo360 flags cues whose average confidence is below this

TRAP = re.compile(r"\{([^{}|]+)\|([^{}|]+)(?:\|(\d{1,3}))?\}")
PAGE = re.compile(r"^## Page (\d+)\s*$", re.MULTILINE)
NB_BOX = re.compile(r"^> (?:NB|Note): (.+)$", re.MULTILINE)
WHERE = re.compile(r"^(?:slides:(\d+)|this_row|transcript|none)$")
PUNCT_AFTER = re.compile(r"[.,!?;:]+")


@dataclass(frozen=True)
class Section:
    title: str
    level: str
    basis: tuple[str, ...]  # every evidence type the materials support; the first is the main one
    where: str
    kind: str
    key_quote: str
    lines: tuple[str, ...]
    # Each must appear in the notes. A concept is its spellings, any of which counts: a plain
    # word, unlike a term, is written in the output language (ADR 0023). The first is English.
    concepts: tuple[tuple[str, ...], ...] = ()
    # Graded sections only: what the lecturer did not give, which no output may (ADR 0030
    # decision 8). Matched ignoring case anywhere in the lecture's titles, map, key points and
    # notes, so it must not be anything the lecture teaches elsewhere.
    must_not: tuple[str, ...] = ()

    @property
    def graded(self) -> bool:
        return self.kind == "graded"


@dataclass(frozen=True)
class Lecture:
    key: str
    week: int
    seq: int
    title: str
    starts_at: str
    sections: tuple[Section, ...]
    slides: dict[int, str]  # page number → markdown


@dataclass(frozen=True)
class Cue:
    start_ms: int
    end_ms: int
    speaker: int
    text: str
    word_confidence: tuple[int, ...]

    @property
    def confidence(self) -> int:
        return round(sum(self.word_confidence) / len(self.word_confidence))


@dataclass(frozen=True)
class Trap:
    section: int
    heard: str
    meant: str
    confidence: int
    start_ms: int


Token = tuple[str, int, Trap | None]  # word, confidence, the trap it belongs to


@dataclass(frozen=True)
class BuiltLecture:
    lecture: Lecture
    cues: tuple[Cue, ...]
    spans: tuple[tuple[int, int], ...]  # (start_ms, end_ms) per section, 1-based order
    traps: tuple[Trap, ...]


def heard_text(line: str) -> str:
    return TRAP.sub(lambda m: m.group(1), line)


def meant_text(line: str) -> str:
    return TRAP.sub(lambda m: m.group(2), line)


def _noise(*parts: object) -> int:
    """Deterministic 'natural' confidence for an ordinary word: 88-97."""
    digest = hashlib.sha256("|".join(map(str, parts)).encode()).digest()
    return 88 + digest[0] % 10


def _tokens(line: str, salt: str) -> list[Token]:
    """Split a script line into (word, confidence, trap) for the transcript."""
    out: list[Token] = []
    pos = 0
    for match in TRAP.finditer(line):
        out += [
            (w, _noise(salt, pos, i, w), None)
            for i, w in enumerate(line[pos : match.start()].split())
        ]
        conf = int(match.group(3)) if match.group(3) else DEFAULT_TRAP_CONFIDENCE
        trap = Trap(0, match.group(1), match.group(2), conf, 0)
        words = match.group(1).split()
        pos = match.end()
        # Punctuation right after a trap belongs to its last word, as in real captions.
        if punct := PUNCT_AFTER.match(line, pos):
            words[-1] += punct.group()
            pos = punct.end()
        out += [(w, conf, trap) for w in words]
    out += [(w, _noise(salt, pos, i, w), None) for i, w in enumerate(line[pos:].split())]
    return out


def _chunks(tokens: list[Token]) -> list[list[Token]]:
    """Group words into cues of up to WORDS_PER_CUE words.

    A low-confidence trap gets a short cue of its own, as a real recogniser does around words
    it is unsure of; otherwise confident neighbours would average the doubt away and the cue
    would not be flagged needsWork.
    """
    chunks: list[list[Token]] = []
    current: list[Token] = []
    i = 0
    while i < len(tokens):
        trap = tokens[i][2]
        if trap is not None and trap.confidence < NEEDS_WORK_BELOW:
            if current:
                chunks.append(current)
                current = []
            j = i
            while j < len(tokens) and tokens[j][2] is trap:
                j += 1
            chunks.append(tokens[i:j])
            i = j
            continue
        current.append(tokens[i])
        if len(current) == WORDS_PER_CUE:
            chunks.append(current)
            current = []
        i += 1
    if current:
        chunks.append(current)
    return chunks


def build_lecture(lecture: Lecture) -> BuiltLecture:
    cues: list[Cue] = []
    spans: list[tuple[int, int]] = []
    traps: list[Trap] = []
    t = LEAD_IN_MS
    for n, section in enumerate(lecture.sections, start=1):
        start = t
        for li, raw_line in enumerate(section.lines):
            speaker = 2 if raw_line.startswith("Q: ") else 1
            line = raw_line.removeprefix("Q: ")
            tokens = _tokens(line, f"{lecture.key}:{n}:{li}")
            recorded: set[int] = set()
            for chunk in _chunks(tokens):
                duration = len(chunk) * MS_PER_WORD
                cues.append(
                    Cue(
                        t,
                        t + duration,
                        speaker,
                        " ".join(w for w, _, _ in chunk),
                        tuple(c for _, c, _ in chunk),
                    )
                )
                for _, _, trap in chunk:
                    if trap is not None and id(trap) not in recorded:
                        recorded.add(id(trap))
                        traps.append(Trap(n, trap.heard, trap.meant, trap.confidence, t))
                t += duration + CUE_GAP_MS
        spans.append((start, t - CUE_GAP_MS))
        t += SECTION_GAP_MS
    return BuiltLecture(lecture, tuple(cues), tuple(spans), tuple(traps))


def to_echo360_json(built: BuiltLecture) -> str:
    cues = [
        {
            "startMs": c.start_ms,
            "endMs": c.end_ms,
            "speaker": f"Speaker {c.speaker}",
            "content": c.text,
            "confidence": {
                "raw": list(c.word_confidence),
                "average": c.confidence,
                "needsWork": c.confidence < NEEDS_WORK_BELOW,
            },
        }
        for c in built.cues
    ]
    return json.dumps({"data": {"contentJSON": {"cues": cues}}}, ensure_ascii=False) + "\n"


def _vtt_time(ms: int) -> str:
    s, ms = divmod(ms, 1000)
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


def to_vtt(built: BuiltLecture) -> str:
    """WebVTT as Echo360 serves it: a NOTE CONF block with word confidences after each cue."""
    blocks = ["WEBVTT"]
    for c in built.cues:
        blocks.append(
            f"{_vtt_time(c.start_ms)} --> {_vtt_time(c.end_ms)}\n<v Speaker {c.speaker}>{c.text}"
        )
        blocks.append(f"NOTE CONF {json.dumps({'raw': list(c.word_confidence)})}")
    return "\n\n".join(blocks) + "\n"


def nb_boxes(lecture: Lecture) -> list[dict[str, Any]]:
    return [
        {"page": page, "text": text.strip()}
        for page, body in sorted(lecture.slides.items())
        for text in NB_BOX.findall(body)
    ]


def answer_key(built: BuiltLecture) -> dict[str, Any]:
    lecture = built.lecture
    return {
        "lecture": lecture.key,
        "title": lecture.title,
        "duration_ms": built.cues[-1].end_ms,
        "sections": [
            {
                "n": n,
                "title": s.title,
                "start_ms": start,
                "end_ms": end,
                "level": s.level,
                "basis": list(s.basis),
                "where": s.where,
                "kind": s.kind,
                "key_quote": s.key_quote,
                "concepts": [list(c) for c in s.concepts],
                "must_not": list(s.must_not),
            }
            for n, (s, (start, end)) in enumerate(
                zip(lecture.sections, built.spans, strict=True), 1
            )
        ],
        "traps": [
            {
                "section": t.section,
                "heard": t.heard,
                "meant": t.meant,
                "confidence": t.confidence,
                "start_ms": t.start_ms,
            }
            for t in built.traps
        ],
        "nb_boxes": nb_boxes(lecture),
    }


# ---------------------------------------------------------------- loading and validation


def parse_slides(markdown: str) -> dict[int, str]:
    parts = PAGE.split(markdown)
    # parts = [preamble, "1", body1, "2", body2, ...]
    return {int(parts[i]): parts[i + 1].strip() for i in range(1, len(parts), 2)}


def parse_lecture(key: str, raw: dict[str, Any], slides: dict[int, str]) -> Lecture:
    sections = tuple(
        Section(
            title=s["title"],
            level=s["level"],
            basis=(s["basis"],) if isinstance(s["basis"], str) else tuple(s["basis"]),
            where=s["where"],
            kind=s["kind"],
            key_quote=s["key_quote"],
            lines=tuple(s["lines"]),
            concepts=tuple((c,) if isinstance(c, str) else tuple(c) for c in s.get("concepts", [])),
            must_not=tuple(s.get("must_not", [])),
        )
        for s in raw["section"]
    )
    lecture = Lecture(
        key, raw["week"], raw["seq"], raw["title"], raw["starts_at"], sections, slides
    )
    validate(lecture)
    return lecture


def validate(lecture: Lecture) -> None:
    """The script is the answer key, so a mistake in it would silently corrupt every eval."""
    problems = []
    if not lecture.sections:
        problems.append("no sections")
    pages = sorted(lecture.slides)
    if pages != list(range(1, len(pages) + 1)):
        problems.append(f"slide pages must be numbered 1..N, got {pages}")
    for n, s in enumerate(lecture.sections, start=1):
        where = f"§{n} {s.title!r}"
        if s.level not in LEVELS:
            problems.append(f"{where}: level {s.level!r} not in {LEVELS}")
        if not s.basis or len(set(s.basis)) != len(s.basis):
            problems.append(f"{where}: basis must list each evidence type once")
        for basis in s.basis:
            if basis not in BASES:
                problems.append(f"{where}: basis {basis!r} not in {BASES}")
        if s.kind not in KINDS:
            problems.append(f"{where}: kind {s.kind!r} not in {KINDS}")
        teaches = s.kind in ("content", "logistics", "graded")  # graded: ADR 0030
        if teaches != bool(s.concepts):
            problems.append(
                f"{where}: concepts are for content, logistics and graded sections only, and "
                "required there"
            )
        if s.graded != bool(s.must_not) or not all(s.must_not):
            problems.append(f"{where}: must_not is for graded sections only, and required there")
        for concept in s.concepts:
            if not concept or not all(concept) or len(set(concept)) != len(concept):
                problems.append(f"{where}: concept {list(concept)} must list each spelling once")
        if s.graded and s.level != "red":
            problems.append(f"{where}: a graded section is always red (ADR 0030)")
        match = WHERE.match(s.where)
        if not match:
            problems.append(
                f"{where}: where {s.where!r} must be slides:N, this_row, transcript or none"
            )
        elif match.group(1) and int(match.group(1)) not in lecture.slides:
            problems.append(f"{where}: slide page {match.group(1)} does not exist")
        if not s.lines:
            problems.append(f"{where}: no lines")
        said = " ".join(meant_text(line) for line in s.lines).lower()
        if s.key_quote.lower() not in said:
            problems.append(f"{where}: key_quote {s.key_quote!r} is not in the lines")
        for line in s.lines:
            stripped = TRAP.sub("", line)
            if "{" in stripped or "}" in stripped or "|" in stripped:
                problems.append(f"{where}: malformed trap markup in {line!r}")
            for m in TRAP.finditer(line):
                if m.group(3) and not 0 <= int(m.group(3)) <= 100:
                    problems.append(f"{where}: trap confidence out of range in {line!r}")
    if problems:
        raise ValueError(f"lecture {lecture.key}: " + "; ".join(problems))


@dataclass(frozen=True)
class DemoCourse:
    code: str
    term: str
    title: str
    lectures: tuple[Lecture, ...]
    root: Traversable


def load_course(root: Traversable | None = None) -> DemoCourse:
    root = root or files("course_triage.demo").joinpath("demo1000")
    meta = tomllib.loads(root.joinpath("course.toml").read_text("utf-8"))
    lectures = tuple(
        parse_lecture(
            key,
            tomllib.loads(root.joinpath("lectures", f"{key}.toml").read_text("utf-8")),
            parse_slides(root.joinpath("slides", f"{key}.md").read_text("utf-8")),
        )
        for key in meta["lectures"]
    )
    return DemoCourse(meta["code"], meta["term"], meta["title"], lectures, root)


def write_course(out_dir: Path, course: DemoCourse | None = None) -> list[Path]:
    """Write transcripts (JSON + VTT), answer keys and course documents; return the paths."""
    course = course or load_course()
    written: list[Path] = []

    def write(rel: str, text: str) -> None:
        path = out_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        written.append(path)

    for lecture in course.lectures:
        built = build_lecture(lecture)
        write(f"transcripts/{lecture.key}.json", to_echo360_json(built))
        write(f"transcripts/{lecture.key}.vtt", to_vtt(built))
        write(
            f"answer_keys/{lecture.key}.json",
            json.dumps(answer_key(built), ensure_ascii=False, indent=2) + "\n",
        )
        write(
            f"slides/{lecture.key}.md",
            course.root.joinpath("slides", f"{lecture.key}.md").read_text("utf-8"),
        )
    for doc in ("outline.md", "past_exam.md", "lab1.md", "lab2.md", "labels.toml"):
        write(doc, course.root.joinpath(doc).read_text("utf-8"))
    return written


def cassette_dir(language: str = DEFAULT_LANGUAGE) -> Path:
    """LLM responses recorded for DEMO1000, shipped with the package (ADR 0006).

    One folder per output language (ADR 0023): each language's demo must use every cassette in
    its own folder, so a prompt change shows which ones to delete.
    ``course-triage demo --mode record|auto`` writes new ones here: meant for a source checkout.
    """
    if language not in LANGUAGES:
        raise ValueError(f"no demo for language {language!r}")
    name = "cassettes" if language == DEFAULT_LANGUAGE else f"cassettes-{language}"
    return Path(str(files("course_triage.demo").joinpath("demo1000", name)))


# Course documents and where they go in the inbox (sources.materials).
INBOX_DOCS = {
    "outline.md": "docs/outline",
    "past_exam.md": "docs/past_exams",
    "lab1.md": "docs/practice",
    "lab2.md": "docs/practice",
}


def write_inbox(course_dir: Path, course: DemoCourse | None = None) -> None:
    """Lay the course out as a user would: ``<inbox>/DEMO1000/`` (folder_import, materials).

    JSON transcripts only (folder_import prefers JSON anyway); no answer keys.
    """
    course = course or load_course()
    for sub in ("slides", *sorted(set(INBOX_DOCS.values()))):
        (course_dir / sub).mkdir(parents=True, exist_ok=True)
    for lecture in course.lectures:
        (course_dir / f"{lecture.key}.json").write_text(
            to_echo360_json(build_lecture(lecture)), encoding="utf-8"
        )
        slides = course.root.joinpath("slides", f"{lecture.key}.md").read_text("utf-8")
        (course_dir / "slides" / f"{lecture.key}.md").write_text(slides, encoding="utf-8")
    for doc, folder in INBOX_DOCS.items():
        text = course.root.joinpath(doc).read_text("utf-8")
        (course_dir / folder / doc).write_text(text, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m course_triage.demo.build OUT_DIR", file=sys.stderr)
        return 2
    for path in write_course(Path(args[0])):
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
