"""Builds web/site/data/panel.json: the 3-AI panel results for the access-request cases the website shows.

  python3 tools/build_site_panel.py           # write the file
  python3 tools/build_site_panel.py --check   # exit 1 if the committed file is out of date

Reads only data/precomputed/panel/<case id>.json (written by tools/run_panel.py --build). The website never
reads data/precomputed directly and never calls an AI. Only the cases below go in: two EXAMPLE requests and
the three historical 2022 XZ analyses. Nothing from the mode 2 files test is included. For historical cases
the conversation text is left out (only the signals' short excerpts and reasons are kept).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PANEL_DIR = ROOT / "data" / "precomputed" / "panel"
OUT = ROOT / "web" / "site" / "data" / "panel.json"
FORMAT = "ajar.site-panel/1"

EXAMPLES = ("example-normal-triage", "example-pressure-fast-publish")
HISTORY = ("xz-2022-both-threads", "xz-2022-java-thread", "xz-2022-patch-thread")
ORDER = ("claude", "gpt", "gemini")
NAMES = {"claude": "Claude Opus 5.5", "gpt": "GPT-5.6 Sol", "gemini": "Gemini 4 Argon"}


def provider_entry(pid: str, raw: dict) -> dict:
    entry = {"id": pid, "name": NAMES[pid], "model_requested": raw.get("model_requested"),
             "answered_by": raw.get("answered_by"), "status": raw["status"], "recorded_at": raw.get("recorded_at")}
    if raw["status"] == "analyzed":
        entry["attention"] = raw["attention"]
        entry["signals"] = [{"type": s["type"], "excerpt": s["excerpt"], "reason": s["reason"]} for s in raw["signals"]]
        entry["looks_normal"] = list(raw.get("looks_normal") or [])
        entry["dropped_signals"] = len(raw.get("dropped_signals") or [])
    else:
        entry["error_kind"] = raw.get("error_kind")
    return entry


def case_entry(case_id: str) -> dict:
    path = PANEL_DIR / f"{case_id}.json"
    raw_bytes = path.read_bytes()
    data = json.loads(raw_bytes)
    case, panel = data["case"], data["panel"]
    historical = case["label"] == "historical"
    # Only when the contributor rule changed the shown level (ajar/review/panel.py).
    lowered = {k: panel[k] for k in ("attention_from_votes", "attention_note") if panel.get(k)}
    return {
        "id": case_id,
        "label": case["label"],
        "kind": "historical" if historical else "example",
        "title": case["title"],
        "request": None if historical else case["text"],
        "verdict": data["verdict"],
        "min_agree": panel["min_agree"],
        **lowered,
        "attention_votes": {pid: panel["attention_votes"].get(pid) for pid in ORDER},
        "signals": [{"type": s["type"], "providers": [p for p in ORDER if p in s["providers"]]} for s in panel["signals"]],
        "providers": [provider_entry(pid, data["providers"][pid]) for pid in ORDER],
        "provenance": {"path": path.relative_to(ROOT).as_posix(), "sha256": hashlib.sha256(raw_bytes).hexdigest()},
    }


def build() -> dict:
    return {
        "format": FORMAT,
        "built_by": "tools/build_site_panel.py",
        "providers": {pid: NAMES[pid] for pid in ORDER},
        "examples": [case_entry(c) for c in EXAMPLES],
        "history": [case_entry(c) for c in HISTORY],
    }


def render(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, indent=1) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare with the committed file, write nothing")
    args = parser.parse_args(argv)
    text = render(build())
    if args.check:
        current = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if current != text:
            print(f"{OUT.relative_to(ROOT)} is out of date: run python3 tools/build_site_panel.py", file=sys.stderr)
            return 1
        print(f"{OUT.relative_to(ROOT)} is up to date")
        return 0
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)} ({len(text)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
