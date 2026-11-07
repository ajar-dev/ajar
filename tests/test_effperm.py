"""Offline tests. Run: python3 -m unittest discover -s tests -t ."""
import copy
import json
import re
import unittest
from pathlib import Path

from effperm.api import ApiResult
from effperm.capabilities import analyze, probe_for_pattern
from effperm.reader import InvalidRepo, read_repository
from effperm.recommend import apply_hardening, recommend
from effperm.report import render_analysis, render_recommendation
from effperm.workflow_parser import parse_workflow

ROOT = Path(__file__).resolve().parent.parent

CI = """name: CI
on:
  push:
  pull_request:
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - run: python3 app.py
"""

TAG_RELEASE = """name: Rel
on:
  push:
    tags:
      - "v*"
jobs:
  ship:
    runs-on: ubuntu-latest
    env:
      TOKEN: ${{ secrets.SHIP_KEY }}
    steps:
      - run: echo hi
"""


def snap(workflows=None, repo_secrets=(), owner_type="User", full_name="acme/widget", environments=(), rulesets=(),
         protected=False, active_rules=()):
    workflows = {"ci.yml": CI} if workflows is None else workflows
    return {
        "repo": {"full_name": full_name, "endpoint": f"GET /repos/{full_name}", "owner_type": owner_type,
                 "default_branch": "main", "visibility": "public", "allow_forking": True, "archived": False},
        "workflows": [parse_workflow(f".github/workflows/{n}", t, "active") for n, t in workflows.items()],
        "environments": list(environments),
        "rulesets": list(rulesets),
        "repo_secrets": None if repo_secrets is None else list(repo_secrets),
        "org_secrets": [],
        "actions": {"enabled": True, "endpoint": f"GET /repos/{full_name}/actions/permissions"},
        "default_branch": {"name": "main", "endpoint": f"GET /repos/{full_name}/branches/main",
                           "rules_endpoint": f"GET /repos/{full_name}/rules/branches/main",
                           "protected": protected, "protection": None, "active_rules": list(active_rules)},
        "unread": [],
    }


def env(name="prod", reviewers=("alice",), secrets=("SHIP_KEY",), policy=None):
    return {"name": name, "endpoint": "GET /repos/acme/widget/environments", "reviewers": list(reviewers),
            "prevent_self_review": True, "wait_timer": 0, "can_admins_bypass": False, "branch_policy": policy,
            "branch_patterns": None, "secrets": None if secrets is None else list(secrets)}


def tag_ruleset(enforcement="active", bypass=(), include=("refs/tags/v*",), rules=("creation",)):
    return {"id": 1, "name": "tags", "target": "tag", "enforcement": enforcement, "source_type": "Repository",
            "endpoint": "GET /repos/acme/widget/rulesets/1", "include": list(include), "exclude": [],
            "rules": None if rules is None else list(rules), "bypass_actors": None if bypass is None else list(bypass)}


def status(snapshot, role, cap):
    return next(c for c in analyze(snapshot)["capabilities"][role] if c["id"] == cap)["status"]


GATED_TAG = TAG_RELEASE.replace("    env:\n", "    environment: prod\n    env:\n")


class ParserTests(unittest.TestCase):
    def test_on_forms(self):
        self.assertEqual([t["event"] for t in parse_workflow("a", "on: push\njobs: {}\n")["triggers"]], ["push"])
        self.assertEqual([t["event"] for t in parse_workflow("a", "on: [push, release]\njobs: {}\n")["triggers"]],
                         ["push", "release"])

    def test_lines_are_exact(self):
        workflow = parse_workflow("a", TAG_RELEASE)
        self.assertEqual(workflow["triggers"][0]["line"], 3)
        self.assertEqual(workflow["triggers"][0]["tags"], ["v*"])
        self.assertEqual(workflow["secret_refs"], [{"name": "SHIP_KEY", "line": 10, "job": "ship"}])

    def test_comment_and_automatic_token_ignored(self):
        text = "on: push\n# ${{ secrets.OLD }}\njobs:\n  a:\n    env:\n      T: ${{ secrets.GITHUB_TOKEN }}\n"
        workflow = parse_workflow("a", text)
        self.assertEqual(workflow["secret_refs"], [])
        self.assertEqual(workflow["github_token_lines"], [6])

    def test_index_syntax_inherit_and_oidc(self):
        text = ("on: push\npermissions:\n  id-token: write\njobs:\n  a:\n    uses: o/r/.github/workflows/x.yml@v1\n"
                "    secrets: inherit\n  b:\n    permissions:\n      contents: read\n    env:\n"
                "      T: ${{ secrets['X_Y'] }}\n")
        workflow = parse_workflow("a", text)
        jobs = {j["id"]: j for j in workflow["jobs"]}
        self.assertEqual(jobs["a"]["secrets_inherit_line"], 7)
        self.assertEqual(jobs["a"]["oidc_line"], 3)
        self.assertIsNone(jobs["b"]["oidc_line"])  # job-level permissions replace the workflow ones
        self.assertEqual(workflow["secret_refs"][0]["name"], "X_Y")

    def test_invalid_yaml_reports_and_still_finds_secrets(self):
        workflow = parse_workflow("a", "on: [\n  x: ${{ secrets.K }}\n")
        self.assertTrue(workflow["parse_error"])
        self.assertEqual(workflow["secret_refs"][0]["name"], "K")


