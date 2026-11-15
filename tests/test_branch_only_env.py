"""An environment that only limits branches, reached by write's own push to the default branch.

Fixture: tests/fixtures/synthetic-public-personal.json (acme-demo/public-app, public, personal account). Its
GitHub Pages deploy job (OIDC) runs in `github-pages`, which only allows `main`, with no reviewer; rulesets = 0
and main has no classic protection, so write can push to main and the push starts the deploy. That is a YES
only when every condition was read and holds; any condition not read keeps it unknown, with the reason named.
"""
import base64
import json
import re
import unittest

from ajar.capabilities import ACTIONS_UNREAD_NOTE, environment_allows_branch, fires_on_default_push
from tests.test_cli import AUTO, MANUAL, SHORT_LIMIT, ReplayGh, check_json, run_cli
from tests.test_public_unread import (CUSTOM_RULES, ENV_SECRETS, POLICIES, REPO, REPO_SECRETS, TAG_ONLY, TOKEN_403,
                                      answers, by_what, policies, run)

DEPLOY_YES = "write can start this deploy without approval"
WORKFLOW = f"repos/{REPO}/contents/.github/workflows/pages.yml?ref=main"
RULESETS = f"repos/{REPO}/rulesets?includes_parents=true&per_page=100"
ENVIRONMENTS = f"repos/{REPO}/environments?per_page=100"
JOB = """jobs:
  deploy:
    runs-on: ubuntu-latest
    permissions:
      pages: write
      id-token: write
    environment:
      name: github-pages
    steps:
      - uses: actions/deploy-pages@v4
"""


def workflow(on):
    text = f"name: Pages\non:\n{on}{JOB}"
    return {WORKFLOW: {"body": {"content": base64.b64encode(text.encode()).decode()}}}


CLASSIC = {f"repos/{REPO}/branches/main": {"body": {"name": "main", "protected": True}},
           f"repos/{REPO}/branches/main/protection": {"body": {"required_pull_request_reviews": {
               "required_approving_review_count": 1, "dismiss_stale_reviews": True}}}}
RULESET_PR = {RULESETS: {"body": [{"id": 7, "name": "protect main", "target": "branch", "enforcement": "active",
                                   "source_type": "Repository"}]},
              f"repos/{REPO}/rulesets/7": {"body": {"conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"],
                                                                                "exclude": []}},
                                                    "rules": [{"type": "pull_request"}], "bypass_actors": []}},
              f"repos/{REPO}/rules/branches/main?per_page=100": {"body": [{
                  "type": "pull_request", "ruleset_id": 7,
                  "parameters": {"required_approving_review_count": 1, "dismiss_stale_reviews_on_push": True}}]}}


def write_caps(result):
    return {c["id"]: c for c in result["roles"]["write"]["capabilities"]}


def deploy_paths(cap):
    return {d["event"]: d["status"] for d in cap["details"] if d["job"] == "deploy"}


def first_reason(cap):
    """The evidence the report shows for a capability: its first API line."""
    return next(e["detail"] for e in cap["evidence"] if e["kind"] == "api")


def details_text(cap):
    return " | ".join(e.get("detail", "") for e in cap["evidence"])


