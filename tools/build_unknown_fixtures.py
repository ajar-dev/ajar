"""Writes the site's test results with unknowns (web/site/tests/fixtures/).

Synthetic: the demo-manual-release fixture renamed to acme-demo/unknowns, with some reads
answered 403, then run through the real core. No network. Run again after a core change:
    python3 tools/build_unknown_fixtures.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ajar import core  # noqa: E402
from ajar.api import ApiResult, classify_failure  # noqa: E402
from tests.test_cli import GOOD_LIMIT  # noqa: E402

SOURCE = "demo-manual-release"
NEW = "acme-demo/unknowns"
OUT = ROOT / "web/site/tests/fixtures"
PLAN_ERROR = "Upgrade to GitHub Pro or make this repository public to enable this feature. (HTTP 403)"
CASES = {
    # Secrets, environments and rulesets hidden: no role can be confirmed.
    "unknowns-admin.json": (("actions/secrets", "environments", "rulesets"), (), None),
    # Only the secret names hidden: write is enough, but a secret read is not ruled out.
    "unknowns-secrets.json": (("actions/secrets",), (), None),
    # Private, on a personal account on GitHub Free: rulesets and branch rules are not on the plan
    # (GitHub's own 403 text); the secret names need admin.
    "unknowns-plan.json": (("actions/secrets",), ("rulesets", "rules/branches"),
                           {"visibility": "private", "private": True, "owner": {"type": "User"}}),
}


def fetcher(responses, hidden, plan=()):
    def get(path, paginate=False, timeout=None):
        endpoint = "GET /" + path.split("?")[0]
        if path == "rate_limit":
            return ApiResult(endpoint, True, data=GOOD_LIMIT, status=200)
        if any(f"/{h}" in path for h in plan):
            return ApiResult(endpoint, False, status=403, kind=None, error=PLAN_ERROR)
        if any(f"/{h}" in path for h in hidden):
            return ApiResult(endpoint, False, status=403, kind="http",
                             error="Resource not accessible by integration (HTTP 403)")
        answer = responses.get(path)
        if answer is None or "body" not in answer:
            status, kind, message = classify_failure(1, (answer or {}).get("stderr", "gh: Not Found (HTTP 404)"))
            return ApiResult(endpoint, False, status=status, error=message, kind=kind)
        return ApiResult(endpoint, True, data=answer["body"], status=200)
    return get


def main():
    fixture = json.loads((ROOT / "tests/fixtures" / f"{SOURCE}.json").read_text())
    old = fixture["repo"]
    responses = json.loads(json.dumps(fixture["responses"]).replace(old, NEW))
    OUT.mkdir(parents=True, exist_ok=True)
    for name, (hidden, plan, meta) in CASES.items():
        answers = json.loads(json.dumps(responses))
        if meta:
            answers[f"repos/{NEW}"]["body"].update(meta)
        result = core.check_repository(NEW, get=fetcher(answers, hidden, plan))
        result["collected_at"] = result["snapshot"]["collected_at"] = "2026-11-14T12:00:00Z"
        (OUT / name).write_text(json.dumps(result, indent=2) + "\n")
        print(name, result["recommendation"]["decision"], len(result["unread"]), "unread")


if __name__ == "__main__":
    main()
