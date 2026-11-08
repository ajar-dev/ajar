"""Command line: `check OWNER/REPO`. Reads only, and only through `gh api`.

The command name comes from how it was invoked, so `[project.scripts]` in pyproject.toml is
the only place that defines it.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .core import EXIT_OK, EXIT_OTHER, EXIT_USAGE, NO_VERDICT, check_repository, check_snapshot
from .output import build_error
from .recommend import DEFAULT_INTENT, INTENTS
from .report import render_check, render_short, sanitize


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
    form = check.add_mutually_exclusive_group()
    form.add_argument("--details", action="store_true",
                      help="print the full report, with the evidence (file:line, endpoints, docs) behind each line")
    form.add_argument("--json", action="store_true", help="print the complete result as JSON (see docs/json-output.md)")
    check.add_argument("--snapshot", metavar="FILE", help="analyze a saved snapshot instead of calling GitHub")
    return parser


def _emit_error(args, kind: str, message: str, code: int, repo=None, unread=None) -> int:
    if getattr(args, "json", False):
        print(json.dumps(build_error(kind, message, code, repo, unread), indent=2))
    print(sanitize(message), file=sys.stderr)
    return code


def _load_snapshot(path: str) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return data["snapshot"] if isinstance(data, dict) and "snapshot" in data else data


def _progress(repo: str) -> None:
    print(f"Reading {repo} (read-only)...", file=sys.stderr)


def _run(args) -> int:
    if args.snapshot:
        try:
            snapshot = _load_snapshot(args.snapshot)
        except (OSError, ValueError) as exc:
            return _emit_error(args, "bad_snapshot", f"Could not load snapshot {args.snapshot}: {exc}", EXIT_USAGE)
        result = check_snapshot(snapshot, args.intent, args.repo)
    else:
        show_progress = not args.json and sys.stderr.isatty()
        result = check_repository(args.repo, args.intent, on_read_start=_progress if show_progress else None)
    if not result["ok"]:
        error = result["error"]
        if args.json:
            print(json.dumps(result, indent=2))
        print(sanitize(error["message"]), file=sys.stderr)
        return error["exit_code"]
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(render_check(result) if args.details else render_short(result))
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
