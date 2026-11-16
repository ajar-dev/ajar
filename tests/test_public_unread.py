"""A public repository on a personal account, read with a fine-grained token that lacks some read permissions.

Fixture: tests/fixtures/synthetic-public-personal.json (acme-demo/public-app). The GitHub Pages deploy job
can write and sign (OIDC) in an environment that only limits branches (to main); four reads answer HTTP 403:
environment secrets, repository secrets, immutable releases and whether Actions is enabled. Everything the
deploy depends on was read, and write can push to main directly, so write can start the deploy without
approval (BranchOnlyDeployTests). TwoReasonsTests keeps the environment limited to tags (v*): the deploy
stays unknown there, as before.
"""
import json
import re
import tempfile
import unittest
from pathlib import Path

from ajar import output, recommend, report
from tests.test_cli import AUTO, FIXTURES, MANUAL, ORG, SHORT_LIMIT, ReplayGh, check_json, load, run_cli

REPO = "acme-demo/public-app"
FIXTURE = json.loads((FIXTURES / "synthetic-public-personal.json").read_text(encoding="utf-8"))["responses"]
DEPLOY = ".github/workflows/pages.yml#deploy"
ENV_SECRETS, REPO_SECRETS = "secret names of environment github-pages", "repository secret names"
PERMISSIONS = {ENV_SECRETS: "Environments: read", "immutable releases": "Administration: read",
               REPO_SECRETS: "Secrets: read", "whether Actions is enabled": "Administration: read"}
CLASSIC_403 = {"stderr": "gh: Must have admin rights to Repository. (HTTP 403)"}
TOKEN_LIKE = re.compile(r"gh[a-z]_[A-Za-z0-9]{6,}|github_pat_")


def answers(admin=True, **overrides):
    responses = json.loads(json.dumps(FIXTURE))
    meta = responses[f"repos/{REPO}"]["body"]
    if admin is None:
        meta.pop("permissions")
    else:
        meta["permissions"] = {**meta["permissions"], "admin": admin}
    responses.update(overrides)
    return responses


def run(*args, responses=None):
    code, out, _ = run_cli(["check", REPO, *args], ReplayGh(responses or answers()))
    assert code == 0, out
    return json.loads(out) if "--json" in args else out


def by_what(result):
    return {item["what"]: item for item in result["unread"]}


POLICIES = f"repos/{REPO}/environments/github-pages/deployment-branch-policies?per_page=100"
CUSTOM_RULES = f"repos/{REPO}/environments/github-pages/deployment_protection_rules"
TOKEN_403 = {"http_status": 403, "stderr": "gh: Resource not accessible by personal access token (HTTP 403)"}


def policies(*rules):
    return {POLICIES: {"body": {"total_count": len(rules),
                                "branch_policies": [{"name": n, "type": t} for n, t in rules]}}}


TAG_ONLY = policies(("v*", "tag"))


