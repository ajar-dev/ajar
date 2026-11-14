"""GitHub's 403 for a feature the plan lacks ("Upgrade to GitHub Pro or make this repository public to enable
this feature.") versus the 403 for a missing permission. Offline, synthetic data only (acme-demo/).

The text was read on 14/11/2026 from rulesets, rules/branches/main and branches/main/protection of a private
repository on GitHub Free. Per the docs, rulesets and protected branches exist in private repositories only on
paid plans, environments only on GitHub Pro/Team (users/organizations) and required reviewers there only on
GitHub Enterprise. The same plan 403 on any other read stays unread, with unknown_reason "plan".
"""
import base64
import json
import unittest

from ajar import capabilities, core, report
from ajar import apply as ap
from ajar.api import ApiResult, plan_limited
from ajar.output import unknown_reason
from ajar.reader import read_repository
from tests.test_apply import FakeGitHub, Isolated, run
from tests.test_cli import AUTO, MANUAL, ORG, SHORT_LIMIT, check_json
from tests.test_private import FORBIDDEN, REPO, ROOT, ROOT_LISTING, cap, check, getter, responses

PLAN_TEXT = "Upgrade to GitHub Pro or make this repository public to enable this feature."
PLAN = {"stderr": f"gh: {PLAN_TEXT} (HTTP 403)"}
RULESETS = f"repos/{REPO}/rulesets?includes_parents=true&per_page=100"
RULES = f"repos/{REPO}/rules/branches/main?per_page=100"
BRANCH = f"repos/{REPO}/branches/main"
PROTECTION = f"repos/{REPO}/branches/main/protection"
ENVIRONMENTS = f"repos/{REPO}/environments?per_page=100"
SECRETS = f"repos/{REPO}/actions/secrets?per_page=100"
ORG_SECRETS = f"repos/{REPO}/actions/organization-secrets?per_page=100"
RELEASE_JOB = ".github/workflows/release.yml"
BLOCKED = ("default_branch_ruleset", "tag_ruleset", "move_secrets_to_environment")


def free_private(owner="User", answer=PLAN, workflows=False, **overrides):
    """The case reported: private repository on GitHub Free, read with a token that lacks admin reads.
    Rulesets and branch rules answer `answer`; the branch is not protected (nothing can protect it here);
    environments, secrets, workflow states, Actions and immutable releases answer the permission 403."""
    base = {RULESETS: answer, RULES: answer, BRANCH: {"body": {"name": "main", "protected": False}},
            ENVIRONMENTS: FORBIDDEN, ROOT: ROOT_LISTING}
    return responses(owner, workflows=workflows, **{**base, **overrides})


def changes(result):
    p = result["protections"]
    return {c["id"]: c for c in result["recommendation"]["required_changes"] + p["required_if_raised"] + p["changes"]}


class DetectionTests(unittest.TestCase):
    def test_only_the_plan_text_on_a_403_counts(self):
        self.assertTrue(plan_limited(ApiResult("GET /x", False, status=403, error=f"gh: {PLAN_TEXT} (HTTP 403)")))
        self.assertTrue(plan_limited(ApiResult("GET /x", False, status=403, error=f"{PLAN_TEXT} (HTTP 403)")))  # server
        self.assertTrue(plan_limited(ApiResult("GET /x", False, status=403,
                                               error="Upgrade to GitHub Team or make this repository public to enable this feature.")))
        for status, error in ((403, "gh: Resource not accessible by personal access token (HTTP 403)"),
                              (403, "gh: Must have admin rights to Repository. (HTTP 403)"),
                              (404, f"gh: {PLAN_TEXT} (HTTP 404)"), (403, None)):
            self.assertFalse(plan_limited(ApiResult("GET /x", False, status=status, error=error)), (status, error))


