"""Map one lecture N times from the same input and say whether the levels are stable enough.

The standard (2026-11-15): same level in every run for ≥ 90% of the time, every pair of runs
agreeing on ≥ 90% of it, the 🔴 share within 10 points, over at least 3 runs. Prints numbers,
§ numbers, levels and bases only, never course content. Exit code: 0 pass, 1 fail, 2 bad input.

Measure N maps already saved (a stability file, as ``repeat --save`` writes):

    uv run python scripts/map_stability.py report runs.json

Map a segmented lecture N times and measure (record calls the API every run: it spends):

    uv run python scripts/map_stability.py repeat --lecture w3l2 --runs 3 --mode record \\
        --save data/stability-w3l2.json
    uv run python scripts/map_stability.py repeat --demo --lecture w1l2 --runs 3 --mode replay

The last one is a smoke test: one recording replayed N times agrees with itself. Replay
measures something only with ``--cassettes`` holding a recording per run (run-1, run-2, ...).

``repeat`` never stores these maps: the lecture's own map, if it has one, stays as it was.
``--demo`` first builds DEMO1000 from the shipped recordings (free), then maps it N times.
"""

import argparse
import contextlib
import io
import os
import sqlite3
import sys
import tempfile
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import get_args

from course_triage.cli import DEMO_TIMETABLE, EXIT_FAILED, EXIT_OK, run_demo, run_llm_command
from course_triage.config import (
    DEFAULT_CONFIG,
    DEFAULT_ENV,
    Config,
    ConfigError,
    Course,
    LlmSettings,
    load_config,
    load_env,
    with_provider,
)
from course_triage.demo.build import cassette_dir as demo_cassette_dir
from course_triage.demo.build import load_course as load_demo_course
from course_triage.evals.stability import (
    MapRuns,
    StabilityInputError,
    load,
    measure,
    render,
    run_of,
    save,
    spans_of,
)
from course_triage.llm import LlmClient, Mode
from course_triage.llm.models import Effort
from course_triage.llm.providers import PROVIDERS
from course_triage.models import DEFAULT_LANGUAGE, LANGUAGES, MapRow
from course_triage.pipelines.clean import Cleaner
from course_triage.pipelines.map import build_request, lecture_input, to_map
from course_triage.store import connect
from course_triage.store.courses import ensure_course
from course_triage.store.llm_calls import last_call_id, live_usage_after
from course_triage.store.maps import mapped_lectures, unmapped_transcripts
from course_triage.store.sections import output_language_of, sections_of

EXIT_PASS, EXIT_FAIL, EXIT_INPUT = 0, 1, 2


def parse_lecture(text: str) -> tuple[int, int]:
    """'w3l2' -> (3, 2)."""
    w, sep, l_ = text.lower().removeprefix("w").partition("l")
    if not sep or not w.isdigit() or not l_.isdigit():
        raise argparse.ArgumentTypeError(f"{text!r}: write the lecture as w<week>l<n>, e.g. w3l2")
    return int(w), int(l_)


def find_transcript(config: Config, course: Course, week: int, seq: int) -> int | None:
    """The newest transcript of the lecture, if it is segmented."""
    conn = connect(config.db_path)
    try:
        course_id = ensure_course(conn, course.code, course.term, course.title)
        found = [(t, w, s) for t, w, s, _ in mapped_lectures(conn, course_id)]
        found += unmapped_transcripts(conn, course_id)
        return next((t for t, w, s in found if (w, s) == (week, seq)), None)
    finally:
        conn.close()