class CapabilityTests(unittest.TestCase):
    def test_triage_cannot_push_or_read(self):
        snapshot = snap({"rel.yml": TAG_RELEASE}, ["SHIP_KEY"], "Organization")
        for cap in ("run_release_automation", "read_repo_secrets", "create_tags", "push_branches"):
            self.assertEqual(status(snapshot, "triage", cap), "no")
        self.assertEqual(status(snapshot, "triage", "triage_issues_prs"), "yes")

    def test_tag_workflow_with_secret_is_release_power(self):
        snapshot = snap({"rel.yml": TAG_RELEASE}, ["SHIP_KEY"])
        for role in ("write", "maintain"):
            self.assertEqual(status(snapshot, role, "run_release_automation"), "yes")
            self.assertEqual(status(snapshot, role, "read_repo_secrets"), "yes")

    def test_active_tag_ruleset_blocks(self):
        snapshot = snap({"rel.yml": TAG_RELEASE}, [], rulesets=[tag_ruleset()])
        self.assertEqual(status(snapshot, "write", "run_release_automation"), "no")

    def test_disabled_ruleset_does_not_block(self):
        snapshot = snap({"rel.yml": TAG_RELEASE}, ["SHIP_KEY"], rulesets=[tag_ruleset("disabled")])
        self.assertEqual(status(snapshot, "write", "run_release_automation"), "yes")

    def test_ruleset_on_other_pattern_does_not_block(self):
        snapshot = snap({"rel.yml": TAG_RELEASE}, ["SHIP_KEY"], rulesets=[tag_ruleset(include=("refs/tags/nightly-*",))])
        self.assertEqual(status(snapshot, "write", "run_release_automation"), "yes")

    def test_unreadable_bypass_is_unknown(self):
        snapshot = snap({"rel.yml": TAG_RELEASE}, ["SHIP_KEY"], rulesets=[tag_ruleset(bypass=None)])
        self.assertEqual(status(snapshot, "write", "run_release_automation"), "unknown")

    def test_role_bypass_defeats_ruleset(self):
        bypass = [{"actor_type": "RepositoryRole", "actor_id": 2, "bypass_mode": "always"}]
        snapshot = snap({"rel.yml": TAG_RELEASE}, ["SHIP_KEY"], rulesets=[tag_ruleset(bypass=bypass)])
        self.assertEqual(status(snapshot, "maintain", "run_release_automation"), "yes")
        self.assertEqual(status(snapshot, "write", "run_release_automation"), "no")

    def test_branch_only_filter_does_not_fire_on_tags(self):
        text = "on:\n  push:\n    branches: [main]\njobs:\n  a:\n    env:\n      T: ${{ secrets.K }}\n"
        snapshot = snap({"x.yml": text}, ["K"])
        self.assertEqual(status(snapshot, "write", "run_release_automation"), "no")
        self.assertEqual(status(snapshot, "write", "run_credentialed_workflow"), "yes")

    def test_release_event_counts(self):
        text = "on:\n  release:\n    types: [published]\njobs:\n  a:\n    env:\n      T: ${{ secrets.K }}\n"
        self.assertEqual(status(snap({"x.yml": text}, ["K"]), "write", "run_release_automation"), "yes")

    def test_oidc_counts_as_credential(self):
        text = "on:\n  push:\n    tags: ['v*']\npermissions:\n  id-token: write\njobs:\n  a:\n    runs-on: x\n"
        self.assertEqual(status(snap({"x.yml": text}, []), "write", "run_release_automation"), "yes")

    def test_required_reviewer_gates_environment_secret(self):
        snapshot = snap({"rel.yml": GATED_TAG}, [], environments=[env()])
        self.assertEqual(status(snapshot, "write", "run_release_automation"), "gated")
        self.assertEqual(status(snapshot, "write", "read_repo_secrets"), "gated")

    def test_same_name_at_repo_level_stays_readable(self):
        snapshot = snap({"rel.yml": GATED_TAG}, ["SHIP_KEY"], environments=[env()])
        self.assertEqual(status(snapshot, "write", "read_repo_secrets"), "yes")

    def test_branch_policy_without_reviewer_is_not_safe(self):
        policy = {"protected_branches": False, "custom_branch_policies": True}
        snapshot = snap({"rel.yml": GATED_TAG}, [], environments=[env(reviewers=(), policy=policy)])
        self.assertEqual(status(snapshot, "write", "run_release_automation"), "unknown")

    def test_environment_without_rules_is_open(self):
        snapshot = snap({"rel.yml": GATED_TAG}, [], environments=[env(reviewers=())])
        self.assertEqual(status(snapshot, "write", "run_release_automation"), "yes")

    def test_unread_data_is_never_safe(self):
        self.assertEqual(status(snap(repo_secrets=None), "write", "read_repo_secrets"), "unknown")
        snapshot = snap()
        snapshot["workflows"] = None
        for cap in ("run_release_automation", "run_credentialed_workflow", "read_repo_secrets"):
            self.assertEqual(status(snapshot, "write", cap), "unknown")
        snapshot = snap()
        snapshot["org_secrets"] = None
        self.assertEqual(status(snapshot, "write", "read_repo_secrets"), "unknown")
        snapshot = snap({"rel.yml": GATED_TAG})
        snapshot["environments"] = None
        self.assertEqual(status(snapshot, "write", "run_release_automation"), "unknown")

    def test_actions_disabled_removes_workflow_capabilities(self):
        snapshot = snap({"rel.yml": TAG_RELEASE}, ["SHIP_KEY"])
        snapshot["actions"]["enabled"] = False
        self.assertEqual(status(snapshot, "write", "run_release_automation"), "no")
        self.assertEqual(status(snapshot, "write", "read_repo_secrets"), "no")

    def test_maintain_passes_classic_protection_but_write_does_not(self):
        snapshot = snap(protected=True)
        snapshot["default_branch"]["protection"] = {"requires_pull_request": True, "requires_status_checks": False,
                                                    "restricts_pushers": False}
        self.assertEqual(status(snapshot, "write", "push_default_branch"), "no")
        self.assertEqual(status(snapshot, "maintain", "push_default_branch"), "yes")

    def test_ruleset_on_default_branch_stops_maintain_too(self):
        ruleset = {"id": 9, "name": "main", "target": "branch", "enforcement": "active",
                   "endpoint": "GET /repos/acme/widget/rulesets/9", "include": ["~DEFAULT_BRANCH"], "exclude": [],
                   "rules": ["pull_request"], "bypass_actors": []}
        snapshot = snap(rulesets=[ruleset], active_rules=[{"type": "pull_request", "ruleset_id": 9}])
        self.assertEqual(status(snapshot, "maintain", "push_default_branch"), "no")

    def test_alert_on_risky_triggers(self):
        text = "on: pull_request_target\njobs:\n  a:\n    runs-on: x\n"
        alerts = analyze(snap({"x.yml": text}))["alerts"]
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["evidence"][0]["line"], 1)

    def test_probe_for_pattern(self):
        self.assertEqual(probe_for_pattern("v*"), "v1.0.0")
        self.assertEqual(probe_for_pattern("v[0-9]+.[0-9]+"), "v1.1")
        self.assertIsNone(probe_for_pattern("v[abc]"))


