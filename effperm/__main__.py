"""CLI: python3 -m effperm owner/repo [--recommend] [--out DIR] [--snapshot FILE]"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .capabilities import analyze
from .reader import InvalidRepo, read_repository
from .recommend import recommend
from .report import render_analysis, render_recommendation


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="effperm", description="Effective permissions of GitHub roles in a repository (read-only).")
    parser.add_argument("repo", nargs="?", help="owner/repo")
    parser.add_argument("--snapshot", help="analyze a saved snapshot instead of calling the API")
    parser.add_argument("--recommend", action="store_true", help="also generate the recommendation for the fixed request")
    parser.add_argument("--out", help="directory for the snapshot, analysis and recommendation JSON files")
    args = parser.parse_args(argv)
    if bool(args.repo) == bool(args.snapshot):
        parser.error("informe owner/repo ou --snapshot")
    try:
        snapshot = json.loads(Path(args.snapshot).read_text()) if args.snapshot else read_repository(args.repo)
    except InvalidRepo as exc:
        print(exc, file=sys.stderr)
        return 2
    analysis = analyze(snapshot)
    rec = recommend(snapshot) if args.recommend else None
    print(render_analysis(analysis))
    if rec:
        print(render_recommendation(rec))
    if args.out and analysis["readable"]:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        stem = analysis["repo"].replace("/", "__")
        payload = {"snapshot": snapshot, "analysis": analysis}
        if rec:
            payload["recommendation"] = rec
        (out / f"{stem}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    return 0 if analysis["readable"] else 1


if __name__ == "__main__":
    sys.exit(main())
