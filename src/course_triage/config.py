"""User configuration (config.local.toml) and secrets (.env).

Real course ids live only in the gitignored config.local.toml; the repository ships
config.example.toml with the fake DEMO1000 course (ADR 0008).
"""

import difflib
import math
import os
import re
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from course_triage.llm.client import DEFAULT_MONTHLY_BUDGET_USD
from course_triage.llm.providers import (
    ANTHROPIC,
    KEY_NAMES,
    PRESETS,
    PROVIDERS,
    STRUCTURED,
    Prices,
    Structured,
    base_url_problem,
)
from course_triage.models import DEFAULT_LANGUAGE, DEFAULT_LINKS, LANGUAGES, LINK_STYLES
from course_triage.sources.ed.api import ED_API_BASE, ED_HOST

DEFAULT_CONFIG = Path("config.local.toml")
DEFAULT_ENV = Path(".env")
ANTHROPIC_KEY = "ANTHROPIC_API_KEY"
SECRET_NAMES = (ANTHROPIC_KEY, "ED_API_TOKEN", *KEY_NAMES)
LLM_STEPS = ("segment", "map", "notes")
_ENV_NAME = re.compile(r"^[A-Z_][A-Z0-9_]*$")


class ConfigError(Exception):
    pass


# Design §9: requests to a course platform keep a minimum interval. The author set the floor
# (2026-12-13); the default stays 1 second.
ED_MIN_INTERVAL_FLOOR_S = 0.5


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
    weeks_off: tuple[int, ...] = ()  # weeks without lectures, such as a flexibility week

    def lecture_number(self, week: int, seq: int) -> int | None:
        """Which lecture of the course W<week>L<seq> is, counted from the timetable.

        Weeks off are skipped, so the count runs on across them: at two a week with week 6
        off, W7L1 is lecture 11. None when the timetable does not say (no timetable, a week
        off, or more lectures in the week than it lists).
        """
        per_week = len(self.timetable)
        if not per_week or week < 1 or week in self.weeks_off or not 1 <= seq <= per_week:
            return None
        weeks_before = sum(1 for w in range(1, week) if w not in self.weeks_off)
        return weeks_before * per_week + seq


@dataclass(frozen=True)
class LlmSettings:
    """Which provider and models the LLM steps use (ADR 0025). The default is Claude, as before.

    For an OpenAI-compatible provider, the preset's fields with the config's changes applied.
    """

    provider: str = ANTHROPIC
    models: Mapping[str, str] = field(default_factory=dict)  # step -> model id, as configured
    base_url: str | None = None
    key_env: str | None = ANTHROPIC_KEY  # None: no key (a model on this machine)
    structured: Structured | None = None
    prices: Prices | None = None


@dataclass(frozen=True)
class Config:
    data_dir: Path
    courses: tuple[Course, ...]
    ed_api_base: str = ED_API_BASE
    ed_min_interval_s: float = 1.0
    output: Path | None = None  # None: <data_dir>/out (ADR 0017)
    html: bool = False  # also write read-only HTML pages next to the markdown (ADR 0019)
    inbox: Path | None = None  # None: <data_dir>/inbox (ADR 0020)
    cassettes: Path | None = None  # None: <data_dir>/cassettes; the demo uses its own
    language: str = DEFAULT_LANGUAGE  # of new lectures and the index (ADR 0023)
    links: str = DEFAULT_LINKS  # how links point at headings; the demo uses "github" (ADR 0024)
    llm: LlmSettings = field(default_factory=LlmSettings)  # the demo always uses the default
    # Live LLM spend a calendar month (UTC) may reach in this data_dir (ADR 0006); any provider.
    monthly_budget_usd: float = DEFAULT_MONTHLY_BUDGET_USD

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


_KINDS = {str: 'text in quotes, e.g. key = "value"', int: "a whole number, without quotes"}


def _require(table: Mapping[str, Any], key: str, kind: type, where: str) -> Any:
    if key not in table:
        raise ConfigError(f"{where}.{key} is missing; it is required (see config.example.toml)")
    value = table[key]
    if not isinstance(value, kind) or isinstance(value, bool):
        raise ConfigError(f"{where}.{key} must be {_KINDS.get(kind, kind.__name__)}")
    return value


def _tables(value: Any, name: str, header: str) -> list[Mapping[str, Any]]:
    """An array of tables (``[[header]]``); anything else would crash with a traceback later."""
    if not isinstance(value, list) or not all(isinstance(t, Mapping) for t in value):
        raise ConfigError(
            f"{name} must be written as [[{header}]] tables (see config.example.toml)"
        )
    return value


