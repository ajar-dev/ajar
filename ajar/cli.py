"""Command line: `check OWNER/REPO` (reads only: through `gh api`, or, without gh's login, GitHub's REST API with
a token variable or with no token; see ajar/access.py), `review`, and `apply`/`undo`, which write
only after the maintainer types the exact confirmation, and only what the plan shows.

The command name comes from how it was invoked, so `[project.scripts]` in pyproject.toml is
the only place that defines it.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from .core import EXIT_OK, EXIT_OTHER, EXIT_USAGE, NO_VERDICT, check_repository, check_snapshot
from .output import build_error
from .recommend import DEFAULT_INTENT, INTENTS
from .report import render_check, render_short, sanitize


def command_name(argv0: str, platform: str, executable: str, which=shutil.which) -> str:
    """The command to show in suggestions, so that it works on the system in use.

    Windows: `python -m ajar`, because ajar.exe (like pip.exe) can be blocked by Smart App Control and the
    scripts folder is often not on PATH. Elsewhere: the installed command (`ajar`), or, when run as a module, the
    Python executable that is running, by name when PATH finds it (`python3 -m ajar`)."""
    name = Path(argv0).name if argv0 else ""
    if platform.startswith("win"):
        return "python -m ajar"
    if name not in ("", "__main__.py", "-c"):
        return name
    python = Path(executable).name if executable else ""
    return f"{python if python and which(python) else 'python3'} -m ajar"


def _prog() -> str:
    return command_name(sys.argv[0] if sys.argv else "", sys.platform, sys.executable)


def _parser() -> argparse.ArgumentParser:
    from . import __version__
    parser = argparse.ArgumentParser(prog=_prog(), description="Read a repository's configuration and report what each "
                                     "GitHub role can effectively do. check and review only read; apply and undo "
                                     "change settings only after you type the confirmation.")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True, metavar="{check,demo,review,apply,undo}")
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
    demo = commands.add_parser("demo", help="the check before and after the fix, from recorded data (no network, no token)",
                               description="Show what check prints for the sandbox demo repository, where write reaches the "
                               "release secret, and then for the same repository after ajar apply added the "
                               "protections. Uses two recorded reads shipped with the package: no network, no token.")
    demo.add_argument("--details", action="store_true", help="print the full reports, as check --details does")
    review = commands.add_parser(
        "review", help="point out takeover patterns in a conversation that asks for access (AI)",
        description="Read the conversation in which someone asks for access and point out patterns seen in past "
        "project takeovers. It talks about the request, never about the person. Without --live it uses only "
        "recorded answers and sends nothing.")
    review.add_argument("source", metavar="SOURCE",
                        help="a GitHub issue, pull request or discussion link, a text file, or - to read stdin")
    review.add_argument("--live", action="store_true",
                        help="call the AI provider when there is no recorded answer (costs money; refused once "
                        "the spending ledger reaches its limit)")
    review.add_argument("--provider", choices=["claude", "gpt", "gemini"], default="claude",
                        help="which AI answers: claude (Anthropic), gpt (OpenAI) or gemini (through OpenRouter)")
    review.add_argument("--json", action="store_true", help="print the complete result as JSON")
    apply = commands.add_parser(
        "apply", help="apply the recommended protections, after you type the confirmation",
        description="Apply the protections the check recommends for OWNER/REPO: rulesets for the default branch and "
        "version tags, an environment with you as required reviewer, and (asked separately) immutable releases. "
        "Shows the plan and asks you to type the exact confirmation; anything else cancels. Never touches "
        "workflow files or secrets. Writes an undo file and prints the undo command.")
    apply.add_argument("repo", metavar="OWNER/REPO")
    apply.add_argument("--plan", action="store_true", help="only show what would be done; change nothing")
    apply.add_argument("--intent", choices=list(INTENTS), default=DEFAULT_INTENT,
                       help="the same intent as check (it decides the recommended role)")
    undo = commands.add_parser("undo", help="revert what one apply did, after you type the confirmation",
                               description="Show what FILE (written by apply) would revert, ask you to type the "
                               "exact confirmation, and revert only what Ajar created or changed.")
    undo.add_argument("file", metavar="FILE", help="the undo file that apply printed")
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


def _spent_line(provider: str = "claude") -> str:
    from .review.spend import SpendError, ledger_for
    ledger = ledger_for(provider)
    try:
        return f"Spent so far: US$ {ledger.total():.4f} of US$ {ledger.limit_usd:.2f}."
    except SpendError as exc:
        return str(exc)


def _run_review(args) -> int:
    from .review.core import review_source
    from .review.providers import PROVIDERS
    from .review.render import render_review
    from .review.spend import ledger_for
    provider = PROVIDERS[args.provider]()
    stdin_text = sys.stdin.read() if args.source == "-" else None
    result = review_source(args.source, provider, stdin_text=stdin_text, live=args.live, ledger=ledger_for(args.provider),
                           purpose=f"cli:{args.provider}")
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    if not result["ok"]:
        print(sanitize(result["error"]["message"]), file=sys.stderr)
    elif not args.json:
        print(render_review(result))
    print(_spent_line(args.provider), file=sys.stderr if args.json or not result["ok"] else sys.stdout)
    return result["error"]["exit_code"] if not result["ok"] else EXIT_OK


def _ask(prompt: str) -> str:
    """One typed answer; end of input counts as no answer."""
    try:
        answer = input(prompt)
    except EOFError:
        print()
        return ""
    return answer[:-1] if answer.endswith("\r") else answer


def _run_apply(args) -> int:
    from . import apply as ap
    from .apply_report import (IMMUTABLE_WARNING, confirm_prompt, immutable_prompt, render_applied, render_compare,
                               render_failure, render_manual, render_plan)
    from .state import UndoFile, display, save_patch
    prog = _prog()
    plan = ap.prepare(args.repo, args.intent, on_read_start=_progress if sys.stderr.isatty() else None)
    if not plan["ok"]:
        print(sanitize(plan["error"]["message"]), file=sys.stderr)
        return plan["error"]["exit_code"]
    print(render_plan(plan))
    if args.plan:
        print("\nNothing was changed (--plan).")
        return EXIT_OK
    if not plan["steps"] and not plan["immutable"]:
        print("\nNothing to apply.")
        return EXIT_OK
    print()
    if plan["steps"] and _ask(confirm_prompt(plan)) != ap.confirm_text(args.repo):
        print("Cancelled. Nothing was changed.")
        return ap.EXIT_CANCELLED
    send = ap.sender(args.repo)
    undo_file = UndoFile.new(args.repo)
    undo_cmd = f"{prog} undo {display(undo_file.path)}"
    record = ap.execute(ap.new_record(plan), plan["steps"], send, undo_file.save)
    if not record["failed"] and plan["immutable"]:
        print(f"\n{IMMUTABLE_WARNING}")
        if _ask(immutable_prompt()) == ap.IMMUTABLE_CONFIRM:
            record = ap.execute(record, [plan["immutable"]], send, undo_file.save)
        else:
            print("Immutable releases left off; the rest stays applied.")
    record = ap.finish(record, undo_file.save)
    print()
    if record["failed"]:
        print("\n".join(render_failure(record, display(undo_file.path), prog)))
        return ap.EXIT_WRITE_FAILED
    if not record["actions"]:
        print("Nothing was changed.")
        return EXIT_OK
    print("\n".join(render_applied(record)))
    if plan.get("not_on_plan"):
        print("Not applied (not available on this GitHub plan here): "
              + ", ".join(sanitize(item["name"]) for item in plan["not_on_plan"]) + ".")
    print(f"Undo file: {display(undo_file.path)}")
    applied_env = any(a["type"] == "environment" for a in record["actions"])
    if ap.manual_left(plan["manual"]):
        patch = plan["manual"]["patch"]["text"]
        patch_path = display(save_patch(args.repo, patch)) if patch else None
        print()
        print("\n".join(render_manual(plan["manual"], patch_path)))
    after = check_repository(args.repo, args.intent)
    print()
    if after["ok"]:
        print("\n".join(render_compare(ap.compare(plan["before"], after, plan["manual"], applied_env))))
    else:
        print(f"Could not run the check again: {sanitize(after['error']['message'])}")
    print(f"\nTo undo: {undo_cmd}")
    return EXIT_OK


def _run_undo(args) -> int:
    from . import apply as ap
    from .apply_report import render_undo_plan, render_undo_result, undo_prompt
    from .state import UndoFile
    undo_file = UndoFile(Path(args.file).expanduser())
    try:
        record = ap.validate_record(undo_file.load())
    except (OSError, ValueError) as exc:
        print(sanitize(f"Could not use {args.file}: {exc}. Nothing was changed."), file=sys.stderr)
        return EXIT_USAGE
    if record.get("undone_at"):
        print(f"Everything in this file was already undone ({record['undone_at']}). Nothing to do.")
        return EXIT_OK
    access = ap.check_access(record["repo"])
    if not access["ok"]:
        print(sanitize(access["error"]["message"]), file=sys.stderr)
        return access["error"]["exit_code"]
    plan = ap.plan_undo(record)
    print(render_undo_plan(plan))
    if plan["steps"]:
        print()
        if _ask(undo_prompt(plan)) != ap.undo_confirm_text(record["repo"]):
            print("Cancelled. Nothing was changed.")
            return ap.EXIT_CANCELLED
    record = ap.execute_undo(record, plan, ap.sender(record["repo"]), undo_file.save)
    print()
    print("\n".join(render_undo_result(record)))
    print(f"To see the report now: {_prog()} check {record['repo']}")
    return ap.EXIT_WRITE_FAILED if record.get("undo_failed") else EXIT_OK


def _run_demo(args) -> int:
    from . import demo
    print(demo.banner(_prog()))
    render = render_check if args.details else render_short
    for command, result in demo.results(_prog()):
        print()
        name = demo.repo()
        print(command.replace(" check " + name, " check " + name + (" --details" if args.details else ""), 1))
        print(render(result))
    return EXIT_OK


def _run(args) -> int:
    if args.command == "demo":
        return _run_demo(args)
    if args.command == "review":
        return _run_review(args)
    if args.command == "apply":
        return _run_apply(args)
    if args.command == "undo":
        return _run_undo(args)
    if args.snapshot:
        try:
            snapshot = _load_snapshot(args.snapshot)
        except (OSError, ValueError) as exc:
            return _emit_error(args, "bad_snapshot", f"Could not load snapshot {args.snapshot}: {exc}", EXIT_USAGE)
        result = check_snapshot(snapshot, args.intent, args.repo)
    else:
        from .access import pick
        show_progress = not args.json and sys.stderr.isatty()
        access = pick()
        if access.note:
            print(sanitize(access.note), file=sys.stderr)
        result = check_repository(args.repo, args.intent, get=access.get,
                                  on_read_start=_progress if show_progress else None, access=access.mode)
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
    if args.command == "check" and bool(args.repo) == bool(args.snapshot):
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
        return _emit_error(args, "internal_error", f"Internal error ({type(exc).__name__}). {NO_VERDICT}", EXIT_OTHER,
                           getattr(args, "repo", None))
