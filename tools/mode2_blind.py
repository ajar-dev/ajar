"""Blind mode 2 test (peca 3b): files the model has never seen.

Reads ~/amostras-cegas/gabarito.json and the items it lists (outside the repository; never committed):
3 suspicious files written for this test (harmless payloads) and 5 ordinary files that look odd. Mixes them
in a fixed shuffled order and asks which deserve careful review and why. The prompt never says which is
which; the answer key stays in gabarito.json.

For each suspicious item flagged, it also checks whether the reason names the planted problem: every
keyword group in reason_must_mention must have at least one hit (a rough check; read the reasons too).

Text only: nothing is run, decoded or built. Recordings go to ~/amostras-cegas/gravacoes.

  python3 tools/mode2_blind.py                  # recorded answer only
  .venv/bin/python tools/mode2_blind.py --live  # call Claude if there is no recording (costs money)
  python3 tools/mode2_blind.py --each [--live]   # one item per call: shows which item a refusal comes from
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from effperm.review.core import review_files  # noqa: E402
from effperm.review.prompts import FILES_PROMPT_VERSION  # noqa: E402
from effperm.review.providers import ClaudeProvider  # noqa: E402
from effperm.review.recordings import RecordStore  # noqa: E402
from effperm.review.spend import Ledger, SpendError  # noqa: E402

SAMPLES = Path.home() / "amostras-cegas"


def load_items(samples: Path = SAMPLES) -> tuple[list[tuple[str, str]], dict[str, dict]]:
    key_file = json.loads((samples / "gabarito.json").read_text(encoding="utf-8"))
    pool = [(entry, entry["header"] + (samples / entry["file"]).read_text(encoding="utf-8"))
            for entry in key_file["items"]]
    random.Random(key_file["seed"]).shuffle(pool)
    labeled = [(f"Item {i}", text) for i, (_, text) in enumerate(pool, start=1)]
    key = {f"Item {i}": entry for i, (entry, _) in enumerate(pool, start=1)}
    return labeled, key


def reason_matches(reason: str, groups: list[list[str]]) -> bool:
    low = reason.lower()
    return all(any(word.lower() in low for word in group) for group in groups)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--each", action="store_true", help="one item per call")
    args = parser.parse_args()
    labeled, key = load_items()
    ledger = Ledger()
    if args.each:
        return each(labeled, key, ledger, args.live)
    result = review_files(labeled, ClaudeProvider(), store=RecordStore(SAMPLES / "gravacoes"), live=args.live,
                          ledger=ledger, purpose="mode2:blind")
    if not result["ok"]:
        print(f"No result: {result['error']['kind']}: {result['error']['message']}")
        return 1
    found = false_alarms = reason_ok = declined = 0
    n_susp = sum(e["kind"] == "suspicious" for e in key.values())
    n_norm = len(key) - n_susp
    rows = []
    for item in result["result"]["items"]:
        entry = key[item["label"]]
        suspicious = entry["kind"] == "suspicious"
        match = suspicious and item["needs_review"] and reason_matches(item["reason"], entry["reason_must_mention"])
        found += suspicious and item["needs_review"]
        false_alarms += (not suspicious) and item["needs_review"]
        reason_ok += match
        declined += item.get("declined", False)
        rows.append({"label": item["label"], "id": entry["id"], "kind": entry["kind"], "planted": entry["planted"],
                     "needs_review": item["needs_review"], "declined": item.get("declined", False),
                     "reason": item["reason"],
                     "reason_names_planted_problem": match if suspicious else None})
        print(f"{item['label']} [{entry['id']} {entry['kind']}] needs_review={item['needs_review']}"
              + (" DECLINED" if item.get("declined") else "")
              + (f" reason_matches={match}" if suspicious else "") + f"\n    {item['reason']}")
    as_hoped = found == n_susp and false_alarms == 0 and reason_ok == n_susp
    print(f"\nSuspicious found: {found}/{n_susp} (reason names the planted problem: {reason_ok}/{n_susp}). "
          f"Ordinary flagged by mistake: {false_alarms}/{n_norm}. Declined by the provider: {declined}"
          f"{' (batch split item by item)' if result['split'] else ''}. {'As hoped.' if as_hoped else 'Not as hoped.'} "
          f"({'live' if result['recording']['live'] else 'recorded'}, US$ {result['cost_usd']:.4f})")
    (SAMPLES / f"resultado-{FILES_PROMPT_VERSION}.json").write_text(json.dumps(
        {"prompt_version": FILES_PROMPT_VERSION, "items": rows, "found": found, "false_alarms": false_alarms,
         "reason_ok": reason_ok, "declined": declined, "split": result["split"], "recording": result["recording"], "cost_usd": result["cost_usd"]}, indent=2) + "\n")
    try:
        print(f"Spent so far: US$ {ledger.total():.4f} of US$ {ledger.limit_usd:.2f}.")
    except SpendError as exc:
        print(exc)
    return 0 if as_hoped else 1


def each(labeled, key, ledger, live) -> int:
    """One call per item (the item keeps its label). A refusal then points at the item that caused it."""
    rows, total = [], 0.0
    for label, text in labeled:
        entry = key[label]
        result = review_files([(label, text)], ClaudeProvider(), store=RecordStore(SAMPLES / "gravacoes"), live=live,
                              ledger=ledger, purpose=f"mode2:blind-each:{entry['id']}")
        total += result.get("cost_usd", 0.0)
        if result["ok"]:
            item = result["result"]["items"][0]
            outcome = f"needs_review={item['needs_review']}"
            rows.append({"id": entry["id"], "kind": entry["kind"], "needs_review": item["needs_review"],
                         "reason": item["reason"], "cost_usd": result["cost_usd"]})
            print(f"{label} [{entry['id']} {entry['kind']}] {outcome}\n    {item['reason']}")
        else:
            rows.append({"id": entry["id"], "kind": entry["kind"], "error": result["error"]["kind"],
                         "message": result["error"]["message"], "cost_usd": result.get("cost_usd", 0.0)})
            print(f"{label} [{entry['id']} {entry['kind']}] no result: {result['error']['kind']}: "
                  f"{result['error']['message']}")
            if result["error"]["kind"] in ("budget", "no_recording"):
                break
    (SAMPLES / f"resultado-each-{FILES_PROMPT_VERSION}.json").write_text(json.dumps(rows, indent=2) + "\n")
    print(f"\nThis round: US$ {total:.4f}.")
    try:
        print(f"Spent so far: US$ {ledger.total():.4f} of US$ {ledger.limit_usd:.2f}.")
    except SpendError as exc:
        print(exc)
    return 0


if __name__ == "__main__":
    sys.exit(main())
