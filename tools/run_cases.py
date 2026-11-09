"""Run the case sets through the request review and show how each one did, plus the spending so far.

Sets: 3a (data/cases, the default), hard (data/cases-hard, peca 3b), murilo (data/cases-murilo/*.txt, no
expected answer: only what the review said is printed and saved, also to data/precomputed/), all (the three).

  python3 tools/run_cases.py [--set 3a|hard|murilo|all]   # recorded answers only, sends nothing
  .venv/bin/python tools/run_cases.py --set all --live     # calls Claude for cases without a recording (costs money)
  python3 tools/run_cases.py --case ID                     # one case (repeatable; searches every set)
  python3 tools/run_cases.py --set all --precompute        # save final results to data/precomputed/ (recordings only)
  python3 tools/run_cases.py --prune                       # delete conversation recordings no current case uses
  .venv/bin/python tools/run_cases.py --set 3a --set hard --repeat data/variation-3c --live
      # consistency pass: a second live answer per case, kept in its own folder (never in data/recordings or
      # data/precomputed), compared with the recorded answer; once kept, running it again sends nothing
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from effperm.review.cases import (PRECOMPUTED_DIR, check_expectations, load_set,  # noqa: E402
                                  outcome)
from effperm.review.core import conversation_task, review_request  # noqa: E402
from effperm.review.providers import ClaudeProvider  # noqa: E402
from effperm.review.recordings import RecordStore  # noqa: E402
from effperm.review.render import render_review  # noqa: E402
from effperm.review.spend import Ledger, SpendError  # noqa: E402

SETS = ("3a", "hard", "murilo")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--set", choices=SETS + ("all",), action="append", default=None)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--case", action="append", default=[])
    parser.add_argument("--precompute", action="store_true")
    parser.add_argument("--prune", action="store_true")
    parser.add_argument("--show", action="store_true", help="print the full review of each case")
    parser.add_argument("--repeat", type=Path, help="folder for a second answer per case, compared with the recorded one")
    args = parser.parse_args()
    if args.live and (args.precompute or args.prune):
        parser.error("--precompute and --prune only use recordings")
    if args.repeat and (args.precompute or args.prune):
        parser.error("--repeat never touches the recordings or data/precomputed")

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

    sets = args.set or []
    chosen = SETS if "all" in sets or (args.case and not sets) else tuple(sets or ["3a"])
    cases = [c for name in chosen for c in load_set(name) if not args.case or c.id in args.case]
    if not cases:
        print("No cases to run." + (" (data/cases-murilo has no .txt files.)" if "murilo" in chosen else ""))
        return 0
    if args.repeat:
        return repeat_pass(cases, provider, store, RecordStore(args.repeat), ledger, live=args.live)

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
            PRECOMPUTED_DIR.mkdir(parents=True, exist_ok=True)
            (PRECOMPUTED_DIR / f"{case.id}.json").write_text(json.dumps(saved, indent=2, ensure_ascii=False) + "\n",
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


def _shape(result: dict) -> tuple:
    analysis = result["analysis"]
    return analysis["attention"], tuple(sorted({s["type"] for s in analysis["signals"]}))


def repeat_pass(cases, provider, store, repeat_store, ledger, *, live: bool) -> int:
    """Second answer per case in its own folder, compared with the recorded answer (attention and signal types)."""
    if repeat_store.directory.resolve() == store.directory.resolve():
        print("--repeat needs a folder other than data/recordings.")
        return 2
    changed, round_cost, missing = [], 0.0, 0
    for case in cases:
        recorded = review_request(case.request(), provider, store=store, live=False)
        again = review_request(case.request(), provider, store=repeat_store, live=live, ledger=ledger,
                               purpose=f"repeat:{case.id}")
        round_cost += again.get("cost_usd", 0.0) if again.get("recording", {}).get("live") else 0.0
        if not recorded["ok"] or not again["ok"]:
            missing += 1
            bad = recorded if not recorded["ok"] else again
            print(f"FAIL {case.id}: {bad['error']['kind']}: {bad['error']['message']}")
            if bad["error"]["kind"] == "budget":
                break
            continue
        before, after = _shape(recorded), _shape(again)
        same = before == after
        changed += [] if same else [case.id]
        line = f"{'same' if same else 'DIFF'} {case.id}: {before[0]} {', '.join(before[1]) or 'no signals'}"
        if not same:
            line += f"  ->  {after[0]} {', '.join(after[1]) or 'no signals'}"
        print(line)
    print(f"{len(changed)} of {len(cases) - missing} case(s) changed attention or signal types"
          + (f"; {missing} without both answers" if missing else "") + ".")
    print(f"This round: US$ {round_cost:.4f}.")
    try:
        print(f"Spent so far: US$ {ledger.total():.4f} of US$ {ledger.limit_usd:.2f}.")
    except SpendError as exc:
        print(exc)
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