class TwoReasonsTests(unittest.TestCase):
    """The required change and the failed reads are two reasons, said apart."""

    @classmethod
    def setUpClass(cls):
        responses = answers(**TAG_ONLY)
        cls.result = run("--json", responses=responses)
        cls.rec = cls.result["recommendation"]
        cls.short = run(responses=responses)
        cls.details = run("--details", responses=responses)

    def test_same_decision_and_role_as_before(self):
        self.assertEqual((self.rec["decision"], self.rec["smallest_role"], self.rec["role_now"]),
                         ("confirm_first", "write", None))
        self.assertEqual(self.rec["recommended_now"], "no role (pull requests from a fork only)")
        self.assertEqual([c["id"] for c in self.rec["required_changes"]], ["move_secrets_to_environment"])
        self.assertEqual(self.rec["required_changes"][0]["params"]["jobs"], [DEPLOY])

    def test_summary_names_the_required_change_and_the_reads_apart(self):
        summary = self.result["summary"]
        self.assertIn(f"write covers prepare-release but waits for a required reviewer on pages.yml#deploy "
                      "and 2 failed reads", summary)
        self.assertNotIn("part of the configuration could not be read", summary)

    def test_waiting_for_separates_changes_reads_and_unresolved(self):
        waiting = self.rec["waiting_for"]
        self.assertEqual(waiting["changes"], ["move_secrets_to_environment"])
        self.assertEqual(waiting["reads"], [ENV_SECRETS, REPO_SECRETS])  # what stays open after the change
        self.assertEqual(waiting["unresolved"], [])
        self.assertEqual(self.rec["condition"],
                         f"applying the required change and reading {ENV_SECRETS} and {REPO_SECRETS}")
        self.assertNotIn("the required change applies if it is confirmed", self.details)

    def test_every_unread_item_names_its_permission_and_cause(self):
        items = by_what(self.result)
        self.assertEqual(set(items), set(PERMISSIONS))
        for what, permission in PERMISSIONS.items():
            self.assertEqual((items[what]["cause"], items[what]["permission"]), ("token", permission), what)
            self.assertIn(f"your token lacks {permission}; this account has admin here", items[what]["how_to_read"])
            self.assertIn(f"to read it: your token lacks {permission}",
                          self.details.replace("\n      ", " "))

    def test_token_advice_lists_the_permissions_and_no_token(self):
        advice = self.result["token_advice"]
        self.assertIn("add Administration: read, Environments: read, Secrets: read to your fine-grained token "
                      f"for {REPO}", advice)
        self.assertIn("Token: add Administration: read", self.details)
        for text in (json.dumps(self.result), self.short, self.details):
            self.assertIsNone(TOKEN_LIKE.search(text))

    def test_reads_that_could_change_the_recommendation_say_what_changes(self):
        items = by_what(self.result)
        actions = items["whether Actions is enabled"]["impact"]
        self.assertEqual((actions["changes_recommendation"], actions["if"]), (True, "Actions is disabled here"))
        self.assertIn("write could be granted now", actions["then"])
        for what, other in ((ENV_SECRETS, REPO_SECRETS), (REPO_SECRETS, ENV_SECRETS)):
            impact = items[what]["impact"]
            self.assertTrue(impact["changes_recommendation"], what)
            self.assertEqual(impact["together_with"], [other])
            self.assertEqual(impact["then"], "the required change alone would be enough to move to write")
        immutable = items["immutable releases"]["impact"]
        self.assertFalse(immutable["changes_recommendation"])
        self.assertIn("the protections would no longer list: turn on immutable releases", immutable["text"])
        line = self.details.replace("\n    ", " ")
        self.assertIn(f"Reading could change this: {ENV_SECRETS} and {REPO_SECRETS} (together, if", line)
        self.assertIn("whether Actions is enabled (if Actions is disabled here: write could be granted now", line)

    def test_impacts_are_measured_not_asserted(self):
        """With the four reads answered in their safest form, the recommendation is what the impacts said."""
        safest = answers(**TAG_ONLY, **{
            f"repos/{REPO}/actions/permissions": {"body": {"enabled": True}},
            f"repos/{REPO}/actions/secrets?per_page=100": {"body": {"total_count": 0, "secrets": []}},
            f"repos/{REPO}/environments/github-pages/secrets?per_page=100": {"body": {"total_count": 0, "secrets": []}},
            f"repos/{REPO}/immutable-releases": {"body": {"enabled": False, "enforced_by_owner": False}},
        })
        everything = run("--json", responses=safest)
        rec = everything["recommendation"]
        self.assertNotIn("viewer_admin", everything["snapshot"]["repo"])  # kept only beside a 403
        self.assertEqual(rec["condition"], "applying the required change")  # only the required change is left
        self.assertEqual(rec["waiting_for"]["reads"], [])
        self.assertEqual(rec["simulation"]["still_open"], [])
        off = answers(**TAG_ONLY, **{f"repos/{REPO}/actions/permissions": {"body": {"enabled": False}}})
        self.assertEqual(run("--json", responses=off)["recommendation"]["decision"], "grant_now")

    def test_roles_say_the_token_not_admin(self):
        self.assertIn("unknown (token cannot read)", self.short.replace("\n    ", " "))
        self.assertNotIn("needs admin to read", self.short)
        self.assertIn("4 need a token permission (Administration: read, Environments: read, Secrets: read), "
                      "3 could change this", self.short.replace("\n  ", " "))

    def test_short_fits_and_lines_are_not_too_wide(self):
        self.assertLessEqual(len(self.short.splitlines()), SHORT_LIMIT)
        for text in (self.short, self.details):
            self.assertLessEqual(max(len(line) for line in text.splitlines()), report.WIDTH)


