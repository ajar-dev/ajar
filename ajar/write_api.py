"""Writes through `gh api`, used only by `apply` and `undo` after the maintainer typed the confirmation.

Every write goes through `guarded`, which calls `check_write` before anything reaches `gh`. `check_write`
is an exact allow-list: the method and the whole path must match one of the forms in ALLOWED_WRITES, for the
repository being changed only, and, when AJAR_WRITE_ONLY_TO is set (tests and development), for that repository
only. Any other form is refused, whatever its first segment is. No write Ajar sends has a query, so a `?` in
the path is refused too, as is any path with `..` or with a percent-encoded dot, slash, backslash or percent sign.
The guard limits the kind of endpoint. What guarantees that only what Ajar created is undone is `undo`, with the
undo file: it sends a DELETE only for the ids and names recorded in that file.
This code never touches the token and never reads or sends a secret value.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from typing import Any, Callable

from .api import KIND_MISSING, ApiResult, classify_failure

WRITE_ONLY_TO_ENV = "AJAR_WRITE_ONLY_TO"
WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")
# The first path segment (after repos/OWNER/REPO/) of every write Ajar sends. This is only the first filter:
# a first segment on this list does not make a path allowed. What is allowed is ALLOWED_WRITES, form by form.
# Secrets, variables, Actions settings and workflow files are in neither.
WRITABLE = ("rulesets", "environments", "immutable-releases")

# The exact writes `apply` and `undo` send, as (methods, regex of the path after repos/OWNER/REPO/), matched
# whole. No write has a query string. An environment name is one path segment (as `urllib.parse.quote(name, safe="")`
# leaves it: no slash) and is not made only of dots; ids are digits.
_ENV = r"(?!\.+\Z)(?:[A-Za-z0-9_.~-]|%[0-9A-Fa-f]{2})+"
_ENV_FORM = rf"environments/{_ENV}"
ALLOWED_WRITES = (
    (("POST",), re.compile(r"rulesets")),
    (("PUT", "DELETE"), re.compile(r"rulesets/[0-9]+")),
    (("PUT", "DELETE"), re.compile(_ENV_FORM)),
    (("POST",), re.compile(_ENV_FORM + r"/deployment-branch-policies")),
    (("DELETE",), re.compile(_ENV_FORM + r"/deployment-branch-policies/[0-9]+")),
    (("PUT", "DELETE"), re.compile(r"immutable-releases")),
)
# Never a segment of a write, even where a form above would let the text through (an environment named so).
NEVER_SEGMENTS = ("secrets", "variables", "actions")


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
    if "%2e" in path.lower():
        raise WriteRefused(f"refused: /{path} has an encoded dot")
    if re.search(r"%(?:2f|5c|25)", path, re.IGNORECASE):
        raise WriteRefused(f"refused: /{path} has an encoded slash, backslash or percent sign")
    if "?" in path:
        raise WriteRefused(f"refused: /{path} has a query; no write Ajar sends has one")
    rest = path[len(prefix):]
    if any(segment.lower() in NEVER_SEGMENTS for segment in rest.split("/")):
        raise WriteRefused(f"refused: Ajar never writes secrets, variables or Actions settings (/{path})")
    if not any(method in methods and form.fullmatch(rest) for methods, form in ALLOWED_WRITES):
        raise WriteRefused(f"refused: {method} /{path} is not one of the writes Ajar sends")
    only = os.environ.get(WRITE_ONLY_TO_ENV)
    if only is not None and repo != only:
        raise WriteRefused(f"refused: {WRITE_ONLY_TO_ENV} allows writes only to {only}, not {repo}")


def guarded(repo: str, send: Callable[..., ApiResult]) -> Callable[..., ApiResult]:
    """`send`, but every call is checked first; a refused call never reaches `send`."""
    def checked(method: str, path: str, body: Any = None) -> ApiResult:
        check_write(repo, method, path)
        return send(method, path, body)
    return checked
