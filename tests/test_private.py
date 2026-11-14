"""Private and internal repositories, and the 404 on the workflows directory. Offline, synthetic data only.

The fixtures here are built from the synthetic organization fixture, renamed to a fictional repository.
"""
import itertools
import json
import unittest

from ajar import capabilities, core, report
from ajar.capabilities import analyze
from ajar.api import KIND_RATE, ApiResult, ReadStopped, classify_failure
from ajar.reader import read_repository
from ajar.recommend import _residual_risk, apply_hardening, recommend
from tests.test_ajar import snap
from tests.test_cli import AUTO, MANUAL, ORG, RATE_LIMITED, check_json, load

REPO = "acme-demo/private-app"
FORBIDDEN = {"stderr": "gh: Resource not accessible by personal access token (HTTP 403)"}
NOT_FOUND = {"stderr": "gh: Not Found (HTTP 404)"}
ROOT_LISTING = {"body": [{"name": "README.md", "path": "README.md", "type": "file"},
                         {"name": "src", "path": "src", "type": "dir"}]}
WORKFLOWS_DIR = f"repos/{REPO}/contents/.github/workflows?ref=main"
WORKFLOW_LIST = f"repos/{REPO}/actions/workflows?per_page=100"
ROOT = f"repos/{REPO}/contents/?ref=main"


def responses(owner="User", visibility="private", allow_forking=True, workflows=True, **overrides):
    """The synthetic organization fixture as `acme-demo/private-app`, with another owner and visibility."""
    renamed = json.loads(json.dumps(load(ORG)).replace(ORG, REPO))
    meta = renamed[f"repos/{REPO}"]["body"]
    renamed[f"repos/{REPO}"] = {"body": {**meta, "visibility": visibility, "private": visibility != "public",
                                         "allow_forking": allow_forking, "owner": {**meta["owner"], "type": owner}}}
    if not workflows:  # no workflow directory on the default branch, read with a token that cannot list workflows
        for key in [k for k in renamed if k.startswith(f"repos/{REPO}/contents/.github/workflows")]:
            del renamed[key]
        renamed[WORKFLOWS_DIR] = NOT_FOUND
        renamed[WORKFLOW_LIST] = FORBIDDEN
    renamed.update(overrides)
    return renamed


def getter(answers):
    def get(path, paginate=False, timeout=None):
        endpoint = "GET /" + path.split("?")[0]
        answer = answers.get(path, NOT_FOUND)
        if "body" not in answer:
            status, kind, message = classify_failure(1, answer["stderr"])
            return ApiResult(endpoint, False, status=status, error=message, kind=kind)
        return ApiResult(endpoint, True, data=answer["body"], status=200)
    return get


def check(answers, intent="prepare-release"):
    return core.check_snapshot(read_repository(REPO, getter(answers)), intent, REPO)


def cap(result, role, cap_id):
    return next(c for c in result["roles"][role]["capabilities"] if c["id"] == cap_id)


class PersonalPrivateTests(unittest.TestCase):
    def test_never_recommends_no_role_or_fork_only(self):
        for intent in ("prepare-release", "review-only"):
            for workflows in (True, False):
                rec = check(responses(workflows=workflows), intent)["recommendation"]
                self.assertNotRegex(rec["recommended_now"], r"^no role|fork only", (intent, workflows))
                self.assertEqual(rec["recommended_now"], "no access yet; the maintainer keeps doing the work")
                self.assertEqual(rec["smallest_role"], "write")
                self.assertIsNone(rec["role_now"])
                self.assertNotEqual(rec["decision"], "no_role_needed")

    def test_note_names_collaborator_maintainer_and_organization(self):
        note = check(responses())["recommendation"]["role_note"]["text"]
        for part in ("private and on a personal account", "cannot see the repository or fork it",
                     "smallest possible role is collaborator (write), with the protections",
                     "moving the repository to an organization"):
            self.assertIn(part, note)
        self.assertIn("which goes past this request", check(responses(), "review-only")["recommendation"]["role_note"]["text"])
        self.assertNotIn("receives contributions by pull request", note)
        self.assertNotIn("the maintainer keeps doing the work", note)  # said once, in "Recommended now"

    def test_protections_are_for_write(self):
        result = check(responses())
        self.assertEqual(result["protections"]["for_role"], "write")
        self.assertTrue(result["recommendation"]["required_changes"] or result["protections"]["changes"])

    def test_collaborator_fork_is_yes_with_the_docs(self):
        result = check(responses())
        fork = cap(result, "write", "propose_via_fork")
        self.assertEqual(fork["status"], "yes")
        self.assertEqual({e.get("url") for e in fork["evidence"] if e["kind"] == "docs"}, {capabilities.DOC_PERSONAL, capabilities.DOC_FORKS})
        for role in ("triage", "maintain"):  # roles that do not exist on a personal account stay as they were
            self.assertEqual(cap(result, role, "propose_via_fork")["status"], "unknown")

    def test_fork_stays_unknown_without_allow_forking(self):
        for allow in (False, None):
            self.assertEqual(cap(check(responses(allow_forking=allow)), "write", "propose_via_fork")["status"], "unknown")

    def test_unknown_owner_never_says_no_role(self):
        snapshot = snap({}, [], None)
        snapshot["repo"]["visibility"] = "private"
        rec = recommend(snapshot)
        self.assertNotRegex(rec["recommended_now"], r"^no role|fork only")
        self.assertTrue(rec["recommended_now"].startswith("no access yet"))