class WaitingForTests(unittest.TestCase):
    """What stays open after the required changes, and why, from the capabilities' own evidence."""

    def analysis(self, *caps):
        return {"capabilities": {"write": list(caps)},
                "unread": [{"what": REPO_SECRETS, "endpoint": f"GET /repos/{REPO}/actions/secrets"}]}

    def cap(self, cap_id, status, *evidence):
        return {"id": cap_id, "status": status, "summary": f"{cap_id} summary", "evidence": list(evidence)}

    def test_open_for_another_reason_is_unresolved_and_said(self):
        vague = {"kind": "api", "endpoint": "x", "detail": "expression", "_vague": True}
        after = self.analysis(self.cap("run_credentialed_workflow", "unknown", vague))
        waiting = recommend._waiting_for(after, [], after, "write")
        self.assertEqual((waiting["reads"], waiting["unresolved"]), ([], ["run_credentialed_workflow"]))
        self.assertIn("even then, write may still be able to run_credentialed_workflow summary (not confirmed)",
                      waiting["text"])
        confirmed = self.analysis(self.cap("read_repo_secrets", "yes"))
        self.assertIn("even then, write can still read_repo_secrets summary",
                      recommend._waiting_for(confirmed, [], confirmed, "write")["text"])

    def test_a_read_counts_only_when_an_open_capability_names_it(self):
        gap = {"kind": "api", "endpoint": f"GET /repos/{REPO}/actions/secrets", "_unread": [f"GET /repos/{REPO}/actions/secrets"]}
        after = self.analysis(self.cap("read_repo_secrets", "unknown", gap))
        self.assertEqual(recommend._waiting_for(after, [], after, "write")["reads"], [REPO_SECRETS])
        closed = self.analysis(self.cap("read_repo_secrets", "no", gap))
        self.assertEqual(recommend._waiting_for(closed, [], closed, "write")["reads"], [])


class WhoCanReadTests(unittest.TestCase):
    """Token or account: told apart only from what GitHub said, never guessed."""

    def test_account_without_admin_needs_an_admin_for_administration_reads(self):
        items = by_what(run("--json", responses=answers(admin=False)))
        self.assertEqual(items["immutable releases"]["cause"], "account")
        self.assertIn("this account has no admin on this repository", items["immutable releases"]["how_to_read"])
        # Secrets need collaborator access in the docs, not admin: not claimed either way.
        self.assertEqual(items[REPO_SECRETS]["cause"], "not_confirmed")
        self.assertEqual(items[REPO_SECRETS]["permission"], "Secrets: read")

    def test_no_token_advice_unless_every_read_is_the_token_s(self):
        self.assertNotIn("token_advice", run("--json", responses=answers(admin=False)))
        result = run("--json", responses=answers(admin=None))
        self.assertNotIn("token_advice", result)
        self.assertTrue(all(item["cause"] == "not_confirmed" for item in result["unread"]))
        self.assertNotIn("viewer_admin", result["snapshot"]["repo"])
        self.assertIn("needs admin to read", run(responses=answers(admin=None)))

    def test_classic_token_message_is_the_account_s_role(self):
        result = run("--json", responses=answers(**{f"repos/{REPO}/actions/permissions": CLASSIC_403}))
        self.assertEqual(by_what(result)["whether Actions is enabled"]["cause"], "account")
        self.assertNotIn("token_advice", result)

    def test_unknown_endpoint_says_not_confirmed(self):
        item = {"what": "something new", "endpoint": f"GET /repos/{REPO}/some/new/thing", "status": 403,
                "reason": "Resource not accessible by personal access token (HTTP 403)"}
        self.assertIsNone(output.token_permission(item["endpoint"], REPO))
        access = output.read_access(item, {"full_name": REPO, "viewer_admin": True})
        self.assertEqual(access["cause"], "token")
        self.assertNotIn("permission", access)
        self.assertIn("a permission that is not confirmed", access["how_to_read"])

    def test_permission_table_matches_the_docs_for_every_endpoint_read(self):
        base = f"GET /repos/{REPO}"
        expected = {"/actions/secrets": "Secrets: read", "/actions/organization-secrets": "Secrets: read",
                    "/environments/x/secrets": "Environments: read", "/environments": "Actions: read",
                    "/environments/x/deployment-branch-policies": "Actions: read",
                    "/environments/x/deployment_protection_rules": "Actions: read",
                    "/actions/workflows": "Actions: read", "/actions/permissions": "Administration: read",
                    "/immutable-releases": "Administration: read", "/branches/main/protection": "Administration: read",
                    "/branches/main": "Contents: read", "/rules/branches/main": "Metadata: read",
                    "/rulesets": "Metadata: read", "/rulesets/12": "Metadata: read", "/tags": "Metadata: read",
                    "/releases": "Contents: read", "/contents/.github/workflows": "Contents: read", "": "Metadata: read"}
        for tail, permission in expected.items():
            self.assertEqual(output.token_permission(base + tail, REPO), permission, tail)

    def test_no_access_keys_on_reads_that_are_not_403(self):
        result = run("--json", responses=answers(**{f"repos/{REPO}/actions/permissions": {"stderr": "gh: Server Error (HTTP 500)"}}))
        item = by_what(result)["whether Actions is enabled"]
        self.assertNotIn("cause", item)
        self.assertNotIn("permission", item)