def map_without_storing(
    collected: list[list[MapRow]],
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
    """map_transcript without its "already mapped" shortcut and without add_map."""
    inp = lecture_input(conn, cleaner, course_id, transcript_id, week, seq)
    language = output_language_of(conn, transcript_id)
    result = llm.call(build_request(inp, model, effort, language))
    rows, _ = to_map(result.output, inp)
    collected.append(rows)
    return f"{len(rows)} rows (not stored)"


def repeat(
    config: Config,
    course: Course,
    week: int,
    seq: int,
    *,
    runs: int,
    mode: Mode,
    env: dict[str, str],
    cassettes: Path | None,
    model: str | None = None,
    effort: Effort | None = None,
    provider: str | None = None,
    temporary_store: bool = False,
) -> MapRuns | None:
    """Map the lecture ``runs`` times; None if it is not segmented.

    Run k reads and writes cassettes in ``cassettes/run-k`` (record keeps every response there,
    replay reads them back); without ``cassettes``, every run uses the config's folder.
    What the live calls cost is added up at the end; ``temporary_store`` says that the
    database they are recorded in goes away, so `status` never counts them.
    """
    transcript_id = find_transcript(config, course, week, seq)
    if transcript_id is None:
        return None
    conn = connect(config.db_path)
    try:
        before = last_call_id(conn)
    finally:
        conn.close()
    one = replace(config, courses=(course,))
    collected: list[list[MapRow]] = []
    names = []
    for k in range(1, runs + 1):
        cfg = one if cassettes is None else replace(one, cassettes=cassettes / f"run-{k}")
        before = len(collected)
        print(f"run{k}:", flush=True)
        code = run_llm_command(
            cfg,
            env,
            command="map",
            pending=lambda conn, course_id: [(transcript_id, week, seq)],
            step=partial(map_without_storing, collected),
            mode=mode,
            model=model,
            effort=effort,
            provider=provider,
        )
        if len(collected) > before:
            names.append(f"run{k}")
        elif code not in (EXIT_OK, EXIT_FAILED):  # credentials or configuration: so will the next
            break
    conn = connect(config.db_path)
    try:
        spans = spans_of(sections_of(conn, transcript_id))
        usage = live_usage_after(conn, before)
    finally:
        conn.close()
    if usage.calls:
        print(
            f"Spent: {usage.calls} live calls, {usage.input_tokens} input and"
            f" {usage.output_tokens} output tokens ({usage.cache_read_tokens} read from the"
            f" cache, {usage.cache_write_tokens} written to it), ${usage.cost_usd:.4f},"
            f" on {', '.join(usage.models)}."
        )
        if temporary_store:
            print("--demo uses a temporary database: `course-triage status` does not count this.")
    label = f"{course.code} w{week}l{seq}"
    return MapRuns(
        label, spans, tuple(run_of(n, rows) for n, rows in zip(names, collected, strict=True))
    )


def report(maps: MapRuns, failed: int = 0) -> int:
    try:
        stability = measure(maps)
    except StabilityInputError as exc:
        print(f"Cannot measure: {exc}", file=sys.stderr)
        return EXIT_INPUT
    print("\n".join(render(stability)))
    if failed:
        print(f"\n{failed} run(s) failed and are not counted.")
    return EXIT_PASS if stability.passed() else EXIT_FAIL


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="action", required=True)
    rep = sub.add_parser("report", help="measure the maps in a stability file")
    rep.add_argument("file", type=Path)
    rpt = sub.add_parser("repeat", help="map one segmented lecture N times, then measure")
    rpt.add_argument("--lecture", type=parse_lecture, required=True, help="e.g. w3l2")
    rpt.add_argument("--course", help="course code (default: the only course in the config)")
    rpt.add_argument("--runs", type=int, default=3, help="how many maps (default 3)")
    rpt.add_argument(
        "--mode",
        choices=get_args(Mode),
        required=True,
        help="record: call the API every run (spends); replay: recorded responses only",
    )
    rpt.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    rpt.add_argument("--env", type=Path, default=DEFAULT_ENV)
    rpt.add_argument(
        "--demo",
        action="store_true",
        help="DEMO1000, built from the shipped recordings, instead of the config's courses",
    )
    rpt.add_argument("--language", choices=LANGUAGES, default=DEFAULT_LANGUAGE, help="--demo only")
    rpt.add_argument("--cassettes", type=Path, help="run k uses CASSETTES/run-k")
    rpt.add_argument("--provider", choices=PROVIDERS)
    rpt.add_argument("--model")
    rpt.add_argument("--effort", choices=get_args(Effort))
    rpt.add_argument("--save", type=Path, help="write the maps as a stability file")
    args = parser.parse_args(argv)

    if args.action == "report":
        try:
            saved = load(args.file)
        except StabilityInputError as exc:
            print(f"Cannot measure: {exc}", file=sys.stderr)
            return EXIT_INPUT
        return report(saved)

    if args.runs < 2:
        parser.error("--runs must be at least 2")
    if args.mode == "replay" and args.cassettes is None and not args.demo:
        print(
            "replay needs --cassettes with a recording per run (run-1, run-2, ...): one folder"
            " replays the same answer every run, which agrees with itself by construction",
            file=sys.stderr,
        )
        return EXIT_INPUT
    if args.save is not None:  # checked before any run spends anything
        try:
            args.save.parent.mkdir(parents=True, exist_ok=True)
            writable = os.access(args.save.parent, os.W_OK)
        except OSError:
            writable = False
        if not writable:
            print(f"--save: cannot write to {args.save.parent}", file=sys.stderr)
            return EXIT_INPUT
    week, seq = args.lecture
    with tempfile.TemporaryDirectory(prefix="map-stability-") as tmp:
        if args.demo:
            work = Path(tmp) / "work"
            # Its own output is about both lectures and the demo's scorecard: one line will do.
            said = io.StringIO()
            with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
                built = run_demo(Path(tmp) / "out", {}, language=args.language, work_dir=work)
            if built != 0:
                print(said.getvalue(), end="", file=sys.stderr)
                print("Could not build DEMO1000 from the recordings", file=sys.stderr)
                return EXIT_INPUT
            print("Built DEMO1000 from the shipped recordings (no API calls).")
            demo = load_demo_course()
            course = Course(demo.code, demo.term, demo.title, timetable=DEMO_TIMETABLE)
            # Replay reads the shipped recordings; anything live goes to a folder of its own,
            # never the package's.
            shipped = demo_cassette_dir(args.language)
            config = Config(
                data_dir=work,
                courses=(course,),
                output=Path(tmp) / "out",
                cassettes=shipped if args.mode == "replay" else Path(tmp) / "cassettes",
                language=args.language,
                llm=LlmSettings(),
            )
        else:
            try:
                config = load_config(args.config)
            except ConfigError as exc:
                print(f"Configuration error: {exc}", file=sys.stderr)
                return EXIT_INPUT
            matching = [c for c in config.courses if args.course in (None, c.code)]
            if len(matching) != 1:
                print(
                    "Name the course with --course: " + ", ".join(c.code for c in config.courses),
                    file=sys.stderr,
                )
                return EXIT_INPUT
            course = matching[0]
        llm = with_provider(config.llm, args.provider)
        env = load_env(args.env, extra=[llm.key_env] if llm.key_env else [])
        # auto replays a cassette that is already there: with one shared folder, runs 2..N would
        # replay run 1 and agree with it by construction. Live runs each get an empty folder.
        cassettes = args.cassettes
        if cassettes is None and args.mode != "replay":
            cassettes = Path(tmp) / "live"
        maps = repeat(
            config,
            course,
            week,
            seq,
            runs=args.runs,
            mode=args.mode,
            env=env,
            cassettes=cassettes,
            model=args.model,
            effort=args.effort,
            provider=args.provider,
            temporary_store=args.demo,
        )
    if maps is None:
        print(f"{course.code} w{week}l{seq} is not segmented: run segment first", file=sys.stderr)
        return EXIT_INPUT
    if args.demo and args.mode == "replay" and args.cassettes is None:
        print(
            "Smoke test: every run replays the same recording, so the runs agree by"
            " construction. This checks the tool, not the model."
        )
    code = report(maps, failed=args.runs - len(maps.runs))  # before saving: never lost
    if args.save is not None:
        try:
            save(maps, args.save)
        except OSError as exc:
            print(f"Could not save the maps to {args.save}: {exc}", file=sys.stderr)
            return EXIT_INPUT
        print(f"Saved {len(maps.runs)} maps to {args.save}")
    return code


if __name__ == "__main__":
    sys.exit(main())
