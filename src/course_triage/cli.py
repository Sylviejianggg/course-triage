"""Command-line entry point.

Exit codes: 0 ok · 1 failed (or another run was going: nothing done) · 2 configuration error ·
3 credentials expired (re-login needed) · 4 out of credit with the LLM provider (top up).
"""

import argparse
import fcntl
import json
import logging
import shlex
import signal
import sqlite3
import sys
import tempfile
import textwrap
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from pathlib import Path
from types import FrameType
from typing import get_args
from urllib.parse import urlsplit

import anthropic
import httpx
import openai

from course_triage import __version__
from course_triage.config import (
    DAYS,
    DEFAULT_CONFIG,
    DEFAULT_ENV,
    LLM_STEPS,
    Config,
    ConfigError,
    Course,
    LectureTime,
    LlmSettings,
    load_config,
    load_env,
    require_secret,
    with_provider,
)
from course_triage.demo.build import cassette_dir as demo_cassette_dir
from course_triage.demo.build import load_course as load_demo_course
from course_triage.demo.build import write_inbox as write_demo_inbox
from course_triage.doctor import doctor, unknown_inbox_folders
from course_triage.evals.checks import check_course, possible_graded, render_checks
from course_triage.evals.demo import WRITTEN_BY, render_scorecard, score_demo, summary_line
from course_triage.evals.hits import course_labels, hits, render_hits
from course_triage.integrations import SKILL, SKILL_HOMES, skill_text
from course_triage.llm import (
    BudgetExceeded,
    LlmAuthError,
    LlmClient,
    LlmError,
    LlmOutOfCredit,
    Mode,
)
from course_triage.llm.client import DEFAULT_MONTHLY_BUDGET_USD, CassetteMissing
from course_triage.llm.compatible import Endpoint
from course_triage.llm.models import Effort, model_info
from course_triage.llm.providers import (
    ANTHROPIC,
    LOCAL_HOSTS,
    PROVIDERS,
    is_evaluated,
    prices_for,
)
from course_triage.llm.subscription import (
    AGENTS,
    CONFIRMED,
    INSTRUCTIONS,
    SUBSCRIPTION,
    Answerer,
    SubscriptionClient,
    model_problem,
    read_answers,
    remove_stale,
    write_text,
)
from course_triage.models import (
    DEFAULT_LANGUAGE,
    LANGUAGES,
    LEVELS,
    SECTION_KINDS,
    MapRow,
    RunStatus,
    Section,
)
from course_triage.notify import notify as macos_notify
from course_triage.pipelines.clean import Cleaner, Rule, load_rules
from course_triage.pipelines.index import knowledge_index
from course_triage.pipelines.labels import corrected, to_labels
from course_triage.pipelines.lines import to_lines
from course_triage.pipelines.map import DEFAULT_EFFORT as MAP_EFFORT
from course_triage.pipelines.map import DEFAULT_MODEL as MAP_MODEL
from course_triage.pipelines.map import map_transcript
from course_triage.pipelines.notes import DEFAULT_EFFORT as NOTES_EFFORT
from course_triage.pipelines.notes import DEFAULT_MODEL as NOTES_MODEL
from course_triage.pipelines.notes import coverage_gaps, notes_transcript
from course_triage.pipelines.segment import DEFAULT_EFFORT as SEGMENT_EFFORT
from course_triage.pipelines.segment import DEFAULT_MODEL as SEGMENT_MODEL
from course_triage.pipelines.segment import segment, segment_transcript
from course_triage.renderers.cheatsheet import (
    SheetOverflow,
    build_sheet,
    lecture_key,
    render_sheet,
    sheet_name,
)
from course_triage.renderers.html import index_page, lecture_page, write_page
from course_triage.renderers.obsidian import (
    Lecture,
    Written,
    only_level_cells_differ,
    read_marks,
    render_index,
    render_map,
    render_notes,
    split_front_matter,
    write_file,
)
from course_triage.schedule import (
    LAUNCH_AGENTS,
    Launchctl,
    ScheduleError,
    agent,
    install,
    installed,
    rotate_log,
    run_launchctl,
    run_log,
    run_times,
    uninstall,
    week_clock,
)
from course_triage.sources.ed.anonymise import (
    Anonymiser,
    load_or_create_salt,
    load_people,
    save_people,
)
from course_triage.sources.ed.api import make_ed_api
from course_triage.sources.ed.sync import sync_ed_course
from course_triage.sources.http import AuthError, ForbiddenRequest, HttpError
from course_triage.sources.materials import sync_materials
from course_triage.sources.transcripts import load_sources
from course_triage.sources.transcripts.downloads import (
    Download,
    LectureId,
    lecture_name,
    next_lecture,
    parse_lecture,
    read_inbox,
    save_to_inbox,
    scan_downloads,
)
from course_triage.sources.transcripts.sync import sync_transcripts
from course_triage.status import status
from course_triage.store import connect, transaction
from course_triage.store.cheatsheet import mapped_lecture_languages, sheet_points
from course_triage.store.courses import ensure_course
from course_triage.store.db import (
    StoreError,
    damaged,
    damaged_text,
)
from course_triage.store.failures import record_failure
from course_triage.store.labels import labels_of, replace_labels
from course_triage.store.llm_calls import answerers, run_spend
from course_triage.store.maps import map_of, mapped_lectures, unmapped_transcripts
from course_triage.store.notes import notes_of, unnoted_transcripts
from course_triage.store.runs import finish_left_open, finish_run, start_run
from course_triage.store.sections import (
    add_sections,
    output_language_of,
    sections_of,
    unsegmented_transcripts,
)
from course_triage.store.status import course_id_of, lecture_progress
from course_triage.store.transcripts import segments_of

EXIT_OK, EXIT_FAILED, EXIT_CONFIG, EXIT_LOGIN_EXPIRED = 0, 1, 2, 3
EXIT_OUT_OF_CREDIT = 4  # the LLM account: every further call would fail the same way
# Claude's model for each LLM step when the config names none (ADR 0006, 0025).
DEFAULT_MODELS = {"segment": SEGMENT_MODEL, "map": MAP_MODEL, "notes": NOTES_MODEL}


def sync_ed(
    conn: sqlite3.Connection,
    config: Config,
    env: dict[str, str],
    ed_transport: httpx.BaseTransport | None = None,
    *,
    full: bool = False,
    allow_many_deletions: bool = False,
) -> None:
    ed_courses = [(c, c.ed) for c in config.courses if c.ed is not None]
    if not ed_courses:
        return
    token = require_secret(env, "ED_API_TOKEN")
    anonymiser = Anonymiser(load_or_create_salt(config.data_dir / "anon.salt"))
    people_path = config.data_dir / "ed_people.json"
    people = load_people(people_path)
    api, client = make_ed_api(
        token, config.ed_api_base, transport=ed_transport, min_interval_s=config.ed_min_interval_s
    )
    failed: list[str] = []  # "Ed CODE: what went wrong", one per course
    with client:
        for course, ed in ed_courses:
            course_id = ensure_course(conn, course.code, course.term, course.title)
            try:
                result = sync_ed_course(
                    conn,
                    api,
                    course_id,
                    ed.course_id,
                    anonymiser,
                    people,
                    full=full,
                    allow_many_deletions=allow_many_deletions,
                )
            except BaseException as exc:
                # Threads saved before a failure are not fetched again: the names learnt from
                # them must be kept, or a later post that only mentions them keeps them. A save
                # that fails here is said, not raised: Ed's error is the one the user must see.
                try:
                    save_people(people_path, people)
                except OSError as save_error:
                    print(f"  could not save {people_path.name}: {save_error}", file=sys.stderr)
                # One course's Ed failing must not hold back the others; a rejected token would
                # fail them all the same way, and anything else is not Ed's doing.
                # A red-line guard tripping (ForbiddenRequest) is not a hiccup either.
                if isinstance(exc, (AuthError, ForbiddenRequest)) or not isinstance(
                    exc, (HttpError, OSError)
                ):
                    raise
                failed.append(f"Ed {course.code}: {exc}")
                continue
            save_people(people_path, people)
            print(
                f"Ed {course.code}: {result.new} new, {result.updated} updated, "
                f"{result.unchanged} unchanged"
                + (f", {result.rescrubbed} re-scrubbed" if result.rescrubbed else "")
                + (
                    f", {result.skipped} skipped (deleted or private on Ed?)"
                    if result.skipped
                    else ""
                )
                + (
                    f", {result.deleted} deleted (gone from Ed; maps made earlier may still "
                    f"mention {'it' if result.deleted == 1 else 'them'})"
                    if result.deleted
                    else ""
                )
            )
            if result.held_back:
                print(
                    f"Ed {course.code}: {result.held_back} threads are gone or hidden on Ed, "
                    "more than a tenth of those stored or all of them; none was deleted, as "
                    "that is more likely your access than the posts. If they really are gone, run: "
                    "course-triage sync --full --allow-many-deletions",
                    file=sys.stderr,
                )
            if result.empty_list:
                print(
                    f"Ed {course.code}: the thread list came back empty; "
                    "no stored thread was deleted",
                    file=sys.stderr,
                )
    if failed:
        raise HttpError("; ".join(failed))


def sync_transcript_sources(conn: sqlite3.Connection, config: Config) -> None:
    for source in load_sources(config):
        for course in config.courses:
            course_id = ensure_course(conn, course.code, course.term, course.title)
            result = sync_transcripts(conn, source, course_id, course)
            if result.new or result.existing or result.skipped:
                print(
                    f"Transcripts {course.code} ({source.name}): "
                    f"{result.new} new, {result.existing} already imported"
                )
            for message in result.skipped:
                print(f"  skipped {message}", file=sys.stderr)


def sync_course_materials(conn: sqlite3.Connection, config: Config) -> None:
    for course in config.courses:
        course_id = ensure_course(conn, course.code, course.term, course.title)
        result = sync_materials(conn, course_id, config.inbox_dir / course.code)
        if result.new or result.existing or result.skipped:
            print(f"Materials {course.code}: {result.new} new, {result.existing} already imported")
        for message in result.skipped:
            print(f"  skipped {message}", file=sys.stderr)


def make_data_dir(config: Config) -> None:
    """Create data_dir if needed; ``main`` reports a StoreError."""
    try:
        config.data_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise StoreError(
            f"Cannot create data_dir {config.data_dir} ({exc.strerror}): set data_dir in the"
            " config to a folder you can write to, or move away the file in its place"
        ) from exc


def open_store(config: Config) -> sqlite3.Connection:
    """Create data_dir if needed and open the database in it; ``main`` reports a StoreError."""
    make_data_dir(config)
    return connect(config.db_path)


def report_inbox(config: Config) -> None:
    """Say what the sync would otherwise pass over in silence: a typo in a folder's name would
    leave its lectures there, unread, with nothing to show for it."""
    inbox = config.inbox_dir
    if not inbox.is_dir():
        print(f"  no inbox at {inbox}: exported lectures go in <COURSE>/ there", file=sys.stderr)
        return
    for name in unknown_inbox_folders(config):
        print(
            f"  skipped {name}/: no course with this code in the config:"
            " rename the folder to a course code, or add the course to [[courses]]",
            file=sys.stderr,
        )


def sync_sources(
    conn: sqlite3.Connection,
    config: Config,
    env: dict[str, str],
    ed_transport: httpx.BaseTransport | None = None,
    *,
    full: bool = False,
    allow_many_deletions: bool = False,
) -> None:
    def sync_inbox() -> None:
        sync_transcript_sources(conn, config)
        sync_course_materials(conn, config)
        report_inbox(config)

    try:
        sync_ed(
            conn, config, env, ed_transport, full=full, allow_many_deletions=allow_many_deletions
        )
    except Exception:  # Ed being down must not hold back the lectures already in the inbox
        try:
            sync_inbox()
        except Exception as exc:  # said, not raised: Ed's error decides what the user is told
            print(f"Inbox sync failed too: {exc}", file=sys.stderr)
        raise
    sync_inbox()


