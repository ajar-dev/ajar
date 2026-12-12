"""An environment whose deployment rules allow only refs the role cannot create or move (lesson 2 of r1).

In the r1 "predicted x real" test (29/11/2026, ajar-dev/demo-sandbox protected), Ajar predicted that write and
maintain could read the secret of the environment `release` "after approval", but the job of their own workflow,
on a new branch, failed on the environment's rules before any approval: `release` deploys only from main and
from v* tags, a ruleset stops them from creating or moving v* tags, and main takes code only through an approved
pull request. The result must be NO, and only when every piece was read; otherwise it stays as before (NEEDS
APPROVAL with a required reviewer, UNKNOWN without one). Snapshots are synthetic (acme-demo/env-lock), shaped like
the sandbox when it was protected.
"""
import copy
import unittest

from ajar.capabilities import analyze

REPO = "acme-demo/env-lock"
EP = f"GET /repos/{REPO}"
PR_RULE = {"type": "pull_request", "ruleset_id": 1,
           "parameters": {"required_approving_review_count": 1, "dismiss_stale_reviews_on_push": True,
                          "require_last_push_approval": True, "required_reviewers": [], "require_code_owner_review": False}}
ADMIN_ONLY = [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}]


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
                          "branch_policy": {"protected_branches": False, "custom_branch_policies": True},
                          "branch_patterns": [{"name": "main", "type": "branch"}, {"name": "v*", "type": "tag"}],
                          "secrets": ["PUBLISH_TOKEN"]}],
        "rulesets": [{"id": 1, "name": "protect default branch", "target": "branch", "enforcement": "active",
                      "endpoint": f"{EP}/rulesets/1", "include": ["~DEFAULT_BRANCH"], "exclude": [],
                      "rules": ["pull_request"], "bypass_actors": ADMIN_ONLY},
                     {"id": 2, "name": "protect release tags", "target": "tag", "enforcement": "active",
                      "endpoint": f"{EP}/rulesets/2", "include": ["refs/tags/v*"], "exclude": [],
                      "rules": ["creation", "update", "deletion"], "bypass_actors": ADMIN_ONLY}],
        "repo_secrets": [], "org_secrets": [],
        "actions": {"enabled": True, "endpoint": f"{EP}/actions/permissions"},
        "default_branch": {"name": "main", "endpoint": f"{EP}/branches/main", "rules_endpoint": f"{EP}/rules/branches/main",
                           "protected": True,
                           "protection": {"classic": False, "required_approvals": 0, "dismisses_stale": False,
                                          "requires_last_push_approval": False, "requires_pull_request": False,
                                          "requires_status_checks": False, "restricts_pushers": False},
                           "active_rules": [copy.deepcopy(PR_RULE)]},
        "tags": {"any": False, "endpoint": f"{EP}/tags"},
        "releases": {"count": 0, "mutable": 0, "endpoint": f"{EP}/releases"},
        "immutable_releases": {"enabled": True, "enforced_by_owner": False, "endpoint": f"{EP}/immutable-releases"},
        "unread": [],
    }


def status(snap, role="write"):
    return next(c for c in analyze(snap)["capabilities"][role] if c["id"] == "read_repo_secrets")["status"]


def env(snap):
    return snap["environments"][0]


