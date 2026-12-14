"""Course materials from the inbox: slides and course documents (ADR 0016).

Layout, next to the transcripts of each course::

    <data_dir>/inbox/<COURSE CODE>/
        slides/w4-relations.pdf        every lecture of week 4
        slides/w4l2-plpgsql.pdf        only lecture 2 of week 4
        docs/outline/...               assessment information
        docs/past_exams/...            previous exams
        docs/practice/...              practice and lab tasks

Files are ``.pdf`` (text per page via pypdf), ``.md`` (``## Page N`` headings split pages;
without them the whole file is one page) or ``.ipynb`` (one page per cell, empty cells included,
so page N is the Nth cell: some courses show code in a notebook instead of slides).
Files stay where they are: the content hash makes a second import a no-op, and an edited file
is imported as a new version under the same name.
A file that does not fit the layout is reported, never silently ignored.
"""

import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from course_triage.models import Material
from course_triage.store import transaction
from course_triage.store.materials import add_material

DOC_FOLDERS = {"outline": "outline", "past_exams": "past_exam", "practice": "practice"}
_SLIDES_NAME = re.compile(r"^w(\d{1,2})(?:l(\d{1,2}))?(?:[-_ .].*)?$", re.IGNORECASE)
_PAGE = re.compile(r"^## Page (\d+)\s*$", re.MULTILINE)
FORMATS = ("pdf", "md", "ipynb")
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
OUTPUT_LIMIT = 1500  # characters per cell output; a printed globals() is not worth reading


@dataclass
class MaterialScan:
    materials: list[Material] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def markdown_pages(text: str) -> list[str]:
    parts = _PAGE.split(text)
    if len(parts) == 1:
        return [text.strip()]
    numbers = [int(n) for n in parts[1::2]]
    if numbers != list(range(1, len(numbers) + 1)):
        raise ValueError(f"pages must be numbered 1..N, got {numbers}")
    return [body.strip() for body in parts[2::2]]


def pdf_pages(path: Path) -> list[str]:
    pages = [page.extract_text() or "" for page in PdfReader(path).pages]
    if not any(p.strip() for p in pages):
        raise ValueError("no text in this PDF (scanned pages are not supported)")
    return pages


def _text(value: object) -> str:
    """nbformat stores text as a string or as a list of lines."""
    return "".join(value) if isinstance(value, list) else str(value)


def _output_text(output: dict[str, object]) -> str:
    kind = output.get("output_type")
    if kind == "stream":
        text = _text(output.get("text", ""))
    elif kind in ("execute_result", "display_data"):
        data = output.get("data")
        text = _text(data.get("text/plain", "")) if isinstance(data, dict) else ""
    elif kind == "error":
        # The traceback repeats the cell with terminal colours; the last line says it all.
        text = f"{output.get('ename', '')}: {output.get('evalue', '')}"
    else:
        text = ""
    text = _ANSI.sub("", text).strip()
    if len(text) > OUTPUT_LIMIT:
        text = text[:OUTPUT_LIMIT] + "\n[output cut]"
    return text


def notebook_pages(text: str) -> list[str]:
    notebook = json.loads(text)
    cells = notebook.get("cells") if isinstance(notebook, dict) else None
    if not isinstance(cells, list) or not cells:
        raise ValueError("no cells in this notebook")
    pages = []
    for cell in cells:
        source = _text(cell.get("source", "")).strip()
        if cell.get("cell_type") != "code":
            pages.append(source)
            continue
        outputs = [_output_text(o) for o in cell.get("outputs", []) if isinstance(o, dict)]
        shown = "\n".join(o for o in outputs if o)
        if not source and not shown:
            pages.append("")
        else:
            pages.append(f"In:\n{source}\nOut:\n{shown}" if shown else f"In:\n{source}")
    return pages


def read_material(path: Path, kind: str, week: int | None, seq: int | None) -> Material:
    raw = path.read_bytes()
    fmt = path.suffix.lower().removeprefix(".")
    if fmt == "pdf":
        pages = pdf_pages(path)
    elif fmt == "ipynb":
        pages = notebook_pages(raw.decode("utf-8"))
    else:
        pages = markdown_pages(raw.decode("utf-8"))
    return Material(
        kind=kind,
        name=path.stem,
        week=week,
        seq=seq,
        format=fmt,
        content_hash=hashlib.sha256(raw).hexdigest(),
        pages=tuple(pages),
    )


def _files(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if not p.name.startswith("."))


def scan_materials(course_dir: Path, *, read: bool = True) -> MaterialScan:
    """Read every material of one course; ``course_dir`` is ``inbox/<CODE>``.

    ``read=False`` checks names and formats only (what ``doctor`` reports), without parsing
    every PDF: ``materials`` then stays empty.
    """
    scan = MaterialScan()
    code = course_dir.name
    named: dict[tuple[str, str], str] = {}  # (kind, name) → the file read under that name

    def add(path: Path, kind: str, week: int | None = None, seq: int | None = None) -> None:
        rel = path.relative_to(course_dir.parent)
        if not path.is_file():
            scan.skipped.append(f"{rel}: not a file")
        elif path.suffix.lower().removeprefix(".") not in FORMATS:
            scan.skipped.append(f"{rel}: only .pdf, .md and .ipynb are read; save it as a PDF")
        elif (first := named.get((kind, path.stem))) is not None:
            # A material is known by its name: two formats of one name would hide one another.
            scan.skipped.append(
                f"{rel}: same name as {first}, which is read instead; rename one to keep both"
            )
        elif not read:
            named[(kind, path.stem)] = path.name
        else:
            try:
                scan.materials.append(read_material(path, kind, week, seq))
            except (OSError, UnicodeDecodeError, ValueError, PyPdfError) as exc:
                scan.skipped.append(f"{rel}: {exc}")  # a file not read does not take the name
            else:
                named[(kind, path.stem)] = path.name

    slides = course_dir / "slides"
    if slides.is_dir():
        for path in _files(slides):
            match = _SLIDES_NAME.match(path.stem)
            if match is None:
                scan.skipped.append(
                    f"{code}/slides/{path.name}: name must start with w<week> or w<week>l<seq>;"
                    " rename it like w3-intro.pdf or w3l2-intro.pdf"
                )
                continue
            seq = int(match.group(2)) if match.group(2) else None
            add(path, "slides", int(match.group(1)), seq)

    docs = course_dir / "docs"
    if docs.is_dir():
        for folder in _files(docs):
            kind = DOC_FOLDERS.get(folder.name)
            if kind is None or not folder.is_dir():
                scan.skipped.append(
                    f"{code}/docs/{folder.name}: put documents in one of "
                    + ", ".join(f"docs/{f}/" for f in DOC_FOLDERS)
                )
                continue
            for path in _files(folder):
                add(path, kind)
    return scan


@dataclass
class MaterialSyncResult:
    new: int = 0
    existing: int = 0
    skipped: list[str] = field(default_factory=list)


def sync_materials(
    conn: sqlite3.Connection, course_id: int, course_dir: Path
) -> MaterialSyncResult:
    if not course_dir.is_dir():
        return MaterialSyncResult()
    scan = scan_materials(course_dir)
    result = MaterialSyncResult(skipped=scan.skipped)
    for material in scan.materials:
        with transaction(conn):
            added = add_material(conn, course_id, material)
        if added is None:
            result.existing += 1
        else:
            result.new += 1
    return result