def run_sync(
    config: Config,
    env: dict[str, str],
    *,
    ed_transport: httpx.BaseTransport | None = None,
    full: bool = False,
    allow_many_deletions: bool = False,
) -> int:
    """Run one sync and record its outcome in the run table."""
    conn = open_store(config)
    run_id = start_run(conn, "sync")
    status, error, code = RunStatus.SUCCEEDED, None, EXIT_OK
    try:
        sync_sources(
            conn, config, env, ed_transport, full=full, allow_many_deletions=allow_many_deletions
        )
    except AuthError as exc:
        status, error, code = RunStatus.LOGIN_EXPIRED, str(exc), EXIT_LOGIN_EXPIRED
        print(f"Credentials expired: {exc}. Update ED_API_TOKEN in .env.", file=sys.stderr)
    except ConfigError as exc:
        status, error, code = RunStatus.FAILED, str(exc), EXIT_CONFIG
        print(f"Configuration error: {exc}", file=sys.stderr)
    except (HttpError, OSError, ValueError) as exc:
        status, error, code = RunStatus.FAILED, f"{type(exc).__name__}: {exc}", EXIT_FAILED
        print(f"Sync failed: {exc}", file=sys.stderr)
    except BaseException:
        # Unexpected: record it, then let it propagate with its traceback.
        finish_run(conn, run_id, RunStatus.FAILED, "unexpected error")
        conn.close()
        raise
    finish_run(conn, run_id, status, error)
    conn.close()
    return code


# One LLM step for one lecture; returns the line to print. Counts only: titles, summaries and
# key points are course content.
LectureStep = Callable[
    [sqlite3.Connection, int, Cleaner, LlmClient, str, Effort | None, int, int, int], str
]
Pending = Callable[[sqlite3.Connection, int], list[tuple[int, int, int]]]


def segment_one(
    conn: sqlite3.Connection,
    course_id: int,
    cleaner: Cleaner,
    llm: LlmClient,
    model: str,
    effort: Effort | None,
    transcript_id: int,
    week: int,
    seq: int,
    *,
    language: str,
) -> str:
    sections = segment_transcript(conn, llm, cleaner, transcript_id, model, effort, language)
    kinds = Counter(s.kind for s in sections)
    flagged = possible_graded(sections, segments_of(conn, transcript_id))
    return (
        f"{len(sections)} sections ("
        + ", ".join(f"{kinds[k]} {k}" for k in SECTION_KINDS)
        + ")"
        + "".join(
            f"; ⚠️ §{n} names assessed work but is not graded: check its map and notes"
            for n in flagged
        )
    )


def map_one(
    conn: sqlite3.Connection,
    course_id: int,
    cleaner: Cleaner,
    llm: LlmClient,
    model: str,
    effort: Effort | None,
    transcript_id: int,
    week: int,
    seq: int,
) -> str:
    rows, key_points = map_transcript(
        conn, llm, cleaner, course_id, transcript_id, week, seq, model, effort
    )
    levels = Counter(r.level for r in rows)
    flagged = sum(bool(r.problems) for r in rows) + sum(bool(k.problems) for k in key_points)
    return (
        f"{len(rows)} rows (" + ", ".join(f"{levels[lv]} {lv}" for lv in LEVELS) + "), "
        f"{len(key_points)} key points, {flagged} with unverified references"
    )


def notes_one(
    conn: sqlite3.Connection,
    course_id: int,
    cleaner: Cleaner,
    llm: LlmClient,
    model: str,
    effort: Effort | None,
    transcript_id: int,
    week: int,
    seq: int,
) -> str:
    inp, rows, logistics, points, repeats = notes_transcript(
        conn, llm, cleaner, course_id, transcript_id, week, seq, model, effort
    )
    topics = len({p.topic for p in points})
    flagged = sum(bool(p.problems) for p in points) + sum(bool(n.problems) for n in logistics)
    content, red = coverage_gaps(inp.sections, rows, points, logistics)
    # A red content § with no point is among the content ones; any other red § is said
    # apart, so this line counts what the layer-1 check does (red § in the notes).
    red_content = [n for n in red if n in content]
    red_other = [n for n in red if n not in content]
    gaps = (
        "every content § covered"
        if not content
        else "no point for content "
        + ", ".join(f"§{n}" for n in content)
        + (" (red: " + ", ".join(f"§{n}" for n in red_content) + ")" if red_content else "")
    )
    if red_other:
        gaps += ", no notes for red " + ", ".join(f"§{n}" for n in red_other)
    # The point is fine, the reply was not: that is for the user, not a ⚠️ in the notes.
    noun = "knowledge point" if repeats == 1 else "knowledge points"
    repeated = f", {repeats} {noun} given more than once, shown once" if repeats else ""
    return (
        f"{len(points)} points in {topics} topics, {len(logistics)} logistics, {gaps}, "
        f"{flagged} with unverified references{repeated}"
    )


def failure_text(exc: Exception) -> str:
    """What ``status`` shows for a lecture that failed (ADR 0029 decision 2): only the
    program's own words. An unexpected error's message can quote anything, course content
    too, so only its type is kept; an LLM error keeps what it says may be kept."""
    if isinstance(exc, LlmError):
        return exc.kept or str(exc) or type(exc).__name__
    return f"unexpected error ({type(exc).__name__})"


def run_lectures(
    conn: sqlite3.Connection,
    config: Config,
    rules: Sequence[Rule],
    llm: LlmClient,
    model: str,
    effort: Effort | None,
    pending: Pending,
    step: LectureStep,
    *,
    command: str,
    run_id: int,
) -> list[str]:
    """Run ``step`` on every lecture ``pending`` lists; return the lectures that failed.

    One lecture failing (an invalid response, a missing cassette, or an unexpected error such
    as a bug) does not stop the others; why it failed is kept for ``status``, one transaction
    per lecture, unless its result was stored before the error. Running out of budget or of
    credit, or a rejected API key, does stop them: the next lecture would fail the same way.
    So does an error of the database or the disk, writing that reason too: a reply paid for
    but not recorded is not counted against the budget, and the next lecture would pay again.
    """
    failures = []
    for course in config.courses:
        course_id = ensure_course(conn, course.code, course.term, course.title)
        cleaner = Cleaner(rules, course.code)
        for transcript_id, week, seq in pending(conn, course_id):
            label = f"{course.code} w{week}l{seq}"
            try:
                summary = step(
                    conn, course_id, cleaner, llm, model, effort, transcript_id, week, seq
                )
            except (BudgetExceeded, LlmAuthError, LlmOutOfCredit):
                raise
            except (sqlite3.Error, StoreError, OSError):
                raise
            except Exception as exc:  # each lecture is its own transaction: nothing half-written
                failures.append(label)
                if isinstance(exc, LlmError):
                    print(f"{label}: {exc}", file=sys.stderr)
                else:
                    print(
                        f"{label}: unexpected error ({type(exc).__name__}: {exc})", file=sys.stderr
                    )
                # An error after the step's own write (its summary) leaves the result stored and
                # the lecture is not tried again: a failure kept for it would never go.
                if any(t == transcript_id for t, _, _ in pending(conn, course_id)):
                    with transaction(conn):
                        record_failure(conn, transcript_id, command, run_id, failure_text(exc))
                continue
            print(f"{label}: {summary}")
    return failures


def compatible_endpoint(llm: LlmSettings) -> Endpoint | None:
    """Where an OpenAI-compatible provider is called, or None for Claude."""
    if llm.provider == ANTHROPIC:
        return None
    assert llm.base_url is not None and llm.structured is not None  # parse_llm fills them
    return Endpoint(llm.provider, llm.base_url, llm.key_env, llm.structured, llm.prices)


def run_llm_command(
    config: Config,
    env: dict[str, str],
    *,
    command: str,
    pending: Pending,
    step: LectureStep,
    mode: Mode,
    model: str | None = None,
    effort: Effort | None = None,
    provider: str | None = None,
    anthropic_client: anthropic.Anthropic | None = None,
    openai_client: openai.OpenAI | None = None,
) -> int:
    """An LLM step over every lecture that needs it, recorded as one run.

    ``command`` is the step (segment, map or notes). Its model is ``model`` if given, else the
    one the config names for the step, else Claude's default (ADR 0025).
    """
    if provider == SUBSCRIPTION:
        return run_subscription_replay(
            config, command=command, pending=pending, step=step, mode=mode
        )
    try:
        llm_settings = with_provider(config.llm, provider)
        model = model or llm_settings.models.get(command)
        if model is None:
            if llm_settings.provider != ANTHROPIC:
                raise ConfigError(
                    f"provider {llm_settings.provider!r} has no tested default model: "
                    f"set [llm] models.{command} in the config, or pass --model"
                )
            model = DEFAULT_MODELS[command]
        endpoint = compatible_endpoint(llm_settings)
        if endpoint is None:
            model_info(model)
        else:
            prices_for(endpoint.provider, model, endpoint.prices)
            if effort == "max":  # else every lecture fails on it, after the run started
                raise ConfigError(
                    f"effort 'max' is only for Anthropic models; {endpoint.provider} takes"
                    " low, medium, high or xhigh"
                )
        rules = load_rules(config.asr_rules_path)
    except (ConfigError, ValueError) as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    if endpoint is not None and not is_evaluated(endpoint.provider, model):
        print(
            f"Experimental: {model} on {endpoint.provider} has not passed the DEMO evaluation "
            "(ADR 0025); check its output before relying on it",
            file=sys.stderr,
        )
    conn = open_store(config)
    run_id = start_run(conn, command)
    llm = LlmClient(
        conn,
        mode=mode,
        cassette_dir=config.cassette_dir,
        api_key=env.get(llm_settings.key_env or "") or None,
        run_id=run_id,
        endpoint=endpoint,
        anthropic_client=anthropic_client,
        openai_client=openai_client,
        monthly_budget_usd=config.monthly_budget_usd,
    )
    status, error, code = RunStatus.SUCCEEDED, None, EXIT_OK
    try:
        failures = run_lectures(
            conn, config, rules, llm, model, effort, pending, step, command=command, run_id=run_id
        )
        if failures:
            status, error, code = RunStatus.FAILED, "failed: " + ", ".join(failures), EXIT_FAILED
    except BudgetExceeded as exc:
        status, error, code = RunStatus.FAILED, str(exc), EXIT_FAILED
        print(f"Stopped: {exc}", file=sys.stderr)
    except LlmOutOfCredit as exc:
        status, error, code = RunStatus.FAILED, str(exc), EXIT_OUT_OF_CREDIT
        print(f"Stopped: {exc}", file=sys.stderr)
    except LlmAuthError as exc:
        status, error, code = RunStatus.LOGIN_EXPIRED, str(exc), EXIT_LOGIN_EXPIRED
        print(f"Credentials rejected: {exc}", file=sys.stderr)
    except BaseException:
        finish_run(conn, run_id, RunStatus.FAILED, "unexpected error")
        conn.close()
        raise
    calls, spent = run_spend(conn, run_id)
    if calls:
        print(f"LLM: {calls} live calls, ${spent:.4f}")
    finish_run(conn, run_id, status, error)
    conn.close()
    return code


def run_segment(
    config: Config,
    env: dict[str, str],
    *,
    mode: Mode,
    model: str | None = None,
    effort: Effort | None = SEGMENT_EFFORT,
    provider: str | None = None,
    anthropic_client: anthropic.Anthropic | None = None,
    openai_client: openai.OpenAI | None = None,
) -> int:
    """Split new transcripts into § sections."""
    return run_llm_command(
        config,
        env,
        command="segment",
        pending=unsegmented_transcripts,
        # The only step that reads the setting; map and notes follow what it stored (ADR 0023).
        step=partial(segment_one, language=config.language),
        mode=mode,
        model=model,
        effort=effort,
        provider=provider,
        anthropic_client=anthropic_client,
        openai_client=openai_client,
    )


