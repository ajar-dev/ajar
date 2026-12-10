#!/usr/bin/env python3
"""Counts the verdicts in predicted-vs-real.csv and predicted-vs-real-2.csv (standard library only).

    python3 docs/evidence/predicted_vs_real_summary.py              # both repositories, each one and the sum
    python3 docs/evidence/predicted_vs_real_summary.py FILE.csv     # one file
"""
import collections
import csv
import sys
from pathlib import Path

HERE = Path(__file__).parent
FILES = [("ajar-dev/demo-sandbox", HERE / "predicted-vs-real.csv"), ("ajar-dev/demo-sandbox-2", HERE / "predicted-vs-real-2.csv")]
KINDS = ("match", "mismatch", "inconclusive", "not testable")


def load(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def block(name, rows):
    main = [r for r in rows if r["verdict"]]
    print(f"== {name}: {len(rows)} rows, {len(main)} with a verdict (main action of a capability, role triage/write/maintain)")
    states = list(dict.fromkeys(r["protection"] for r in main))
    for state in states:
        c = collections.Counter(r["verdict"] for r in main if r["protection"] == state)
        print(f"{state}: " + ", ".join(f"{k} {c[k]}" for k in KINDS))
    c = collections.Counter(r["verdict"] for r in main)
    decided = c["match"] + c["mismatch"]
    print(f"decided: {decided}; matched at test time: {c['match']} of {decided}")
    after = [r for r in main if r["verdict"] in ("match", "mismatch")]
    ok = sum(1 for r in after if {"yes": "allowed", "no": "denied"}.get(r["predicted_after_fixes_post_hoc"]) == r["real_outcome"])
    print(f"post hoc, current code on the saved reads: {ok} of {len(after)} (not a blind prediction)")
    return c, ok, len(after)


if len(sys.argv) > 1:
    block(sys.argv[1], load(sys.argv[1]))
    sys.exit(0)

total, post, post_n = collections.Counter(), 0, 0
for name, path in FILES:
    c, ok, n = block(name, load(path))
    total.update(c)
    post += ok
    post_n += n
    print()
decided = total["match"] + total["mismatch"]
print(f"== both repositories together: {', '.join(f'{k} {total[k]}' for k in KINDS)}")
print(f"decided: {decided}; matched at test time: {total['match']} of {decided}")
print(f"post hoc, current code on the saved reads: {post} of {post_n} (not a blind prediction)")
