#!/usr/bin/env python3
"""Recounts the saved 3-AI panel answers from data/precomputed/panel/ (standard library only, no network).

    python3 docs/evidence/panel_cases_summary.py

1. Conversation cases: for each case with a written expectation, is the panel's level one of the expected levels?
   27 of the 30 are examples written for the project (so they measure little), 3 are public 2022 messages of the xz
   case. For the 20 hard cases the expectation was written first and its hash is pinned in a test. The 3 cases of the
   author's own examples have no expectation and are not counted.
2. File check (experimental): the votes on the 8 files of the blind test. Which item is which is kept outside the
   repository; only its hash is public (docs/mode2-blind-test.md).
"""
import collections
import json
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[2] / "data" / "precomputed" / "panel"
index = json.loads((root / "index.json").read_text(encoding="utf-8"))
counted = [c for c in index["cases"] if c["expected_attention"]]
ok = [c for c in counted if c["verdict"] in c["expected_attention"]]
print(f"{len(ok)} of {len(counted)} cases with an expectation: the panel level is one of the expected levels")
print("by kind:", dict(collections.Counter(c["label"] for c in counted)))
print("panel levels:", dict(collections.Counter(c["verdict"] for c in counted)))
for c in counted:
    if c not in ok:
        print("outside the expectation:", c["id"], c["verdict"], c["expected_attention"])

files = json.loads((root / "mode2-blind.json").read_text(encoding="utf-8"))["items"]
flagged = [i["label"] for i in files if i["verdict"] == "flagged"]
print(f"file check: {len(files)} items, flagged by the panel: {len(flagged)} ({', '.join(flagged)})")
for i in files:
    print(f"  {i['label']}: {i['verdict']:<11} " + " ".join(f"{k}={v}" for k, v in i["votes"].items()))
sys.exit(0 if len(ok) == len(counted) else 1)