def run_map(
    config: Config,
    env: dict[str, str],
    *,
    mode: Mode,
    model: str | None = None,
    effort: Effort | None = MAP_EFFORT,
    provider: str | None = None,
    anthropic_client: anthropic.Anthropic | None = None,
    openai_client: openai.OpenAI | None = None,
) -> int:
    """Map every segmented lecture that has no map yet."""
    return run_llm_command(
        config,
        env,
        command="map",
        pending=unmapped_transcripts,
        step=map_one,
        mode=mode,
        model=model,
        effort=effort,
        provider=provider,
        anthropic_client=anthropic_client,
        openai_client=openai_client,
    )


def run_notes(
    config: Config,
    env: dict[str, str],
    *,
    mode: Mode,
    model: str | None = None,
    effort: Effort | None = NOTES_EFFORT,
    provider: str | None = None,
    anthropic_client: anthropic.Anthropic | None = None,
    openai_client: openai.OpenAI | None = None,
) -> int:
    """Write notes for every mapped lecture that has none yet."""
    return run_llm_command(
        config,
        env,
        command="notes",
        pending=unnoted_transcripts,
        step=notes_one,
        mode=mode,
        model=model,
        effort=effort,
        provider=provider,
        anthropic_client=anthropic_client,
        openai_client=openai_client,
    )


# ---------------------------------------------------------------------- subscription mode
# The user's own AI answers the requests; this program never calls one (llm/subscription.py).
SUBSCRIPTION_MODEL = "subscription"  # what a request names as its model: whoever answers picks
NEXT_STEP = {"segment": "map", "map": "notes"}


class GradedUnconfirmed(LlmError):
    """A segment answer left a § that names assessed work as not graded, without confirming."""


def segment_one_checked(
    conn: sqlite3.Connection,
    course_id: int,
    cleaner: Cleaner,
    llm: LlmClient,
    model: str,
    effort: Effort | None,
    transcript_id: int,
    week: int,
    seq: int,
    *,
    language: str,
) -> str:
    """``segment_one`` for an answer from the user's AI, where the API path's warning about
    possible graded work becomes a rejection: nothing is stored until every flagged § is either
    marked graded or listed in ``confirmed_not_graded`` (design §9; the API path only warns)."""
    assert isinstance(llm, SubscriptionClient)
    captions = segments_of(conn, transcript_id)
    sections = segment(llm, to_lines(cleaner.clean(captions)), model, effort, language)
    flagged = possible_graded(sections, captions)
    unconfirmed = [n for n in flagged if n not in llm.confirmed]
    if unconfirmed:
        listed = ", ".join(f"§{n}" for n in unconfirmed)
        raise GradedUnconfirmed(
            f"{listed} name assessed work (an assignment, quiz or exam) but are not graded. "
            f"Read those sections' lines again: if one is about graded work, set its kind to "
            f'"graded"; if it is not, add its number to "{CONFIRMED}" in answer.json '
            f"(1 = the first section). Then run ingest again"
        )
    with transaction(conn):
        add_sections(conn, transcript_id, sections, language)
    kinds = Counter(s.kind for s in sections)
    confirmed = [n for n in flagged if n in llm.confirmed]
    return (
        f"{len(sections)} sections ("
        + ", ".join(f"{kinds[k]} {k}" for k in SECTION_KINDS)
        + ")"
        + "".join(f"; §{n} confirmed not graded" for n in confirmed)
    )


def subscription_step(
    config: Config, step: str
) -> tuple[Pending, LectureStep, tuple[tuple[str, Pending], ...]]:
    """A step's pending lectures, its work on one lecture, and the earlier steps it needs."""
    if step == "segment":
        return unsegmented_transcripts, partial(segment_one_checked, language=config.language), ()
    if step == "map":
        return unmapped_transcripts, map_one, (("segment", unsegmented_transcripts),)
    return (
        unnoted_transcripts,
        notes_one,
        (("segment", unsegmented_transcripts), ("map", unmapped_transcripts)),
    )


@dataclass
class SubscriptionPass:
    done: list[str]  # "<lecture>: <summary>"
    waiting: list[str]  # lectures with no answer yet
    failed: list[str]  # "<folder or lecture>: <why>"


def subscription_lectures(
    conn: sqlite3.Connection,
    config: Config,
    rules: Sequence[Rule],
    client: SubscriptionClient,
    pending: Pending,
    step: LectureStep,
) -> SubscriptionPass:
    """``step`` on every pending lecture. An answer's cassette is written only once the step's
    own checks passed too; a rejected one leaves nothing behind."""
    found = SubscriptionPass([], [], [])
    for course in config.courses:
        course_id = ensure_course(conn, course.code, course.term, course.title)
        cleaner = Cleaner(rules, course.code)
        for transcript_id, week, seq in pending(conn, course_id):
            label = f"{course.code} w{week}l{seq}"
            client.lecture = f"{course.code}-w{week}l{seq}"
            client.answering = None
            try:
                summary = step(
                    conn,
                    course_id,
                    cleaner,
                    client,
                    SUBSCRIPTION_MODEL,
                    None,
                    transcript_id,
                    week,
                    seq,
                )
            except CassetteMissing:  # also RequestExported: written out for the AI
                client.drop_accepted()
                found.waiting.append(label)
                continue
            except LlmError as exc:
                client.drop_accepted()
                where = client.answering.name if client.answering is not None else label
                # The step's own message ends with advice for the API path; drop it.
                why = str(exc).split(". The response is in the cassette")[0]
                found.failed.append(f"{where}: {why}")
                continue
            except Exception as exc:  # as run_lectures: one lecture's problem, the rest go on
                client.drop_accepted()
                found.failed.append(f"{label}: unexpected error ({type(exc).__name__}: {exc})")
                continue
            client.save_accepted()
            found.done.append(f"{label}: {summary}")
    return found


def waiting_on(conn: sqlite3.Connection, config: Config, pending: Pending) -> int:
    return sum(
        len(pending(conn, ensure_course(conn, c.code, c.term, c.title))) for c in config.courses
    )


def subscription_instructions(step: str, folders: Sequence[Path], ingest: str) -> str:
    """INSTRUCTIONS.md for the user's AI: what to read, what to write, how to hand it back."""
    listed = "\n".join(f"- `{folder.name}/`" for folder in folders)
    return f"""# Answer the `{step}` requests

course-triage needs {len(folders)} answer(s) for the `{step}` step. You, the user's AI, write
them. The program never calls an AI itself.

## What to do for each folder

{listed}

1. Read `system.md` (your instructions for this request), then `prompt-01.md`,
   `prompt-02.md`... in order (each part ends with `[end of part i of n]`), then `schema.json`.
2. Write `answer.json` in that same folder: one JSON object that matches `schema.json`.
   JSON only: no markdown code fence, no comments, no text before or after it. Its `lecture`
   is copied from the first line of the `prompt-01.md` you answered. Finish one folder before
   reading the next: an answer naming another folder's lecture is rejected.
3. Do not change `request.json`, `system.md`, the prompt files or `schema.json`.

## Hand it back

When every folder has its `answer.json`, run:

    {ingest}

with `--agent` set to the program you are (claude-code, codex, antigravity, or manual if the
user pastes answers) and `--model` to the model that wrote them.

`ingest` checks every answer. If it rejects one, it prints the folder, the field and why: fix
that `answer.json` and run the same command again. Accepted answers are kept. If the same answer
is rejected three times, stop and tell the user what the message says.

## Rules

- Use only the files in these folders. Do not read the program's other files, its recorded
  responses or any answer keys.
- Graded work (a marked assignment or quiz) is written up only as the lecturer said it, never
  solved: follow `system.md`.
"""


def run_prepare(config: Config, step: str, where: str) -> int:
    """Write every request of ``step`` that has no answer yet, for the user's AI to answer.

    Lectures already answered are replayed from their cassettes first, so a later step sees
    their results. ``where`` repeats how the config was given (``--demo DIR`` or ``--config``).
    """
    try:
        rules = load_rules(config.asr_rules_path)
    except (ConfigError, ValueError) as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    pending, one, earlier = subscription_step(config, step)
    step_dir = config.data_dir / SUBSCRIPTION / step
    conn = open_store(config)
    run_id = start_run(conn, f"prepare {step}")
    client = SubscriptionClient(
        conn, cassette_dir=config.cassette_dir, run_id=run_id, export_dir=step_dir
    )
    try:
        found = subscription_lectures(conn, config, rules, client, pending, one)
        blocked = [(name, n) for name, waits in earlier if (n := waiting_on(conn, config, waits))]
    except BaseException:
        finish_run(conn, run_id, RunStatus.FAILED, "unexpected error")
        conn.close()
        raise
    folders = [e.folder for e in client.exported]
    discarded = remove_stale(step_dir, keep=set(folders), cassette_dir=config.cassette_dir)
    instructions = step_dir / INSTRUCTIONS
    for line in found.done:
        print(line)
    for folder in discarded:
        print(
            f"{step}/{folder.name}: removed with an answer.json that was never ingested: "
            f"its request changed since, so that answer no longer fits",
            file=sys.stderr,
        )
    for line in found.failed:
        print(f"{step}/{line}", file=sys.stderr)
    for name, n in blocked:
        print(
            f"{n} lecture(s) still need {name}: run `course-triage prepare {name} {where}`, "
            f"answer, and `ingest {name}` first",
            file=sys.stderr,
        )
    if folders:
        ingest = f"course-triage ingest {step} {where} --agent AGENT --model MODEL"
        write_text(instructions, subscription_instructions(step, folders, ingest))
        print(
            f"{len(folders)} request(s) written to {step_dir}/. "
            f"Answer them as {instructions} says, then run:\n  {ingest}"
        )
    else:
        instructions.unlink(missing_ok=True)
        if not found.failed and not blocked:
            print(f"Nothing to prepare: every lecture has its {step} already.")
    code = EXIT_FAILED if found.failed or (blocked and not folders) else EXIT_OK
    status = RunStatus.SUCCEEDED if code == EXIT_OK else RunStatus.FAILED
    finish_run(conn, run_id, status, None if code == EXIT_OK else "nothing prepared")
    conn.close()
    return code


def run_ingest(config: Config, step: str, answerer: Answerer, where: str) -> int:
    """Check the AI's answers to ``step`` and keep the good ones as subscription cassettes.

    An answer must parse, fit the schema and pass the step's own checks, exactly as a live
    response must. A rejected answer is reported with its folder and field and nothing of it
    is saved. Exit 1 while any answer is rejected or missing.
    """
    try:
        rules = load_rules(config.asr_rules_path)
    except (ConfigError, ValueError) as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    step_dir = config.data_dir / SUBSCRIPTION / step
    answers = read_answers(step_dir)
    if not (answers.answers or answers.problems or answers.unanswered):
        print(
            f"Nothing to ingest in {step_dir}: run `course-triage prepare {step} {where}` first",
            file=sys.stderr,
        )
        return EXIT_FAILED
    pending, one, _ = subscription_step(config, step)
    conn = open_store(config)
    run_id = start_run(conn, f"ingest {step}")
    client = SubscriptionClient(
        conn,
        cassette_dir=config.cassette_dir,
        run_id=run_id,
        answers=answers.answers,
        answerer=answerer,
    )
    try:
        found = subscription_lectures(conn, config, rules, client, pending, one)
    except BaseException:
        finish_run(conn, run_id, RunStatus.FAILED, "unexpected error")
        conn.close()
        raise
    rejected = [f"{step}/{line}" for line in found.failed]
    rejected += [f"{step}/{folder.name}: {why}" for folder, why in answers.problems.items()]
    for request_hash, answer in answers.answers.items():
        if request_hash not in client.used and not client.cassette_path(request_hash).is_file():
            rejected.append(
                f"{step}/{answer.folder.name}: no pending request has this hash (its lecture "
                f"already has a {step}, or the request changed): run "
                f"`course-triage prepare {step} {where}` again and answer the folders it writes"
            )
    for line in found.done:
        print(line)
    for line in rejected:
        print(line, file=sys.stderr)
    accepted = len(found.done)
    print(
        f"{accepted} answer(s) accepted as {answerer.served_model}, "
        f"saved in {config.cassette_dir / SUBSCRIPTION}/"
    )
    ingest = (
        f"course-triage ingest {step} {where} --agent {answerer.agent} --model {answerer.model}"
    )
    if rejected:
        print(
            f"Fix the answer.json files named above, then run again:\n  {ingest}", file=sys.stderr
        )
    elif found.waiting:
        print(
            f"{len(found.waiting)} lecture(s) have no answer yet: "
            + ", ".join(found.waiting)
            + f". Write their answer.json (run `course-triage prepare {step} {where}` if a folder "
            f"is missing), then run again:\n  {ingest}",
            file=sys.stderr,
        )
    elif step in NEXT_STEP:
        print(f"Next: course-triage prepare {NEXT_STEP[step]} {where}")
    code = EXIT_FAILED if rejected or found.waiting else EXIT_OK
    status = RunStatus.SUCCEEDED if code == EXIT_OK else RunStatus.FAILED
    finish_run(conn, run_id, status, None if code == EXIT_OK else f"{len(rejected)} rejected")
    conn.close()
    return code


