"""Classic branch protection that restricts who can push (a list of users, teams and apps): what a person newly
given triage, write or maintain can do on the default branch. Found by the second predicted-vs-real test
(docs/evidence/predicted-vs-real-2.md): the old answer said maintain could push and write could land code."""
import copy
import json
import unittest
from pathlib import Path

from ajar.core import check_snapshot

DEMO = Path(__file__).resolve().parent.parent / "ajar" / "demo_data" / "before.json"


def classic(restricts, approvals=0, pull_request=None, dismisses=False):
    return {"classic": True, "required_approvals": approvals, "dismisses_stale": dismisses,
            "requires_last_push_approval": False, "requires_pull_request": restricts if pull_request is None else pull_request,
            "requires_status_checks": False, "restricts_pushers": restricts}


def snapshot(protection, protected=True):
    with open(DEMO) as fh:
        snap = json.load(fh)
    snap = copy.deepcopy(snap)
    snap["rulesets"] = []
    snap["default_branch"] = {**snap["default_branch"], "protected": protected, "protection": protection, "active_rules": []}
    return snap


def statuses(snap):
    res = check_snapshot(snap, repo=snap["repo"]["full_name"])
    return {role: {c["id"]: c for c in r["capabilities"]} for role, r in res["roles"].items()}


class PushListTests(unittest.TestCase):
    def test_write_cannot_push_or_merge_and_so_cannot_land_code(self):
        caps = statuses(snapshot(classic(True)))["write"]
        self.assertEqual([caps[c]["status"] for c in ("push_default_branch", "merge_prs", "land_without_approval")], ["no", "no", "no"])
        self.assertIn("not authorized to push", " ".join(caps["merge_prs"]["notes"]))

    def test_maintain_cannot_push_but_the_merge_stays_open_with_the_doubt_written_down(self):
        caps = statuses(snapshot(classic(True)))["maintain"]
        self.assertEqual(caps["push_default_branch"]["status"], "no")
        self.assertEqual(caps["merge_prs"]["status"], "yes")
        self.assertEqual(caps["land_without_approval"]["status"], "yes")          # a merge with 0 approvals required
        self.assertIn("not in GitHub's docs", " ".join(caps["merge_prs"]["notes"]))
        evidence = " ".join(e["detail"] for e in caps["push_default_branch"]["evidence"])
        self.assertIn("restricts who can push to a list", evidence)

    def test_a_deploy_started_by_a_push_to_the_default_branch_is_out_of_reach_for_both(self):
        snap = snapshot(classic(True))
        for role in ("write", "maintain"):
            paths = statuses(snap)[role]["run_credentialed_workflow"]["details"]
            self.assertFalse([p for p in paths if p["event"] == "push" and p["status"] == "yes"], role)

    def test_maintain_that_has_to_get_an_approval_does_not_land(self):
        protection = classic(True, approvals=1, dismisses=True)
        protection["requires_last_push_approval"] = True  # review 2026-12 (H3): dismiss-stale alone is not enough
        caps = statuses(snapshot(protection))["maintain"]
        self.assertEqual(caps["land_without_approval"]["status"], "no")

    def test_triage_is_unchanged(self):
        caps = statuses(snapshot(classic(True)))["triage"]
        self.assertEqual([caps[c]["status"] for c in ("push_default_branch", "merge_prs", "land_without_approval")], ["no", "no", "no"])

    def test_without_a_push_list_nothing_changes(self):
        for protection in (classic(False), classic(False, pull_request=True), None):
            snap = snapshot(protection)
            for role in ("write", "maintain"):
                caps = statuses(snap)[role]
                self.assertEqual(caps["merge_prs"]["status"], "yes", (protection, role))
                self.assertFalse(caps["merge_prs"]["notes"], (protection, role))
        self.assertEqual(statuses(snapshot(classic(False)))["maintain"]["push_default_branch"]["status"], "yes")
        self.assertEqual(statuses(snapshot(classic(False)))["write"]["push_default_branch"]["status"], "yes")
        self.assertEqual(statuses(snapshot(None, protected=True))["maintain"]["push_default_branch"]["status"], "yes")

    def test_a_branch_that_is_not_protected_ignores_a_stale_list(self):
        caps = statuses(snapshot(classic(True), protected=False))
        self.assertEqual(caps["maintain"]["push_default_branch"]["status"], "yes")
        self.assertEqual(caps["write"]["merge_prs"]["status"], "yes")

    def test_a_list_of_the_other_kind_of_protection_is_not_a_push_list(self):
        p = classic(True)
        p["classic"] = False
        caps = statuses(snapshot(p))
        self.assertEqual(caps["maintain"]["push_default_branch"]["status"], "yes")
        self.assertEqual(caps["write"]["merge_prs"]["status"], "yes")


if __name__ == "__main__":
    unittest.main()
