"""Compare two runs over the same lectures, e.g. the default effort against medium (design §10).

Each run has its own config file, data directory and database; render both first. Prints
numbers and § numbers only, never course content.

    uv run python scripts/compare_runs.py data/calibration/sonnet.toml data/calibration/medium.toml
"""

import argparse
from pathlib import Path

from course_triage.config import load_config
from course_triage.evals.compare import compare, load_run


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("baseline", type=Path, help="config file of the run to compare against")
    parser.add_argument("other", type=Path, help="config file of the run being tried")
    args = parser.parse_args()
    a = load_run(args.baseline.stem, load_config(args.baseline))
    b = load_run(args.other.stem, load_config(args.other))
    print("\n".join(compare(a, b)))


if __name__ == "__main__":
    main()