class OrganizationPrivateTests(unittest.TestCase):
    """Today's model has no read role: a private organization repository falls back to triage, never to no role."""

    def test_falls_back_to_triage(self):
        for visibility in ("private", "internal"):
            for intent, decision in (("prepare-release", "no_role_confirmed"), ("review-only", "grant_now")):
                rec = check(responses("Organization", visibility), intent)["recommendation"]
                self.assertEqual((rec["recommended_now"], rec["decision"]), ("triage", decision), (visibility, intent))
                self.assertIsNone(rec["role_note"])

    def test_fork_in_an_organization_is_unchanged(self):
        result = check(responses("Organization"))
        for role in ("triage", "write", "maintain"):
            self.assertEqual(cap(result, role, "propose_via_fork")["status"], "unknown")


class PublicUnchangedTests(unittest.TestCase):
    def test_public_recommendations_stay_as_they_were(self):
        expected = {
            (AUTO, True, "prepare-release"): ("harden_first", "no role (pull requests from a fork only)"),
            (AUTO, False, "prepare-release"): ("harden_first", "triage"),
            (AUTO, True, "review-only"): ("no_role_needed", "no role (public reviews and comments need none)"),
            (AUTO, False, "review-only"): ("grant_now", "triage"),
            (MANUAL, True, "prepare-release"): ("grant_now", "write"),
            (MANUAL, True, "review-only"): ("no_role_needed", "no role (public reviews and comments need none)"),
        }
        for (repo, personal, intent), pair in expected.items():
            rec = check_json(repo, "--intent", intent, personal=personal)["recommendation"]
            self.assertEqual((rec["decision"], rec["recommended_now"]), pair, (repo, personal, intent))

    def test_public_personal_note_keeps_the_pull_request_alternative(self):
        note = check_json(AUTO, personal=True)["recommendation"]["role_note"]["text"]
        self.assertIn("the maintainer does the merges and receives contributions by pull request", note)

    def test_public_synthetic_repo_is_the_same_as_the_organization_fixture(self):
        renamed = check(responses("Organization", "public"))
        original = check_json(ORG)
        for key in ("decision", "recommended_now", "smallest_role", "role_now"):
            self.assertEqual(renamed["recommendation"][key], original["recommendation"][key])


class WorkflowDirectoryTests(unittest.TestCase):
    def test_404_with_a_working_content_read_means_no_workflow_files(self):
        snapshot = read_repository(REPO, getter(responses(workflows=False, **{ROOT: ROOT_LISTING})))
        self.assertEqual(snapshot["workflows"], [])
        self.assertNotIn(".github/workflows directory", [u["what"] for u in snapshot["unread"]])
        result = core.check_snapshot(snapshot, "prepare-release", REPO)
        for cap_id in ("run_release_automation", "run_credentialed_workflow", "trigger_tag_workflows"):
            self.assertEqual(cap(result, "write", cap_id)["status"], "no", cap_id)
        # A new workflow on a new branch still reaches the secrets: the unread secret list keeps it unknown.
        secrets = cap(result, "write", "read_repo_secrets")
        self.assertEqual((secrets["status"], secrets["unknown_reason"]), ("unknown", "needs_admin"))
        self.assertIn("workflows on other branches", result["not_visible"])

    def test_404_without_proof_stays_unread(self):
        for root in (NOT_FOUND, FORBIDDEN, {"body": {"type": "file"}}):
            snapshot = read_repository(REPO, getter(responses(workflows=False, **{ROOT: root})))
            self.assertIsNone(snapshot["workflows"], root)
            self.assertIn(".github/workflows directory", [u["what"] for u in snapshot["unread"]])
            result = core.check_snapshot(snapshot, "prepare-release", REPO)
            self.assertEqual(cap(result, "write", "run_release_automation")["status"], "unknown")

    def test_listed_workflows_keep_the_404_unread(self):
        listed = {"body": {"total_count": 1, "workflows": [{"path": ".github/workflows/ship.yml", "state": "active"}]}}
        snapshot = read_repository(REPO, getter(responses(workflows=False, **{ROOT: ROOT_LISTING, WORKFLOW_LIST: listed})))
        self.assertIsNone(snapshot["workflows"])

    def test_proof_read_only_happens_after_the_404(self):
        seen = []
        get = getter(responses(**{ROOT: ROOT_LISTING}))
        read_repository(REPO, lambda path, **kw: seen.append(path) or get(path, **kw))
        self.assertNotIn(ROOT, seen)

    def test_rate_limit_on_the_proof_read_stops_everything(self):
        with self.assertRaises(ReadStopped) as stopped:
            read_repository(REPO, getter(responses(workflows=False, **{ROOT: {"stderr": RATE_LIMITED}})))
        self.assertEqual(stopped.exception.result.kind, KIND_RATE)


