"""Run the fixed cases through the request review and show how each one did, plus the spending so far.

  python3 tools/run_cases.py                  # recorded answers only, sends nothing
  .venv/bin/python tools/run_cases.py --live  # calls Claude for cases without a recording (costs money)
  python3 tools/run_cases.py --case ID        # one case (repeatable)
  python3 tools/run_cases.py --precompute     # save the final results to data/precomputed/ (recordings only)
  python3 tools/run_cases.py --prune          # delete conversation recordings no current case uses
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from effperm.review.cases import PRECOMPUTED_DIR, check_expectations, load_cases  # noqa: E402
from effperm.review.core import conversation_task, review_request  # noqa: E402
from effperm.review.providers import ClaudeProvider  # noqa: E402
from effperm.review.recordings import RecordStore  # noqa: E402
from effperm.review.render import render_review  # noqa: E402
from effperm.review.spend import Ledger, SpendError  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--case", action="append", default=[])
    parser.add_argument("--precompute", action="store_true")
    parser.add_argument("--prune", action="store_true")
    parser.add_argument("--show", action="store_true", help="print the full review of each case")
    args = parser.parse_args()
    if args.live and (args.precompute or args.prune):
        parser.error("--precompute and --prune only use recordings")

    provider, store, ledger = ClaudeProvider(), RecordStore(), Ledger()
    cases = [c for c in load_cases() if not args.case or c.id in args.case]
    if args.prune:
        keep = {conversation_task(c.request()).fingerprint(provider.name, provider.model) for c in load_cases()}
        removed = 0
        for path in sorted((store.directory / provider.name).glob("*.json")):
            if json.loads(path.read_text())["task_kind"] == "conversation" and path.stem not in keep:
                path.unlink()
                removed += 1
        print(f"Removed {removed} recording(s) no current case uses.")
        return 0

    failed, round_cost = 0, 0.0
    for case in cases:
        result = review_request(case.request(), provider, store=store, live=args.live, ledger=ledger,
                                purpose=f"case:{case.id}")
        round_cost += result.get("cost_usd", 0.0)
        failures = check_expectations(result, case.expect)
        failed += bool(failures)
        if result["ok"]:
            types = ", ".join(s["type"] for s in result["analysis"]["signals"]) or "no signals"
            how = "live" if result["recording"]["live"] else "recorded"
            print(f"{'ok  ' if not failures else 'FAIL'} {case.id} [{case.label}] {result['analysis']['attention']}: "
                  f"{types} ({how}, US$ {result['cost_usd']:.4f})")
            if result["dropped_signals"]:
                print(f"     dropped: {len(result['dropped_signals'])} (excerpt not in the conversation)")
        else:
            print(f"FAIL {case.id} [{case.label}]: {result['error']['kind']}: {result['error']['message']}")
            if result["error"]["kind"] == "budget":
                break
        for failure in failures:
            print(f"     - {failure}")
        if args.show and result["ok"]:
            print("\n".join("     " + line for line in render_review(result).splitlines()))
        if args.precompute:
            if not result["ok"]:
                print("     not saved: no valid recorded answer")
                continue
            PRECOMPUTED_DIR.mkdir(parents=True, exist_ok=True)
            saved = {"case": {"id": case.id, "label": case.label, "title": case.title, "sources": list(case.sources),
                              "text": case.text}, "result": result}
            (PRECOMPUTED_DIR / f"{case.id}.json").write_text(json.dumps(saved, indent=2, ensure_ascii=False) + "\n",
                                                             encoding="utf-8")
    print(f"{len(cases) - failed}/{len(cases)} cases as expected. This round: US$ {round_cost:.4f}.")
    try:
        print(f"Spent so far: US$ {ledger.total():.4f} of US$ {ledger.limit_usd:.2f}.")
    except SpendError as exc:
        print(exc)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
