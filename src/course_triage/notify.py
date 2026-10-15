"""macOS notifications for unattended runs (design §8): a run that needs the user says so.

Only fixed text is shown: never course content, never a secret.
"""

import contextlib
import json
import subprocess
import sys

TITLE = "Course Triage"


def notify(message: str) -> None:
    """Show a notification on macOS; elsewhere, do nothing. Never fails the run."""
    if sys.platform != "darwin":
        return
    # json.dumps gives a double-quoted string with \" and \\ escapes, as AppleScript reads them.
    script = f"display notification {json.dumps(message)} with title {json.dumps(TITLE)}"
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        subprocess.run(["osascript", "-e", script], check=False, timeout=10)