def _table(value: Any, name: str, header: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ConfigError(f"{name} must be a [{header}] table (see config.example.toml)")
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


_LLM_KEYS = ("provider", "models", "base_url", "api_key_env", "structured", "prices")
_COMPATIBLE_ONLY = ("base_url", "api_key_env", "structured", "prices")


def _price(table: Mapping[str, Any], key: str) -> float:
    value = table.get(key)
    if not isinstance(value, int | float) or isinstance(value, bool) or value < 0:
        raise ConfigError(f"llm.prices.{key} must be a non-negative number (USD per million)")
    return float(value)


def parse_llm(raw: Any) -> LlmSettings:
    """The ``[llm]`` table. Absent: Claude with the default models, exactly as before."""
    if raw is None:
        return LlmSettings()
    if not isinstance(raw, Mapping):
        raise ConfigError("llm must be a table")
    if unknown := [k for k in raw if k not in _LLM_KEYS]:
        raise ConfigError(f"llm.{unknown[0]} is not a setting ({', '.join(_LLM_KEYS)})")
    provider = raw.get("provider", ANTHROPIC)
    if provider not in PROVIDERS:
        raise ConfigError(f"llm.provider must be one of {', '.join(map(repr, PROVIDERS))}")
    models = raw.get("models", {})
    if not isinstance(models, Mapping):
        raise ConfigError('llm.models must be a table, e.g. { map = "model-id" }')
    for step, model in models.items():
        if step not in LLM_STEPS:
            raise ConfigError(f"llm.models.{step}: the steps are {', '.join(LLM_STEPS)}")
        if not isinstance(model, str) or not model.strip():
            raise ConfigError(f"llm.models.{step} must be a model id")
    if provider == ANTHROPIC:
        if given := [k for k in _COMPATIBLE_ONLY if k in raw]:
            raise ConfigError(f"llm.{given[0]} is only for OpenAI-compatible providers")
        return LlmSettings(models=dict(models))

    preset = PRESETS[provider]
    base_url = raw.get("base_url", preset.base_url)
    if base_url is None:
        raise ConfigError(f"llm.base_url is required for provider {provider!r}")
    if not isinstance(base_url, str):
        raise ConfigError("llm.base_url must be an address")
    if problem := base_url_problem(base_url):
        raise ConfigError(f"llm.base_url: {problem}")
    key_env = raw.get("api_key_env", preset.key_env)
    if key_env is not None and (not isinstance(key_env, str) or not _ENV_NAME.match(key_env)):
        raise ConfigError("llm.api_key_env must be a variable name like MY_LLM_API_KEY")
    structured = raw.get("structured", preset.structured)
    if structured not in STRUCTURED:
        raise ConfigError(f"llm.structured must be one of {', '.join(map(repr, STRUCTURED))}")
    prices = preset.prices
    if "prices" in raw:
        table = raw["prices"]
        if not isinstance(table, Mapping):
            raise ConfigError("llm.prices must be a table: { input = ..., output = ... }")
        if unknown := [k for k in table if k not in ("input", "cached_input", "output")]:
            raise ConfigError(f"llm.prices.{unknown[0]}: use input, cached_input, output")
        cost_in = _price(table, "input")
        # No cache price given: cached tokens are counted at the full input price.
        cached = _price(table, "cached_input") if "cached_input" in table else cost_in
        prices = Prices(cost_in, cached, _price(table, "output"))
    return LlmSettings(
        provider=provider,
        models=dict(models),
        base_url=base_url.rstrip("/"),
        key_env=key_env,
        structured=structured,
        prices=prices,
    )


def with_provider(llm: LlmSettings, provider: str | None) -> LlmSettings:
    """``--provider``: another provider's preset, without the config's ``[llm]`` changes,
    which were written for the configured one."""
    if provider is None or provider == llm.provider:
        return llm
    return parse_llm({"provider": provider})


def _weeks_off(entry: Mapping[str, Any], where: str) -> tuple[int, ...]:
    weeks = entry.get("weeks_off", [])
    if (
        not isinstance(weeks, list)
        or not all(isinstance(w, int) and not isinstance(w, bool) and w >= 1 for w in weeks)
        or len(set(weeks)) != len(weeks)
    ):
        raise ConfigError(f"{where}.weeks_off must list week numbers (1, 2, ...), each once")
    return tuple(sorted(weeks))


def _check_codes(courses: Sequence[Course]) -> None:
    """A code names the inbox folder (matched ignoring case) and the course in every command:
    an empty or repeated one would silently mix two courses, e.g. after copying a [[courses]]
    block and forgetting to change it."""
    seen: dict[str, int] = {}
    for i, course in enumerate(courses):
        if not course.code.strip():
            raise ConfigError(f'courses[{i}].code is empty; write the course code, e.g. "ABC1000"')
        code = course.code.strip()
        if "/" in code or "\\" in code or ".." in code or code.startswith("."):
            raise ConfigError(
                f"courses[{i}].code {course.code!r} names a folder in the inbox and the output:"
                ' it cannot hold / or \\, "..", or start with "."'
            )
        key = code.casefold()
        if key in seen:
            raise ConfigError(
                f"courses[{i}].code {course.code!r} repeats courses[{seen[key]}]; "
                "give each [[courses]] its own code"
            )
        seen[key] = i


def parse_config(raw: Mapping[str, Any], base_dir: Path) -> Config:
    courses = []
    for i, entry in enumerate(_tables(raw.get("courses", []), "courses", "courses")):
        where = f"courses[{i}]"
        ed_course = None
        if "ed" in entry:
            ed_table = _table(entry["ed"], f"{where}.ed", "courses.ed")
            ed_course = EdCourse(course_id=_require(ed_table, "course_id", int, f"{where}.ed"))
        lectures = _tables(entry.get("timetable", []), f"{where}.timetable", "courses.timetable")
        courses.append(
            Course(
                code=_require(entry, "code", str, where),
                term=_require(entry, "term", str, where),
                title=entry.get("title", ""),
                ed=ed_course,
                timetable=tuple(
                    _lecture_time(t, f"{where}.timetable[{j}]") for j, t in enumerate(lectures)
                ),
                weeks_off=_weeks_off(entry, where),
            )
        )
    _check_codes(courses)
    data_dir_raw = raw.get("data_dir", "data")
    if not isinstance(data_dir_raw, str):
        raise ConfigError('data_dir must be a path in quotes, e.g. data_dir = "data"')
    data_dir = Path(data_dir_raw)
    ed = _table(raw.get("ed", {}), "ed", "ed")
    min_interval = ed.get("min_interval_s", 1.0)
    if (
        not isinstance(min_interval, int | float)
        or isinstance(min_interval, bool)
        or not math.isfinite(min_interval)
    ):
        raise ConfigError("ed.min_interval_s must be a number of seconds")
    if min_interval < ED_MIN_INTERVAL_FLOOR_S:
        raise ConfigError(
            f"ed.min_interval_s must be at least {ED_MIN_INTERVAL_FLOOR_S} seconds:"
            " requests to Ed are always spaced out (a red line, design §9)"
        )
    api_base = ed.get("api_base", ED_API_BASE)
    # The allowlist checks the host at request time; a longer path, a port or a user would
    # still pass it. Ed's other regions answer at their own hosts (eu.edstem.org/api), which
    # are not on the allowlist either: anything else is a mistake, said now.
    if not isinstance(api_base, str) or api_base.rstrip("/") != ED_API_BASE:
        host = urlsplit(api_base).hostname if isinstance(api_base, str) else None
        regional = host is not None and host != ED_HOST and host.endswith(f".{ED_HOST}")
        raise ConfigError(
            f"ed.api_base must be {ED_API_BASE} (or leave it out): course-triage reads Ed only"
            " there"
            + (
                f"; {host} is not on the allowlist (sources/ed/api.py), and adding it is a"
                " change to a red line (design §9)"
                if regional
                else ""
            )
        )
    output = raw.get("output_dir")
    if output is not None and not isinstance(output, str):
        raise ConfigError("output_dir must be a path")
    inbox = raw.get("inbox_dir")
    if inbox is not None and not isinstance(inbox, str):
        raise ConfigError("inbox_dir must be a path")
    html = raw.get("html", False)
    if not isinstance(html, bool):
        raise ConfigError("html must be true or false")
    language = raw.get("language", DEFAULT_LANGUAGE)
    if language not in LANGUAGES:
        raise ConfigError(f"language must be one of {', '.join(map(repr, LANGUAGES))}")
    links = raw.get("links", DEFAULT_LINKS)
    if links not in LINK_STYLES:
        raise ConfigError(f"links must be one of {', '.join(map(repr, LINK_STYLES))}")
    budget = raw.get("monthly_budget_usd", DEFAULT_MONTHLY_BUDGET_USD)
    if (
        not isinstance(budget, int | float)
        or isinstance(budget, bool)
        or not 0 < budget < math.inf  # TOML has nan and inf
    ):
        raise ConfigError("monthly_budget_usd must be a positive number of US dollars, e.g. 60")
    if unknown := unknown_settings(raw):
        # A misspelled key (output-dir) used to be ignored, so output went to the default place.
        verb = "is not a setting" if len(unknown) == 1 else "are not settings"
        raise ConfigError(
            f"{', '.join(unknown)} {verb}; fix the spelling or remove it (see config.example.toml)"
        )
    return Config(
        output=None if output is None else _resolve(Path(output).expanduser(), base_dir),
        html=html,
        language=language,
        links=links,
        llm=parse_llm(raw.get("llm")),
        monthly_budget_usd=float(budget),
        inbox=None if inbox is None else _resolve(Path(inbox).expanduser(), base_dir),
        data_dir=data_dir if data_dir.is_absolute() else base_dir / data_dir,
        courses=tuple(courses),
        ed_api_base=api_base,
        ed_min_interval_s=float(min_interval),
    )


def _resolve(path: Path, base_dir: Path) -> Path:
    return path if path.is_absolute() else base_dir / path


def load_config(path: Path = DEFAULT_CONFIG) -> Config:
    if path.is_dir():
        raise ConfigError(f"{path} is a folder: give the config file, such as config.local.toml")
    if not path.is_file():
        raise ConfigError(f"{path} not found; copy config.example.toml to {path} and edit it")
    with path.open("rb") as f:
        try:
            raw = tomllib.load(f)
        except tomllib.TOMLDecodeError as exc:
            # tomllib's message has the line and column but not the file, and no fix.
            raise ConfigError(
                f"{path} is not valid TOML: {exc}. Check that line for a missing quote, "
                'bracket or "=", and compare it with config.example.toml'
            ) from None
    try:
        return parse_config(raw, path.resolve().parent)
    except ConfigError as exc:  # say which file: --config may point anywhere
        raise ConfigError(f"{path}: {exc}") from None


# Every key parse_config reads, by table; [llm] rejects unknown keys itself (parse_llm).
_SETTINGS: dict[str, tuple[str, ...]] = {
    "": (
        "data_dir",
        "output_dir",
        "html",
        "language",
        "links",
        "inbox_dir",
        "monthly_budget_usd",
        "llm",
        "ed",
        "courses",
    ),
    "ed": ("api_base", "min_interval_s"),
    "courses": ("code", "term", "title", "ed", "timetable", "weeks_off"),
    "courses.ed": ("course_id",),
    "courses.timetable": ("day", "start", "end"),
}


def unknown_settings(raw: Mapping[str, Any]) -> list[str]:
    """Keys parse_config does not read, usually misspelled ("output-dir"), with the nearest one."""
    found: list[str] = []

    def check(table: Any, kind: str, where: str) -> None:
        if not isinstance(table, Mapping):
            return
        for key in table:
            if key in _SETTINGS[kind]:
                continue
            near = difflib.get_close_matches(key, _SETTINGS[kind], n=1)
            hint = f" (did you mean {near[0]}?)" if near else ""
            found.append(f"{where}{key}{hint}")

    check(raw, "", "")
    check(raw.get("ed"), "ed", "ed.")
    courses = raw.get("courses")
    for i, entry in enumerate(courses if isinstance(courses, list) else []):
        check(entry, "courses", f"courses[{i}].")
        if isinstance(entry, Mapping):
            check(entry.get("ed"), "courses.ed", f"courses[{i}].ed.")
            lectures = entry.get("timetable")
            for j, lecture in enumerate(lectures if isinstance(lectures, list) else []):
                check(lecture, "courses.timetable", f"courses[{i}].timetable[{j}].")
    return found


def load_env(
    path: Path = DEFAULT_ENV, extra: Sequence[str] = (), environ: Mapping[str, str] = os.environ
) -> dict[str, str]:
    """Read KEY=VALUE lines from .env. Environment variables override SECRET_NAMES and
    ``extra`` (a key variable named in the config).

    ``environ={}``: the file alone, as a launchd run sees it (doctor).
    """
    values: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("export ") or line.startswith("export\t"):
                line = line[len("export") :].lstrip()  # a line copied from a shell profile
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip("\"'")
    for name in (*SECRET_NAMES, *extra):
        if environ.get(name):
            values[name] = environ[name]
    return values


def require_secret(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "")
    if not value:
        raise ConfigError(f"{name} is not set; add it to .env (see .env.example)")
    return value