def run_subscription_replay(
    config: Config, *, command: str, pending: Pending, step: LectureStep, mode: Mode
) -> int:
    """``--provider subscription``: replay the answers ``ingest`` saved. Never calls anything,
    so there is nothing to record and nothing to spend."""
    if mode == "record":
        print(
            "Configuration error: subscription answers are only replayed; "
            "write new ones with `prepare` and `ingest`",
            file=sys.stderr,
        )
        return EXIT_CONFIG
    try:
        rules = load_rules(config.asr_rules_path)
    except (ConfigError, ValueError) as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    conn = open_store(config)
    run_id = start_run(conn, command)
    client = SubscriptionClient(conn, cassette_dir=config.cassette_dir, run_id=run_id)
    try:
        failures = run_lectures(
            conn,
            config,
            rules,
            client,
            SUBSCRIPTION_MODEL,
            None,
            pending,
            step,
            command=command,
            run_id=run_id,
        )
    except BaseException:
        finish_run(conn, run_id, RunStatus.FAILED, "unexpected error")
        conn.close()
        raise
    status, error, code = RunStatus.SUCCEEDED, None, EXIT_OK
    if failures:
        status, error, code = RunStatus.FAILED, "failed: " + ", ".join(failures), EXIT_FAILED
    finish_run(conn, run_id, status, error)
    conn.close()
    return code


def demo_workdir(work: Path, language: str) -> Path:
    """A kept working folder for DEMO1000 in subscription mode; return its config file.

    Written once: a config naming DEMO1000 (as the demo runs it), and its inbox. The answer keys
    stay in the package, so the user's AI working here never sees them.
    """
    config_path = work / "config.toml"
    if config_path.is_file():
        return config_path
    course = load_demo_course()
    clock = [
        (DAYS[t.day], f"{t.start // 60:02}:{t.start % 60:02}", f"{t.end // 60:02}:{t.end % 60:02}")
        for t in DEMO_TIMETABLE
    ]
    timetable = "".join(
        f'\n  [[courses.timetable]]\n  day = "{day}"\n  start = "{start}"\n  end = "{end}"\n'
        for day, start, end in clock
    )
    text = (
        "# DEMO1000 in subscription mode (course-triage prepare/ingest --demo).\n"
        'data_dir = "."\n'
        f"language = {json.dumps(language)}\n"
        'links = "github"\n\n'
        "[[courses]]\n"
        f"code = {json.dumps(course.code)}\n"
        f"term = {json.dumps(course.term)}\n"
        f"title = {json.dumps(course.title)}\n"
        f"{timetable}"
    )
    write_demo_inbox(work / "inbox" / course.code, course)
    write_text(config_path, text)
    return config_path


def collect_marks(
    conn: sqlite3.Connection,
    path: Path,
    transcript_id: int,
    rows: Sequence[MapRow],
    sections: Sequence[Section],
) -> list[str]:
    """Store the reader's marks on a rendered map as labels (M4); return what was unreadable,
    and the marked rows the reader removed.

    The file is the source of truth for its lecture: a row removed takes its marks with it,
    as editing them away would. No file, or one we did not write: the stored labels stay as
    they are.
    """
    if not path.is_file():
        return []
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        # One map saved in another encoding must not stop the render of every later file.
        return ["not UTF-8 text: its marks were not read and the file is kept as it is"]
    digest, body = split_front_matter(text)
    if digest is None:
        return []
    marks = read_marks(body)
    labels, problems = to_labels(marks, rows, sections)
    # Nothing on the map shows a row that is gone, so say what went with it.
    removed = sorted({b.section for b in labels_of(conn, transcript_id)} - marks.keys())
    if removed:
        listed = ", ".join(f"§{n}" for n in removed)
        problems.append(
            f"{listed}: row removed from the map; its marks were removed too"
            if len(removed) == 1
            else f"{listed}: rows removed from the map; their marks were removed too"
        )
    with transaction(conn):
        replace_labels(conn, transcript_id, labels)
    return problems


def read_map_marks(
    conn: sqlite3.Connection,
    folder: Path,
    code: str,
    transcript_id: int,
    key: str,
    rows: Sequence[MapRow],
    sections: Sequence[Section],
) -> str:
    """Store the marks on lecture ``key``'s map (``collect_marks``), say what could not be read,
    and return the map's file name."""
    name = f"{key}-map.md"
    for problem in collect_marks(conn, folder / name, transcript_id, rows, sections):
        print(f"  {code}/{name}: {problem}", file=sys.stderr)
    return name


def render_course(
    conn: sqlite3.Connection, config: Config, code: str, course_id: int
) -> tuple[Counter[str], list[str]]:
    """Write a course's maps, notes and index; return how many files ended up in each state,
    and the files of the course this render left as they were (``left_over``).

    The reader's marks on each map are read first and stored as labels, so a render never
    loses them; a map edited only in its Level column is then rewritten with them. With
    ``config.html``, the HTML pages are made from the same text (``done["html"]`` of them).
    """
    folder = config.output_dir / code
    done: Counter[str] = Counter()
    rendered: set[str] = set()

    def write(
        name: str,
        lecture: Lecture | None,
        kind: str,
        body: str,
        replaceable: Callable[[str], bool] | None = None,
    ) -> None:
        status = write_file(folder / name, lecture, code, kind, body, replaceable)
        rendered.add(name)
        done[status] += 1
        if status in (Written.EDITED, Written.FOREIGN):
            print(f"  {status} {code}/{name}", file=sys.stderr)

    pages: list[tuple[Lecture, str, str | None]] = []
    for transcript_id, week, seq, title in mapped_lectures(conn, course_id):
        language = output_language_of(conn, transcript_id)
        lecture = Lecture(code, week, seq, title, language, config.links)
        sections = sections_of(conn, transcript_id)
        mapped = map_of(conn, transcript_id)
        assert mapped is not None
        rows, key_points = mapped
        map_name = read_map_marks(conn, folder, code, transcript_id, lecture.key, rows, sections)
        labels = labels_of(conn, transcript_id)
        logistics, points = notes_of(conn, transcript_id) or ([], [])
        body = render_map(lecture, sections, rows, key_points, points, labels, logistics)
        write(map_name, lecture, "map", body, partial(only_level_cells_differ, new=body))
        notes = None
        if points or logistics:  # only logistics is notes too (ADR 0030 decision 13)
            notes = render_notes(lecture, sections, corrected(rows, labels), logistics, points)
            write(f"{lecture.key}-notes.md", lecture, "notes", notes)
        pages.append((lecture, body, notes))
    # A lecture keeps the language it was segmented in (ADR 0023): say so when the setting
    # has changed since, so the reader knows why those files look different.
    if other := [p[0].key for p in pages if p[0].language != config.language]:
        print(
            f"  {code}: {len(other)} of {len(pages)} lectures ({', '.join(other)}) are not in"
            f" the configured language {config.language!r}: a lecture keeps the language it"
            " was segmented in"
        )
    index = None
    if entries := knowledge_index(conn, course_id):
        course = next((c for c in config.courses if c.code == code), None)
        number = course.lecture_number if course else None
        index = render_index(code, entries, config.language, config.links, number)
        write("index.md", None, "index", index)
    if config.html:
        for lecture, map_body, notes in pages:
            page = lecture_page(lecture, map_body, notes, index=index is not None)
            write_page(folder / "html" / f"{lecture.key}.html", page)
            rendered.add(f"html/{lecture.key}.html")
        if index is not None:
            notes_by_key = {lecture.key: notes for lecture, _, notes in pages if notes is not None}
            page = index_page(code, index, config.language, notes_by_key)
            write_page(folder / "html" / "index.html", page)
            rendered.add("html/index.html")
        done["html"] = len(pages) + (index is not None)
    return done, left_over(conn, config, folder, course_id, rendered)


def left_over(
    conn: sqlite3.Connection, config: Config, folder: Path, course_id: int, rendered: set[str]
) -> list[str]:
    """The files of the course's lectures (and its index) on disk that this render did not
    write: made from earlier captions, as every step works on a lecture's newest ones. They
    are neither changed nor deleted, only named. A markdown file course-triage did not write
    (a folder note named index.md) is not one of them; html/ holds only its pages."""
    names = []
    for p in lecture_progress(conn, course_id):
        key = lecture_key(p.week, p.seq)
        names += [f"{key}-map.md", f"{key}-notes.md"]
        if config.html:
            names.append(f"html/{key}.html")
    names.append("index.md")
    if config.html:
        names.append("html/index.html")
    return [n for n in names if n not in rendered and ours(folder / n)]


def ours(path: Path) -> bool:
    """Whether ``path`` is a file course-triage wrote: any page in html/, or a markdown file
    with its front matter."""
    if not path.is_file():
        return False
    if path.suffix != ".md":
        return True
    try:
        return split_front_matter(path.read_text(encoding="utf-8"))[0] is not None
    except UnicodeDecodeError:  # saved in another encoding: not a file we wrote
        return False
    except OSError:  # unreadable: only a notice is lost, not the render
        return False


def output_problem(exc: OSError, output_dir: Path) -> str:
    """Why a file under ``output_dir`` could not be written, and what to change."""
    where = Path(exc.filename) if exc.filename else output_dir
    # mkdir meets a file (FileExistsError) or a file is in the path (NotADirectoryError).
    blocked = isinstance(exc, FileExistsError | NotADirectoryError)
    in_the_way = (
        next((p for p in (where, *where.parents) if p.is_file()), None) if blocked else None
    )
    if in_the_way is not None:
        fix = (
            f"{in_the_way} is a file, not a folder: move that file away, or set output_dir"
            " in the config to a folder"
        )
    elif isinstance(exc, PermissionError):
        fix = (
            f"no permission to create or write {where}: set output_dir in the config to a folder"
            " you can write to, or change that folder's permissions"
        )
    else:
        fix = f"{exc.strerror or exc} ({where}); `course-triage doctor` checks output_dir"
    return f"Cannot write to output_dir {output_dir}: {fix}."


def not_in_the_index(conn: sqlite3.Connection, course_id: int) -> str:
    """The lectures the index leaves out, and why: "w1l2 (no notes), w2l1 (no map)". The
    index only lists lectures with notes, and says nothing of the others."""
    return ", ".join(
        f"w{p.week}l{p.seq} ({'no notes' if p.mapped else 'no map'})"
        for p in lecture_progress(conn, course_id)
        if not p.noted
    )