class ResidualWordingTests(unittest.TestCase):
    def test_unconfirmed_publish_reads_may_still_be_able_to(self):
        snapshot = snap({}, [], "User")
        snapshot["rulesets"] = None
        residual = recommend(snapshot)["residual_risk"]
        self.assertTrue(residual.startswith("write may still be able to publish (not confirmed) a new GitHub Release"),
                        residual)
        self.assertNotIn("possibly", residual)

    def test_confirmed_publish_keeps_can_still(self):
        residual = recommend(snap({}, [], "User"))["residual_risk"]
        self.assertTrue(residual.startswith("write can still publish a new GitHub Release"), residual)

    def test_unconfirmed_publish_with_other_items(self):
        snapshot = snap({}, [], "User", releases=(1, 1))
        snapshot["rulesets"] = None
        residual = recommend(snapshot)["residual_risk"]
        self.assertIn("; it can still replace assets of published releases that are not locked", residual)


ADMIN_FORBIDDEN = {  # on top of what the base fixture already answers with 403
    f"repos/{REPO}/rulesets?includes_parents=true&per_page=100": FORBIDDEN,
    f"repos/{REPO}/rules/branches/main?per_page=100": FORBIDDEN,
    f"repos/{REPO}/environments?per_page=100": FORBIDDEN,
    ROOT: ROOT_LISTING,
}
EXPECTED_RESIDUAL = (
    "write may still be able to publish (not confirmed) a new GitHub Release with assets using a tag outside v* "
    "or one that exists, and the assets need not match the code; read secrets with its own workflow on a new branch "
    "(not confirmed); it can still replace assets of published releases that are not locked.")


def admin_forbidden():
    """Private repository on a personal account, read with a token that gets 403 on everything admin reads."""
    return responses(workflows=False, **ADMIN_FORBIDDEN)


