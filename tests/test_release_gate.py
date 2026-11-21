"""Rules read from a repository with gated tags and a pull request rule that asks for no approval.

Fixture: tests/fixtures/synthetic-release-gate.json (acme-demo/release-gate, public, organization), read without
admin, so GitHub leaves the bypass lists out of the ruleset details. The default branch ruleset has a pull request
rule with required_approving_review_count = 0; the tag rulesets cover every tag (one blocks update, deletion and
force push; the other requires a successful deployment to environment release, which deploys only from main).
"""
import json
import unittest

from tests.test_cli import FIXTURES, ReplayGh, run_cli

REPO = "acme-demo/release-gate"
BASE = f"repos/{REPO}"
FIXTURE = json.loads((FIXTURES / "synthetic-release-gate.json").read_text(encoding="utf-8"))["responses"]
F403 = {"http_status": 403, "stderr": "gh: Resource not accessible by integration (HTTP 403)"}


def variant(**changes):
    """The fixture with some responses replaced (None removes one)."""
    responses = json.loads(json.dumps(FIXTURE))
    for path, answer in changes.items():
        if answer is None:
            responses.pop(path, None)
        else:
            responses[path] = answer
    return responses


def check(responses=None):
    code, out, _ = run_cli(["check", REPO, "--json"], ReplayGh(responses or FIXTURE))
    assert code == 0, out
    return json.loads(out)


def cap(result, cap_id, role="write"):
    return next(c for c in result["roles"][role]["capabilities"] if c["id"] == cap_id)


def details(capability):
    return [e["detail"] for e in capability["evidence"]]


def branch_rules(**params):
    """The default branch rules of the fixture, with the pull request rule parameters changed."""
    rules = json.loads(json.dumps(FIXTURE[f"{BASE}/rules/branches/main?per_page=100"]))
    for rule in rules["body"]:
        if rule["type"] == "pull_request":
            rule["parameters"].update(params)
    return {f"{BASE}/rules/branches/main?per_page=100": rules}


class ZeroApprovalTests(unittest.TestCase):
    """A pull request rule read with 0 approvals: code lands with no approval, whatever the bypass list says."""

    def test_zero_approvals_is_yes_and_cites_the_rule(self):
        result = check()
        for role in ("write", "maintain"):
            land = cap(result, "land_without_approval", role)
            self.assertEqual(land["status"], "yes", role)
            first = land["evidence"][0]
            self.assertEqual(first["endpoint"], f"GET /{BASE}/rules/branches/main")
            self.assertIn("ruleset 'main needs a pull request'", first["detail"])
            self.assertIn("required_approving_review_count=0", first["detail"])
            self.assertNotIn("unreadable", " ".join(details(land)))
            self.assertNotIn("not readable", " ".join(details(land)))

    def test_the_bypass_list_was_not_read(self):
        """The fixture reproduces the case: bypass unknown, so the direct push itself stays UNKNOWN."""
        result = check()
        self.assertIsNone(next(r for r in result["snapshot"]["rulesets"] if r["id"] == 11)["bypass_actors"])
        self.assertEqual(cap(result, "push_default_branch")["status"], "unknown")

    def test_unread_classic_protection_keeps_it_unknown_for_that_reason(self):
        result = check(variant(**{f"{BASE}/branches/main/protection": F403}))
        land = cap(result, "land_without_approval")
        self.assertEqual(land["status"], "unknown")
        self.assertIn("classic protection details not read", " ".join(details(land)))
        self.assertIn("required_approving_review_count=0", " ".join(details(land)))
        self.assertNotIn("unreadable", " ".join(details(land)))

    def test_one_approval_with_unread_bypass_stays_unknown(self):
        result = check(variant(**branch_rules(required_approving_review_count=1)))
        land = cap(result, "land_without_approval")
        self.assertEqual(land["status"], "unknown")
        self.assertIn("requires 1 approval(s), but its bypass list was not read", " ".join(details(land)))

    def test_zero_approvals_with_code_owner_review_is_not_yes(self):
        result = check(variant(**branch_rules(require_code_owner_review=True)))
        land = cap(result, "land_without_approval")
        self.assertEqual(land["status"], "unknown")
        self.assertIn("code owner or required reviewer approval; effect not calculated", " ".join(details(land)))

    def test_unreadable_count_says_so(self):
        result = check(variant(**branch_rules(required_approving_review_count=None)))
        land = cap(result, "land_without_approval")
        self.assertEqual(land["status"], "unknown")
        self.assertIn("required approvals not readable", " ".join(details(land)))


if __name__ == "__main__":
    unittest.main()
