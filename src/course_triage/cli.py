"""Command-line entry point.

Subcommands are added milestone by milestone; see docs/01-设计.md §13.

Exit codes: 0 ok · 1 failed · 2 configuration error · 3 credentials expired (re-login needed).
"""

import argparse
import logging
import sqlite3
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import get_args

import anthropic
import httpx

from course_triage import __version__
from course_triage.config import (
    DEFAULT_CONFIG,
    DEFAULT_ENV,
    Config,
    ConfigError,
    load_config,
    load_env,
    require_secret,
)
from course_triage.llm import BudgetExceeded, LlmAuthError, LlmClient, LlmError, Mode
from course_triage.llm.models import model_info
from course_triage.models import SECTION_KINDS, RunStatus
from course_triage.pipelines.clean import Cleaner, Rule, load_rules
from course_triage.pipelines.segment import DEFAULT_MODEL, segment_transcript
from course_triage.sources.ed.anonymise import (
    Anonymiser,
    load_or_create_salt,
    load_people,
    save_people,
)
from course_triage.sources.ed.api import make_ed_api
from course_triage.sources.ed.sync import sync_ed_course
from course_triage.sources.http import AuthError, HttpError
from course_triage.sources.materials import sync_materials
from course_triage.sources.transcripts import load_sources
from course_triage.sources.transcripts.sync import sync_transcripts
from course_triage.store import connect
from course_triage.store.courses import ensure_course
from course_triage.store.llm_calls import run_spend
from course_triage.store.runs import finish_run, start_run
from course_triage.store.sections import unsegmented_transcripts

EXIT_OK, EXIT_FAILED, EXIT_CONFIG, EXIT_LOGIN_EXPIRED = 0, 1, 2, 3


def sync_ed(
    conn: sqlite3.Connection,
    config: Config,
    env: dict[str, str],
    ed_transport: httpx.BaseTransport | None = None,
    *,
    full: bool = False,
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
    with client:
        for course, ed in ed_courses:
            course_id = ensure_course(conn, course.code, course.term, course.title)
            result = sync_ed_course(
                conn, api, course_id, ed.course_id, anonymiser, people, full=full
            )
            save_people(people_path, people)
            print(
                f"Ed {course.code}: {result.new} new, {result.updated} updated, "
                f"{result.unchanged} unchanged"
                + (f", {result.rescrubbed} re-scrubbed" if result.rescrubbed else "")
            )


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


def sync_sources(
    conn: sqlite3.Connection,
    config: Config,
    env: dict[str, str],
    ed_transport: httpx.BaseTransport | None = None,
    *,
    full: bool = False,
) -> None:
    sync_ed(conn, config, env, ed_transport, full=full)
    sync_transcript_sources(conn, config)
    sync_course_materials(conn, config)


def run_sync(
    config: Config,
    env: dict[str, str],
    *,
    ed_transport: httpx.BaseTransport | None = None,
    full: bool = False,
) -> int:
    """Run one sync and record its outcome in the run table."""
    config.data_dir.mkdir(parents=True, exist_ok=True)
    conn = connect(config.db_path)
    run_id = start_run(conn, "sync")
    status, error, code = RunStatus.SUCCEEDED, None, EXIT_OK
    try:
        sync_sources(conn, config, env, ed_transport, full=full)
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


def segment_lectures(
    conn: sqlite3.Connection, config: Config, rules: Sequence[Rule], llm: LlmClient, model: str
) -> list[str]:
    """Segment every lecture whose newest transcript has no sections; return the failures.

    One lecture failing (an invalid response, a missing cassette) does not stop the others.
    Running out of budget, or a rejected API key, does.
    """
    failures = []
    for course in config.courses:
        course_id = ensure_course(conn, course.code, course.term, course.title)
        cleaner = Cleaner(rules, course.code)
        for transcript_id, week, seq in unsegmented_transcripts(conn, course_id):
            label = f"{course.code} w{week}l{seq}"
            try:
                sections = segment_transcript(conn, llm, cleaner, transcript_id, model)
            except (BudgetExceeded, LlmAuthError):
                raise
            except LlmError as exc:
                failures.append(label)
                print(f"{label}: {exc}", file=sys.stderr)
                continue
            # Counts only: titles are course content.
            kinds = Counter(s.kind for s in sections)
            print(
                f"{label}: {len(sections)} sections ("
                + ", ".join(f"{kinds[k]} {k}" for k in SECTION_KINDS)
                + ")"
            )
    return failures


def run_segment(
    config: Config,
    env: dict[str, str],
    *,
    mode: Mode,
    model: str = DEFAULT_MODEL,
    anthropic_client: anthropic.Anthropic | None = None,
) -> int:
    """Segment new transcripts into § sections and record the run."""
    try:
        model_info(model)
        rules = load_rules(config.asr_rules_path)
    except ValueError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    config.data_dir.mkdir(parents=True, exist_ok=True)
    conn = connect(config.db_path)
    run_id = start_run(conn, "segment")
    llm = LlmClient(
        conn,
        mode=mode,
        cassette_dir=config.cassette_dir,
        api_key=env.get("ANTHROPIC_API_KEY") or None,
        run_id=run_id,
        anthropic_client=anthropic_client,
    )
    status, error, code = RunStatus.SUCCEEDED, None, EXIT_OK
    try:
        failures = segment_lectures(conn, config, rules, llm, model)
        if failures:
            status, error, code = RunStatus.FAILED, "failed: " + ", ".join(failures), EXIT_FAILED
    except BudgetExceeded as exc:
        status, error, code = RunStatus.FAILED, str(exc), EXIT_FAILED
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
    segment = sub.add_parser("segment", help="split new transcripts into § sections (LLM)")
    segment.add_argument(
        "--mode",
        choices=get_args(Mode),
        default="auto",
        help="replay: cassettes only, no API calls; record: always call the API; "
        "auto (default): replay when a cassette exists, otherwise call the API",
    )
    segment.add_argument("--model", default=DEFAULT_MODEL, help="Claude model id")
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
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    env = load_env(args.env)
    if args.command == "segment":
        return run_segment(config, env, mode=args.mode, model=args.model)
    return run_sync(config, env, full=args.full)
