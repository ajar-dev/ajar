"""Development only: run `ajar` with writes locked to ajar-dev/demo-sandbox-2 (second predicted-vs-real test).

    .venv/bin/python tools/sandbox2.py apply ajar-dev/demo-sandbox-2 --plan
    .venv/bin/python tools/sandbox2.py undo ~/.local/state/ajar/undo/ajar-dev-demo-sandbox-2-....json

Sets AJAR_WRITE_ONLY_TO before anything is imported, so every write to any other repository is refused
before it reaches gh, and refuses to start for apply or undo on another repository. This file is pinned to
exactly one repository (exception of 09/12/2026 in CLAUDE.md); tools/sandbox.py stays pinned to the first one.
"""
import json
import os
import sys
from pathlib import Path

SANDBOX = "ajar-dev/demo-sandbox-2"
os.environ["AJAR_WRITE_ONLY_TO"] = SANDBOX
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ajar import cli  # noqa: E402


def _undo_repo(path):
    try:
        return json.loads(Path(path).expanduser().read_text()).get("repo")
    except (OSError, ValueError):
        return None


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["apply"] and SANDBOX not in args:
        sys.exit(f"tools/sandbox2.py: apply only runs on {SANDBOX}")
    if args[:1] == ["undo"] and (len(args) < 2 or _undo_repo(args[1]) != SANDBOX):
        sys.exit(f"tools/sandbox2.py: undo only runs on a record of {SANDBOX}")
    sys.exit(cli.main(args))
