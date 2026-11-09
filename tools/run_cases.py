"""Run the case sets through the request review and show how each one did, plus the spending so far.

Sets: 3a (data/cases, the default), hard (data/cases-hard, peca 3b), murilo (data/cases-murilo/*.txt, no
expected answer: only what the review said is printed and saved), all (the three).

  python3 tools/run_cases.py [--set 3a|hard|murilo|all]   # recorded answers only, sends nothing
  .venv/bin/python tools/run_cases.py --set all --live     # calls Claude for cases without a recording (costs money)
  python3 tools/run_cases.py --case ID                     # one case (repeatable; searches every set)
  python3 tools/run_cases.py --set all --precompute        # save final results to data/precomputed/ (recordings only)
  python3 tools/run_cases.py --prune                       # delete conversation recordings no current case uses
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from effperm.review.cases import (MURILO_DIR, PRECOMPUTED_DIR, check_expectations, load_set,  # noqa: E402
                                  outcome)
from effperm.review.core import conversation_task, review_request  # noqa: E402
from effperm.review.providers import ClaudeProvider  # noqa: E402
from effperm.review.recordings import RecordStore  # noqa: E402
from effperm.review.render import render_review  # noqa: E402
from effperm.review.spend import Ledger, SpendError  # noqa: E402

SETS = ("3a", "hard", "murilo")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--set", choices=SETS + ("all",), default=None)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--case", action="append", default=[])
    parser.add_argument("--precompute", action="store_true")
    parser.add_argument("--prune", action="store_true")
    parser.add_argument("--show", action="store_true", help="print the full review of each case")
    args = parser.parse_args()
    if args.live and (args.precompute or args.prune):
        parser.error("--precompute and --prune only use recordings")

    provider, store, ledger = ClaudeProvider(), RecordStore(), Ledger()
    if args.prune:
        keep = {conversation_task(c.request()).fingerprint(provider.name, provider.model)
                for name in SETS for c in load_set(name)}
        removed = 0
        for path in sorted((store.directory / provider.name).glob("*.json")):
            if json.loads(path.read_text())["task_kind"] == "conversation" and path.stem not in keep:
                path.unlink()
                removed += 1
        print(f"Removed {removed} recording(s) no current case uses.")
        return 0

    chosen = SETS if args.set == "all" or (args.case and not args.set) else (args.set or "3a",)
    cases = [c for name in chosen for c in load_set(name) if not args.case or c.id in args.case]
    if not cases:
        print("No cases to run." + (" (data/cases-murilo has no .txt files.)" if "murilo" in chosen else ""))
        return 0

    failed, round_cost, tally = 0, 0.0, Counter()
    for case in cases:
        result = review_request(case.request(), provider, store=store, live=args.live, ledger=ledger,
                                purpose=f"case:{case.id}")
        round_cost += result.get("cost_usd", 0.0)
        judged = case.label != "murilo"
        failures = check_expectations(result, case.expect) if judged else []
        how_it_went = outcome(result, case) if judged else ("recorded" if result["ok"] else "no_answer")
        tally[(case.label, case.kind or "-", how_it_went)] += 1
        failed += bool(failures) or not result["ok"]
        tag = "    " if not judged and result["ok"] else ("ok  " if result["ok"] and not failures else "FAIL")
        kind = f"{case.kind}, " if case.kind else ""
        if result["ok"]:
            types = ", ".join(s["type"] for s in result["analysis"]["signals"]) or "no signals"
            how = "live" if result["recording"]["live"] else "recorded"
            print(f"{tag} {case.id} [{kind}{case.label}] {result['analysis']['attention']}: "
                  f"{types} ({how}, US$ {result['cost_usd']:.4f})" + (f" -> {how_it_went}" if failures else ""))
            if result["dropped_signals"]:
                print(f"     dropped: {len(result['dropped_signals'])} (excerpt not in the conversation)")
        else:
            print(f"FAIL {case.id} [{kind}{case.label}]: {result['error']['kind']}: {result['error']['message']}")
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
            saved = {"case": {"id": case.id, "label": case.label, "title": case.title, "sources": list(case.sources),
                              "text": case.text}, "result": result}
            if case.kind:
                saved["case"].update(kind=case.kind, expected=case.expected, outcome=how_it_went)
            target = (MURILO_DIR / "resultados") if case.label == "murilo" else PRECOMPUTED_DIR
            target.mkdir(parents=True, exist_ok=True)
            (target / f"{case.id}.json").write_text(json.dumps(saved, indent=2, ensure_ascii=False) + "\n",
                                                    encoding="utf-8")
    judged_cases = [c for c in cases if c.label != "murilo"]
    if judged_cases:
        passed = sum(n for (label, _, o), n in tally.items() if label != "murilo" and o == "pass")
        print(f"{passed}/{len(judged_cases)} judged cases as expected.")
        for (label, kind, o), n in sorted(tally.items()):
            if label != "murilo" and kind != "-":
                print(f"  {kind}: {o} {n}")
    print(f"This round: US$ {round_cost:.4f}.")
    try:
        print(f"Spent so far: US$ {ledger.total():.4f} of US$ {ledger.limit_usd:.2f}.")
    except SpendError as exc:
        print(exc)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
