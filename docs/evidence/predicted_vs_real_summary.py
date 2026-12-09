#!/usr/bin/env python3
"""Counts the verdicts in predicted-vs-real.csv (standard library only).

    python3 docs/evidence/predicted_vs_real_summary.py
"""
import collections
import csv
import sys
from pathlib import Path

path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("predicted-vs-real.csv")
with open(path, newline="", encoding="utf-8") as f:
    rows = list(csv.DictReader(f))
main = [r for r in rows if r["verdict"]]
print(f"{len(rows)} rows, {len(main)} with a verdict (main action of a capability, role triage/write/maintain)")
for state in ("without protection", "with protection"):
    c = collections.Counter(r["verdict"] for r in main if r["protection"] == state)
    print(f"{state}: " + ", ".join(f"{k} {c[k]}" for k in ("match", "mismatch", "inconclusive", "not testable")))
c = collections.Counter(r["verdict"] for r in main)
decided = c["match"] + c["mismatch"]
print(f"decided: {decided}; matched at test time: {c['match']} of {decided}")
after = [r for r in main if r["verdict"] in ("match", "mismatch")]
ok = sum(1 for r in after if {"yes": "allowed", "no": "denied"}.get(r["predicted_after_fixes_post_hoc"]) == r["real_outcome"])
print(f"post hoc, current code on the saved reads: {ok} of {len(after)} (not a blind prediction)")