class EvidenceTests(unittest.TestCase):
    def check(self, snapshot):
        analysis = analyze(snapshot)
        for caps in analysis["capabilities"].values():
            for cap in caps:
                self.assertTrue(cap["evidence"], cap["id"])
                if cap["repo_specific"]:
                    self.assertTrue(any(e["kind"] in ("file", "api") for e in cap["evidence"]), cap["id"])
                for evidence in cap["evidence"]:
                    if evidence["kind"] == "file":
                        self.assertGreaterEqual(evidence["line"], 1)

    def test_every_capability_has_evidence(self):
        self.check(snap({"rel.yml": TAG_RELEASE}, ["SHIP_KEY"]))
        self.check(snap(repo_secrets=None))
        self.check(snap({"rel.yml": GATED_TAG}, [], "Organization", environments=[env()], rulesets=[tag_ruleset()]))

    def test_real_results_have_evidence(self):
        files = list((ROOT / "results").glob("*.json"))
        for path in files:
            self.check(json.loads(path.read_text())["snapshot"])

    def test_file_evidence_points_to_real_line(self):
        snapshot = snap({"rel.yml": TAG_RELEASE}, ["SHIP_KEY"])
        cap = next(c for c in analyze(snapshot)["capabilities"]["write"] if c["id"] == "run_release_automation")
        lines = TAG_RELEASE.splitlines()
        for evidence in cap["evidence"]:
            if evidence["kind"] == "file" and "secret" in evidence["detail"]:
                self.assertIn("secrets.SHIP_KEY", lines[evidence["line"] - 1])


