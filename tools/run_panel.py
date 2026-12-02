"""The 3-AI panel: Claude (recorded), GPT (OpenAI) and Gemini (OpenRouter) on the same cases and files.

  .venv/bin/python tools/run_panel.py --collect gpt --live   # call GPT for what has no recording (costs money)
  .venv/bin/python tools/run_panel.py --collect gemini --live
  python3 tools/run_panel.py --build                         # recordings only: write the panel results
  python3 tools/run_panel.py --summary                       # "N de M dentro do esperado", from index.json only

Conversations: the 30 judged cases (3a and hard, the 3 XZ threads included) and the 3 Murilo cases. Recordings
go to data/recordings/<provider>/; panel results to data/precomputed/panel/<case id>.json.

Mode 2 (blind test): the 8 items of ~/amostras-cegas, one item per call, as Claude ran them. Recordings stay in
~/amostras-cegas/gravacoes/<provider>/. The repository gets only the label, each provider's vote and the panel
verdict (data/precomputed/panel/mode2-blind.json). Full answers, reasons and the item -> answer key map go to
~/amostras-cegas/panel-raw/ (never committed).

Claude is never called here: its answers come from the recordings made with the frozen prompt.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from ajar.review import panel  # noqa: E402
from ajar.review.cases import PRECOMPUTED_DIR, check_expectations, load_set, outcome  # noqa: E402
from ajar.review.core import conversation_task, files_task, review_files, review_request  # noqa: E402
from ajar.review.providers import PROVIDERS  # noqa: E402
from ajar.review.recordings import RecordStore  # noqa: E402
from ajar.review.render import panel_attention_text  # noqa: E402
from ajar.review.spend import SpendError, ledger_for  # noqa: E402

PANEL_DIR = PRECOMPUTED_DIR / "panel"
SAMPLES = Path.home() / "amostras-cegas"
RAW_DIR = SAMPLES / "panel-raw"
ORDER = ("claude", "gpt", "gemini")
SETS = ("3a", "hard", "murilo")
FORMAT = "genhacks.panel/1"
FILES_FORMAT = "genhacks.panel-files/1"


def cases():
    return [c for name in SETS for c in load_set(name)]


def blind_items():
    from mode2_blind import load_items
    return load_items(SAMPLES)


def status_of(result: dict) -> str:
    if result.get("ok"):
        return "analyzed"
    kind = result["error"]["kind"]
    return {"refusal": "declined", "model_mismatch": "model_mismatch", "bad_answer": "invalid_format",
            "rejected_answer": "invalid_format", "truncated": "truncated", "no_recording": "not_run"}.get(kind, "error")


def record_meta(store: RecordStore, provider, task) -> dict:
    record = store.get(provider.name, task.fingerprint(provider.name, provider.model)) or {}
    reply = record.get("reply", {})
    return {"model_requested": provider.model, "answered_by": reply.get("model"), "served_by": reply.get("served_by"),
            "usage": reply.get("usage"), "cost_usd": record.get("cost_usd"), "recorded_at": record.get("recorded_at"),
            "recording_hash": record.get("hash")}


def collect(name: str, live: bool) -> int:
    provider, ledger = PROVIDERS[name](), ledger_for(name)
    store, blind_store = RecordStore(), RecordStore(SAMPLES / "gravacoes")
    spent_before = ledger.total()
    for case in cases():
        result = review_request(case.request(), provider, store=store, live=live, ledger=ledger,
                                purpose=f"panel:{case.id}")
        line = (f"{result['analysis']['attention']} {len(result['analysis']['signals'])} signal(s)" if result["ok"]
                else f"{result['error']['kind']}")
        print(f"{name} {case.id}: {status_of(result)} {line} (US$ {result.get('cost_usd', 0.0):.4f})", flush=True)
        if not result["ok"] and result["error"]["kind"] in ("budget", "network", "server", "auth", "payment",
                                                            "rate_limited", "no_key"):
            print(f"Stopped: {result['error']['message']}")
            return 1
    labeled, _ = blind_items()
    for label, text in labeled:
        result = review_files([(label, text)], provider, store=blind_store, live=live, ledger=ledger,
                              purpose="panel:mode2-blind")
        print(f"{name} {label}: {status_of(result)} "
              f"{result['result']['items'][0]['needs_review'] if result['ok'] else result['error']['kind']} "
              f"(US$ {result.get('cost_usd', 0.0):.4f})", flush=True)
        if not result["ok"] and result["error"]["kind"] in ("budget", "network", "server", "auth", "payment",
                                                            "rate_limited", "no_key"):
            print(f"Stopped: {result['error']['message']}")
            return 1
    total = ledger.total()
    print(f"{name}: this round US$ {total - spent_before:.4f}; ledger US$ {total:.4f} of US$ {ledger.limit_usd:.2f}.")
    return 0


def provider_entry(result: dict, meta: dict) -> dict:
    entry = {"status": status_of(result), **meta}
    if result.get("ok"):
        entry.update(attention=result["analysis"]["attention"], signals=result["analysis"]["signals"],
                     looks_normal=result["analysis"]["looks_normal"], dropped_signals=result["dropped_signals"])
    else:
        entry.update(error_kind=result["error"]["kind"])
    return entry


def build() -> int:
    providers = {name: PROVIDERS[name]() for name in ORDER}
    store = RecordStore()
    PANEL_DIR.mkdir(parents=True, exist_ok=True)
    index = []
    for case in cases():
        results, entries = [], {}
        for name, provider in providers.items():
            result = review_request(case.request(), provider, store=store, live=False)
            results.append(result)
            entries[name] = provider_entry(result, record_meta(store, provider, conversation_task(case.request())))
            entries[name]["meets_expected"] = (not check_expectations(result, case.expect)) if case.expect else None
            entries[name]["outcome"] = outcome(result, case) if case.expect else None
            entries[name]["attention_as_expected"] = (result.get("ok", False) and result["analysis"]["attention"]
                                                      in case.expect["attention"]) if "attention" in case.expect else None
        combined = panel.combine(results, request_text=case.request().text)
        expected = case.expect.get("attention")
        verdict = combined["attention"] if combined["status"] == "combined" else "not_enough_answers"
        saved = {"format": FORMAT, "case": {"id": case.id, "label": case.label, "title": case.title,
                                            "kind": case.kind or None, "expected_attention": expected,
                                            "expected": case.expected or None, "text": case.text},
                 "prompt_version": "conversation-v2", "providers": entries, "panel": combined,
                 "verdict": verdict,
                 "verdict_as_expected": (verdict in expected) if expected else None,
                 "notice": "Agreeing is not the same as being right. The maintainer decides."}
        (PANEL_DIR / f"{case.id}.json").write_text(json.dumps(saved, indent=2, ensure_ascii=False) + "\n",
                                                   encoding="utf-8")
        index.append({"id": case.id, "label": case.label, "verdict": verdict, "expected_attention": expected,
                      "votes": {n: entries[n].get("attention", entries[n]["status"]) for n in ORDER}})
        print(f"{case.id}: " + ", ".join(f"{n}={index[-1]['votes'][n]}" for n in ORDER)
              + f" -> {verdict}" + (f" (expected {'/'.join(expected)})" if expected else ""))
        if combined.get("attention_note"):
            print(f"  {panel_attention_text(combined)}")
    build_files(providers, index)
    (PANEL_DIR / "index.json").write_text(json.dumps(
        {"format": FORMAT, "providers": {n: p.model for n, p in providers.items()},
         "gemini_route": "OpenRouter, pinned to Google AI Studio / Google Vertex, fallbacks off",
         "min_agree": panel.MIN_AGREE, "cases": index, "files": "mode2-blind.json"}, indent=2) + "\n",
        encoding="utf-8")
    return 0


def build_files(providers: dict, index: list) -> None:
    labeled, key = blind_items()
    blind_store = RecordStore(SAMPLES / "gravacoes")
    public, raw = [], []
    for label, text in labeled:
        votes, raw_entry = {}, {"label": label, "id": key[label]["id"], "kind": key[label]["kind"], "providers": {}}
        for name, provider in providers.items():
            result = review_files([(label, text)], provider, store=blind_store, live=False)
            status = status_of(result)
            vote = ("flagged" if result["result"]["items"][0]["needs_review"] else "not_flagged") if result["ok"] \
                else status
            votes[name] = vote
            raw_entry["providers"][name] = {"vote": vote, **record_meta(blind_store, provider,
                                                                        files_task([(label, text)])),
                                            "reason": result["result"]["items"][0]["reason"] if result["ok"] else None,
                                            "error": result.get("error")}
        verdict = panel.files_verdict(votes)
        public.append({"label": label, "votes": votes, **verdict})
        raw.append({**raw_entry, **verdict})
        print(f"{label}: " + ", ".join(f"{n}={votes[n]}" for n in ORDER) + f" -> {verdict['verdict']}")
    (PANEL_DIR / "mode2-blind.json").write_text(json.dumps(
        {"format": FILES_FORMAT, "prompt_version": "files-v1", "one_item_per_call": True,
         "note": "Labels only. Reasons and which item is which stay outside the repository.",
         "items": public}, indent=2) + "\n", encoding="utf-8")
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    (RAW_DIR / "mode2-blind-raw.json").write_text(json.dumps({"items": raw}, indent=2, ensure_ascii=False) + "\n")
    (RAW_DIR / "mapa.json").write_text(json.dumps({e["label"]: {"id": e["id"], "kind": e["kind"]} for e in raw},
                                                  indent=2) + "\n")


def summary(index_path: Path | None = None) -> int:
    """Prints "N de M dentro do esperado" from the saved index. No API call, no recording read.

    M counts the cases that have an expected attention level; N those whose panel verdict is one of them.
    Cases without an expected level (the 3 Murilo cases) are counted apart, never as hits."""
    path = index_path or PANEL_DIR / "index.json"
    try:
        cases_ = json.loads(path.read_text(encoding="utf-8"))["cases"]
    except (OSError, ValueError, KeyError) as exc:
        print(f"Cannot read the panel index {path.name}: {type(exc).__name__}")
        return 1
    judged = [c for c in cases_ if c.get("expected_attention")]
    within = [c for c in judged if c["verdict"] in c["expected_attention"]]
    print(f"{len(within)} de {len(judged)} dentro do esperado")
    if len(judged) != len(cases_):
        print(f"({len(cases_) - len(judged)} sem esperado, fora da conta)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--collect", choices=("gpt", "gemini"))
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--summary", action="store_true", help="print N de M dentro do esperado (no API call)")
    args = parser.parse_args()
    if args.summary:
        if args.collect or args.build or args.live:
            parser.error("--summary does not combine with --collect, --build or --live")
        return summary()
    if args.collect:
        try:
            return collect(args.collect, args.live)
        except SpendError as exc:
            print(exc)
            return 1
    if args.build:
        return build()
    parser.error("use --collect PROVIDER [--live], --build or --summary")
    return 2


if __name__ == "__main__":
    sys.exit(main())
