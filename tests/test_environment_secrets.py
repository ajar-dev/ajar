"""Write and maintain can replace a secret stored in an environment (lesson 1 of the r1 test, 29/11/2026).

In the r1 "predicted x real" test, a machine account with write and with maintain created the secret
AJAR_TEST_DUMMY in the environment `release` of ajar-dev/demo-sandbox (required reviewer, branch rules for
main and v*), and triage got 403. Ajar did not model it. The capability `overwrite_environment_secrets` says it,
from what the token reads: YES only for a secret read in an environment's list on an organization repository.
Snapshots here are synthetic (acme-demo/env-secrets), shaped like the sandbox when it was protected.
"""
import copy
import unittest

from ajar.capabilities import analyze
from ajar.core import check_snapshot
from ajar.recommend import recommend
from ajar.report import render_short

REPO = "acme-demo/env-secrets"
EP = f"GET /repos/{REPO}"


def snapshot():
    return {
        "repo": {"full_name": REPO, "endpoint": EP, "owner_type": "Organization", "default_branch": "main",
                 "visibility": "public", "allow_forking": True, "archived": False},
        "collected_at": "2026-11-29T00:00:00Z",
        "workflows": [{"path": ".github/workflows/release.yml", "state": "active", "name": "Release", "parse_error": None,
                       "triggers": [{"event": "push", "line": 4, "tags": ["v*"], "tags_line": 6}],
                       "jobs": [{"id": "publish", "line": 12, "end_line": 20, "environment": "release",
                                 "environment_line": 14, "environment_dynamic": False, "secrets_inherit_line": None,
                                 "oidc_line": None, "uses": None}],
                       "secret_refs": [{"name": "PUBLISH_TOKEN", "line": 16, "job": "publish"}],
                       "github_token_lines": [], "all_secrets_lines": [], "all_secrets_refs": []}],
        "environments": [{"name": "release", "endpoint": f"{EP}/environments", "reviewers": ["User"],
                          "prevent_self_review": True, "wait_timer": 0, "can_admins_bypass": True,
                          "branch_policy": None, "branch_patterns": None, "secrets": ["PUBLISH_TOKEN"]}],
        "rulesets": [], "repo_secrets": [], "org_secrets": [],
        "actions": {"enabled": True, "endpoint": f"{EP}/actions/permissions"},
        "default_branch": {"name": "main", "endpoint": f"{EP}/branches/main", "rules_endpoint": f"{EP}/rules/branches/main",
                           "protected": False, "protection": None, "active_rules": []},
        "tags": {"any": False, "endpoint": f"{EP}/tags"},
        "releases": {"count": 0, "mutable": 0, "endpoint": f"{EP}/releases"},
        "immutable_releases": {"enabled": True, "enforced_by_owner": False, "endpoint": f"{EP}/immutable-releases"},
        "unread": [],
    }


def cap(snap, role="write", cap_id="overwrite_environment_secrets"):
    return next(c for c in analyze(snap)["capabilities"][role] if c["id"] == cap_id)


class EnvironmentSecretTests(unittest.TestCase):
    def test_write_and_maintain_can_replace_a_secret_read_in_an_environment(self):
        for role in ("write", "maintain"):
            item = cap(snapshot(), role)
            self.assertEqual(item["status"], "yes", role)
            self.assertEqual(item["summary"], "replace a secret stored in the release environment, without reading it")
            self.assertEqual(item["details"], [{"environment": "release", "secret": "PUBLISH_TOKEN"}])
            details = [e["detail"] for e in item["evidence"]]
            self.assertIn("PUBLISH_TOKEN stored in environment 'release'", details)
            self.assertTrue(any("collaborator access" in d for d in details), details)
            self.assertTrue(any("Using secrets" in n for n in item["notes"]), item["notes"])

    def test_triage_cannot(self):
        self.assertEqual(cap(snapshot(), "triage")["status"], "no")

    def test_a_required_reviewer_does_not_stop_it(self):
        snap = snapshot()
        snap["environments"][0]["branch_policy"] = {"protected_branches": False, "custom_branch_policies": True}
        snap["environments"][0]["branch_patterns"] = [{"name": "main", "type": "branch"}, {"name": "v*", "type": "tag"}]
        self.assertEqual(cap(snap)["status"], "yes")

    def test_several_secrets_and_environments_are_named(self):
        snap = snapshot()
        snap["environments"][0]["secrets"] = ["A", "B"]
        snap["environments"].append({**copy.deepcopy(snap["environments"][0]), "name": "deploy", "secrets": ["C"]})
        item = cap(snap)
        self.assertEqual(item["summary"],
                         "replace secrets stored in the release and deploy environments, without reading them")
        self.assertEqual(len(item["details"]), 3)

    def test_environments_not_read_is_unknown_with_the_read(self):
        snap = snapshot()
        snap["environments"] = None
        item = check_snapshot(snap)["roles"]["write"]["capabilities"]
        item = next(c for c in item if c["id"] == "overwrite_environment_secrets")
        self.assertEqual(item["status"], "unknown")
        self.assertEqual(item["unknown_reason"], "other")
        self.assertIn(f"{EP}/environments", [e.get("endpoint") for e in item["evidence"]])

    def test_secret_list_not_read_is_unknown_never_yes(self):
        snap = snapshot()
        snap["environments"][0]["secrets"] = None
        snap["unread"] = [{"what": "secret names of environment release", "endpoint": f"{EP}/environments/release/secrets",
                           "status": 403, "reason": "HTTP 403"}]
        item = next(c for c in check_snapshot(snap)["roles"]["write"]["capabilities"]
                    if c["id"] == "overwrite_environment_secrets")
        self.assertEqual(item["status"], "unknown")
        self.assertEqual(item["unknown_reason"], "needs_admin")

    def test_personal_account_is_unknown(self):
        snap = snapshot()
        snap["repo"]["owner_type"] = "User"
        item = cap(snap)
        self.assertEqual(item["status"], "unknown")
        self.assertTrue(any("docs disagree" in e["detail"] for e in item["evidence"]))

    def test_no_secret_in_any_environment_is_no(self):
        snap = snapshot()
        snap["environments"][0]["secrets"] = []
        # Review 2026-12 (H18): an environment secret takes precedence over a repository secret of the same name and
        # whether this role can add one is not documented, so an empty environment is unknown, not no.
        self.assertEqual(cap(snap)["status"], "unknown")
        snap["environments"] = []
        self.assertEqual(cap(snap)["status"], "no")

    def test_residual_risk_names_it_and_the_role_stays(self):
        with_secret = recommend(snapshot())
        without = snapshot()
        without["environments"][0]["secrets"] = []
        base = recommend(without)
        self.assertIn("replace a secret stored in the release environment, without reading it",
                      with_secret["residual_risk"])
        self.assertNotIn("environment", base["residual_risk"] or "")
        # It never holds the role back.
        self.assertEqual(with_secret["decision"], base["decision"])
        self.assertEqual(with_secret["role_now"], base["role_now"])
        self.assertEqual([c["id"] for c in with_secret["config_changes"]], [c["id"] for c in base["config_changes"]])

    def test_unknown_stays_out_of_the_residual_sentence(self):
        snap = snapshot()
        snap["repo"]["owner_type"] = "User"
        self.assertNotIn("replace a secret stored", recommend(snap)["residual_risk"] or "")

    def test_short_report_lists_it_for_write(self):
        text = render_short(check_snapshot(snapshot()))
        self.assertIn("replacing environment secrets", text)


if __name__ == "__main__":
    unittest.main()
