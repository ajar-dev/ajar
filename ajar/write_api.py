"""Writes through `gh api`, used only by `apply` and `undo` after the maintainer typed the confirmation.

Every write goes through `guarded`, which refuses any path outside the repository being changed and,
when AJAR_WRITE_ONLY_TO is set (tests and development), any repository other than that one.
This code never touches the token and never reads or sends a secret value.
"""
from __future__ import annotations

import json
import os
import subprocess
from typing import Any, Callable

from .api import KIND_MISSING, ApiResult, classify_failure

WRITE_ONLY_TO_ENV = "AJAR_WRITE_ONLY_TO"
WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")
# The only kinds of path Ajar ever writes. Secrets and workflow files are not among them.
WRITABLE = ("rulesets", "environments", "immutable-releases")


class WriteRefused(Exception):
    """A write that the guard stopped before it reached GitHub."""


def gh_send(method: str, path: str, body: Any = None, timeout: int = 60) -> ApiResult:
    """Send one write. Failures come back as data, never as exceptions."""
    endpoint = f"{method} /{path.split('?')[0]}"
    cmd = ["gh", "api", "-X", method, path]
    data = None
    if body is not None:
        cmd += ["--input", "-"]
        data = json.dumps(body)
    try:
        proc = subprocess.run(cmd, input=data, capture_output=True, encoding="utf-8", errors="replace",
                              timeout=timeout, env={**os.environ, "GH_PROMPT_DISABLED": "1"},
                              **({} if data is not None else {"stdin": subprocess.DEVNULL}))
    except subprocess.TimeoutExpired:
        return ApiResult(endpoint, False, error=f"timed out after {timeout}s")
    except OSError as exc:
        return ApiResult(endpoint, False, error=f"could not run gh: {exc.strerror}", kind=KIND_MISSING)
    if proc.returncode != 0:
        status, kind, message = classify_failure(proc.returncode, proc.stderr or "")
        return ApiResult(endpoint, False, status=status, error=message, kind=kind)
    try:
        parsed = json.loads(proc.stdout) if proc.stdout.strip() else None
    except json.JSONDecodeError:
        parsed = None
    return ApiResult(endpoint, True, data=parsed, status=200)


def check_write(repo: str, method: str, path: str) -> None:
    """Raise WriteRefused unless this write is one Ajar may send for `repo`."""
    if method not in WRITE_METHODS:
        raise WriteRefused(f"not a write method: {method}")
    prefix = f"repos/{repo}/"
    if not path.startswith(prefix) or ".." in path:
        raise WriteRefused(f"refused: {method} /{path} is outside repos/{repo}")
    if path[len(prefix):].split("/")[0].split("?")[0] not in WRITABLE:
        raise WriteRefused(f"refused: Ajar never writes /{path}")
    only = os.environ.get(WRITE_ONLY_TO_ENV)
    if only is not None and repo != only:
        raise WriteRefused(f"refused: {WRITE_ONLY_TO_ENV} allows writes only to {only}, not {repo}")


def guarded(repo: str, send: Callable[..., ApiResult]) -> Callable[..., ApiResult]:
    """`send`, but every call is checked first; a refused call never reaches `send`."""
    def checked(method: str, path: str, body: Any = None) -> ApiResult:
        check_write(repo, method, path)
        return send(method, path, body)
    return checked