def run_render(config: Config) -> int:
    """Render every mapped lecture to markdown. No LLM calls."""
    conn = open_store(config)
    run_id = start_run(conn, "render")
    try:
        for course in config.courses:
            course_id = ensure_course(conn, course.code, course.term, course.title)
            done, earlier = render_course(conn, config, course.code, course_id)
            if done:
                print(
                    f"Rendered {course.code} to {config.output_dir / course.code}: "
                    + ", ".join(f"{done[s]} {s.value}" for s in Written if done[s])
                    + (f"; {done['html']} HTML pages in html/" if done["html"] else "")
                )
            if left_out := not_in_the_index(conn, course_id):
                print(
                    f"{course.code}: not in the index yet: {left_out}. See `course-triage status`."
                )
            if earlier:
                print(
                    f"{course.code}: these files are from earlier captions and were left as they"
                    f" were: {', '.join(earlier)}."
                )
    except OSError as exc:
        finish_run(conn, run_id, RunStatus.FAILED, f"{type(exc).__name__}: {exc}")
        conn.close()
        print(f"Render failed. {output_problem(exc, config.output_dir)}", file=sys.stderr)
        return EXIT_FAILED
    except BaseException:
        finish_run(conn, run_id, RunStatus.FAILED, "unexpected error")
        conn.close()
        raise
    finish_run(conn, run_id, RunStatus.SUCCEEDED)
    conn.close()
    return EXIT_OK


CHEATSHEET_REMINDER = (
    "First check that this exam allows a cheat sheet, and its rules: how many pages, one or"
    " both sides, handwritten or printed."
)


def week_range(text: str) -> tuple[int, int]:
    """``--weeks``: ``1-5`` or a single week ``3``, as the w<week> of the lecture files."""
    # isdecimal, not isdigit: isdigit accepts "²", which int() rejects with a bare ValueError.
    # An en dash too: a range copied from a course outline is often written "1\u20135".
    first, sep, last = text.replace("\u2013", "-").partition("-")
    first, last = first.strip(), last.strip()  # "1 - 5" too
    if not first.isdecimal() or (sep and not last.isdecimal()):
        raise argparse.ArgumentTypeError(
            f"{text!r} is not a week range: write the first and last week, like 1-5, or one week"
        )
    start, end = int(first), int(last) if sep else int(first)
    if start > end:
        raise argparse.ArgumentTypeError(
            f"{text!r} starts after it ends: write the earlier week first, {end}-{start}"
        )
    return start, end


def page_count(text: str) -> int:
    if not text.isdecimal() or int(text) < 1:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number of pages: use 1 or more")
    return int(text)


def read_marks_in_weeks(
    conn: sqlite3.Connection, config: Config, code: str, course_id: int, weeks: tuple[int, int]
) -> None:
    """Store the reader's marks on the maps of these weeks, as ``render`` does before it
    writes; say what could not be read."""
    first, last = weeks
    folder = config.output_dir / code
    for transcript_id, week, seq, _ in mapped_lectures(conn, course_id):
        if not first <= week <= last:
            continue
        mapped = map_of(conn, transcript_id)
        assert mapped is not None
        sections = sections_of(conn, transcript_id)
        key = lecture_key(week, seq)
        read_map_marks(conn, folder, code, transcript_id, key, mapped[0], sections)


def run_cheatsheet(config: Config, code: str, weeks: tuple[int, int], pages: int) -> int:
    """Write a course's cheat sheet for a range of weeks (ADR 0022). No LLM, run by hand only.

    The marks on these weeks' maps are read first and stored, as ``render`` does: a level
    corrected on a map counts even before the next render (ADR 0022, decision 3).
    """
    print(CHEATSHEET_REMINDER)
    first, last = weeks
    # Codes are unique ignoring case (config), as inbox folders are matched.
    course = next((c for c in config.courses if c.code.casefold() == code.casefold()), None)
    if course is None:
        known = ", ".join(c.code for c in config.courses) or "none"
        print(
            f"Course {code!r} is not in the config (courses: {known}). Use a course code from"
            " [[courses]] in the config.",
            file=sys.stderr,
        )
        return EXIT_CONFIG
    code = course.code
    path = config.db_path
    if not path.is_file():
        print(
            f"No database yet at {path}: there are no maps to make a cheat sheet from."
            " `course-triage run` makes them.",
            file=sys.stderr,
        )
        return EXIT_FAILED
    conn = connect(path)  # a database it cannot use raises StoreError, which main reports
    try:
        course_id = course_id_of(conn, course.code, course.term)
        mapped = [] if course_id is None else mapped_lecture_languages(conn, course_id)
        chosen = [m for m in mapped if first <= m[0] <= last]
        if course_id is None or not chosen:
            have = sorted({m[0] for m in mapped})
            print(
                f"No lecture maps for {code} in weeks {first}-{last}"
                + (f"; weeks with maps: {', '.join(map(str, have))}" if have else "")
                + ". Choose weeks that have maps (`course-triage status` lists them).",
                file=sys.stderr,
            )
            return EXIT_FAILED
        read_marks_in_weeks(conn, config, code, course_id, weeks)
        points = sheet_points(conn, course_id, first, last)
        absent = [
            f"w{p.week}l{p.seq}"
            for p in lecture_progress(conn, course_id)
            if first <= p.week <= last and not p.mapped
        ]
    except sqlite3.Error as exc:
        text = (
            damaged_text(path, exc) if damaged(exc) else f"Cannot read the database {path}: {exc}"
        )
        print(text + ".", file=sys.stderr)
        return EXIT_FAILED
    finally:
        conn.close()
    try:
        sheet = build_sheet(points, pages)
    except SheetOverflow as exc:
        print(
            f"The cheat sheet does not fit: {exc}. No 🔴 point is dropped: choose fewer weeks"
            f" (--weeks) or more pages (--pages {pages + 1}).",
            file=sys.stderr,
        )
        return EXIT_FAILED
    # A lecture keeps the language it was segmented in (ADR 0023); a sheet mixing languages
    # uses the configured one for its fixed text.
    languages = {m[2] for m in chosen}
    language = languages.pop() if len(languages) == 1 else config.language
    out = config.output_dir / code / sheet_name(first, last)
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".tmp")
        tmp.write_text(render_sheet(sheet, code, first, last, language), encoding="utf-8")
        tmp.replace(out)
    except OSError as exc:
        print(
            f"Cannot write the cheat sheet to {out}. {output_problem(exc, config.output_dir)}",
            file=sys.stderr,
        )
        return EXIT_FAILED
    lay = sheet.layout
    print(
        f"Layout: {lay.font_pt:g}pt, {lay.columns} columns, {lay.margin_mm:g}mm margins,"
        f" {pages} page(s); about {sheet.used} of {sheet.room} characters."
    )
    if sheet.no_level:
        placed = {f"{b.lecture} #{e.idx + 1}" for b in sheet.blocks for e in b.entries}
        on = [p for p in sheet.no_level if p in placed]
        off = [p for p in sheet.no_level if p not in placed]
        print(
            "No § to take a level from (counted as 🟡, 🫥 left off):"
            + (f" on the sheet {', '.join(on)}" if on else "")
            + (";" if on and off else "")
            + (f" not on it {', '.join(off)}" if off else "")
        )
    if sheet.left_out:
        print("🟡 left out for room: " + ", ".join(f"{key} {n}" for key, n in sheet.left_out))
    if sheet.graded:  # ADR 0030 decision 10
        print(
            "📌 from graded sections, left off: "
            + ", ".join(f"{key} {n}" for key, n in sheet.graded)
        )
    if absent:  # a lecture missing from the sheet must not look like one with nothing on it
        print(
            f"Not on the sheet (no map yet): {', '.join(absent)}."
            " `course-triage status` shows why.",
            file=sys.stderr,
        )
    print("Levels include the corrections marked on the maps.")
    print(f"Wrote {out}: open it in a browser and print, or save as PDF.")
    return EXIT_OK


# What an unattended run tells the user when it needs them (fixed text only).
_NEEDS_THE_USER = {EXIT_CONFIG: 1, EXIT_LOGIN_EXPIRED: 1, EXIT_OUT_OF_CREDIT: 1}
RUN_NOTICES = {
    EXIT_FAILED: "A run failed; see the log.",
    EXIT_CONFIG: "A run stopped: configuration error; see the log.",
    EXIT_LOGIN_EXPIRED: "A run stopped: a login or API key was rejected; update .env.",
    EXIT_OUT_OF_CREDIT: "A run stopped: the LLM account is out of credit; top up, then run again.",
}
GRADED_NOTICE = "A new lecture may talk about graded work without marking it; see the log."
DATABASE_NOTICE = "A run stopped: the database needs you; see the log."
BUSY = "Another run is in progress; nothing done."
BUSY_NOTICE = "A run was skipped: another run was in progress."
RUN_LOCK = "run.lock"  # in data_dir


def newly_flagged(conn: sqlite3.Connection, transcript_ids: Sequence[int]) -> int:
    """How many § of these lectures, now segmented, name assessed work but are not graded."""
    return sum(
        len(possible_graded(sections, segments_of(conn, tid)))
        for tid in transcript_ids
        if (sections := sections_of(conn, tid))
    )


@contextmanager
def run_lock(config: Config) -> Iterator[bool]:
    """Whether this process now holds ``data_dir/run.lock``, without waiting for it.

    A scheduled run and a manual one at the same time would each pay for the same lecture.
    The lock is flock's: the kernel lets it go when the file is closed or the process ends,
    killed or not, so it is never left behind. The file stays; only the lock on it matters.
    """
    make_data_dir(config)
    path = config.data_dir / RUN_LOCK
    file = None
    held = True
    try:
        file = path.open("a")
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:  # another run holds it
        held = False
    except OSError as exc:  # a folder with no flock (some network ones): as before the lock
        print(f"Could not lock {path} ({exc.strerror}); going on without it.", file=sys.stderr)
    try:
        yield held
    finally:
        if file is not None:
            file.close()


def while_no_other_run(config: Config, step: Callable[[], int]) -> int:
    """``step()`` with the run lock held; while another run holds it, nothing."""
    with run_lock(config) as held:
        if not held:
            print(BUSY, file=sys.stderr)
            return EXIT_FAILED
        return step()


@contextmanager
def stopped_by_sigterm() -> Iterator[None]:
    """launchd stops a scheduled run with SIGTERM (``schedule uninstall``, logging out).

    Python's default is to die on the spot, past every ``except`` and ``finally``: the run
    stays ``running`` in the run table for ever, and ``status`` shows it still going. Here
    SIGTERM is a SystemExit raised where the run happens to be: the step going on records
    itself as failed on the way out, and any run left open after that is finished here.
    """
    stopped: list[int] = []

    def stop(signum: int, frame: FrameType | None) -> None:
        # A second SIGTERM (one to `uv run` as well as to the run, say) is ignored: raised in
        # the middle of the recording, it would leave the run open all the same. SIGKILL,
        # which launchd sends if the run is still there 20 seconds on, still ends it.
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        stopped.append(signum)
        raise SystemExit(128 + signum)

    before = signal.signal(signal.SIGTERM, stop)
    try:
        yield
    except BaseException:
        if not stopped:
            raise
        # Whatever the stop turned into on its way here (recording the step as failed may
        # itself have failed), the runs left open are finished and the exit is the stop's.
        try:
            finish_left_open("unexpected error")
        except (sqlite3.Error, StoreError) as exc:
            print(f"Could not record the stopped run as failed: {exc}", file=sys.stderr)
        raise SystemExit(128 + stopped[0]) from None
    finally:
        signal.signal(signal.SIGTERM, before)


def run_all(
    config: Config,
    env: dict[str, str],
    *,
    llm: bool,
    notify: Callable[[str], None] | None = None,
    anthropic_client: anthropic.Anthropic | None = None,
    sync: bool = True,
) -> int:
    """sync, then segment, map and notes (if ``llm``: they may call the API), then render.

    What the scheduled job runs (ADR 0013). A failed step does not stop the later ones, which
    carry on with what is ready; a configuration error, a rejected credential or an empty
    LLM account does, as it needs the user. Returns the first failure's exit code, unless a
    later one needs the user;
    ``notify`` hears about it, and then about a lecture segmented this run that may talk about
    graded work without marking it.
    ``sync=False`` is for a caller that has just synced (``add``, ADR 0021 revision).
    While another run holds the lock, does nothing and returns ``EXIT_FAILED``.
    """
    with run_lock(config) as held:
        if not held:
            print(BUSY, file=sys.stderr)
            if notify is not None:
                notify(BUSY_NOTICE)
            return EXIT_FAILED
        return run_steps(
            config, env, llm=llm, notify=notify, anthropic_client=anthropic_client, sync=sync
        )


