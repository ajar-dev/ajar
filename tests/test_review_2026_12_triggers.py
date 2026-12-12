"""Review 2026-12, group A (triggers and ruleset matching): H4, H5, H6, H7, H9, H17. No network."""
from tests.review_helpers import *
from ajar.capabilities import _match_ref

ACTOR = {"bypass_mode": "always"}


def tag_rs(include, rules, rid=1):
    return ruleset(rid, "tag", include, rules)


def branch_rs(include, rules, rid=1):
    return ruleset(rid, "branch", include, rules)


class H04TagMoveTests(unittest.TestCase):
    def test_h04_moving_an_existing_tag_is_open_when_only_creation_is_blocked(self):
        r = responses(workflow(ON_TAG), [tag_rs(["refs/tags/v*"], ["creation"])], tags=["v1.0.0"])
        self.assertEqual(status(r, "write", "trigger_tag_workflows"), "yes")
        self.assertEqual(status(r, "write", "run_release_automation"), "yes")

    def test_h04_control_creation_and_update_blocked_with_a_tag_is_no(self):
        r = responses(workflow(ON_TAG), [tag_rs(["refs/tags/v*"], ["creation", "update"])], tags=["v1.0.0"])
        self.assertEqual(status(r, "write", "trigger_tag_workflows"), "no")

    def test_h04_control_creation_blocked_and_no_tag_exists_is_no(self):
        r = responses(workflow(ON_TAG), [tag_rs(["refs/tags/v*"], ["creation"])])
        self.assertEqual(status(r, "write", "trigger_tag_workflows"), "no")

    def test_h04_tags_not_read_with_creation_blocked_is_unknown(self):
        r = responses(workflow(ON_TAG), [tag_rs(["refs/tags/v*"], ["creation"])])
        del r[f"{BASE}/tags?per_page=1"]
        self.assertEqual(status(r, "write", "trigger_tag_workflows"), "unknown")


class H05ProbeTests(unittest.TestCase):
    def test_h05_a_name_outside_the_ruleset_keeps_the_pattern_open(self):
        r = responses(workflow(ON_TAG), [tag_rs(["refs/tags/v1.*"], ["creation", "update", "deletion"])],
                      tags=["v1.0.0"])
        self.assertEqual(status(r, "write", "trigger_tag_workflows"), "yes")
        self.assertEqual(status(r, "write", "create_tags"), "yes")

    def test_h05_all_probes_blocked_without_proof_of_coverage_is_unknown(self):
        r = responses(workflow(ON_TAG),
                      [tag_rs(["refs/tags/v1.*", "refs/tags/v2.*", "refs/tags/vx"], ["creation"])])
        self.assertEqual(status(r, "write", "trigger_tag_workflows"), "unknown")
        self.assertEqual(status(r, "write", "create_tags"), "unknown")

    def test_h05_control_literal_tag_blocked_by_a_literal_ruleset_is_no(self):
        r = responses(workflow("  push:\n    tags: ['v1.0.0']"), [tag_rs(["refs/tags/v1.0.0"], ["creation"])])
        self.assertEqual(status(r, "write", "trigger_tag_workflows"), "no")

    def test_h05_push_branches_open_through_an_excluded_name(self):
        rs = branch_rs(["~ALL"], ["creation"])
        rs["conditions"]["ref_name"]["exclude"] = ["refs/heads/feature/**/*"]
        self.assertEqual(status(responses(rulesets=[rs]), "write", "push_branches"), "yes")

    def test_h05_push_branches_narrow_rulesets_on_every_probe_is_unknown(self):
        rs = branch_rs(["refs/heads/example-new-branch", "refs/heads/feature/*", "refs/heads/release/*"], ["creation"])
        self.assertEqual(status(responses(rulesets=[rs]), "write", "push_branches"), "unknown")

    def test_h05_control_push_branches_all_covered_is_no(self):
        r = responses(rulesets=[branch_rs(["~ALL"], ["creation"])])
        self.assertEqual(status(r, "write", "push_branches"), "no")

    def test_h05_control_push_branches_without_ruleset_is_yes(self):
        self.assertEqual(status(responses(), "write", "push_branches"), "yes")