class PersonalFreeTests(unittest.TestCase):
    """Private repository on a personal account, GitHub Free: the case in the report."""

    @classmethod
    def setUpClass(cls):
        cls.snapshot = read_repository(REPO, getter(free_private()))
        cls.result = core.check_snapshot(cls.snapshot, "prepare-release", REPO)
        cls.details = report.render_check(cls.result)
        cls.short = report.render_short(cls.result)

    def test_rulesets_and_branch_rules_are_absent_not_unread(self):
        self.assertEqual(self.snapshot["rulesets"], [])
        self.assertEqual(self.snapshot["default_branch"]["active_rules"], [])
        self.assertEqual([i["feature"] for i in self.result["plan_limited"]], ["rulesets", "branch_rules"])
        unread = {u["what"]: u for u in self.result["unread"]}
        self.assertNotIn("rulesets", unread)
        self.assertNotIn("active rules on branch main", unread)
        for what in ("environments", "repository secret names", "immutable releases", "whether Actions is enabled",
                     "workflow states"):
            self.assertEqual((unread[what]["status"], unread[what].get("plan")), (403, None), what)

    def test_items_that_depended_only_on_rulesets_leave_unknown(self):
        for cap_id in ("push_branches", "push_default_branch", "land_without_approval", "create_tags",
                       "create_github_release"):
            item = cap(self.result, "write", cap_id)
            self.assertEqual((item["status"], item["unknown_reason"]), ("yes", None), cap_id)
        evidence = [e for e in cap(self.result, "write", "push_branches")["evidence"] if e["kind"] == "docs"]
        self.assertIn(capabilities.DOC_RULESETS, [e["url"] for e in evidence])

    def test_permission_403s_stay_needs_admin(self):
        item = cap(self.result, "write", "read_repo_secrets")
        self.assertEqual((item["status"], item["unknown_reason"]), ("unknown", "needs_admin"))

    def test_rulesets_are_never_suggested_as_if_they_could_be_applied(self):
        found = changes(self.result)
        for cap_id in ("default_branch_ruleset", "tag_ruleset"):
            self.assertIs(found[cap_id]["available"], False)
            self.assertIn("need GitHub Pro, or a public repository", found[cap_id]["plan_note"])
            self.assertEqual(found[cap_id]["effects"], [])
        self.assertNotIn("available", found["immutable_releases"])  # not limited by plan in the docs
        self.assertIn("not available on this GitHub plan: rulesets and branch protection in a private repository "
                      "need GitHub Pro, or a public repository; left out of the simulation", self.details.replace("\n      ", " "))

    def test_residual_risk_has_no_protection_the_plan_does_not_allow(self):
        residual = self.result["residual_risk"]
        self.assertEqual(residual["plan_excluded"], ["default_branch_ruleset", "tag_ruleset"])
        self.assertIn("land code on the default branch with no approval", residual["text"])
        self.assertIn("RESIDUAL RISK (write, every change this GitHub plan allows here)", self.short)
        simulation = self.result["recommendation"]["simulation"]
        self.assertEqual(simulation["status_after"]["create_tags"], "yes")
        self.assertEqual(simulation["status_after"]["land_without_approval"], "yes")

    def test_terminal_says_not_available_on_this_github_plan(self):
        self.assertIn("NOT AVAILABLE ON THIS GITHUB PLAN: rulesets, branch rules; none applies here", self.short)
        self.assertIn("not available on this GitHub plan here, so left out: the default branch ruleset, the tag ruleset",
                      self.short.replace("\n  ", " "))
        self.assertIn("Not available on this GitHub plan here (HTTP 403), so none applies: rulesets", self.details)
        self.assertNotIn("rulesets (HTTP 403, needs admin", self.details)
        self.assertLessEqual(len(self.short.splitlines()), SHORT_LIMIT)
        self.assertLessEqual(max(len(line) for line in self.details.splitlines()), report.WIDTH)

    def test_plan_limited_protection_is_known_too(self):
        snapshot = read_repository(REPO, getter(free_private(**{BRANCH: {"body": {"name": "main", "protected": True}},
                                                                PROTECTION: PLAN})))
        self.assertEqual(snapshot["default_branch"]["protection"]["classic"], False)
        self.assertIn("classic_protection", [i["feature"] for i in snapshot["plan_limited"]])
        result = core.check_snapshot(snapshot, "prepare-release", REPO)
        self.assertEqual(cap(result, "write", "push_default_branch")["status"], "yes")