class AdminForbiddenPersonalPrivateTests(unittest.TestCase):
    """`acme-demo/private-app` with no workflow files and 403 on rulesets, branch rules, protection, secrets,
    environments, Actions and immutable releases."""

    @classmethod
    def setUpClass(cls):
        cls.result = check(admin_forbidden())
        cls.text = report.render_check(cls.result)

    def test_the_case_is_the_one_described(self):
        unread = {u["what"] for u in self.result["unread"]}
        for what in ("rulesets", "active rules on branch main", "classic protection of branch main", "environments",
                     "repository secret names", "immutable releases", "whether Actions is enabled"):
            self.assertIn(what, unread)
        self.assertEqual(cap(self.result, "write", "propose_via_fork")["status"], "yes")
        self.assertEqual(self.result["residual_risk"]["role"], "write")

    def test_residual_risk_states_only_what_is_confirmed(self):
        self.assertEqual(self.result["residual_risk"]["text"], EXPECTED_RESIDUAL)

    def test_new_branch_rule_binds_even_with_the_rules_unread(self):
        """A new rule with no bypass only restricts: landing with no approval goes from UNKNOWN to NO."""
        change = next(c for c in self.result["protections"]["required_if_raised"] + self.result["protections"]["changes"]
                      if c["id"] == "default_branch_ruleset")
        effects = {e["id"]: (e["before"], e["after"]) for e in change["effects"]}
        self.assertEqual(effects["land_without_approval"], ("unknown", "no"))
        self.assertEqual(effects["push_default_branch"], ("unknown", "no"))
        self.assertNotIn("land code", self.result["residual_risk"]["text"])

    def test_unread_rules_stay_unread(self):
        """The simulated rule never turns the real rules into read ones."""
        snapshot = read_repository(REPO, getter(admin_forbidden()))
        plan = recommend(snapshot)["protections_if_raised"]
        after = apply_hardening(snapshot, plan)
        self.assertIsNone(after["rulesets"])
        self.assertIsNone(after["default_branch"]["active_rules"])
        caps = {c["id"]: c["status"] for c in analyze(after)["capabilities"]["write"]}
        self.assertEqual(caps["create_github_release"], "unknown")  # the tag rule cannot be checked against them
        no_rule = analyze(apply_hardening(snapshot, [i for i in plan if i["id"] != "default_branch_ruleset"]))
        self.assertEqual({c["id"]: c["status"] for c in no_rule["capabilities"]["write"]}["land_without_approval"],
                         "unknown")

    def test_recommendation_lines_wrap_and_do_not_repeat_the_note(self):
        lines = self.text.splitlines()
        self.assertLessEqual(max(len(line) for line in lines), report.WIDTH)
        recommended = [line for line in lines if line.startswith("  Recommended now: ")]
        self.assertEqual(recommended, ["  Recommended now: no access yet; the maintainer keeps doing the work"])
        note = self.result["recommendation"]["role_note"]["text"]
        self.assertNotIn("the maintainer keeps doing the work", note)
        self.assertIn("smallest possible role is collaborator (write)", note)

    def test_residual_block_in_the_report(self):
        block = next(b for b in self.text.split("\n\n") if b.startswith("RESIDUAL RISK"))
        self.assertEqual(block.replace("\n  ", " "), "RESIDUAL RISK (write, all changes applied): " + EXPECTED_RESIDUAL)


class ResidualMarkerTests(unittest.TestCase):
    """Every UNKNOWN item carries "(not confirmed)" under "may still be able to"; YES items under "can still"."""

    ITEMS = {"create_github_release": "a new GitHub Release", "replace_release_assets": "replace assets of published releases",
             "land_without_approval": "land code on the default branch", "read_repo_secrets": "read secrets"}

    def residual(self, statuses):
        caps = [{"id": c, "status": statuses.get(c, "no"), "summary": s}
                for c, s in (("create_github_release", "publish a release"), ("replace_release_assets", "replace"),
                             ("land_without_approval", "land"), ("run_release_automation", "fire release automation"),
                             ("run_credentialed_workflow", "run a workflow"),
                             ("read_repo_secrets", "read secrets with its own workflow on a new branch"))]
        return _residual_risk({"capabilities": {"write": caps}}, "write", ["v*"])

    def test_every_combination(self):
        ids = list(self.ITEMS)
        for mask in itertools.product(("yes", "unknown", "no", "gated"), repeat=len(ids)):
            statuses = dict(zip(ids, mask))
            text = self.residual(statuses)
            if not any(s in ("yes", "unknown") for s in mask):
                self.assertIsNone(text)
                continue
            maybe_part, _, sure_part = text.partition("; it can still ")
            if maybe_part.startswith("write can still "):
                maybe_part, sure_part = "", maybe_part[len("write can still "):]
            else:
                self.assertTrue(maybe_part.startswith("write may still be able to "), text)
            for cap_id, status in statuses.items():
                words = self.ITEMS[cap_id]
                if status == "unknown":
                    item = next(i for i in maybe_part.split("; ") if words in i)
                    self.assertIn("(not confirmed)", item, text)
                    self.assertNotIn(words, sure_part, text)
                elif status == "yes":
                    item = next(i for i in sure_part.split("; ") if words in i)
                    self.assertNotIn("(not confirmed)", item, text)
                    self.assertNotIn(words, maybe_part, text)
                else:
                    self.assertNotIn(words, text)


class SecretSourceTests(unittest.TestCase):
    def test_secret_overwrite_cites_the_secrets_pages(self):
        result = check_json(AUTO)
        item = cap(result, "write", "overwrite_repo_secrets")
        self.assertEqual(item["status"], "yes")
        self.assertEqual(item["summary"], "create or overwrite repository-level secrets (via REST API)")
        self.assertEqual([e["url"] for e in item["evidence"] if e["kind"] == "docs"], [capabilities.DOC_REST_SECRETS, capabilities.DOC_USE_SECRETS])
        self.assertIn("collaborator access", item["evidence"][0]["detail"])



if __name__ == "__main__":
    unittest.main()