def run_steps(
    config: Config,
    env: dict[str, str],
    *,
    llm: bool,
    notify: Callable[[str], None] | None,
    anthropic_client: anthropic.Anthropic | None,
    sync: bool,
) -> int:
    """``run_all``'s steps, with the lock held."""
    client = anthropic_client
    steps: list[Callable[[], int]] = [lambda: run_sync(config, env)] if sync else []
    if llm:
        steps += [
            lambda: run_segment(config, env, mode="auto", anthropic_client=client),
            lambda: run_map(config, env, mode="auto", anthropic_client=client),
            lambda: run_notes(config, env, mode="auto", anthropic_client=client),
        ]
    steps.append(lambda: run_render(config))
    code = EXIT_OK
    pending: list[int] = []  # lectures this run will segment, once sync has found them
    for i, step in enumerate(steps):
        result = step()
        # The code the user hears: one that needs them (a rejected key, a configuration error,
        # an empty LLM account) outranks a plain failure before it; otherwise the first
        # failure's.
        if _NEEDS_THE_USER.get(result, 0) > _NEEDS_THE_USER.get(code, 0):
            code = result
        code = code or result
        if sync and i == 0 and config.db_path.exists():
            conn = connect(config.db_path)
            ids = [course_id_of(conn, course.code, course.term) for course in config.courses]
            pending = [
                tid
                for course_id in ids
                if course_id is not None
                for tid, _, _ in unsegmented_transcripts(conn, course_id)
            ]
            conn.close()
        if result in (EXIT_CONFIG, EXIT_LOGIN_EXPIRED, EXIT_OUT_OF_CREDIT):
            break
    if notify is not None:
        if code != EXIT_OK:
            notify(RUN_NOTICES[code])
        # Said even after a failure: only this run segmented these lectures, so a later run
        # would never say it, and it is a red-line reminder.
        if pending:
            try:
                with closing(connect(config.db_path)) as conn:
                    flagged = newly_flagged(conn, pending)
            except (sqlite3.Error, StoreError) as exc:  # the step may have failed on it too
                print(f"Could not check the new lectures for graded work: {exc}", file=sys.stderr)
                flagged = 0
            if flagged:
                notify(GRADED_NOTICE)
    return code


SPEND_QUESTION = (
    "Scheduled runs with the LLM steps send each new lecture's transcript and course materials "
    "to {destination}, to be split, mapped and written up. Cost: {estimate}; it stops once "
    "the local budget of ${budget:.2f} a month is reached. Without the LLM steps, scheduled "
    "runs only sync and render, and you run segment, map and notes yourself."
)


def llm_destination(llm: LlmSettings) -> str:
    """Where the LLM steps send each lecture, said before anything is spent (ADR 0025)."""
    if llm.provider == ANTHROPIC:
        return "Anthropic's Claude API (api.anthropic.com), using your key"
    assert llm.base_url is not None  # parse_llm fills it
    address = urlsplit(llm.base_url)
    if address.hostname in LOCAL_HOSTS:
        return f"{llm.provider}, a model on this Mac ({address.netloc})"
    return f"{llm.provider} ({address.netloc}), using your key"


def llm_estimate(llm: LlmSettings) -> str:
    """What a lecture costs, where it was measured: Claude with the default models."""
    if llm.provider == ANTHROPIC and all(
        llm.models.get(step, DEFAULT_MODELS[step]) == DEFAULT_MODELS[step] for step in LLM_STEPS
    ):
        return "about $0.50-0.60 for a two-hour lecture"
    return "not measured for these models"


def question(text: str, ask: str, llm: LlmSettings, budget: float, **fields: object) -> str:
    """A question before spending: says where the lectures go and what it may cost."""
    body = text.format(
        destination=llm_destination(llm),
        estimate=llm_estimate(llm),
        budget=budget,
        **fields,
    )
    return textwrap.fill(body, width=88) + f"\n{ask} [y/N] "


def spend_question(llm: LlmSettings, budget: float = DEFAULT_MONTHLY_BUDGET_USD) -> str:
    return question(SPEND_QUESTION, "Allow scheduled runs to call the API?", llm, budget)


def run_schedule(
    config: Config,
    config_path: Path,
    env_path: Path,
    action: str,
    *,
    llm: bool | None = None,
    ask: Callable[[str], str] | None = None,
    agents_dir: Path = LAUNCH_AGENTS,
    launchctl: Launchctl = run_launchctl,
    platform: str = sys.platform,
) -> int:
    """show / install / uninstall the launchd agent that runs every step after each lecture.

    install asks before letting unattended runs spend money (``llm`` None); the answer
    defaults to no, and without a terminal to ask on, it must be given as ``llm``.
    """
    runs = run_times(config.courses)
    if action == "show":
        print("Runs a week, in this Mac's local time:" if runs else "No [[courses.timetable]].")
        for at, reasons in runs.items():
            print(f"  {week_clock(at)}  " + "; ".join(reasons))
        if runs:  # every run does every course, so a course without times is not left out
            for course in config.courses:
                if not course.timetable:
                    print(
                        f"  {course.code} has no [[courses.timetable]]: its lectures are done in"
                        " the runs above"
                    )
        try:
            current = installed(agents_dir)
        except ScheduleError as exc:
            print(f"Installed, but {exc}: run `schedule install` again.")
            return EXIT_CONFIG
        if current is None:
            print("Not installed.")
        else:
            no_llm = "--no-llm" in current["ProgramArguments"]
            print(
                "Installed: "
                + ("sync and render only." if no_llm else "every step (may call the API).")
            )
            expected = agent(config, config_path, env_path, llm=not no_llm)
            if current["StartCalendarInterval"] != expected["StartCalendarInterval"]:
                print("The timetable changed since: run `schedule install` again.")
            if current["ProgramArguments"] != expected["ProgramArguments"]:
                print(
                    "Installed with another config, .env or Python than this command uses:"
                    " run `schedule install` again to use these."
                )
        return EXIT_OK
    if platform != "darwin":
        print("The schedule uses launchd, which needs macOS.", file=sys.stderr)
        return EXIT_CONFIG
    if action == "uninstall":
        try:
            removed = uninstall(agents_dir, launchctl)
        except ScheduleError as exc:
            print(f"Uninstall incomplete: {exc}", file=sys.stderr)
            return EXIT_FAILED
        print("Uninstalled." if removed else "Nothing was installed.")
        return EXIT_OK
    if not runs:
        print("Configuration error: no [[courses.timetable]] to schedule.", file=sys.stderr)
        return EXIT_CONFIG
    if llm is None:
        if ask is None:
            print("Pass --allow-llm or --no-llm: there is no terminal to ask on.", file=sys.stderr)
            return EXIT_CONFIG
        print(f"Scheduled runs: {len(runs)} a week.")
        try:
            answer = ask(spend_question(config.llm, config.monthly_budget_usd))
        except (EOFError, KeyboardInterrupt):  # no answer: as with no terminal and no flag
            print("\nNothing installed.")
            return EXIT_CONFIG
        llm = answer.strip().lower() in ("y", "yes")
    spec = agent(config, config_path, env_path, llm=llm)
    try:
        path = install(spec, agents_dir, launchctl)
    except (ScheduleError, OSError) as exc:
        print(f"Install failed: {exc}", file=sys.stderr)
        return EXIT_FAILED
    print(
        f"Installed {path}: {len(runs)} runs a week, "
        + ("every step (may call the API)." if llm else "sync and render only.")
    )
    print(f"Log: {spec['StandardOutPath']}. Undo with `course-triage schedule uninstall`.")
    return EXIT_OK


def fits(lecture: LectureId, course: Course) -> bool:
    """A lecture the timetable allows: not in a week off, and within the lectures of a week."""
    week, seq = lecture
    per_week = len(course.timetable)
    return week not in course.weeks_off and (not per_week or seq <= per_week)


def ask_lecture(
    ask: Callable[[str], str], download: Download, proposed: LectureId, taken: set[LectureId]
) -> LectureId | None:
    """Which lecture this download is; None to skip it. A lecture already there is refused."""
    print(f"{download.path.name}")
    when = datetime.fromtimestamp(download.downloaded_at).strftime("%d %b %H:%M")
    named = ""
    if download.named is not None:
        named = f", its name says {lecture_name(download.named)}"
        if download.named in taken:
            named += " (already in the inbox)"
        elif not fits(download.named, download.course):
            named += " (not a lecture in the timetable)"
    print(f'  file dated {when}, {download.minutes} min{named}, opens: "{download.opening}"')
    while True:
        answer = ask(
            f"  Save as {lecture_name(proposed)}? [Enter: yes, w8l1: another lecture, s: skip] "
        )
        answer = answer.strip().lower()
        if answer == "s":
            return None
        lecture = parse_lecture(answer) if answer else proposed
        if lecture is None:
            print("  Type w<week>l<seq>, like w8l1, or s to skip.")
        elif lecture in taken:
            print(f"  {lecture_name(lecture)} is already in the inbox.")
        else:
            return lecture


GENERATE_QUESTION = (
    "{n} lecture{s} need{verb} maps and notes. Generating them sends the transcripts and course "
    "materials to {destination}. Cost: {estimate}; it stops once the local budget of "
    "${budget:.2f} a month is reached."
)


def needs_generating(config: Config) -> int:
    """How many lectures still need sections, a map or notes, across the configured courses."""
    conn = connect(config.db_path)
    pending: set[int] = set()
    for course in config.courses:
        course_id = course_id_of(conn, course.code, course.term)
        if course_id is None:
            continue
        for query in (unsegmented_transcripts, unmapped_transcripts, unnoted_transcripts):
            pending |= {tid for tid, _, _ in query(conn, course_id)}
    conn.close()
    return len(pending)


def offer_to_generate(
    config: Config,
    env: dict[str, str],
    ask: Callable[[str], str],
    anthropic_client: anthropic.Anthropic | None = None,
) -> int:
    """Import what ``add`` saved, then ask before the steps that spend money (ADR 0021 revision).

    The count in the question comes after the sync, so it is the real number of lectures the
    API will be called for. Anything but yes, including the end of input, only renders.
    The sync and the generating each take the run lock, but not the question: it may be left
    open for hours. A run going on leaves the import for later.
    """
    with run_lock(config) as held:
        if not held:
            print(
                "Another run is in progress: run `course-triage sync` once it ends.",
                file=sys.stderr,
            )
            return EXIT_FAILED
        code = run_sync(config, env)
    if code in (EXIT_CONFIG, EXIT_LOGIN_EXPIRED):
        return code
    n = needs_generating(config)
    if n:
        text = question(
            GENERATE_QUESTION,
            "Generate them now?",
            config.llm,
            config.monthly_budget_usd,
            n=n,
            s="s" * (n > 1),
            verb="" if n > 1 else "s",
        )
        try:
            answer = ask(text)
        except (EOFError, KeyboardInterrupt):
            answer = ""
            print()
        if answer.strip().lower() in ("y", "yes"):
            result = while_no_other_run(
                config,
                lambda: run_steps(
                    config,
                    env,
                    llm=True,
                    notify=None,
                    anthropic_client=anthropic_client,
                    sync=False,
                ),
            )
            return code or result
    result = run_render(config)
    if n:
        print('Run "course-triage run" when you want them.')
    return code or result


