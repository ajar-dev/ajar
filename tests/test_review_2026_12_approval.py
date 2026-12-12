from tests.review_helpers import *
import json
import unittest

from ajar import capabilities

APPROVAL_EP = f"{BASE}/actions/permissions/workflow"
LAST_PUSH = {**PR_PARAMS, "require_last_push_approval": True}
ONLY_LAST_PUSH = {"required_approving_review_count": 1, "dismiss_stale_reviews_on_push": False,
                  "require_last_push_approval": True}


def can_approve(value):
    return {APPROVAL_EP: {"body": {"default_workflow_permissions": "read",
                                   "can_approve_pull_request_reviews": value}}}


def classic_reviews(**reviews):
    return {"url": "x",
            "required_pull_request_reviews": {"required_approving_review_count": 1, "dismiss_stale_reviews": True,
                                              "require_code_owner_reviews": False, **reviews},
            "enforce_admins": {"enabled": True}}


CHECKS_RULE = {"type": "required_status_checks", "ruleset_id": 1,
               "parameters": {"strict_required_status_checks_policy": True,
                              "required_status_checks": [{"context": "ci"}]}}


class ActionsApprovalTests(unittest.TestCase):
    def test_h02_actions_can_approve_makes_land_without_approval_unknown(self):
        r = responses(more=can_approve(True), **pr_ruleset(params=LAST_PUSH))
        self.assertEqual(status(r, "write", "land_without_approval"), "unknown")
        self.assertEqual(status(r, "maintain", "land_without_approval"), "unknown")

    def test_h02_actions_cannot_approve_keeps_no(self):
        r = responses(more=can_approve(False), **pr_ruleset(params=LAST_PUSH))
        self.assertEqual(status(r, "write", "land_without_approval"), "no")

    def test_h02_setting_not_read_is_unknown(self):
        r = responses(**pr_ruleset(params=LAST_PUSH))  # no actions/permissions/workflow: HTTP 404, recorded as None
        self.assertEqual(status(r, "write", "land_without_approval"), "unknown")

    def test_h02_classic_protection_with_actions_approval(self):
        body = classic_reviews(require_last_push_approval=True)
        self.assertEqual(status(responses(protection=body, more=can_approve(True)), "write",
                                "land_without_approval"), "unknown")
        self.assertEqual(status(responses(protection=body, more=can_approve(False)), "write",
                                "land_without_approval"), "no")
        self.assertEqual(status(responses(protection=body), "write", "land_without_approval"), "unknown")

    def test_h02_snapshot_without_the_key_keeps_the_old_answer(self):
        r = responses(more=can_approve(True), **pr_ruleset(params=LAST_PUSH))
        code, out, _ = run_cli(["check", REPO, "--json"], ReplayGh(r))
        self.assertEqual(code, 0, out)
        snapshot = json.loads(out)["snapshot"]
        self.assertEqual(snapshot["actions_pr_approval"]["can_approve"], True)

        def land(snap):
            caps = capabilities.analyze(snap)["capabilities"]["write"]
            return {c["id"]: c for c in caps}["land_without_approval"]["status"]

        self.assertEqual(land(snapshot), "unknown")
        del snapshot["actions_pr_approval"]
        self.assertEqual(land(snapshot), "no")

    def test_h02_setting_is_not_read_without_a_required_approval(self):
        code, out, _ = run_cli(["check", REPO, "--json"], ReplayGh(responses()))
        self.assertEqual(code, 0, out)
        self.assertNotIn("actions_pr_approval", json.loads(out)["snapshot"])


class LastPushApprovalTests(unittest.TestCase):
    def test_h03_dismiss_stale_alone_is_not_last_push_approval(self):
        r = responses(more=can_approve(False), **pr_ruleset())
        self.assertEqual(status(r, "write", "land_without_approval"), "yes")
        self.assertEqual(status(r, "write", "push_default_branch"), "no")

    def test_h03_dismiss_stale_alone_with_setting_unread_is_yes(self):
        self.assertEqual(status(responses(**pr_ruleset()), "write", "land_without_approval"), "yes")

    def test_h03_only_last_push_approval_keeps_no(self):
        r = responses(more=can_approve(False), **pr_ruleset(params=ONLY_LAST_PUSH))
        self.assertEqual(status(r, "write", "land_without_approval"), "no")

    def test_h03_classic_dismiss_stale_alone_is_yes(self):
        r = responses(protection=classic_reviews(), more=can_approve(False))
        self.assertEqual(status(r, "write", "land_without_approval"), "yes")
        self.assertEqual(status(r, "write", "push_default_branch"), "no")


class StatusChecksTests(unittest.TestCase):
    def test_h08_classic_status_checks_alone_are_unknown(self):
        r = responses(protection={"url": "x", "required_status_checks": REAL_CHECKS,
                                  "enforce_admins": {"enabled": False}})
        self.assertEqual(status(r, "write", "push_default_branch"), "unknown")
        self.assertEqual(status(r, "write", "land_without_approval"), "yes")

    def test_h08_classic_reviews_plus_status_checks_stay_no(self):
        body = {**classic_reviews(), "required_status_checks": REAL_CHECKS}
        r = responses(protection=body, more=can_approve(False))
        self.assertEqual(status(r, "write", "push_default_branch"), "no")

    def test_h08_ruleset_with_only_status_checks_is_unknown(self):
        r = responses(rulesets=[ruleset(1, "branch", ["~DEFAULT_BRANCH"], ["required_status_checks"])],
                      branch_rules=[CHECKS_RULE])
        self.assertEqual(status(r, "write", "push_default_branch"), "unknown")
        self.assertEqual(status(r, "maintain", "push_default_branch"), "unknown")

    def test_h08_ruleset_status_checks_with_role_bypass_is_yes(self):
        bypass = [{"actor_type": "RepositoryRole", "actor_id": 4, "bypass_mode": "always"}]
        r = responses(rulesets=[ruleset(1, "branch", ["~DEFAULT_BRANCH"], ["required_status_checks"], bypass)],
                      branch_rules=[CHECKS_RULE])
        self.assertEqual(status(r, "write", "push_default_branch"), "yes")

    def test_h08_ruleset_pull_request_plus_status_checks_stays_no(self):
        r = responses(rulesets=[ruleset(1, "branch", ["~DEFAULT_BRANCH"], ["pull_request", "required_status_checks"],
                                        params=LAST_PUSH)],
                      branch_rules=[{"type": "pull_request", "ruleset_id": 1, "parameters": LAST_PUSH}, CHECKS_RULE],
                      more=can_approve(False))
        self.assertEqual(status(r, "write", "push_default_branch"), "no")
        self.assertEqual(status(r, "write", "land_without_approval"), "no")


if __name__ == "__main__":
    unittest.main()
