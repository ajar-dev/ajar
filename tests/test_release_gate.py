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


def with_tag(name):
    """The fixture with the first listed tag renamed (None: no tags)."""
    body = [] if name is None else [{"name": name, "commit": {"sha": "0" * 40}}]
    return variant(**{f"{BASE}/tags?per_page=1": {"body": body}})


def tag_ruleset(result):
    return next(c for c in result["protections"]["changes"] if c["id"] == "tag_ruleset")


class TagPatternTests(unittest.TestCase):
    """The example tag and the suggested tag ruleset follow how tags are named here, read from an existing tag."""

    def test_tags_without_v_are_not_tested_or_protected_as_v(self):
        result = check()
        self.assertEqual(result["snapshot"]["tags"]["name"], "2.4.1")
        tags = cap(result, "create_tags")
        self.assertEqual(tags["summary"], "create version tags (examples tested: 1.0.0)")
        self.assertIn(f"GET /{BASE}/tags", [e["endpoint"] for e in tags["evidence"]])
        self.assertIn("existing tag '2.4.1' does not match v*; version tags here are taken as *", details(tags))
        change = tag_ruleset(result)
        self.assertEqual(change["params"]["patterns"], ["*"])
        self.assertNotIn("v*", change["text"])
        self.assertNotIn("v*", result["residual_risk"]["text"])
        self.assertNotIn("v1.0.0", json.dumps(result["roles"]))

    def test_a_prefix_before_the_version_is_kept(self):
        result = check(with_tag("release-3.1"))
        self.assertEqual(cap(result, "create_tags")["summary"], "create version tags (examples tested: release-1.0.0)")
        self.assertEqual(tag_ruleset(result)["params"]["patterns"], ["release-*"])

    def test_v_tags_keep_v(self):
        for name in ("v2.0.0", None):
            result = check(with_tag(name))
            tags = cap(result, "create_tags")
            self.assertEqual(tags["summary"], "create version tags (examples tested: v1.0.0)", name)
            self.assertEqual(tag_ruleset(result)["params"]["patterns"], ["v*"], name)
            self.assertFalse([d for d in details(tags) if "existing tag" in d], name)


def branch_says(protection, details=F403):
    """GET branches/main with this `protection` object (None: left out), and its details answering `details`."""
    body = {"name": "main", "protected": True}
    if protection is not None:
        body["protection"] = protection
    return variant(**{f"{BASE}/branches/main": {"body": body}, f"{BASE}/branches/main/protection": details})


OFF = {"enabled": False, "required_status_checks": {"checks": [], "contexts": [], "enforcement_level": "off"}}


class ProtectionEnabledFalseTests(unittest.TestCase):
    """Without admin the protection details answer 403, but GET on the branch already says protection.enabled=false:
    a read state, no classic protection."""

    def test_enabled_false_is_no_classic_protection(self):
        result = check(branch_says(OFF))
        self.assertEqual(result["snapshot"]["default_branch"]["protection"]["read_from"], "branch")
        self.assertNotIn("classic protection of branch main", [u["what"] for u in result["unread"]])
        land = cap(result, "land_without_approval")
        self.assertEqual(land["status"], "yes")
        self.assertIn("required_approving_review_count=0", land["evidence"][0]["detail"])
        self.assertIn("main: protected=true, protection.enabled=false: no classic protection (only rulesets protect it)",
                      details(cap(result, "push_default_branch")))
        self.assertIn(f"GET /{BASE}/branches/main", [e["endpoint"] for e in land["evidence"]])

    def test_enabled_true_or_missing_stays_unread(self):
        for protection in ({"enabled": True}, None):
            result = check(branch_says(protection))
            self.assertIn("classic protection of branch main", [u["what"] for u in result["unread"]], protection)
            self.assertEqual(cap(result, "land_without_approval")["status"], "unknown", protection)

    def test_unread_branch_rules_keep_push_and_landing_unknown(self):
        """protection.enabled=false only says there is no classic protection: with the branch rules (and the
        ruleset list) unread, a ruleset may still stop a push or ask for approval."""
        rules = f"{BASE}/rules/branches/main?per_page=100"
        listed = f"{BASE}/rulesets?includes_parents=true&per_page=100"
        for unread in ((rules,), (rules, listed)):
            responses = branch_says(OFF)
            responses.update({path: F403 for path in unread})
            result = check(responses)
            self.assertEqual(result["snapshot"]["default_branch"]["protection"]["read_from"], "branch", unread)
            self.assertIsNone(result["snapshot"]["default_branch"]["active_rules"], unread)
            for role in ("write", "maintain"):
                for cap_id in ("push_default_branch", "land_without_approval"):
                    found = cap(result, cap_id, role)
                    self.assertEqual(found["status"], "unknown", (unread, role, cap_id))
                    self.assertIn(f"GET /{BASE}/rules/branches/main", [e.get("endpoint") for e in found["evidence"]])
                    self.assertIn("active branch rules not read", details(found))

    def test_readable_details_still_win(self):
        """A 404 "Branch not protected" keeps its own evidence, on the details endpoint."""
        result = check(branch_says(OFF, FIXTURE[f"{BASE}/branches/main/protection"]))
        self.assertNotIn("read_from", result["snapshot"]["default_branch"]["protection"])
        self.assertIn("main: no classic protection (only rulesets protect it)",
                      details(cap(result, "push_default_branch")))