class H06MatchTests(unittest.TestCase):
    def test_h06_star_does_not_cross_a_slash(self):
        self.assertFalse(_match_ref(["refs/heads/*"], "refs/heads/a/b", "main"))
        self.assertTrue(_match_ref(["refs/heads/*"], "refs/heads/a", "main"))

    def test_h06_double_star_slash_matches_directories(self):
        self.assertTrue(_match_ref(["refs/heads/**/*"], "refs/heads/a/b", "main"))
        self.assertTrue(_match_ref(["refs/heads/**/*"], "refs/heads/a", "main"))

    def test_h06_bare_double_star_behaves_like_star(self):
        self.assertFalse(_match_ref(["refs/heads/**"], "refs/heads/a/b", "main"))
        self.assertTrue(_match_ref(["refs/heads/**"], "refs/heads/a", "main"))

    def test_h06_all_and_default_branch(self):
        self.assertTrue(_match_ref(["~ALL"], "refs/heads/a/b", "main"))
        self.assertTrue(_match_ref(["~DEFAULT_BRANCH"], "refs/heads/main", "main"))
        self.assertFalse(_match_ref(["~DEFAULT_BRANCH"], "refs/heads/dev", "main"))

    def test_h06_question_mark_and_class(self):
        self.assertFalse(_match_ref(["refs/heads/a?b"], "refs/heads/a/b", "main"))
        self.assertTrue(_match_ref(["refs/tags/v[0-9]*"], "refs/tags/v1.0.0", "main"))
        self.assertFalse(_match_ref(["refs/tags/v[0-9]*"], "refs/tags/vx", "main"))

    def test_h06_nested_branch_not_covered_by_single_star_ruleset(self):
        r = responses(workflow("  push:\n    branches: ['release/**']"),
                      [branch_rs(["refs/heads/*"], ["creation", "update"])])
        self.assertEqual(status(r, "write", "run_credentialed_workflow"), "yes")

    def test_h06_control_matching_ruleset_with_creation_and_update_is_no(self):
        r = responses(workflow("  push:\n    branches: ['release/*']"),
                      [branch_rs(["refs/heads/release/*"], ["creation", "update"])])
        self.assertEqual(status(r, "write", "run_credentialed_workflow"), "no")


class H07UpdateOnlyTests(unittest.TestCase):
    def test_h07_update_only_ruleset_on_a_branch_pattern_is_unknown(self):
        r = responses(workflow("  push:\n    branches: ['release/*']"),
                      [branch_rs(["refs/heads/release/*"], ["update"])])
        self.assertEqual(status(r, "write", "run_credentialed_workflow"), "unknown")


class H09BypassActorTests(unittest.TestCase):
    def test_h09_team_app_or_deploy_key_bypass_is_unknown(self):
        for actor_type, actor_id in (("Team", 777), ("Integration", 12345), ("DeployKey", None)):
            with self.subTest(actor_type):
                r = responses(**pr_ruleset([{"actor_type": actor_type, "actor_id": actor_id, **ACTOR}]))
                self.assertEqual(status(r, "write", "push_default_branch"), "unknown")

    def test_h09_control_no_bypass_actor_is_no(self):
        self.assertEqual(status(responses(**pr_ruleset()), "write", "push_default_branch"), "no")

    def test_h09_control_role_bypass_still_bypasses(self):
        r = responses(**pr_ruleset([{"actor_type": "RepositoryRole", "actor_id": 4, **ACTOR}]))
        self.assertEqual(status(r, "write", "push_default_branch"), "yes")

    def test_h09_control_role_bypass_wins_over_a_team_actor(self):
        r = responses(**pr_ruleset([{"actor_type": "Team", "actor_id": 777, **ACTOR},
                                    {"actor_type": "RepositoryRole", "actor_id": 4, **ACTOR}]))
        self.assertEqual(status(r, "write", "push_default_branch"), "yes")


class H17CreateEventTests(unittest.TestCase):
    def test_h17_create_fires_for_a_new_branch_when_tags_are_blocked(self):
        r = responses(workflow("  create:"), [tag_rs(["~ALL"], ["creation", "update", "deletion"])])
        self.assertEqual(status(r, "write", "run_release_automation"), "yes")
        self.assertEqual(status(r, "write", "run_credentialed_workflow"), "yes")

    def test_h17_create_with_tags_and_branches_both_blocked_is_no(self):
        r = responses(workflow("  create:"), [tag_rs(["~ALL"], ["creation"]),
                                              branch_rs(["~ALL"], ["creation"], rid=2)])
        self.assertEqual(status(r, "write", "run_release_automation"), "no")

    def test_h17_control_create_without_ruleset_is_yes(self):
        self.assertEqual(status(responses(workflow("  create:")), "write", "run_release_automation"), "yes")


if __name__ == "__main__":
    unittest.main()