class BranchOnlyDeployTests(unittest.TestCase):
    """Everything read: write pushes to main, the push fires the deploy, the environment lets main deploy."""

    @classmethod
    def setUpClass(cls):
        cls.result = run("--json")
        cls.rec = cls.result["recommendation"]
        cls.cap = write_caps(cls.result)["run_credentialed_workflow"]
        cls.short = re.sub(r"\s+", " ", run())
        cls.details = re.sub(r"\s+", " ", run("--details"))

    def test_the_deploy_is_yes_and_says_why(self):
        self.assertEqual((self.cap["status"], self.cap["unknown_reason"]), ("yes", None))
        self.assertEqual(deploy_paths(self.cap)["push"], "yes")
        self.assertIn(DEPLOY_YES, details_text(self.cap))
        self.assertIn("'github-pages' only limits branches/tags, allowing main, with no required reviewer; "
                      f"write can push to main directly, and the push fires this job: {DEPLOY_YES}", self.details)

    def test_a_manual_run_stays_unknown(self):
        """Only the branch push is modeled; a manual run's ref is not tied to main here."""
        self.assertEqual(deploy_paths(self.cap)["workflow_dispatch"], "unknown")

    def test_the_required_change_is_confirmed(self):
        self.assertEqual((self.rec["decision"], self.rec["smallest_role"], self.rec["role_now"]),
                         ("harden_first", "write", None))
        change = self.rec["required_changes"][0]
        self.assertEqual((change["id"], change["params"]["jobs"]),
                         ("move_secrets_to_environment", [".github/workflows/pages.yml#deploy"]))
        self.assertIn({"id": "run_credentialed_workflow", "summary": self.cap["summary"], "before": "yes",
                       "after": "gated"}, change["effects"])
        self.assertIn("effect: credentialed workflows YES -> NEEDS APPROVAL", self.details)
        self.assertNotIn("UNKNOWN -> NEEDS APPROVAL", self.details)
        self.assertNotIn("applies if it is confirmed", self.details)
        self.assertEqual(self.rec["condition"], f"applying the required change and reading {ENV_SECRETS} and {REPO_SECRETS}")
        self.assertIn("write covers prepare-release but reaches credentials with no approval step, and 2 failed "
                      "reads also hold it back", self.result["summary"])

    def test_reading_could_change_this_is_recalculated(self):
        items = by_what(self.result)
        actions = items["whether Actions is enabled"]["impact"]
        self.assertEqual((actions["changes_recommendation"], actions["if"]), (True, "Actions is disabled here"))
        self.assertIn("write could be granted now", actions["then"])
        for what in (ENV_SECRETS, REPO_SECRETS):
            self.assertEqual(items[what]["impact"]["then"], "the required change alone would be enough to move to write")
        self.assertIn(f"Reading could change this: {ENV_SECRETS} and {REPO_SECRETS} (together, if", self.details)

    def test_the_yes_carries_the_actions_assumption(self):
        """Actions could not be read (403): the YES rests on "assumed enabled". The JSON says so with a stable
        id in `assumptions` (the note string stays in `notes`); --details says it next to the YES; the item
        stays under COULD NOT READ with its effect."""
        self.assertIsNone(self.result["snapshot"]["actions"])
        self.assertEqual(self.cap["assumptions"], ["actions_enabled"])
        self.assertIn(ACTIONS_UNREAD_NOTE, self.cap["notes"])
        self.assertIn("YES, assumes Actions is on (not read): run a workflow with a credential", self.details)
        self.assertIn("whether Actions is enabled", by_what(self.result))
        self.assertIn("whether Actions is enabled (HTTP 403, token cannot read", self.details)
        self.assertIn("effect: could change the recommendation: if Actions is disabled here, write could be granted",
                      self.details)

    def test_only_what_rests_on_actions_carries_the_assumption(self):
        """The YES and reading secrets (UNKNOWN; NO with Actions off: its own workflow would not run)."""
        assumed = ("run_credentialed_workflow", "read_repo_secrets")
        for role, data in self.result["roles"].items():
            for cap in data["capabilities"]:
                if cap["id"] not in assumed or role == "triage":
                    self.assertNotIn("assumptions", cap, f"{role} {cap['id']}")
        self.assertEqual(write_caps(self.result)["read_repo_secrets"]["assumptions"], ["actions_enabled"])
        self.assertEqual(self.details.count("assumes Actions is on"), 2)  # write (personal account: no maintain)
        self.assertIn("UNKNOWN (token cannot read), assumes Actions is on (not read): read secrets", self.details)

    def test_the_short_report_has_no_assumption_suffix(self):
        """The short report keeps its line limit: the assumption is in COULD NOT READ's count, not on the line."""
        self.assertNotIn("assumes", self.short)
        self.assertLessEqual(len(run().splitlines()), SHORT_LIMIT)

    def test_short_lists_credentialed_workflows_as_yes(self):
        self.assertIn("credentialed workflows, overwriting secrets; unknown (token cannot read): swapping release "
                      "assets, reading secrets", self.short)

    def test_with_every_read_answered_only_the_required_change_is_left(self):
        rec = run("--json", responses=answers(**{
            f"repos/{REPO}/actions/permissions": {"body": {"enabled": True}},
            f"repos/{REPO}/actions/secrets?per_page=100": {"body": {"total_count": 0, "secrets": []}},
            f"repos/{REPO}/environments/github-pages/secrets?per_page=100": {"body": {"total_count": 0, "secrets": []}},
            f"repos/{REPO}/immutable-releases": {"body": {"enabled": False, "enforced_by_owner": False}},
        }))["recommendation"]
        self.assertEqual((rec["decision"], rec["condition"]), ("harden_first", "applying the required changes"))
        self.assertEqual(rec["simulation"]["still_open"], [])
        self.assertNotIn("waiting_for", rec)

    def test_with_actions_read_no_assumption_appears(self):
        """Actions read and enabled: the same YES stands on what was read; no assumption in JSON or text."""
        responses = answers(**{f"repos/{REPO}/actions/permissions": {"body": {"enabled": True}}})
        result = run("--json", responses=responses)
        self.assertEqual(result["snapshot"]["actions"]["enabled"], True)
        cap = write_caps(result)["run_credentialed_workflow"]
        self.assertEqual(cap["status"], "yes")
        self.assertNotIn(ACTIONS_UNREAD_NOTE, cap["notes"])
        for data in result["roles"].values():
            for item in data["capabilities"]:
                self.assertNotIn("assumptions", item)
        details = re.sub(r"\s+", " ", run("--details", responses=responses))
        self.assertIn("YES: run a workflow with a credential", details)
        self.assertNotIn("assumes", details)
        self.assertNotIn("whether Actions is enabled", details)

    def test_custom_rules_are_kept_in_the_snapshot_and_no_mark_leaks(self):
        environment = self.result["snapshot"]["environments"][0]
        self.assertEqual(environment["custom_rules"], [])
        public = json.dumps({k: v for k, v in self.result.items() if k != "snapshot"})
        self.assertNotIn('"_unread"', public)
        self.assertNotIn('"_vague"', public)


