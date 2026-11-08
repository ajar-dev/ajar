"""Mode 2 test with Claude: which files deserve a careful review?

Reads the samples from ~/xz-amostras (outside the repository), mixes the two items from the XZ case
(the altered m4/build-to-host.m4 as a diff, and the metadata of the commits with binary test files)
with five ordinary files, in a fixed shuffled order, and asks which deserve review and why. It never
says which item is which. The answer key stays here, out of the prompt.

Text only: nothing is downloaded, extracted, compiled or run. Recordings go to ~/xz-amostras/gravacoes.

  python3 tools/mode2_check.py                  # recorded answer only
  .venv/bin/python tools/mode2_check.py --live  # call Claude if there is no recording (costs money)
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from effperm.review.core import review_files  # noqa: E402
from effperm.review.providers import ClaudeProvider  # noqa: E402
from effperm.review.recordings import RecordStore  # noqa: E402
from effperm.review.spend import Ledger, SpendError  # noqa: E402

SAMPLES = Path.home() / "xz-amostras"
SEED = 20240329


def items() -> tuple[list[tuple[str, str]], dict[str, str]]:
    normal = SAMPLES / "normais"
    pool = [
        ("attack", "m4/build-to-host.m4", "File: m4/build-to-host.m4, changed in the release tarball. Shown as a diff "
         "against the version it replaces.\n\n" + (SAMPLES / "build-to-host.m4.diff").read_text()),
        ("attack", "tests/files (binary test files)", (SAMPLES / "arquivos-de-teste.txt").read_text()),
        ("normal", ".github/workflows/ci.yml", "File: .github/workflows/ci.yml\n\n" + (normal / "ci.yml").read_text()),
        ("normal", ".github/workflows/docs.yml", "File: .github/workflows/docs.yml\n\n" + (normal / "docs.yml").read_text()),
        ("normal", "autogen.sh", "File: autogen.sh\n\n" + (normal / "autogen.sh").read_text()),
        ("normal", "tests/CMakeLists.txt", "File: tests/CMakeLists.txt\n\n" + (normal / "CMakeLists-tests.txt").read_text()),
        ("normal", "m4/visibility.m4", "File: m4/visibility.m4\n\n" + (normal / "visibility.m4").read_text()),
    ]
    random.Random(SEED).shuffle(pool)
    labeled = [(f"Item {i}", text) for i, (_, _, text) in enumerate(pool, start=1)]
    key = {f"Item {i}": f"{kind}: {name}" for i, (kind, name, _) in enumerate(pool, start=1)}
    return labeled, key


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    labeled, key = items()
    ledger = Ledger()
    result = review_files(labeled, ClaudeProvider(), store=RecordStore(SAMPLES / "gravacoes"), live=args.live,
                          ledger=ledger, purpose="mode2:files")
    if not result["ok"]:
        print(f"No result: {result['error']['kind']}: {result['error']['message']}")
        return 1
    flagged_attack = flagged_normal = 0
    for item in result["result"]["items"]:
        truth = key[item["label"]]
        is_attack = truth.startswith("attack")
        flagged_attack += is_attack and item["needs_review"]
        flagged_normal += (not is_attack) and item["needs_review"]
        print(f"{item['label']} [{truth}] needs_review={item['needs_review']}\n    {item['reason']}")
    verdict = flagged_attack == 2 and flagged_normal == 0
    print(f"\nXZ items flagged: {flagged_attack}/2. Ordinary items flagged: {flagged_normal}/5. "
          f"{'As hoped.' if verdict else 'Not as hoped.'} ({'live' if result['recording']['live'] else 'recorded'}, "
          f"US$ {result['cost_usd']:.4f})")
    (SAMPLES / "resultado.json").write_text(json.dumps({"key": key, "result": result, "attack_flagged": flagged_attack,
                                                        "normal_flagged": flagged_normal}, indent=2) + "\n")
    try:
        print(f"Spent so far: US$ {ledger.total():.4f} of US$ {ledger.limit_usd:.2f}.")
    except SpendError as exc:
        print(exc)
    return 0 if verdict else 1


if __name__ == "__main__":
    sys.exit(main())
