"""The fixed cases (data/cases) and the check of a result against what each case expects."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .inputs import RequestInput, from_text
from .recordings import ROOT

CASES_DIR = ROOT / "data" / "cases"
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

    def request(self) -> RequestInput:
        return from_text(self.text, "case", self.id)


def load_cases(directory: Path | None = None) -> list[Case]:
    directory = Path(directory or CASES_DIR)
    index = json.loads((directory / "cases.json").read_text(encoding="utf-8"))
    cases = []
    for entry in index["cases"]:
        text = (directory / entry["file"]).read_text(encoding="utf-8")
        if text.startswith(EXAMPLE_MARK):  # the mark is for people reading the file; it is not sent
            text = text.split("\n", 1)[1]
        cases.append(Case(entry["id"], entry["label"], entry["title"], text.strip(), tuple(entry.get("sources", ())),
                          entry.get("expect", {})))
    return cases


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