class NoYesTests(unittest.TestCase):
    """Each condition alone: when it is not read, it stays unknown with the reason named; when it does not
    hold, there is no YES."""

    def deploy(self, **overrides):
        result = run("--json", responses=answers(**overrides))
        cap = write_caps(result)["run_credentialed_workflow"]
        self.assertNotEqual(cap["status"], "yes")
        self.assertNotIn(DEPLOY_YES, details_text(cap))
        return result, cap

    def test_unreadable_rulesets_stay_unknown_and_named(self):
        result, cap = self.deploy(**{RULESETS: TOKEN_403})
        self.assertEqual(deploy_paths(cap)["push"], "unknown")
        self.assertIn("rulesets not read, so a push to main is not confirmed", details_text(cap))
        self.assertEqual(by_what(result)["rulesets"]["permission"], "Metadata: read")
        # Unread rulesets already leave pushing a branch unknown, so no role is confirmed to cover the request.
        self.assertEqual(result["recommendation"]["decision"], "no_role_confirmed")

    def test_policy_only_for_tags_keeps_the_current_behavior(self):
        _, cap = self.deploy(**TAG_ONLY)
        self.assertEqual(cap["status"], "unknown")
        self.assertIn("'github-pages' only limits branches/tags, with no required reviewer; effect not guaranteed",
                      details_text(cap))

    def test_classic_protection_that_blocks_push_gives_no_yes(self):
        result, cap = self.deploy(**CLASSIC)
        self.assertEqual(write_caps(result)["push_default_branch"]["status"], "no")
        self.assertIn(deploy_paths(cap).get("push"), (None, "no"))  # a path that is "no" is not listed

    def test_classic_protection_with_a_push_on_any_branch(self):
        """The branch probe is a new branch, but the deploy only runs from main, which write cannot push to."""
        _, cap = self.deploy(**CLASSIC, **workflow("  push:\n"))
        self.assertEqual(deploy_paths(cap)["push"], "unknown")
        self.assertIn("write cannot push to main directly", details_text(cap))

    def test_ruleset_that_blocks_push_gives_no_yes(self):
        result, cap = self.deploy(**RULESET_PR)
        self.assertEqual(write_caps(result)["push_default_branch"]["status"], "no")
        _, cap = self.deploy(**RULESET_PR, **workflow("  push:\n"))
        self.assertIn("write cannot push to main directly", details_text(cap))

    def test_unreadable_classic_protection_is_the_reason_shown(self):
        result, cap = self.deploy(**{f"repos/{REPO}/branches/main": {"body": {"name": "main", "protected": True}},
                                     f"repos/{REPO}/branches/main/protection": {
                                         "stderr": "gh: Must have admin rights to Repository. (HTTP 403)"}})
        self.assertEqual(write_caps(result)["push_default_branch"]["status"], "unknown")
        self.assertEqual(first_reason(cap), "main: protected=true, details not read")

    def test_the_reason_shown_is_the_condition_that_failed(self):
        for overrides, reason in (({RULESETS: TOKEN_403}, "rulesets not read"),
                                  ({CUSTOM_RULES: TOKEN_403}, "custom deployment protection rules were not read"),
                                  ({POLICIES: TOKEN_403}, "its branch/tag rules were not read")):
            _, cap = self.deploy(**overrides)
            self.assertIn(reason, first_reason(cap), overrides)

    def test_unreadable_custom_rules_stay_unknown_and_named(self):
        result, cap = self.deploy(**{CUSTOM_RULES: TOKEN_403})
        self.assertIn("its custom deployment protection rules were not read", details_text(cap))
        item = by_what(result)["custom deployment protection rules of environment github-pages"]
        self.assertEqual((item["cause"], item["permission"]), ("token", "Actions: read"))

    def test_a_missing_custom_rules_read_stays_unknown(self):
        responses = answers()
        responses.pop(CUSTOM_RULES)  # the fake answers 404: not read
        result = run("--json", responses=responses)
        cap = write_caps(result)["run_credentialed_workflow"]
        self.assertEqual(cap["status"], "unknown")
        self.assertIn("its custom deployment protection rules were not read", details_text(cap))
        self.assertIn("custom deployment protection rules of environment github-pages", by_what(result))

    def test_a_custom_rule_is_not_modeled(self):
        _, cap = self.deploy(**{CUSTOM_RULES: {"body": {"total_count": 1, "custom_deployment_protection_rules": [
            {"id": 1, "enabled": True, "app": {"slug": "acme-demo-gate"}}]}}})
        self.assertIn("1 custom deployment protection rule(s), decided by an app", details_text(cap))

    def test_unreadable_branch_rules_stay_unknown_and_named(self):
        result, cap = self.deploy(**{f"repos/{REPO}/environments/github-pages/deployment-branch-policies?per_page=100":
                                     TOKEN_403})
        self.assertIn("its branch/tag rules were not read", details_text(cap))
        self.assertEqual(by_what(result)["branch/tag rules of environment github-pages"]["permission"], "Actions: read")

    def test_a_branch_rule_that_is_not_modeled(self):
        _, cap = self.deploy(**policies(("ma?n", "branch")))
        self.assertIn("a branch rule could not be resolved", details_text(cap))

    def test_glob_characters_in_a_branch_rule_are_unknown_never_yes_or_no(self):
        """`?`, `[...]` and `{...}` are not modeled: the deploy stays unknown, for that reason, even when the rule
        would (or would not) cover main. Only a rule the model reads (a literal or `*`) can decide."""
        for rule in ("ma?n", "mai?", "ma[i]n", "[m]ain", "{main}", "{main,dev}", "ma{i}n"):
            for rules in (((rule, "branch"),), ((rule, "branch"), ("v*", "tag")), ((rule, "branch"), ("dev", "branch"))):
                _, cap = self.deploy(**policies(*rules))
                self.assertEqual((cap["status"], deploy_paths(cap)["push"]), ("unknown", "unknown"), rules)
                self.assertIn("a branch rule could not be resolved", details_text(cap), rules)

    def test_a_branch_rule_for_other_branches(self):
        self.deploy(**policies(("release/*", "branch")))

    def test_protected_branches_only_is_not_modeled(self):
        envs = answers()[ENVIRONMENTS]
        envs = json.loads(json.dumps(envs))
        envs["body"]["environments"][0]["deployment_branch_policy"] = {"custom_branch_policies": False,
                                                                       "protected_branches": True}
        _, cap = self.deploy(**{ENVIRONMENTS: envs})
        self.assertIn("(protected branches only)", details_text(cap))

    def test_a_trigger_that_does_not_fire_on_main(self):
        self.deploy(**workflow("  push:\n    branches: [develop]\n  workflow_dispatch:\n"))

    def test_a_tag_trigger_is_not_measured_against_branch_rules(self):
        result, _ = self.deploy(**workflow("  push:\n    tags: ['v*']\n"))
        self.assertEqual(write_caps(result)["run_release_automation"]["status"], "unknown")


