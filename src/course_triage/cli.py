"""Command-line entry point.

Subcommands (sync, map, eval, demo, labels) are added milestone by milestone;
see docs/01-设计.md §13.
"""

import argparse
from collections.abc import Sequence

from course_triage import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="course-triage",
        description="Turn scattered course materials into prioritised lecture maps.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    parser.parse_args(argv)
    parser.print_help()
    return 0