class PermissionVersusPlanTests(unittest.TestCase):
    def test_the_permission_403_keeps_the_old_answer(self):
        result = check(free_private(answer=FORBIDDEN))
        self.assertNotIn("plan_limited", result)
        unread = {u["what"]: u for u in result["unread"]}
        self.assertEqual((unread["rulesets"]["status"], unread["rulesets"].get("plan")), (403, None))
        for cap_id in ("push_branches", "create_tags", "push_default_branch"):
            self.assertEqual(cap(result, "write", cap_id)["unknown_reason"], "needs_admin", cap_id)
        self.assertFalse([c for c in changes(result).values() if "available" in c])
        self.assertNotIn("plan_excluded", result["residual_risk"])
        self.assertNotIn("GitHub plan", report.render_check(result) + report.render_short(result))

    def test_plan_403_on_another_read_is_unknown_reason_plan(self):
        answers = responses("Organization", **{ENVIRONMENTS: PLAN, SECRETS: {"body": {"secrets": []}},
                                               ORG_SECRETS: {"body": {"secrets": []}}})
        result = check(answers)
        self.assertNotIn("plan_limited", result)  # environments are not read as absent
        self.assertIs(next(u for u in result["unread"] if u["what"] == "environments")["plan"], True)
        item = cap(result, "write", "read_repo_secrets")
        self.assertEqual((item["status"], item["unknown_reason"]), ("unknown", "plan"))
        details, short = report.render_check(result), report.render_short(result)
        self.assertIn("UNKNOWN (not available on this GitHub plan): read secrets", details)
        self.assertIn("environments (HTTP 403, not available on this GitHub plan, GET .../environments)", details)
        self.assertIn("unknown (not available on this GitHub plan): reading secrets", short.replace("\n    ", " "))
        self.assertIn("COULD NOT READ: 4 item(s), 3 need admin to read, 1 not available on this GitHub plan", short)

    def test_a_mix_of_plan_and_permission_is_other(self):
        unread = [{"endpoint": "GET /a", "status": 403, "plan": True}, {"endpoint": "GET /b", "status": 403}]
        evidence = [{"kind": "api", "endpoint": "GET /a", "_unread": ["GET /a", "GET /b"]}]
        self.assertEqual(unknown_reason({"status": "unknown", "evidence": evidence}, unread), "other")
        self.assertEqual(unknown_reason({"status": "unknown", "evidence": evidence}, unread[:1] + [
            {"endpoint": "GET /b", "status": 403, "plan": True}]), "plan")


class OrganizationFreeTests(unittest.TestCase):
    def test_private_organization_names_team_and_keeps_triage(self):
        result = check(free_private("Organization", workflows=True))
        self.assertEqual(result["recommendation"]["recommended_now"], "triage")
        found = changes(result)
        for cap_id in BLOCKED:
            self.assertIs(found[cap_id]["available"], False, cap_id)
        self.assertIn("need GitHub Team or GitHub Enterprise Cloud, or a public repository",
                      found["tag_ruleset"]["plan_note"])
        self.assertIn("required reviewers in a private repository need GitHub Enterprise Cloud",
                      found["move_secrets_to_environment"]["plan_note"])
        short = report.render_short(result)
        self.assertIn("the environment with a required reviewer, the default branch ruleset, the tag ruleset",
                      short.replace("\n  ", " "))
        self.assertLessEqual(len(short.splitlines()), SHORT_LIMIT)


class RequiredChangeTests(unittest.TestCase):
    """A credentialed release job: the required environment is not on this plan either."""

    @classmethod
    def setUpClass(cls):
        cls.result = check(free_private(workflows=True))

    def test_required_change_is_flagged_and_not_simulated(self):
        rec = self.result["recommendation"]
        required = rec["required_changes"][0]
        self.assertEqual((required["id"], required["available"]), ("move_secrets_to_environment", False))
        self.assertIn("they need a public repository", required["plan_note"])
        self.assertEqual(rec["condition"], "applying the required changes, which are not available on this GitHub plan here")
        self.assertEqual(rec["simulation"]["status_after"]["run_release_automation"], "yes")
        self.assertIn("fire release automation with a credential", self.result["residual_risk"]["text"])
        self.assertIn("Some of those protections are not available on this GitHub plan here.", rec["role_note"]["text"])

    def test_short_output_fits(self):
        short = report.render_short(self.result)
        self.assertIn("  - required: credentials behind a required reviewer (not available on this GitHub plan)", short)
        self.assertIn("move to it after the required change below", short)
        self.assertLessEqual(len(short.splitlines()), SHORT_LIMIT)

    def test_environment_reviewers_are_ignored_on_this_plan(self):
        """Docs: on GitHub Free, rules of an environment in a repository that is not public are ignored."""
        env = {"body": {"environments": [{"name": "release", "protection_rules": [
            {"type": "required_reviewers", "prevent_self_review": True, "reviewers": [{"type": "User"}]}]}]}}
        answers = free_private(workflows=True, **{ENVIRONMENTS: env})
        workflow = f"repos/{REPO}/contents/{RELEASE_JOB}?ref=main"
        text = "on:\n  push:\n    tags: [\"v*\"]\njobs:\n  ship:\n    runs-on: ubuntu-latest\n" \
               "    environment: release\n    steps:\n      - run: echo ${{ secrets.PACKAGE_KEY }}\n"
        answers[workflow] = {"body": {"content": base64.b64encode(text.encode()).decode()}}
        result = check(answers)
        self.assertEqual(cap(result, "write", "run_release_automation")["status"], "yes")
        public = check({**answers, f"repos/{REPO}": {"body": {**answers[f"repos/{REPO}"]["body"], "visibility": "public",
                                                              "private": False}}})
        self.assertEqual(cap(public, "write", "run_release_automation")["status"], "gated")


