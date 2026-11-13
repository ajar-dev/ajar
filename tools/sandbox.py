"""Development only: run `ajar` with writes locked to ajar-dev/demo-sandbox.

    .venv/bin/python tools/sandbox.py apply ajar-dev/demo-sandbox --plan
    .venv/bin/python tools/sandbox.py undo ~/.local/state/ajar/undo/ajar-dev-demo-sandbox-....json

Sets AJAR_WRITE_ONLY_TO before anything is imported, so every write to any other repository is refused
before it reaches gh, and refuses to start for apply on another repository.
"""
import os
import sys
from pathlib import Path

SANDBOX = "ajar-dev/demo-sandbox"
os.environ["AJAR_WRITE_ONLY_TO"] = SANDBOX
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ajar import cli  # noqa: E402

if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["apply"] and SANDBOX not in args:
        sys.exit(f"tools/sandbox.py: apply only runs on {SANDBOX}")
    sys.exit(cli.main(args))
