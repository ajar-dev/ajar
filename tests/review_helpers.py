"""Shared builders for the 2026-12 adversarial review tests (synthetic repo acme-demo/tag-release, no network)."""
import base64
import copy
import json
import unittest

from ajar.capabilities import _match_ref
from tests.test_cli import FIXTURES, ReplayGh, run_cli

REPO = "acme-demo/tag-release"
BASE = f"repos/{REPO}"
FIXTURE = json.loads((FIXTURES / "synthetic-tag-release.json").read_text(encoding="utf-8"))["responses"]
DOC_EVENTS = "https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows"
DOC_RULES = "https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets"
DOC_CREATING = "https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/creating-rulesets-for-a-repository"
DOC_PROTECTED = "https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches"
DOC_SECURE = "https://docs.github.com/en/actions/reference/security/secure-use"
STATUSES = {"yes", "no", "unknown", "gated"}
SECRET_STEP = "      - run: ./publish.sh\n        env:\n          T: ${{ secrets.PUBLISH_TOKEN }}\n"
WF_PATH = f"{BASE}/contents/.github/workflows/release.yml?ref=main"


def workflow(on, steps=SECRET_STEP, top="", name="W"):
    return (f"name: {name}\non:\n{on}\n{top}jobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n"
            f"      - uses: actions/checkout@v4\n{steps}")


def ruleset(rid, target, include, rule_types, bypass=(), params=None):
    rules = [{"type": t, **({"parameters": params} if params and t == "pull_request" else {})} for t in rule_types]
    return {"bypass_actors": list(bypass), "conditions": {"ref_name": {"exclude": [], "include": include}},
            "enforcement": "active", "id": rid, "name": f"rs{rid}", "rules": rules, "target": target}


def responses(wf=None, rulesets=(), branch_rules=(), protection=None, extra_workflows=None, tags=(), more=None):
    r = copy.deepcopy(FIXTURE)
    if wf is not None:
        r[WF_PATH] = {"body": {"content": base64.b64encode(wf.encode()).decode(), "encoding": "base64"}}
    for name, text in (extra_workflows or {}).items():
        path = f".github/workflows/{name}"
        r[f"{BASE}/actions/workflows?per_page=100"]["body"]["workflows"].append({"path": path, "state": "active"})
        r[f"{BASE}/contents/.github/workflows?ref=main"]["body"].append({"name": name, "path": path, "type": "file"})
        r[f"{BASE}/contents/{path}?ref=main"] = {"body": {"content": base64.b64encode(text.encode()).decode(),
                                                          "encoding": "base64"}}
    for key in [k for k in r if "/rulesets" in k]:
        del r[key]
    r[f"{BASE}/rulesets?includes_parents=true&per_page=100"] = {"body": [
        {"enforcement": "active", "id": s["id"], "name": s["name"], "source_type": "Repository", "target": s["target"]}
        for s in rulesets]}
    for s in rulesets:
        r[f"{BASE}/rulesets/{s['id']}"] = {"body": s}
    r[f"{BASE}/rules/branches/main?per_page=100"] = {"body": list(branch_rules)}
    r[f"{BASE}/tags?per_page=1"] = {"body": [{"name": t} for t in tags]}
    if protection is not None:
        r[f"{BASE}/branches/main"] = {"body": {"name": "main", "protected": True}}
        r[f"{BASE}/branches/main/protection"] = {"body": protection}
    r.update(more or {})
    return r


def status(resp, role, cap):
    code, out, _ = run_cli(["check", REPO, "--json"], ReplayGh(resp))
    assert code == 0, out
    return {c["id"]: c for c in json.loads(out)["roles"][role]["capabilities"]}[cap]["status"]


PR_PARAMS = {"required_approving_review_count": 1, "dismiss_stale_reviews_on_push": True,
             "require_last_push_approval": False}
REAL_CHECKS = {"strict": True, "contexts": ["ci"], "checks": [{"context": "ci", "app_id": None}]}
ON_TAG = "  push:\n    tags: ['v*']"
ON_COMMENT = "  issue_comment:\n    types: [created]"
ON_PRT = "  pull_request_target:\n    types: [opened]"
HEAD_CHECKOUT = ("      - uses: actions/checkout@v4\n        with:\n          ref: ${{ github.event.pull_request.head.sha }}\n"
                 "      - run: npm ci\n        env:\n          T: ${{ secrets.PUBLISH_TOKEN }}\n")


def pr_ruleset(bypass=(), params=PR_PARAMS):
    return dict(rulesets=[ruleset(1, "branch", ["~DEFAULT_BRANCH"], ["pull_request"], bypass, params)],
                branch_rules=[{"type": "pull_request", "ruleset_id": 1, "parameters": params}])


