"""``python -m course_triage``: how the launchd agent calls the CLI, with the venv's Python."""

from course_triage.cli import main

raise SystemExit(main())