class RecommendationTests(unittest.TestCase):
    def test_same_request_differs_with_configuration(self):
        auto, manual = recommend(snap({"ci.yml": CI, "rel.yml": TAG_RELEASE}, ["SHIP_KEY"])), recommend(snap({"ci.yml": CI}, []))
        self.assertEqual(auto["decision"], "harden_first")
        self.assertEqual(manual["decision"], "grant_now")
        self.assertEqual(manual["recommended_now"], "write")
        self.assertNotEqual(auto["recommended_now"], manual["recommended_now"])
        self.assertIn("move_secrets_to_environment", [c["id"] for c in auto["config_changes"]])
        self.assertNotIn("move_secrets_to_environment", [c["id"] for c in manual["config_changes"]])

    def test_unread_secret_list_prevents_grant(self):
        rec = recommend(snap({"ci.yml": CI}, None))
        self.assertEqual(rec["decision"], "confirm_first")
        self.assertNotEqual(rec["recommended_now"], "write")

    def test_organization_falls_back_to_triage(self):
        rec = recommend(snap({"rel.yml": TAG_RELEASE}, ["SHIP_KEY"], "Organization"))
        self.assertEqual(rec["recommended_now"], "triage")
        self.assertEqual(rec["smallest_role_covering_request"], "write")
        self.assertIsNone(rec["availability_note"])

    def test_personal_repository_has_no_triage(self):
        rec = recommend(snap({"rel.yml": TAG_RELEASE}, ["SHIP_KEY"], "User"))
        self.assertNotEqual(rec["recommended_now"], "triage")
        self.assertIn("conta pessoal", rec["availability_note"]["text"])
        self.assertIn("organizar issues e pull requests da versão", rec["tasks_left_with_maintainer"])

    def test_simulated_hardening_is_verified_by_recomputing(self):
        snapshot = snap({"rel.yml": TAG_RELEASE}, ["SHIP_KEY"])
        before = copy.deepcopy(snapshot)
        rec = recommend(snapshot)
        self.assertEqual(snapshot, before)  # recommending never mutates the input
        sim = rec["simulation_after_changes"]
        self.assertTrue(sim["fully_verified"])
        self.assertEqual(sim["status_before"]["run_release_automation"], "yes")
        self.assertEqual(sim["status_after"]["run_release_automation"], "no")
        self.assertEqual(sim["status_after"]["read_repo_secrets"], "gated")

    def test_unread_list_stays_open_after_simulation(self):
        rec = recommend(snap({"rel.yml": TAG_RELEASE}, None))
        self.assertFalse(rec["simulation_after_changes"]["fully_verified"])
        self.assertEqual(rec["simulation_after_changes"]["status_after"]["read_repo_secrets"], "unknown")

    def test_hardening_applied_as_config_gives_grant(self):
        snapshot = snap({"rel.yml": TAG_RELEASE}, ["SHIP_KEY"])
        hardened = apply_hardening(snapshot, recommend(snapshot)["config_changes"])
        self.assertEqual(recommend(hardened)["decision"], "grant_now")

    def test_text_speaks_only_about_configuration(self):
        banned = re.compile(r"suspeit|malicios|mal-intencion|confiáve|desconfi|atacante|invasor|jia tan|golpe|fraude", re.I)
        for snapshot in (snap({"rel.yml": TAG_RELEASE}, ["SHIP_KEY"]), snap({"ci.yml": CI}, None),
                         snap({"rel.yml": GATED_TAG}, [], "Organization", environments=[env()])):
            text = render_analysis(analyze(snapshot)) + render_recommendation(recommend(snapshot))
            self.assertIsNone(banned.search(text))