def run_add(
    config: Config,
    source: Path,
    *,
    ask: Callable[[str], str] | None,
    env: dict[str, str] | None = None,
    anthropic_client: anthropic.Anthropic | None = None,
    course_code: str | None = None,
) -> int:
    """Copy new transcripts from the downloads folder into the inbox, confirming each lecture.

    A wrong lecture number would cost an LLM run and misfile the notes, so without a terminal to
    ask on, nothing is saved. Once something is saved, it offers to generate the maps and notes.
    With ``course_code``, every file in the folder is that course's, whatever its name.
    """
    if ask is None:
        print("Run `add` in a terminal: each lecture needs your confirmation.", file=sys.stderr)
        return EXIT_CONFIG
    only: Course | None = None
    if course_code is not None:
        only = next(
            (c for c in config.courses if c.code.casefold() == course_code.casefold()), None
        )
        if only is None:
            known = ", ".join(c.code for c in config.courses) or "none"
            print(
                f"Course {course_code!r} is not in the config (courses: {known}). Use a course"
                " code from [[courses]] in the config.",
                file=sys.stderr,
            )
            return EXIT_CONFIG
    if not source.is_dir():
        print(
            f"No folder at {source}. Point --from at the folder your browser saves to.",
            file=sys.stderr,
        )
        return EXIT_FAILED
    try:
        scan = scan_downloads(source, config.courses, only)
    except OSError as exc:
        print(
            f"Cannot read {source} ({exc.strerror}). If macOS asked whether your terminal may "
            "open this folder, allow it in System Settings → Privacy & Security → Files and "
            "Folders, then run `add` again.",
            file=sys.stderr,
        )
        return EXIT_FAILED
    for message in scan.skipped:
        print(f"  skipped {message}", file=sys.stderr)
    added, already, stopped = 0, 0, False
    try:
        for course in config.courses:
            folder = config.inbox_dir / course.code
            inbox = read_inbox(folder)
            for download in scan.downloads:
                if download.course != course:
                    continue
                if download.cues in inbox.cues:
                    already += 1
                    continue
                named = download.named
                if named is not None and fits(named, course) and named not in inbox.taken:
                    proposed = named
                else:
                    proposed = next_lecture(inbox.taken, len(course.timetable), course.weeks_off)
                lecture = ask_lecture(ask, download, proposed, inbox.taken)
                if lecture is None:
                    continue
                try:
                    dest = save_to_inbox(download, folder, lecture)
                except OSError as exc:
                    if exc.filename is not None and Path(exc.filename) == download.path:
                        # moved or deleted since the scan: the inbox is fine, go on
                        print(
                            f"  Cannot read {download.path.name}: {exc.strerror}", file=sys.stderr
                        )
                        continue
                    # the inbox: the next one would fail the same way
                    name = f"{course.code}/{lecture_name(lecture)}.{download.file_format}"
                    print(f"Cannot save {name}: {exc.strerror or exc}", file=sys.stderr)
                    print(f"{added} added to the inbox, {already} already there.")
                    return EXIT_FAILED
                inbox.taken.add(lecture)
                inbox.cues[download.cues] = lecture
                added += 1
                print(f"  Saved {course.code}/{dest.name}")
    except (EOFError, KeyboardInterrupt):
        print("\nStopped. What was saved stays saved.")
        stopped = True
    print(f"{added} added to the inbox, {already} already there.")
    if not added:
        return EXIT_OK
    if stopped:  # stop means stop: generating would sync, and may reach Ed
        print("Run `course-triage sync` when ready.")
        return EXIT_OK
    return offer_to_generate(config, env or {}, ask, anthropic_client)


DEMO_TIMETABLE = (LectureTime(0, 10 * 60, 12 * 60), LectureTime(2, 14 * 60, 16 * 60))


@dataclass(frozen=True)
class DemoTrial:
    """The demo on a provider or model other than the shipped recordings (ADR 0025)."""

    llm: LlmSettings
    model: str | None  # every step; None: each step's model from llm, else Claude's default
    cassettes: Path  # the user's: <data_dir>/cassettes
    subscription: bool = False  # replay the answers of the user's own AI (prepare/ingest)

    def models_used(self) -> dict[str, str]:
        return {
            step: self.model or self.llm.models.get(step) or DEFAULT_MODELS[step]
            for step in LLM_STEPS
        }


def run_demo(
    out_dir: Path,
    env: dict[str, str],
    *,
    mode: Mode = "replay",
    language: str = DEFAULT_LANGUAGE,
    work_dir: Path | None = None,
    anthropic_client: anthropic.Anthropic | None = None,
    trial: DemoTrial | None = None,
    openai_client: openai.OpenAI | None = None,
) -> int:
    """Every step on the fake course DEMO1000, from an empty database; the markdown to out_dir,
    with the layer-3 scorecard as out_dir/eval.md.

    Replay (the default) uses the cassettes shipped with the package: offline, free, and the
    output is examples/ (examples/zh/ for Chinese, ADR 0023). The database and inbox live in
    work_dir (default: a temporary folder), so the local monthly budget sees only this run's spend.

    A ``trial`` runs another provider or model (ADR 0025, decision 10). Its cassettes are the
    user's, never the package's, and the scorecard says what ran.
    """
    course = load_demo_course()
    report = out_dir / "eval.md"
    # Before any step: a trial pays for its maps, and would get no scorecard.
    if report.is_file() and WRITTEN_BY.encode() not in report.read_bytes():
        print(
            f"Kept {report}: it was not written by `course-triage demo`. Move it, or give"
            " another folder, to run the demo.",
            file=sys.stderr,
        )
        return EXIT_FAILED
    llm = trial.llm if trial is not None else LlmSettings()
    model = trial.model if trial is not None else None
    with tempfile.TemporaryDirectory(prefix="course-triage-demo-") as tmp:
        config = Config(
            data_dir=work_dir or Path(tmp),
            # Two lectures a week, as in config.example.toml: the index numbers them.
            courses=(Course(course.code, course.term, course.title, timetable=DEMO_TIMETABLE),),
            output=out_dir,
            cassettes=trial.cassettes if trial is not None else demo_cassette_dir(language),
            language=language,  # read by segment only; later steps read it from the database
            links="github",  # examples/ is read on GitHub (ADR 0024)
            llm=llm,
        )
        write_demo_inbox(config.inbox_dir / course.code, course)
        a, o = anthropic_client, openai_client
        p = SUBSCRIPTION if trial is not None and trial.subscription else None
        steps: list[Callable[[], int]] = [
            lambda: run_sync(config, env),
            lambda: run_segment(
                config, env, mode=mode, model=model, provider=p, anthropic_client=a, openai_client=o
            ),
            lambda: run_map(
                config, env, mode=mode, model=model, provider=p, anthropic_client=a, openai_client=o
            ),
            lambda: run_notes(
                config, env, mode=mode, model=model, provider=p, anthropic_client=a, openai_client=o
            ),
            lambda: run_render(config),
        ]
        for step in steps:
            if (code := step()) != EXIT_OK:
                if trial is None and mode == "replay":
                    print(
                        "The demo replays the recordings shipped with course-triage. To run it"
                        " on a model of your own, pass --provider and --model: they need the"
                        " config, and record into your data folder.",
                        file=sys.stderr,
                    )
                return code
        conn = connect(config.db_path)
        card = score_demo(conn, course)
        checked = check_course(conn, course.code, course.term, config.output_dir)
        answered = answerers(conn, SUBSCRIPTION) if p is not None else {}
        conn.close()
    scorecard = render_scorecard(card, checked, language)
    if p is not None:
        who = "; ".join(f"{step} {', '.join(by)}" for step, by in answered.items())
        scorecard = f"> Trial: subscription (answered by the user's AI); {who}.\n\n{scorecard}"
    elif trial is not None:
        models = ", ".join(f"{step} {m}" for step, m in trial.models_used().items())
        scorecard = f"> Trial: {llm.provider}; {models}.\n\n{scorecard}"
    report.write_text(scorecard, encoding="utf-8")
    failures = [f"{c.key}: {f}" for c in checked for f in c.failures]
    for failure in failures:
        print(f"Check failed: {failure}", file=sys.stderr)
    h = card.hits
    print(
        f"Layer 1: {len(failures)} invariants broken. "
        f"Layer 2: missed {h.missed}/{h.examined}, severe {h.severe}. "
        f"Layer 3: {summary_line(card)} ({report})"
    )
    return EXIT_FAILED if failures else EXIT_OK


