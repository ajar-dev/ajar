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


def with_bypass(actors):
    """Ruleset 'tags need a deploy' read with a bypass list (as an admin would read it)."""
    detail = json.loads(json.dumps(FIXTURE[f"{BASE}/rulesets/13"]))
    detail["body"]["bypass_actors"] = actors
    return variant(**{f"{BASE}/rulesets/13": detail})


class RequiredDeploymentTagTests(unittest.TestCase):
    """A tag ruleset that requires a successful deployment to an environment before a tag is created."""

    def test_the_reader_keeps_the_environments_the_rule_names(self):
        ruleset = next(r for r in check()["snapshot"]["rulesets"] if r["id"] == 13)
        self.assertEqual(ruleset["required_deployments"], ["release"])
        self.assertNotIn("required_deployments", next(r for r in check()["snapshot"]["rulesets"] if r["id"] == 12))

    def test_creating_a_tag_is_not_yes_and_says_why(self):
        result = check()
        for role in ("write", "maintain"):
            tags = cap(result, "create_tags", role)
            self.assertEqual(tags["status"], "unknown", role)
            first = tags["evidence"][0]
            self.assertEqual(first["endpoint"], f"GET /{BASE}/rulesets/13")
            for text in ("ruleset 'tags need a deploy'", "requires a successful deployment to environment 'release'",
                         "'release' deploys only from main", f"whether {role} can get that deployment is not calculated",
                         "its bypass list was not read"):
                self.assertIn(text, first["detail"], role)
            self.assertEqual(tags["unknown_reason"], "other", role)  # reading more would not settle it

    def test_unread_branch_rules_stay_unknown_with_the_cause(self):
        endpoint = f"{BASE}/environments/release/deployment-branch-policies?per_page=100"
        result = check(variant(**{endpoint: F403}))
        tags = cap(result, "create_tags")
        self.assertEqual(tags["status"], "unknown")
        self.assertIn("'release' limits branches/tags, but those rules were not read", tags["evidence"][0]["detail"])
        self.assertIn(f"GET /{BASE}/environments/release/deployment-branch-policies",
                      [e["endpoint"] for e in tags["evidence"]])
        self.assertIn("branch/tag rules of environment release", [u["what"] for u in result["unread"]])

    def test_a_read_empty_bypass_list_still_binds(self):
        tags = cap(check(with_bypass([])), "create_tags")
        self.assertEqual(tags["status"], "unknown")
        self.assertNotIn("bypass list was not read", tags["evidence"][0]["detail"])

    def test_a_role_with_bypass_is_not_held(self):
        actors = [{"actor_id": 4, "actor_type": "RepositoryRole", "bypass_mode": "always"}]
        tags = cap(check(with_bypass(actors)), "create_tags")
        self.assertEqual(tags["status"], "yes")
        self.assertIn("ruleset 'tags need a deploy' has bypass for role write", tags["evidence"][0]["detail"])

    def test_a_release_can_still_use_a_tag_that_exists(self):
        release = cap(check(), "create_github_release")
        self.assertEqual(release["status"], "yes")
        self.assertIn("a new tag needs a successful deployment first, but a release can use a tag that already exists",
                      release["notes"])
        self.assertIn("tags exist", details(release))


if __name__ == "__main__":
    unittest.main()