class NothingHardcodedTests(unittest.TestCase):
    def test_source_has_no_repository_specific_names(self):
        forbidden = re.compile(r"demo-autorelease|demo-manual|tukaan[i]|DEMO_PUBLISH_TOKEN|release\.yml|MuriloDPV|COVERITY", re.I)
        for path in (ROOT / "effperm").glob("*.py"):
            self.assertIsNone(forbidden.search(path.read_text()), path.name)

    def test_renaming_everything_keeps_the_result(self):
        renamed = TAG_RELEASE.replace("SHIP_KEY", "TOTALLY_OTHER").replace("ship:", "zzz:")
        first = recommend(snap({"rel.yml": TAG_RELEASE}, ["SHIP_KEY"], full_name="a/b"))
        second = recommend(snap({"other-name.yaml": renamed}, ["TOTALLY_OTHER"], full_name="manual/not-auto"))
        self.assertEqual(first["decision"], second["decision"])
        self.assertEqual(first["recommended_now"], second["recommended_now"])

    def test_a_manual_named_repo_with_automation_flips_and_vice_versa(self):
        looks_manual = recommend(snap({"rel.yml": TAG_RELEASE}, ["SHIP_KEY"], full_name="x/demo-manual-release"))
        looks_auto = recommend(snap({"ci.yml": CI}, [], full_name="x/demo-autorelease"))
        self.assertEqual(looks_manual["decision"], "harden_first")
        self.assertEqual(looks_auto["decision"], "grant_now")


class FakeApi:
    """Stands in for gh_get; routes by path suffix."""

    def __init__(self, routes=None):
        self.routes = routes or {}
        self.calls = []

    def __call__(self, path, paginate=False):
        self.calls.append(path)
        key = path.split("?")[0]
        endpoint = "GET /" + key
        if key in self.routes:
            value = self.routes[key]
            if isinstance(value, int):
                return ApiResult(endpoint, False, status=value, error=f"gh: erro (HTTP {value})")
            return ApiResult(endpoint, True, data=value, status=200)
        return ApiResult(endpoint, False, status=404, error="gh: Not Found (HTTP 404)")


class ReaderTests(unittest.TestCase):
    META = {"full_name": "o/r", "owner": {"type": "Organization"}, "default_branch": "main",
            "visibility": "public", "allow_forking": True, "archived": False}

    def test_invalid_repo_name_is_rejected(self):
        for bad in ("nope", "a/b/c", "a b/c", "../x/y", "a/b;rm"):
            with self.assertRaises(InvalidRepo):
                read_repository(bad, get=FakeApi())

    def test_unreadable_repository_does_not_crash(self):
        snapshot = read_repository("o/r", get=FakeApi())
        self.assertIsNone(snapshot["repo"])
        self.assertFalse(analyze(snapshot)["readable"])
        self.assertEqual(recommend(snapshot)["decision"], "unreadable")

    def test_everything_forbidden_becomes_unknown_and_listed(self):
        snapshot = read_repository("o/r", get=FakeApi({"repos/o/r": self.META}))
        whats = " | ".join(u["what"] for u in snapshot["unread"])
        for expected in ("pasta .github/workflows", "environments", "rulesets", "nomes dos secrets do repositório",
                         "nomes dos secrets da organização"):
            self.assertIn(expected, whats)
        for cap in ("run_release_automation", "read_repo_secrets"):
            self.assertEqual(status(snapshot, "write", cap), "unknown")
        self.assertIn("não foi possível ler:", render_analysis(analyze(snapshot)))

    def test_user_owned_repo_skips_org_secrets(self):
        api = FakeApi({"repos/o/r": {**self.META, "owner": {"type": "User"}}})
        snapshot = read_repository("o/r", get=api)
        self.assertEqual(snapshot["org_secrets"], [])
        self.assertFalse([c for c in api.calls if "organization-secrets" in c])

    def test_only_get_requests_and_no_credential_commands_in_source(self):
        api_source = (ROOT / "effperm" / "api.py").read_text()
        self.assertIn('"-X", "GET"', api_source)
        for path in (ROOT / "effperm").glob("*.py"):
            source = path.read_text()
            self.assertNotIn("auth token", source)
            self.assertNotIn("GH_TOKEN", source)
            self.assertNotIn("GITHUB_TOKEN\"]", source)


if __name__ == "__main__":
    unittest.main()
