"""Local files of `apply`: the undo record and the suggested workflow patch.

They live outside any repository, under $XDG_STATE_HOME/ajar (default ~/.local/state/ajar), or under
AJAR_STATE_DIR when set (the tests use a temporary one). Files are readable only by their owner.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

STATE_DIR_ENV = "AJAR_STATE_DIR"


def state_dir() -> Path:
    explicit = os.environ.get(STATE_DIR_ENV)
    if explicit:
        return Path(explicit)
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "ajar"


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%SZ")


def new_path(kind: str, repo: str, suffix: str) -> Path:
    """A file name that names the repository and the time, and never overwrites an older one."""
    folder = state_dir() / kind
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    base = f"{repo.replace('/', '-')}-{_stamp()}"
    path = folder / f"{base}{suffix}"
    count = 1
    while path.exists():
        count += 1
        path = folder / f"{base}-{count}{suffix}"
    return path


def _write_private(path: Path, text: str) -> None:
    temporary = path.with_name(path.name + ".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(temporary, path)


class UndoFile:
    """Writes the record again after every change, so it always matches what was done."""

    def __init__(self, path: Path):
        self.path = Path(path)

    @classmethod
    def new(cls, repo: str) -> "UndoFile":
        return cls(new_path("undo", repo, ".json"))

    def save(self, record: dict) -> None:
        _write_private(self.path, json.dumps(record, indent=2) + "\n")

    def load(self) -> dict:
        return json.loads(self.path.read_text(encoding="utf-8"))


def save_patch(repo: str, text: str) -> Path:
    path = new_path("patches", repo, ".patch")
    _write_private(path, text)
    return path


def display(path: Path) -> str:
    """The path with the home folder written as ~, for the terminal."""
    home = str(Path.home())
    text = str(path)
    return "~" + text[len(home):] if text == home or text.startswith(home + os.sep) else text
