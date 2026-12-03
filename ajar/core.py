"""The check as a library: read, calculate, recommend. No printing, no input, no exiting.

`check_repository` and `check_snapshot` return the documented result (docs/json-output.md): the
success object, or the error object with `ok: false` and the exit code a command line should use.
The terminal command and a future web version both call this and only format what comes back.
"""
from __future__ import annotations

import time
from typing import Callable

from .api import (FATAL_KINDS, GH_INSTALL_URL, KIND_AUTH, KIND_GH_ERROR, KIND_MISSING, KIND_NETWORK, KIND_OUTDATED,
                  KIND_RATE, ApiResult, ReadStopped, gh_get, preflight, rate_limit_reset)
from .capabilities import analyze
from .output import build_error, build_result
from .reader import InvalidRepo, read_repository
from .recommend import DEFAULT_INTENT

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_GH = 3
EXIT_REPO = 4
EXIT_RATE = 5
EXIT_NETWORK = 6
EXIT_OTHER = 7
NO_VERDICT = "Nothing was concluded about this repository."
# How the reads reach GitHub: "gh" (gh api, with gh's login), "token" (a token variable, when gh is missing or not
# logged in; see ajar/access.py) or "anonymous" (no token at all: public data only, 60 requests per hour per IP).
ACCESS_MODES = ("gh", "token", "anonymous")
LOGIN_HINT = "log in with gh auth login (or set GITHUB_TOKEN)"


def failure_from_api(result: ApiResult, repo: str | None, get=gh_get, access: str = "gh") -> tuple[str, str, int]:
    """(kind, message, exit code) for a failure that stops the read."""
    if access == "token" and result.kind == KIND_AUTH:
        return KIND_AUTH, (f"{result.error or 'GitHub rejected the token'} (HTTP 401). Fix or unset it, "
                           f"or log in with gh auth login. {NO_VERDICT}"), EXIT_GH
    if result.kind == KIND_MISSING:
        return KIND_MISSING, f"GitHub CLI (gh) was not found. Install it from {GH_INSTALL_URL}, then run: gh auth login", EXIT_GH
    if result.kind == KIND_AUTH:
        return KIND_AUTH, "gh is not logged in. Run: gh auth login", EXIT_GH
    if result.kind == KIND_OUTDATED:
        return KIND_OUTDATED, f"This version of gh is too old. Update it: {GH_INSTALL_URL}", EXIT_GH
    if result.kind == KIND_RATE:
        reset = (result.data or {}).get("reset") if isinstance(result.data, dict) else None
        reset = reset or rate_limit_reset(get)
        when = f" Try again after {time.strftime('%H:%M UTC', time.gmtime(reset))}." if reset else " Try again later."
        if access == "anonymous":
            return KIND_RATE, (f"GitHub's limit for reads with no login (60 per hour) is used up.{when[:-1]}, or "
                               f"{LOGIN_HINT} for 5,000 per hour. 'ajar demo' works offline. {NO_VERDICT}"), EXIT_RATE
        return KIND_RATE, f"GitHub API rate limit reached.{when} {NO_VERDICT}", EXIT_RATE
    if result.kind == KIND_NETWORK:
        return KIND_NETWORK, f"Could not reach the GitHub API. Check your connection and try again. {NO_VERDICT}", EXIT_NETWORK
    return KIND_GH_ERROR, f"gh failed: {result.error or 'unknown error'}. {NO_VERDICT}", EXIT_OTHER


def failure_from_snapshot(snapshot: dict, repo: str | None, access: str = "gh") -> tuple[str, str, int]:
    """(kind, message, exit code) for a repository that could not be read at all."""
    first = (snapshot.get("unread") or [{}])[0]
    status = first.get("status")
    if status == 404 and access != "gh":
        who = "this token cannot see it" if access == "token" else f"no login was used ({LOGIN_HINT} to check it)"
        return "not_found", f"Repository {repo} was not found, or it is private and {who}. {NO_VERDICT}", EXIT_REPO
    if status == 404:
        return "not_found", f"Repository {repo} was not found, or it is private and this gh account cannot see it. {NO_VERDICT}", EXIT_REPO
    if status in (401, 403, 451):
        return "forbidden", (f"GitHub refused access to {repo} (HTTP {status}). This gh account may lack access, "
                             f"for example because of organization SSO. {NO_VERDICT}"), EXIT_REPO
    if status == 200:
        return "no_default_branch", f"Repository {repo} reports no default branch, so it may be empty. {NO_VERDICT}", EXIT_REPO
    reason = f"HTTP {status}" if status else (first.get("reason") or "unknown error")
    return KIND_GH_ERROR, f"Could not read {repo} ({reason}). {NO_VERDICT}", EXIT_OTHER


def check_snapshot(snapshot: dict, intent: str = DEFAULT_INTENT, repo: str | None = None,
                   access: str = "gh") -> dict:
    """Result for a snapshot already read (or loaded from a saved --json output)."""
    if not analyze(snapshot)["readable"]:
        return build_error(*failure_from_snapshot(snapshot, repo, access), repo, snapshot.get("unread"))
    return build_result(snapshot, intent)


def check_repository(repo: str, intent: str = DEFAULT_INTENT, get=gh_get,
                     on_read_start: Callable[[str], None] | None = None, access: str = "gh") -> dict:
    """Read OWNER/REPO through `get` (read-only) and return the result or the error object.

    `on_read_start` is called with the repository name once the preflight passes, before the
    slow part; the terminal uses it for a progress line. `access` (one of ACCESS_MODES) picks the
    messages; with "token" or "anonymous", a rate limit reached after the repository data was read does
    not stop the read: what was left out is listed as unread (unknown, never safe).
    """
    check = preflight(get)
    if not check.ok and check.kind in FATAL_KINDS:
        return build_error(*failure_from_api(check, repo, get, access), repo)
    if on_read_start:
        on_read_start(repo)
    try:
        snapshot = read_repository(repo, get, limit_is_gap=access != "gh")
    except InvalidRepo as exc:
        return build_error("invalid_repository", str(exc), EXIT_USAGE, repo)
    except ReadStopped as stopped:
        return build_error(*failure_from_api(stopped.result, repo, get, access), repo)
    return check_snapshot(snapshot, intent, repo, access)