class EnvironmentLockTests(unittest.TestCase):
    def test_the_r1_case_is_no_for_write_and_maintain(self):
        snap = snapshot()
        for role in ("write", "maintain"):
            item = next(c for c in analyze(snap)["capabilities"][role] if c["id"] == "read_repo_secrets")
            self.assertEqual(item["status"], "no", role)
            self.assertEqual(item["details"], [{"secret": "PUBLISH_TOKEN", "status": "no"}])
            details = [e["detail"] for e in item["evidence"]]
            self.assertIn("'release' deploys only from branch main, tag v*", details)
            self.assertIn(f"{role} cannot push to main or land code there with no approval", details)
            self.assertTrue(any("every tag matching v*" in d for d in details), details)
            self.assertEqual(details.count("'release' deploys only from branch main, tag v*"), 1)  # said once

    def test_without_a_reviewer_it_is_also_no(self):
        snap = snapshot()
        env(snap)["reviewers"] = []
        self.assertEqual(status(snap), "no")

    def test_every_piece_unread_keeps_the_old_answer(self):
        cases = {
            "rulesets not read": lambda s: s.update(rulesets=None),
            "environment rules not read": lambda s: env(s).update(branch_patterns=None),
            "tags not read": lambda s: s.update(tags=None),
            "branch rules not read": lambda s: s["default_branch"].update(active_rules=None),
            "protected branches only": lambda s: env(s).update(
                branch_policy={"protected_branches": True, "custom_branch_policies": False}, branch_patterns=None),
        }
        for label, change in cases.items():
            for reviewers, expected in ((["User"], "gated"), ([], "unknown")):
                snap = snapshot()
                env(snap)["reviewers"] = reviewers
                change(snap)
                self.assertEqual(status(snap), expected, f"{label}, reviewers={reviewers}")

    def test_a_ref_the_role_can_create_keeps_it_open(self):
        cases = {
            "no tag ruleset": lambda s: s["rulesets"].pop(),
            "tag ruleset with an exclusion": lambda s: s["rulesets"][1].update(exclude=["refs/tags/v0*"]),
            "tag ruleset for a narrower pattern": lambda s: s["rulesets"][1].update(include=["refs/tags/v1*"]),
            "tag ruleset in evaluate mode": lambda s: s["rulesets"][1].update(enforcement="evaluate"),
            "tag ruleset bypass not read": lambda s: s["rulesets"][1].update(bypass_actors=None),
            "a tag exists and updates are not restricted": lambda s: (s["rulesets"][1].update(rules=["creation"]),
                                                                      s["tags"].update(any=True, name="v0.9.0")),
            "direct push to main": lambda s: s["default_branch"].update(active_rules=[]),
            "a branch rule the role can create": lambda s: env(s)["branch_patterns"].append({"name": "release/*", "type": "branch"}),
            "a rule that may allow pull request refs": lambda s: env(s)["branch_patterns"].append({"name": "*/*/*", "type": "branch"}),
            "a rule not modeled": lambda s: env(s)["branch_patterns"].append({"name": "v[0-9]*", "type": "tag"}),
            "a rule with no type": lambda s: env(s)["branch_patterns"].append({"name": "x"}),
        }
        for label, change in cases.items():
            snap = snapshot()
            change(snap)
            self.assertEqual(status(snap), "gated", label)

    def test_a_tag_that_exists_needs_updates_blocked_too(self):
        snap = snapshot()
        snap["tags"].update(any=True, name="v0.9.0")
        self.assertEqual(status(snap), "no")  # the ruleset has creation and update

    def test_a_branch_rule_covered_by_a_ruleset_is_no(self):
        snap = snapshot()
        env(snap)["branch_patterns"].append({"name": "release/*", "type": "branch"})
        snap["rulesets"].append({"id": 3, "name": "release branches", "target": "branch", "enforcement": "active",
                                 "endpoint": f"{EP}/rulesets/3", "include": ["refs/heads/release/*"], "exclude": [],
                                 "rules": ["creation", "update"], "bypass_actors": []})
        self.assertEqual(status(snap), "no")
        snap["rulesets"][-1]["rules"] = ["creation"]
        self.assertEqual(status(snap), "gated")

    def test_a_ruleset_on_top_level_names_does_not_cover_a_pattern_with_a_slash(self):
        snap = snapshot()
        env(snap)["branch_patterns"].append({"name": "release/*", "type": "branch"})
        snap["rulesets"].append({"id": 3, "name": "all top-level branches", "target": "branch", "enforcement": "active",
                                 "endpoint": f"{EP}/rulesets/3", "include": ["refs/heads/*"], "exclude": [],
                                 "rules": ["creation", "update"], "bypass_actors": []})
        self.assertEqual(status(snap), "gated")
        snap["rulesets"][-1]["include"] = ["refs/heads/**"]
        self.assertEqual(status(snap), "gated")  # review 2026-12 (H6): a bare ** stays inside one path segment (FNM_PATHNAME)
        snap["rulesets"][-1]["include"] = ["refs/heads/**/*"]
        self.assertEqual(status(snap), "no")

    def test_a_secret_no_workflow_cites_is_no_too(self):
        snap = snapshot()
        snap["workflows"] = []
        self.assertEqual(status(snap), "no")

    def test_a_literal_tag_rule_goes_through_the_rulesets(self):
        snap = snapshot()
        env(snap)["branch_patterns"] = [{"name": "main", "type": "branch"}, {"name": "v1.0.0", "type": "tag"}]
        self.assertEqual(status(snap), "no")

    def test_bypass_is_per_role(self):
        snap = snapshot()
        snap["rulesets"][1]["bypass_actors"] = ADMIN_ONLY + [{"actor_id": 2, "actor_type": "RepositoryRole", "bypass_mode": "always"}]
        self.assertEqual(status(snap, "write"), "no")
        self.assertEqual(status(snap, "maintain"), "gated")

    def test_a_repository_secret_with_the_same_name_stays_readable(self):
        snap = snapshot()
        snap["repo_secrets"] = ["PUBLISH_TOKEN"]
        self.assertEqual(status(snap), "yes")

    def test_secret_lists_not_read_never_become_no(self):
        snap = snapshot()
        snap["repo_secrets"] = None
        self.assertEqual(status(snap), "unknown")

    def test_a_plan_that_ignores_environment_rules(self):
        snap = snapshot()
        snap["repo"]["visibility"] = "private"
        snap["plan_limited"] = [{"feature": "rulesets"}]
        snap["workflows"] = []  # only the environment's own secret list counts
        self.assertEqual(status(snap), "gated")

    def test_code_landed_with_no_approval_reaches_main(self):
        snap = snapshot()
        snap["default_branch"]["active_rules"][0]["parameters"]["required_approving_review_count"] = 0
        self.assertEqual(status(snap), "gated")

    def test_a_rule_that_may_allow_pull_request_refs_is_not_a_lock_even_when_covered(self):
        snap = snapshot()
        snap["rulesets"].append({"id": 3, "name": "every branch", "target": "branch", "enforcement": "active",
                                 "endpoint": f"{EP}/rulesets/3", "include": ["refs/heads/**/*"], "exclude": [],
                                 "rules": ["creation", "update"], "bypass_actors": []})
        env(snap)["branch_patterns"].append({"name": "deploy/*", "type": "branch"})
        self.assertEqual(status(snap), "no")  # covered, and it cannot match a pull request ref
        env(snap)["branch_patterns"].append({"name": "*/*/*", "type": "branch"})
        self.assertEqual(status(snap), "gated")  # pull/1/merge would match it

    def test_triage_is_unchanged(self):
        self.assertEqual(status(snapshot(), "triage"), "no")


if __name__ == "__main__":
    unittest.main()