class OtherYesTests(unittest.TestCase):
    def test_any_branch_rule_and_a_push_with_no_filter(self):
        for overrides in (policies(("*", "branch")), workflow("  push:\n"), policies(("main", "branch"), ("v*", "tag"))):
            result = run("--json", responses=answers(**overrides))
            cap = write_caps(result)["run_credentialed_workflow"]
            self.assertEqual(cap["status"], "yes", overrides)
            self.assertIn(DEPLOY_YES, details_text(cap))

    def test_a_push_with_no_filter_also_fires_on_tags_and_those_stay_unknown(self):
        """A tag push runs on the tag, which the environment does not allow: only the branch push is a YES."""
        caps = write_caps(run("--json", responses=answers(**workflow("  push:\n"))))
        for cap_id in ("run_release_automation", "trigger_tag_workflows"):
            self.assertEqual(caps[cap_id]["status"], "unknown", cap_id)
            self.assertNotIn(DEPLOY_YES, details_text(caps[cap_id]))


class PatternTests(unittest.TestCase):
    def test_push_trigger_on_the_default_branch(self):
        cases = [({"event": "push"}, True), ({"event": "push", "branches": ["main"]}, True),
                 ({"event": "push", "branches": ["**"]}, True), ({"event": "push", "branches": ["ma*"]}, True),
                 ({"event": "push", "branches": ["develop"]}, False),
                 ({"event": "push", "branches": ["**", "!main"]}, False),
                 ({"event": "push", "branches_ignore": ["develop"]}, False),
                 ({"event": "push", "tags": ["v*"]}, False), ({"event": "push", "tags_ignore": ["x"]}, False),
                 ({"event": "push", "branches": ["mai?"]}, False), ({"event": "workflow_dispatch"}, False)]
        for trigger, expected in cases:
            self.assertIs(fires_on_default_push(trigger, "main"), expected, trigger)
        self.assertIs(fires_on_default_push({"event": "push", "branches": ["release/*"]}, "release/a/b"), False)
        self.assertIs(fires_on_default_push({"event": "push", "branches": ["release/**"]}, "release/a/b"), True)

    def test_environment_branch_rules(self):
        def allows(branch, *rules):
            return environment_allows_branch({"branch_patterns": [{"name": n, "type": t} for n, t in rules]}, branch)
        self.assertIs(True, allows("main", ("main", "branch")))
        self.assertIs(True, allows("main", ("*", "branch")))
        self.assertIs(False, allows("main", ("main", "tag")))
        self.assertIs(False, allows("main", ("v*", "tag")))
        self.assertIs(False, allows("main"))
        self.assertIs(False, allows("release/a/b", ("release/*", "branch")))
        self.assertIs(False, allows("a/b", ("**", "branch")))  # the narrower reading: `*` never crosses a slash
        self.assertIsNone(allows("main", ("ma?n", "branch")))
        self.assertIsNone(allows("main", ("main", None)))
        self.assertIsNone(allows("main", ("dev", "branch"), ("ma[i]n", "branch")))
        for rule in ("{main}", "{main,dev}", "ma{i}n", "mai?", "[m]ain"):
            self.assertIsNone(allows("main", (rule, "branch")), rule)
        # A branch named with the glob characters themselves: never a literal match (a wrong YES).
        for name in ("a{b}", "a?b", "a[b]"):
            self.assertIsNone(allows(name, (name, "branch")), name)
        self.assertIs(True, allows("main", ("ma[i]n", "branch"), ("main", "branch")))


class ReadOnlyWhereItDecidesTests(unittest.TestCase):
    def commands(self, responses):
        gh = ReplayGh(responses)
        run_cli(["check", REPO, "--json"], gh)
        return [c[4] for c in gh.commands]

    def test_custom_rules_read_only_for_a_branch_limit_without_reviewer(self):
        self.assertIn(CUSTOM_RULES, self.commands(answers()))
        envs = json.loads(json.dumps(answers()[ENVIRONMENTS]))
        envs["body"]["environments"][0]["protection_rules"] = [
            {"type": "required_reviewers", "reviewers": [{"type": "User"}]}]
        self.assertNotIn(CUSTOM_RULES, self.commands(answers(**{ENVIRONMENTS: envs})))

    def test_demos_never_read_it_and_keep_their_shape(self):
        for repo in (AUTO, MANUAL):
            result = check_json(repo)
            self.assertTrue(all("custom_rules" not in e for e in result["snapshot"]["environments"] or []))


if __name__ == "__main__":
    unittest.main()
