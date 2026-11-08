"""Command line: `check OWNER/REPO`. Reads only, and only through `gh api`.

The command name comes from how it was invoked, so `[project.scripts]` in pyproject.toml is
the only place that defines it.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from .api import (FATAL_KINDS, GH_INSTALL_URL, KIND_AUTH, KIND_GH_ERROR, KIND_MISSING, KIND_NETWORK, KIND_OUTDATED,
                  KIND_RATE, ApiResult, ReadStopped, preflight, rate_limit_reset)
from .capabilities import analyze
from .output import build_error, build_result
from .reader import InvalidRepo, read_repository
from .recommend import DEFAULT_INTENT, INTENTS
from .report import render_check, sanitize

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_GH = 3
EXIT_REPO = 4
EXIT_RATE = 5
EXIT_NETWORK = 6
EXIT_OTHER = 7
NO_VERDICT = "Nothing was concluded about this repository."


def _prog() -> str:
    name = Path(sys.argv[0]).name if sys.argv and sys.argv[0] else ""
    return "python3 -m effperm" if name in ("", "__main__.py", "-c") else name


def _parser() -> argparse.ArgumentParser:
    from . import __version__
    parser = argparse.ArgumentParser(prog=_prog(), description="Read a repository's configuration and report what each "
                                     "GitHub role can effectively do. Read-only: it never changes anything.")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True, metavar="check")
    check = commands.add_parser("check", help="report roles, recommendation, protections and what could not be read",
                                description="Report what each role can do in OWNER/REPO, the smallest role for the "
                                "intent, the protections that reduce its risk, and what could not be read.")
    check.add_argument("repo", nargs="?", metavar="OWNER/REPO")
    check.add_argument("--intent", choices=list(INTENTS), default=DEFAULT_INTENT,
                       help="; ".join(f"{name}: {data['description']}" for name, data in INTENTS.items()))
    check.add_argument("--json", action="store_true", help="print the complete result as JSON (see docs/json-output.md)")
    check.add_argument("--snapshot", metavar="FILE", help="analyze a saved snapshot instead of calling GitHub")
    return parser


def _failure_from_api(result: ApiResult, repo: str | None) -> tuple[str, str, int]:
    """(kind, message, exit code) for a failure that stops the read."""
    if result.kind == KIND_MISSING:
        return KIND_MISSING, f"GitHub CLI (gh) was not found. Install it from {GH_INSTALL_URL}, then run: gh auth login", EXIT_GH
    if result.kind == KIND_AUTH:
        return KIND_AUTH, "gh is not logged in. Run: gh auth login", EXIT_GH
    if result.kind == KIND_OUTDATED:
        return KIND_OUTDATED, f"This version of gh is too old. Update it: {GH_INSTALL_URL}", EXIT_GH
    if result.kind == KIND_RATE:
        reset = (result.data or {}).get("reset") if isinstance(result.data, dict) else None
        reset = reset or rate_limit_reset()
        when = f" Try again after {time.strftime('%H:%M UTC', time.gmtime(reset))}." if reset else " Try again later."
        return KIND_RATE, f"GitHub API rate limit reached.{when} {NO_VERDICT}", EXIT_RATE
    if result.kind == KIND_NETWORK:
        return KIND_NETWORK, f"Could not reach the GitHub API. Check your connection and try again. {NO_VERDICT}", EXIT_NETWORK
    return KIND_GH_ERROR, f"gh failed: {result.error or 'unknown error'}. {NO_VERDICT}", EXIT_OTHER


def _failure_from_snapshot(snapshot: dict, repo: str | None) -> tuple[str, str, int]:
    """(kind, message, exit code) for a repository that could not be read at all."""
    first = (snapshot.get("unread") or [{}])[0]
    status = first.get("status")
    if status == 404:
        return "not_found", f"Repository {repo} was not found, or it is private and this gh account cannot see it. {NO_VERDICT}", EXIT_REPO
    if status in (401, 403, 451):
        return "forbidden", (f"GitHub refused access to {repo} (HTTP {status}). This gh account may lack access, "
                             f"for example because of organization SSO. {NO_VERDICT}"), EXIT_REPO
    if status == 200:
        return "no_default_branch", f"Repository {repo} reports no default branch, so it may be empty. {NO_VERDICT}", EXIT_REPO
    reason = f"HTTP {status}" if status else (first.get("reason") or "unknown error")
    return KIND_GH_ERROR, f"Could not read {repo} ({reason}). {NO_VERDICT}", EXIT_OTHER


def _emit_error(args, kind: str, message: str, code: int, repo=None, unread=None) -> int:
    if getattr(args, "json", False):
        print(json.dumps(build_error(kind, message, code, repo, unread), indent=2))
    print(sanitize(message), file=sys.stderr)
    return code


def _load_snapshot(path: str) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return data["snapshot"] if isinstance(data, dict) and "snapshot" in data else data


def _run(args) -> int:
    if args.snapshot:
        try:
            snapshot = _load_snapshot(args.snapshot)
        except (OSError, ValueError) as exc:
            return _emit_error(args, "bad_snapshot", f"Could not load snapshot {args.snapshot}: {exc}", EXIT_USAGE)
    else:
        check = preflight()
        if not check.ok and check.kind in FATAL_KINDS:
            return _emit_error(args, *_failure_from_api(check, args.repo), args.repo)
        if not args.json and sys.stderr.isatty():
            print(f"Reading {args.repo} (read-only)...", file=sys.stderr)
        try:
            snapshot = read_repository(args.repo)
        except InvalidRepo as exc:
            return _emit_error(args, "invalid_repository", str(exc), EXIT_USAGE, args.repo)
        except ReadStopped as stopped:
            return _emit_error(args, *_failure_from_api(stopped.result, args.repo), args.repo)
    if not analyze(snapshot)["readable"]:
        return _emit_error(args, *_failure_from_snapshot(snapshot, args.repo), args.repo, snapshot.get("unread"))
    result = build_result(snapshot, args.intent)
    print(json.dumps(result, indent=2) if args.json else render_check(result))
    return EXIT_OK


def main(argv=None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if bool(args.repo) == bool(args.snapshot):
        parser.error("give OWNER/REPO or --snapshot FILE")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    try:
        return _run(args)
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:  # for example, piping into `head`
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return EXIT_OK
    except Exception as exc:  # the last line of defense: no traceback, and never a verdict
        return _emit_error(args, "internal_error", f"Internal error ({type(exc).__name__}). {NO_VERDICT}", EXIT_OTHER, args.repo)