class PublicUnchangedTests(unittest.TestCase):
    def test_the_plan_text_on_a_public_repository_changes_nothing(self):
        """GitHub only sends it for a repository that is not public; if it ever did, it stays an ordinary 403."""
        def public(answer):
            answers = free_private("Organization", answer=answer, workflows=True)
            meta = answers[f"repos/{REPO}"]["body"]
            answers[f"repos/{REPO}"] = {"body": {**meta, "visibility": "public", "private": False}}
            result = check(answers)
            for item in result["unread"]:
                item.pop("reason")
            return result
        plan, permission = public(PLAN), public(FORBIDDEN)
        for result in (plan, permission):
            for c in result["roles"]["write"]["capabilities"]:
                for e in c["evidence"]:
                    e.pop("reason", None)
        self.assertNotIn("plan_limited", plan)
        self.assertEqual(json.dumps({k: v for k, v in plan.items() if k != "snapshot"}, sort_keys=True),
                         json.dumps({k: v for k, v in permission.items() if k != "snapshot"}, sort_keys=True))

    def test_demos_have_no_plan_keys(self):
        for repo in (AUTO, MANUAL, ORG):
            for personal in (False, True):
                result = check_json(repo, personal=personal)
                text = json.dumps(result)
                for key in ('"plan_limited"', '"plan_excluded"', '"plan_note"', '"plan": true'):
                    self.assertNotIn(key, text, (repo, personal, key))


PLAN_REPO = "acme-demo/private-app"


class PlanFake(FakeGitHub):
    """A private personal repository on GitHub Free behind the fake gh: rulesets and branch rules answer
    the plan 403, and so would any ruleset write."""

    def __init__(self, **kwargs):
        super().__init__(repo=PLAN_REPO, **kwargs)
        meta = self.static[f"repos/{PLAN_REPO}"]["body"]
        meta.update(visibility="private", private=True, owner={**meta.get("owner", {}), "type": "User"})

    def read(self, path):
        plain = path.split("?")[0]
        if plain in (f"repos/{PLAN_REPO}/rulesets", f"repos/{PLAN_REPO}/rules/branches/main"):
            return 403, {"message": PLAN_TEXT}
        return super().read(path)


class ApplyRefusesTests(Isolated):
    def test_apply_refuses_before_any_write(self):
        for args in (["apply", PLAN_REPO], ["apply", PLAN_REPO, "--plan"]):
            fake = PlanFake()
            code, out, err, prompts = run(args, fake, answers=[f"apply {PLAN_REPO}", "immutable"])
            self.assertEqual((code, fake.writes, prompts), (ap.EXIT_NOT_ON_PLAN, [], []), args)
            self.assertIn("Not available on this GitHub plan: the default branch ruleset and the tag ruleset: "
                          "rulesets and branch protection in a private repository need GitHub Pro, or a public "
                          "repository", err)
            self.assertIn("Nothing was changed.", err)

    def test_plan_refusal_is_none_without_a_blocked_change(self):
        self.assertIsNone(ap.plan_refusal(PLAN_REPO, [{"id": "immutable_releases", "text": "turn on immutable releases"}]))


if __name__ == "__main__":
    unittest.main()