class RedirectedRepoTests(unittest.TestCase):
    """A repository asked for under a name GitHub redirects (moved or renamed; the canonical name has a different
    length) must give the same answer as when it is asked for by its canonical name. Only the first read goes to
    the typed name; the snapshot and every other read use the canonical one."""

    ASKED = "old-owner/old-name"

    @classmethod
    def setUpClass(cls):
        assert len(cls.ASKED) != len(REPO)
        cls.responses = answers()
        cls.responses[f"repos/{cls.ASKED}"] = cls.responses[f"repos/{REPO}"]  # the redirect: same data, canonical full_name
        cls.runs = {}
        for name, args in (("text", []), ("details", ["--details"]), ("json", ["--json"])):
            plain = run_cli(["check", REPO, *args], ReplayGh(cls.responses))
            gh = ReplayGh(cls.responses)
            redirected = run_cli(["check", cls.ASKED, *args], gh)
            cls.runs[name] = (plain, redirected, gh)

    @staticmethod
    def without_clock(out):
        result = json.loads(out)
        result["collected_at"] = result["snapshot"]["collected_at"] = None
        return result

    def test_only_the_first_read_uses_the_asked_name(self):
        gh = self.runs["json"][2]
        paths = [command[4] for command in gh.commands if command[4] != "rate_limit"]
        self.assertEqual(paths[0], f"repos/{self.ASKED}")
        self.assertTrue(all(path.startswith(f"repos/{REPO}/") for path in paths[1:]), paths)

    def test_snapshot_endpoints_all_use_the_canonical_name(self):
        redirected = json.loads(self.runs["json"][1][1])
        self.assertEqual(redirected["snapshot"]["repo"]["endpoint"], f"GET /repos/{REPO}")
        self.assertNotIn(self.ASKED, self.runs["json"][1][1])
        self.assertTrue(all(item["endpoint"].startswith(f"GET /repos/{REPO}") for item in redirected["unread"]))

    def test_json_is_the_same(self):
        plain, redirected, _ = self.runs["json"]
        self.assertEqual((redirected[0], redirected[2]), (plain[0], plain[2]))
        self.assertEqual(self.without_clock(redirected[1]), self.without_clock(plain[1]))

    def test_text_is_the_same(self):
        for name in ("text", "details"):
            plain, redirected, _ = self.runs[name]
            self.assertEqual(redirected, plain, name)

    def test_the_compared_output_has_what_the_redirect_used_to_break(self):
        result = json.loads(self.runs["json"][1][1])
        self.assertTrue(result["summary"] and result["unread"] and result["token_advice"])
        self.assertIn("impact", json.dumps(result))
        self.assertIn("waiting_for", json.dumps(result))
        for item in result["unread"]:
            self.assertTrue({"cause", "permission", "how_to_read"} <= set(item), item["what"])


