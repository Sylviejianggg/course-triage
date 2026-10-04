"""Command-line entry point.

Subcommands are added milestone by milestone; see docs/01-设计.md §13.

Exit codes: 0 ok · 1 failed · 2 configuration error · 3 credentials expired (re-login needed).
"""

import argparse
import logging
import sqlite3
import sys
from collections.abc import Sequence
from pathlib import Path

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
from course_triage.models import RunStatus
from course_triage.sources.ed.anonymise import (
    Anonymiser,
    load_or_create_salt,
    load_people,
    save_people,
)
from course_triage.sources.ed.api import make_ed_api
from course_triage.sources.ed.sync import sync_ed_course
from course_triage.sources.http import AuthError, HttpError
from course_triage.sources.transcripts import load_sources
from course_triage.sources.transcripts.sync import sync_transcripts
from course_triage.store import connect
from course_triage.store.courses import ensure_course
from course_triage.store.runs import finish_run, start_run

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
    return run_sync(config, load_env(args.env), full=args.full)