def tag_rules(rules, actors=None):
    """Ruleset 'tags stay put' with other rules, and with a read bypass list when `actors` is given."""
    detail = json.loads(json.dumps(FIXTURE[f"{BASE}/rulesets/12"]))
    detail["body"]["rules"] = [{"type": t} for t in rules]
    if actors is not None:
        detail["body"]["bypass_actors"] = actors
    return variant(**{f"{BASE}/rulesets/12": detail})


class TagMoveClauseTests(unittest.TestCase):
    """Replacing assets keeps its status; "move the tag" is only claimed when no tag rule stands in the way."""

    def assets(self, responses=None):
        return cap(check(responses), "replace_release_assets")

    def test_update_rule_with_unread_bypass_is_not_claimed(self):
        assets = self.assets()
        self.assertEqual(assets["summary"], "replace assets of a published release (moving its tag not confirmed)")
        self.assertIn("ruleset 'tags stay put' applies ['update'] to refs/tags/2.4.1, but its bypass list was not read",
                      details(assets))
        self.assertEqual((assets["status"], assets["unknown_reason"]), ("unknown", "needs_admin"))  # assets only

    def test_update_rule_with_no_bypass_blocks_the_move(self):
        assets = self.assets(tag_rules(["deletion", "non_fast_forward", "update"], actors=[]))
        self.assertEqual(assets["summary"], "replace assets of a published release (a tag ruleset blocks moving its tag)")
        self.assertIn("active ruleset 'tags stay put' applies ['update'] to refs/tags/2.4.1", details(assets))

    def test_deletion_or_force_push_alone_is_not_enough(self):
        for rules in (["deletion"], ["non_fast_forward"]):
            responses = tag_rules(rules, actors=[])
            responses[f"{BASE}/rulesets?includes_parents=true&per_page=100"]["body"] = [
                r for r in responses[f"{BASE}/rulesets?includes_parents=true&per_page=100"]["body"] if r["id"] != 13]
            assets = self.assets(responses)
            self.assertEqual(assets["summary"], "replace assets of a published release (moving its tag not confirmed)",
                             rules)
            self.assertIn(f"ruleset 'tags stay put' has {rules} on refs/tags/2.4.1; effect not calculated",
                          details(assets))

    def test_no_tag_rule_keeps_the_clause(self):
        responses = variant()
        responses[f"{BASE}/rulesets?includes_parents=true&per_page=100"]["body"] = [
            r for r in responses[f"{BASE}/rulesets?includes_parents=true&per_page=100"]["body"] if r["target"] != "tag"]
        self.assertEqual(self.assets(responses)["summary"], "replace assets or move the tag of a published release")


if __name__ == "__main__":
    unittest.main()