class SnapshotSavedBeforeCanonicalNamesTests(unittest.TestCase):
    """Snapshots saved by an earlier version recorded the typed name in the endpoints of a redirected repository;
    `check --snapshot` still has to name the token permission for those reads."""

    ASKED = "old-owner/old-name"

    @classmethod
    def setUpClass(cls):
        cls.plain = run("--json")
        old_style = json.loads(json.dumps(cls.plain["snapshot"]).replace(f"GET /repos/{REPO}", f"GET /repos/{cls.ASKED}"))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "snapshot.json"
            path.write_text(json.dumps(old_style), encoding="utf-8")
            code, out, _ = run_cli(["check", "--snapshot", str(path), "--json"])
        assert code == 0, out
        cls.old = json.loads(out)

    def test_the_snapshot_really_has_the_typed_name(self):
        self.assertEqual(self.old["snapshot"]["repo"]["endpoint"], f"GET /repos/{self.ASKED}")
        self.assertEqual(self.old["repository"]["full_name"], REPO)

    def test_unread_items_say_the_same_as_without_the_redirect(self):
        for what, item in by_what(self.plain).items():
            other = by_what(self.old)[what]
            self.assertEqual([other.get(k) for k in ("cause", "permission", "how_to_read")],
                             [item.get(k) for k in ("cause", "permission", "how_to_read")], what)
            self.assertIn("permission", other, what)

    def test_token_advice_is_the_same(self):
        self.assertEqual(self.old["token_advice"], self.plain["token_advice"])


class UnchangedShapeTests(unittest.TestCase):
    def test_demos_have_none_of_the_new_keys(self):
        for repo in (AUTO, MANUAL):
            for personal in (False, True):
                result = check_json(repo, personal=personal)
                for key in ("waiting_for", "plan_warning"):
                    self.assertNotIn(key, result["recommendation"], (repo, personal))
                self.assertNotIn("token_advice", result)
                self.assertNotIn("viewer_admin", result["snapshot"]["repo"])
                self.assertEqual(result["unread"], [])

    def test_harden_first_without_reads_keeps_the_old_condition(self):
        rec = check_json(AUTO, personal=True)["recommendation"]
        self.assertEqual(rec["condition"], "applying the required changes")
        self.assertNotIn("waiting_for", rec)

    def test_organization_fixture_names_the_reads_it_waits_for(self):
        rec = check_json(ORG)["recommendation"]
        self.assertEqual(rec["decision"], "harden_first")
        self.assertEqual(rec["waiting_for"]["reads"], [REPO_SECRETS, "organization secret names visible to the repository"])
        self.assertIn("also hold it back", check_json(ORG)["summary"])


class FreePrivateGrantTests(unittest.TestCase):
    """Private repository on GitHub Free with nothing that reaches a credential: write stays the
    recommendation, with the warning that nothing on this plan protects it."""
    PLAN_403 = "gh: Upgrade to GitHub Pro or make this repository public to enable this feature. (HTTP 403)"

    @classmethod
    def setUpClass(cls):
        responses = load(MANUAL, personal=True)
        responses[f"repos/{MANUAL}"]["body"].update(visibility="private", private=True)
        for key in list(responses):
            if "/rulesets" in key or "/rules/branches" in key:
                responses[key] = {"stderr": cls.PLAN_403}
        gh = ReplayGh(responses)
        cls.result = json.loads(run_cli(["check", MANUAL, "--json"], gh)[1])
        cls.short = run_cli(["check", MANUAL], ReplayGh(responses))[1]
        cls.details = run_cli(["check", MANUAL, "--details"], ReplayGh(responses))[1]

    def test_write_stays_the_recommendation(self):
        rec = self.result["recommendation"]
        self.assertEqual((rec["decision"], rec["role_now"], rec["recommended_now"]), ("grant_now", "write", "write"))

    def test_warning_says_write_is_unprotected_and_why(self):
        warning = self.result["recommendation"]["plan_warning"]
        self.assertEqual(warning["unprotected"], ["push_default_branch", "create_tags", "create_github_release"])
        self.assertEqual(warning["text"], "on this GitHub plan, write is unprotected: it could push to main, create "
                                          "version tags and publish releases; the branch and tag rules need GitHub Pro "
                                          "or a public repository")
        self.assertIn("recommended: write, but on this GitHub plan, write is unprotected", self.result["summary"])
        for text in (self.short, self.details):
            self.assertIn("Warning: on this GitHub plan, write is unprotected", text)
        self.assertLessEqual(len(self.short.splitlines()), SHORT_LIMIT)

    def test_no_warning_on_the_public_demo(self):
        self.assertNotIn("plan_warning", check_json(MANUAL, personal=True)["recommendation"])


if __name__ == "__main__":
    unittest.main()
