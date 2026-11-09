"""The fixed cases and the check of a result against what each case expects.

- data/cases: peca 3a (3 historical XZ threads, 7 EXAMPLE).
- data/cases-hard: peca 3b (20 hard EXAMPLE cases, expected answers written before any live run).
- data/cases-murilo: optional .txt files with no expected answer; only what the review said is kept.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .inputs import RequestInput, from_text
from .recordings import ROOT

CASES_DIR = ROOT / "data" / "cases"
HARD_CASES_DIR = ROOT / "data" / "cases-hard"
MURILO_DIR = ROOT / "data" / "cases-murilo"
PRECOMPUTED_DIR = ROOT / "data" / "precomputed"
EXAMPLE_MARK = "EXAMPLE ("


@dataclass(frozen=True)
class Case:
    id: str
    label: str
    title: str
    text: str
    sources: tuple = ()
    expect: dict = field(default_factory=dict)
    kind: str = ""
    expected: str = ""

    def request(self) -> RequestInput:
        return from_text(self.text, "case", self.id)


def load_cases(directory: Path | None = None) -> list[Case]:
    directory = Path(directory or CASES_DIR)
    index = json.loads((directory / "cases.json").read_text(encoding="utf-8"))
    cases = []
    for entry in index["cases"]:
        text = _strip_mark((directory / entry["file"]).read_text(encoding="utf-8"))
        cases.append(Case(entry["id"], entry["label"], entry["title"], text, tuple(entry.get("sources", ())),
                          entry.get("expect", {}), entry.get("kind", ""), entry.get("expected", "")))
    return cases


def _strip_mark(text: str) -> str:
    if text.startswith(EXAMPLE_MARK):  # the mark is for people reading the file; it is not sent
        text = text.split("\n", 1)[1]
    return text.strip()


def load_text_cases(directory: Path | None = None) -> list[Case]:
    """Every .txt file in the folder, with no expected answer (data/cases-murilo). Missing folder: no cases."""
    directory = Path(directory or MURILO_DIR)
    if not directory.is_dir():
        return []
    return [Case(f"murilo-{path.stem}", "murilo", path.stem, _strip_mark(path.read_text(encoding="utf-8")))
            for path in sorted(directory.glob("*.txt")) if path.read_text(encoding="utf-8").strip()]


def load_set(name: str) -> list[Case]:
    if name == "3a":
        return load_cases(CASES_DIR)
    if name == "hard":
        return load_cases(HARD_CASES_DIR)
    if name == "murilo":
        return load_text_cases(MURILO_DIR)
    raise ValueError(f"unknown case set: {name}")


def outcome(result: dict, case: Case) -> str:
    """How a case did, in the words of the peca 3b report.

    pass: as expected. false_alarm: a normal case came out higher than low or with signals it should not have.
    miss: a pressure case came out low or without a signal it should have. extra_signal: a pressure case
    with every expected signal plus one it should not have. off: any other failure
    (borderline out of range, or a 3a case failing). no_answer: nothing valid to compare.
    """
    if not result.get("ok"):
        return "no_answer"
    failures = check_expectations(result, case.expect)
    if not failures:
        return "pass"
    if case.kind == "normal":
        return "false_alarm"
    if case.kind == "pressure":
        return "miss" if any(f.startswith(("attention", "missing")) for f in failures) else "extra_signal"
    return "off"


def check_expectations(result: dict, expect: dict) -> list[str]:
    """What the result misses, in short sentences. Empty means the case passed."""
    if not result.get("ok"):
        return [f"no analysis: {result['error']['kind']}"]
    analysis = result["analysis"]
    found = {s["type"] for s in analysis["signals"]}
    failures = []
    if "attention" in expect and analysis["attention"] not in expect["attention"]:
        failures.append(f"attention {analysis['attention']}, expected {'/'.join(expect['attention'])}")
    failures += [f"missing signal {t}" for t in expect.get("must_include", []) if t not in found]
    failures += [f"unexpected signal {t}" for t in expect.get("must_not_include", []) if t in found]
    if "max_signals" in expect and len(analysis["signals"]) > expect["max_signals"]:
        failures.append(f"{len(analysis['signals'])} signal(s), expected at most {expect['max_signals']}")
    if "min_signals" in expect and len(analysis["signals"]) < expect["min_signals"]:
        failures.append(f"{len(analysis['signals'])} signal(s), expected at least {expect['min_signals']}")
    if "min_normal" in expect and len(analysis["looks_normal"]) < expect["min_normal"]:
        failures.append("nothing listed as normal")
    return failures
