#!/usr/bin/env python3
"""Recomputes the totals of the 200-repository measurement from 200-repos-anonymized.csv.

    python3 docs/evidence/200_repos_totals.py            # prints the totals
    python3 docs/evidence/200_repos_totals.py --check    # also checks the three claims; exit 1 if one fails

Only the Python standard library. Reads the CSV next to this script (or the path given after the options).
Values in the CSV: yes, no, not_confirmed (could not be read from public data, never counted as safe), and
not_shown (a value left out of that row so that the row cannot point to one repository; never a "yes").
"""
import collections
import csv
import sys
from pathlib import Path

CAPABILITIES = [
    ("create_github_release", "publish a GitHub Release without approval"),
    ("push_default_branch", "push straight to the default branch"),
    ("reach_credential", "reach a secret or credential without approval (read a secret, or run a workflow that uses one)"),
]
CLAIMS = [  # (column, minimum number of "yes" the write-up claims)
    ("create_github_release", 197),
    ("reach_credential", 156),
    ("push_default_branch", 71),
]
BANDS = ["100-999", "1k-4.9k", "5k-20k", ">20k", "not_shown"]
VALUES = ["yes", "no", "not_confirmed", "not_shown"]


def table(rows, title):
    print(title)
    print(f"  {'':<24}" + "".join(f"{v:>15}" for v in VALUES))
    for column, _ in CAPABILITIES:
        counts = collections.Counter(r[column] for r in rows)
        print(f"  {column:<24}" + "".join(f"{counts[v]:>15}" for v in VALUES))


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    path = Path(args[0]) if args else Path(__file__).with_name("200-repos-anonymized.csv")
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    print(f"{path.name}: {len(rows)} rows, {len({r['id'] for r in rows})} distinct ids")
    table(rows, "All repositories")
    for band in BANDS:
        part = [r for r in rows if r["stars_band"] == band]
        if part:
            print()
            table(part, f"Stars {band} ({len(part)} rows)")
    print()
    for column, text in CAPABILITIES:
        yes = sum(1 for r in rows if r[column] == "yes")
        print(f"{yes:>4} of {len(rows)} ({yes / len(rows):.1%}): {text}")
    if "--check" not in argv:
        return 0
    failed = []
    for column, minimum in CLAIMS:
        yes = sum(1 for r in rows if r[column] == "yes")
        status = "ok" if yes >= minimum else "FAIL"
        print(f"claim {column}: at least {minimum} -> {yes} {status}")
        if yes < minimum:
            failed.append(column)
    if len(rows) != 200:
        failed.append("rows")
        print(f"FAIL: expected 200 rows, found {len(rows)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
