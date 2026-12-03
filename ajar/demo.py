"""`demo`: the video's scenario from recorded reads, with no network and no token.

Two real reads of the project's sandbox demo repository, saved as snapshots in ajar/demo_data/ (made on
2026-11-29 by `check --json` with an account that has admin there, so nothing was left unread):

- before.json: the release workflow uses the publishing secret from the `release` environment, with no
  reviewer, no rulesets and immutable releases off. Write reaches the secret.
- after.json: the same repository once `apply` added what the check recommends (branch and tag rulesets,
  the maintainer as required reviewer on `release`, immutable releases).

Each one goes through `check_snapshot` and the same terminal text as `check`, so the output is what a check
of that data gives today. Only the first line says that it is a demonstration. The repository name comes
from the recorded data, never from this code.
"""
from __future__ import annotations

import json
from importlib import resources

from .core import check_snapshot
from .recommend import DEFAULT_INTENT

STEPS = (("before", "$ {prog} check {repo}"),
         ("after", "$ {prog} check {repo}   # after {prog} apply {repo} added the protections above"))


def snapshot(name: str) -> dict:
    data = resources.files("ajar").joinpath("demo_data", f"{name}.json").read_text(encoding="utf-8")
    return json.loads(data)


def repo() -> str:
    return snapshot("before")["repo"]["full_name"]


def banner(prog: str) -> str:
    day = snapshot("before")["collected_at"][:10]
    return (f"DEMO with recorded data: two saved reads of {repo()} ({day}); no network, no token. "
            f"For a live read: {prog} check OWNER/REPO")


def results(prog: str, intent: str = DEFAULT_INTENT) -> list[tuple[str, dict]]:
    """[(command line, check result)] for the two steps, in order."""
    name = repo()
    return [(command.format(prog=prog, repo=name), check_snapshot(snapshot(step), intent, name))
            for step, command in STEPS]
