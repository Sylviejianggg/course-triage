"""User configuration (config.local.toml) and secrets (.env).

Real course ids live only in the gitignored config.local.toml; the repository ships
config.example.toml with the fake DEMO1000 course (ADR 0008).
"""

import os
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_CONFIG = Path("config.local.toml")
DEFAULT_ENV = Path(".env")
SECRET_NAMES = ("ANTHROPIC_API_KEY", "ED_API_TOKEN")


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class EdCourse:
    course_id: int


DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_CLOCK = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


@dataclass(frozen=True)
class LectureTime:
    """One recorded lecture a week, in this Mac's local time (ADR 0013)."""

    day: int  # 0 = Monday, as DAYS
    start: int  # minutes after midnight
    end: int

    def __str__(self) -> str:
        return f"{DAYS[self.day]} {self.start // 60:02}:{self.start % 60:02}" + (
            f"\u2013{self.end // 60:02}:{self.end % 60:02}"
        )


@dataclass(frozen=True)
class Course:
    code: str
    term: str
    title: str = ""
    ed: EdCourse | None = None
    timetable: tuple[LectureTime, ...] = ()


@dataclass(frozen=True)
class Config:
    data_dir: Path
    courses: tuple[Course, ...]
    ed_api_base: str = "https://edstem.org/api"
    ed_min_interval_s: float = 1.0
    output: Path | None = None  # None: <data_dir>/out (ADR 0017)
    html: bool = False  # also write read-only HTML pages next to the markdown (ADR 0019)
    inbox: Path | None = None  # None: <data_dir>/inbox (ADR 0020)
    cassettes: Path | None = None  # None: <data_dir>/cassettes; the demo uses its own

    @property
    def output_dir(self) -> Path:
        """Where the rendered markdown goes; may be an Obsidian vault folder."""
        return self.output if self.output is not None else self.data_dir / "out"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "triage.db"

    @property
    def inbox_dir(self) -> Path:
        """Exported transcripts go here, one folder per course code (see folder_import).

        May be a folder in Downloads, where the transcript exporter saves (ADR 0020).
        """
        return self.inbox if self.inbox is not None else self.data_dir / "inbox"

    @property
    def cassette_dir(self) -> Path:
        """Recorded LLM responses (ADR 0006). They contain course content: data/ only."""
        return self.cassettes if self.cassettes is not None else self.data_dir / "cassettes"

    @property
    def asr_rules_path(self) -> Path:
        """ASR correction rules (ADR 0014). Optional; never committed."""
        return self.data_dir / "asr_corrections.toml"


def _require(table: Mapping[str, Any], key: str, kind: type, where: str) -> Any:
    value = table.get(key)
    if not isinstance(value, kind) or isinstance(value, bool):
        raise ConfigError(f"{where}.{key} must be a {kind.__name__}")
    return value


def _minutes(table: Mapping[str, Any], key: str, where: str) -> int:
    match = _CLOCK.match(str(table.get(key, "")))
    if not match:
        raise ConfigError(f'{where}.{key} must be a 24-hour time like "14:00"')
    return int(match.group(1)) * 60 + int(match.group(2))


def _lecture_time(entry: Mapping[str, Any], where: str) -> LectureTime:
    day = entry.get("day")
    if day not in DAYS:
        raise ConfigError(f"{where}.day must be one of {', '.join(DAYS)}")
    start, end = _minutes(entry, "start", where), _minutes(entry, "end", where)
    if end <= start:
        raise ConfigError(f"{where}: end must be after start, on the same day")
    return LectureTime(DAYS.index(day), start, end)


def parse_config(raw: Mapping[str, Any], base_dir: Path) -> Config:
    courses = []
    for i, entry in enumerate(raw.get("courses", [])):
        where = f"courses[{i}]"
        ed = None
        if "ed" in entry:
            ed = EdCourse(course_id=_require(entry["ed"], "course_id", int, f"{where}.ed"))
        courses.append(
            Course(
                code=_require(entry, "code", str, where),
                term=_require(entry, "term", str, where),
                title=entry.get("title", ""),
                ed=ed,
                timetable=tuple(
                    _lecture_time(t, f"{where}.timetable[{j}]")
                    for j, t in enumerate(entry.get("timetable", []))
                ),
            )
        )
    data_dir = Path(raw.get("data_dir", "data"))
    ed = raw.get("ed", {})
    min_interval = ed.get("min_interval_s", 1.0)
    if (
        not isinstance(min_interval, int | float)
        or isinstance(min_interval, bool)
        or min_interval < 0
    ):
        raise ConfigError("ed.min_interval_s must be a non-negative number")
    output = raw.get("output_dir")
    if output is not None and not isinstance(output, str):
        raise ConfigError("output_dir must be a path")
    inbox = raw.get("inbox_dir")
    if inbox is not None and not isinstance(inbox, str):
        raise ConfigError("inbox_dir must be a path")
    html = raw.get("html", False)
    if not isinstance(html, bool):
        raise ConfigError("html must be true or false")
    return Config(
        output=None if output is None else _resolve(Path(output).expanduser(), base_dir),
        html=html,
        inbox=None if inbox is None else _resolve(Path(inbox).expanduser(), base_dir),
        data_dir=data_dir if data_dir.is_absolute() else base_dir / data_dir,
        courses=tuple(courses),
        ed_api_base=ed.get("api_base", "https://edstem.org/api"),
        ed_min_interval_s=float(min_interval),
    )


def _resolve(path: Path, base_dir: Path) -> Path:
    return path if path.is_absolute() else base_dir / path


def load_config(path: Path = DEFAULT_CONFIG) -> Config:
    if not path.is_file():
        raise ConfigError(f"{path} not found; copy config.example.toml to {path} and edit it")
    with path.open("rb") as f:
        raw = tomllib.load(f)
    return parse_config(raw, path.resolve().parent)


def load_env(path: Path = DEFAULT_ENV) -> dict[str, str]:
    """Read KEY=VALUE lines from .env. Environment variables override SECRET_NAMES."""
    values: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip("\"'")
    for name in SECRET_NAMES:
        if os.environ.get(name):
            values[name] = os.environ[name]
    return values


def require_secret(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "")
    if not value:
        raise ConfigError(f"{name} is not set; add it to .env (see .env.example)")
    return value