def run_eval(config: Config) -> int:
    """Layers 1 and 2 on every configured course (ADR 0005). Local data only; no LLM.

    Renders first, which reads the latest marks from the maps (ADR 0018).
    """
    if (code := run_render(config)) != EXIT_OK:
        return code
    conn = connect(config.db_path)
    broken = 0
    for course in config.courses:
        lectures = course_labels(conn, course.code, course.term)
        if not lectures:
            print(f"\n{course.code}: nothing mapped yet.")
            continue
        checked = check_course(conn, course.code, course.term, config.output_dir)
        failures = [f"{c.key}: {f}" for c in checked for f in c.failures]
        broken += len(failures)
        # check_course and course_labels both go through mapped_lectures, in the same order
        marked = [c.key for c, lecture in zip(checked, lectures, strict=True) if lecture.labels]
        print(
            f"\n## {course.code}: {len(lectures)} lectures mapped, "
            + (f"{len(marked)} marked ({', '.join(marked)})" if marked else "none marked")
            + "\n"
        )
        print(f"Layer 1: {len(failures)} invariants broken.\n")
        for line in render_checks(checked):
            print(line)
        print("\nLayer 2:\n")
        if not marked:
            print("No 📝 or corrections on the maps yet: layer 2 has nothing to measure.\n")
        for line in render_hits(hits(lectures)):
            print(line)
    conn.close()
    return EXIT_FAILED if broken else EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="course-triage",
        description="Turn scattered course materials into prioritised lecture maps.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="config file")
    parser.add_argument("--env", type=Path, default=DEFAULT_ENV, help="secrets file")
    parser.add_argument("-v", "--verbose", action="store_true", help="log every request")
    sub = parser.add_subparsers(dest="command")
    sync = sub.add_parser("sync", help="fetch new material from all configured sources")
    sync.add_argument(
        "--full", action="store_true", help="re-fetch everything, not just what changed"
    )
    sync.add_argument(
        "--allow-many-deletions",
        action="store_true",
        help="delete Ed threads gone from Ed even when more than a tenth, or all, are gone at once",
    )
    for name, help_text, default_effort in (
        ("segment", "split new transcripts into § sections (LLM)", SEGMENT_EFFORT),
        ("map", "map segmented lectures: a level per §, and key points (LLM)", MAP_EFFORT),
        ("notes", "write notes for mapped lectures: every knowledge point (LLM)", NOTES_EFFORT),
    ):
        llm_command = sub.add_parser(name, help=help_text)
        llm_command.add_argument(
            "--mode",
            choices=get_args(Mode),
            default="auto",
            help="replay: cassettes only, no API calls; record: always call the API; "
            "auto (default): replay when a cassette exists, otherwise call the API",
        )
        llm_command.add_argument(
            "--provider",
            choices=(*PROVIDERS, SUBSCRIPTION),
            help="LLM provider (default: [llm] provider in the config, else anthropic); "
            "a preset, without the config's other [llm] settings (ADR 0025); "
            "subscription: replay the answers `ingest` saved, never calling anything",
        )
        llm_command.add_argument(
            "--model",
            help=f"model id (default: [llm] models.{name} in the config, else "
            f"{DEFAULT_MODELS[name]} on anthropic)",
        )
        llm_command.add_argument(
            "--effort",
            choices=get_args(Effort),
            default=default_effort,
            help="how much the model thinks (billed as output); default: the model's own",
        )
    add = sub.add_parser(
        "add", help="copy downloaded transcripts into the inbox, confirming each lecture"
    )
    add.add_argument(
        "--from",
        dest="source",
        type=Path,
        default=Path.home() / "Downloads",
        help="the folder to look in; default: ~/Downloads",
    )
    add.add_argument(
        "--course",
        metavar="CODE",
        help="every transcript in the folder is this course's, even if its name does not say so",
    )
    sub.add_parser(
        "doctor", help="check the config, secrets, folders, database and schedule (read-only)"
    )
    sub.add_parser(
        "status",
        help="how far each lecture got, the latest runs and this month's spend",
        description="Read-only. Exit code 0 when it is shown, even with lectures waiting or a"
        " failed run; 2 if the database cannot be read as it is (other commands use 1).",
    )
    sub.add_parser("render", help="write maps, notes and the index as markdown (no LLM)")
    cheatsheet = sub.add_parser(
        "cheatsheet",
        help="print-ready cheat sheet from the 📌 key points of some weeks (no LLM, ADR 0022)",
    )
    cheatsheet.add_argument("course", metavar="COURSE", help="a course code from the config")
    cheatsheet.add_argument(
        "--weeks",
        type=week_range,
        required=True,
        metavar="FIRST-LAST",
        help="the weeks the exam covers, like 1-5 (or one week, like 3)",
    )
    cheatsheet.add_argument(
        "--pages", type=page_count, default=2, help="pages the exam allows (default: 2)"
    )
    sub.add_parser(
        "eval", help="checks and hit rates against your marks on the maps (no LLM, local only)"
    )
    run = sub.add_parser(
        "run", help="every step: sync, segment, map, notes, render (what the schedule runs)"
    )
    run.add_argument(
        "--no-llm",
        action="store_true",
        help="skip segment, map and notes: no API calls, no spending",
    )
    run.add_argument(
        "--notify",
        action="store_true",
        help="show a macOS notification if the run fails, or if a new lecture may talk about "
        "graded work without marking it",
    )
    schedule = sub.add_parser("schedule", help="run every step after each lecture (launchd)")
    schedule.add_argument("action", choices=("show", "install", "uninstall"))
    spend = schedule.add_mutually_exclusive_group()
    spend.add_argument(
        "--allow-llm",
        dest="llm",
        action="store_const",
        const=True,
        help="install: let scheduled runs call the API, without asking",
    )
    spend.add_argument(
        "--no-llm",
        dest="llm",
        action="store_const",
        const=False,
        help="install: scheduled runs only sync and render, without asking",
    )
    demo = sub.add_parser(
        "demo", help="run every step on the fake course DEMO1000 (offline by default)"
    )
    demo.add_argument(
        "out_dir",
        nargs="?",
        type=Path,
        default=Path("demo-out"),
        help="where the markdown goes (default: demo-out)",
    )
    demo.add_argument(
        "--mode",
        choices=get_args(Mode),
        default="replay",
        help="replay (default): the recorded responses, no API calls; "
        "record / auto: call the API with your key and record the responses",
    )
    demo.add_argument(
        "--provider",
        choices=(*PROVIDERS, SUBSCRIPTION),
        help="evaluate another provider (ADR 0025): the config's [llm] settings if [llm] "
        "provider is this one, else its preset; its responses are recorded in your data folder. "
        "subscription: replay the answers `ingest` saved under the config's data folder "
        "(pass the config of `prepare --demo DIR`: DIR/config.toml)",
    )
    demo.add_argument(
        "--model",
        help="evaluate this model for every step: a trial, which needs the config and records"
        " into your data folder, as --provider does",
    )
    demo.add_argument(
        "--language",
        choices=LANGUAGES,
        default=DEFAULT_LANGUAGE,
        help="output language (default: en); each has its own recorded responses",
    )
    for name, help_text in (
        (
            "prepare",
            "subscription mode: write the requests of a step that have no answer yet, "
            "for your own AI to answer (no LLM call)",
        ),
        (
            "ingest",
            "subscription mode: check your AI's answer.json files and keep the valid ones "
            "(no LLM call)",
        ),
    ):
        command = sub.add_parser(name, help=help_text)
        command.add_argument("step", choices=LLM_STEPS, help="segment, then map, then notes")
        command.add_argument(
            "--demo",
            type=Path,
            metavar="DIR",
            help="work on the fake course DEMO1000 in DIR (created on first use) instead of "
            "the config's courses",
        )
        if name == "prepare":
            command.add_argument(
                "--language",
                choices=LANGUAGES,
                help="with --demo, when DIR is created: the output language (default: en); "
                "later runs keep DIR's language",
            )
        else:
            command.add_argument(
                "--agent", required=True, choices=AGENTS, help="the program that answered"
            )
            command.add_argument(
                "--model", required=True, help="the model that answered, as that program names it"
            )
    skill = sub.add_parser(
        "skill",
        help="subscription mode: print the skill for your AI's command line and where to "
        "save it (writes nothing)",
    )
    skill.add_argument("agent", choices=tuple(SKILL_HOMES), help="the AI's command line")
    # `course-triage doctor --config X` is what people type; without these, argparse rejects
    # a real option as "unrecognized". SUPPRESS keeps the global value when it is not given here.
    for command in sub.choices.values():
        command.add_argument("--config", type=Path, default=argparse.SUPPRESS, help="config file")
        command.add_argument("--env", type=Path, default=argparse.SUPPRESS, help="secrets file")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    if args.command is None:
        parser.print_help()
        return EXIT_OK
    if args.command == "demo" and args.provider is None and args.model is None:
        # needs no config file
        return run_demo(args.out_dir, load_env(args.env), mode=args.mode, language=args.language)
    if args.command in ("prepare", "ingest"):  # --demo needs no config file
        return subscription_command(args)
    if args.command == "skill":
        return print_skill(args.agent)
    if args.command == "doctor":  # reports a broken config instead of stopping at it
        return EXIT_OK if doctor(args.config, args.env, agents_dir=LAUNCH_AGENTS) else EXIT_CONFIG
    # A scheduled run's stderr goes to a log nobody reads: a run that stops before run_all
    # (a misspelled key, a database a newer branch wrote) still has to notify.
    scheduled = args.command == "run" and args.notify
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        if scheduled:
            macos_notify(RUN_NOTICES[EXIT_CONFIG])
        return EXIT_CONFIG
    try:
        return dispatch(args, config)
    except StoreError as exc:  # a damaged database, or one a newer version wrote
        print(f"{exc}.", file=sys.stderr)
        if scheduled:
            macos_notify(DATABASE_NOTICE)
        return EXIT_FAILED
    except Exception:  # anything else that ends the run: say so, keep the traceback for the log
        if scheduled:
            macos_notify(RUN_NOTICES[EXIT_FAILED])
        raise


def print_skill(agent: str) -> int:
    """Print the skill for ``agent`` (stdout) and where to save it (stderr); write nothing."""
    home = SKILL_HOMES[agent]
    print(skill_text(agent), end="")
    print(
        f"\nSave the text above as {home}/{SKILL}, for example:\n"
        f"  mkdir -p {home} && course-triage skill {agent} > {home}/{SKILL}\n"
        "course-triage itself writes nothing there.",
        file=sys.stderr,
    )
    return EXIT_OK


def subscription_command(args: argparse.Namespace) -> int:
    """``prepare`` or ``ingest``, on the config's courses or (``--demo DIR``) on DEMO1000."""
    if args.command == "ingest" and (problem := model_problem(args.model)):
        print(f"Configuration error: --model {problem}", file=sys.stderr)
        return EXIT_CONFIG
    if args.demo is not None:
        work = args.demo.resolve()
        if args.command == "ingest" and not (work / "config.toml").is_file():
            print(
                f"Configuration error: no DEMO1000 working folder in {work}: "
                f"run `course-triage prepare segment --demo {shlex.quote(str(work))}` first",
                file=sys.stderr,
            )
            return EXIT_CONFIG
        language = getattr(args, "language", None)  # only `prepare` takes it
        config_path = demo_workdir(work, language or DEFAULT_LANGUAGE)
        where = f"--demo {shlex.quote(str(work))}"
    else:
        config_path = args.config
        where = f"--config {shlex.quote(str(args.config.resolve()))}"
    try:
        config = load_config(config_path)
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    # A working folder keeps the language it was made with: its requests are in it.
    if args.demo is not None and language is not None and language != config.language:
        print(
            f"Configuration error: {work} was made for language {config.language!r}, "
            f"not {language!r}: leave out --language, or use another folder "
            f"(or delete {work} and start again)",
            file=sys.stderr,
        )
        return EXIT_CONFIG
    try:
        if args.command == "prepare":
            fresh = args.demo is not None and not config.db_path.is_file()
            if fresh and (code := run_sync(config, {})) != EXIT_OK:
                return code
            return run_prepare(config, args.step, where)
        return run_ingest(config, args.step, Answerer(args.agent, args.model), where)
    except StoreError as exc:
        print(f"{exc}.", file=sys.stderr)
        return EXIT_FAILED


def dispatch(args: argparse.Namespace, config: Config) -> int:
    """Run a command that needs the config."""
    if args.command == "demo" and args.provider == SUBSCRIPTION:
        if args.model is not None:
            print(
                "Configuration error: --model does not apply to subscription answers: "
                "the model that answered is recorded with each one",
                file=sys.stderr,
            )
            return EXIT_CONFIG
        # The answers were written in the language the working folder was made with.
        if args.language not in (DEFAULT_LANGUAGE, config.language):
            print(
                f"Configuration error: the answers in this folder are in {config.language!r} "
                f"(its config.toml), not {args.language!r}",
                file=sys.stderr,
            )
            return EXIT_CONFIG
        trial = DemoTrial(config.llm, None, config.cassette_dir, subscription=True)
        return run_demo(args.out_dir, {}, mode=args.mode, language=config.language, trial=trial)
    if args.command == "demo":
        llm = with_provider(config.llm, args.provider)
        trial = DemoTrial(llm, args.model, config.cassette_dir)
        env = load_env(args.env, extra=[llm.key_env] if llm.key_env else [])
        return run_demo(args.out_dir, env, mode=args.mode, language=args.language, trial=trial)
    if args.command in DEFAULT_MODELS and args.provider == SUBSCRIPTION:
        # As `demo` does: who answered is recorded with each answer, nothing is called here.
        ignored = [f"--{name}" for name in ("model", "effort") if getattr(args, name) is not None]
        if ignored:
            print(
                f"Configuration error: {' and '.join(ignored)} "
                f"{'does' if len(ignored) == 1 else 'do'} not apply to subscription answers: "
                "the model that answered is recorded with each one",
                file=sys.stderr,
            )
            return EXIT_CONFIG
    env = load_env(args.env, extra=[config.llm.key_env] if config.llm.key_env else [])
    if args.command in DEFAULT_MODELS:
        run_step = {"segment": run_segment, "map": run_map, "notes": run_notes}[args.command]
        # By hand during a run, both would pay for the same lecture.
        return while_no_other_run(
            config,
            lambda: run_step(
                config,
                env,
                mode=args.mode,
                model=args.model,
                effort=args.effort,
                provider=args.provider,
            ),
        )
    if args.command == "add":
        return run_add(
            config,
            args.source,
            ask=input if sys.stdin.isatty() else None,
            env=env,
            course_code=args.course,
        )
    if args.command == "status":
        return EXIT_OK if status(config) else EXIT_CONFIG
    if args.command == "render":
        return run_render(config)
    if args.command == "cheatsheet":
        return run_cheatsheet(config, args.course, args.weeks, args.pages)
    if args.command == "eval":
        return run_eval(config)
    if args.command == "schedule":
        return run_schedule(
            config,
            args.config,
            args.env,
            args.action,
            llm=args.llm,
            ask=input if sys.stdin.isatty() else None,
        )
    if args.command == "run":
        rotate_log(run_log(config))
        notify = macos_notify if args.notify else None
        with stopped_by_sigterm():
            return run_all(config, env, llm=not args.no_llm, notify=notify)
    # Alongside a run's own sync, Ed would be asked at twice the rate.
    return while_no_other_run(
        config,
        lambda: run_sync(
            config, env, full=args.full, allow_many_deletions=args.allow_many_deletions
        ),
    )
