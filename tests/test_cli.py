"""The command line, replaying recorded API answers. No network."""
import base64
import contextlib
import io
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ajar import cli
from ajar.api import ApiResult, classify_failure
from ajar.capabilities import analyze, ruleset_patterns
from ajar.output import build_result
from ajar.reader import read_repository
from ajar.recommend import apply_hardening, recommend
from ajar.report import render_check, render_short
from ajar.workflow_parser import parse_workflow
from tests.test_ajar import CI, GATED_TAG, TAG_RELEASE, FakeApi, env, snap, status

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
AUTO, MANUAL, ORG = "ajar-dev/demo-autorelease", "ajar-dev/demo-manual-release", "acme-demo/widget"
FIXTURE_OF = {AUTO: "demo-autorelease", MANUAL: "demo-manual-release", ORG: "synthetic-org"}
NOT_FOUND = "gh: Not Found (HTTP 404)"
RATE_LIMITED = "gh: API rate limit exceeded for user ID 1. (HTTP 403)"
SECONDARY = "gh: You have exceeded a secondary rate limit. (HTTP 403)"
NOT_LOGGED_IN = "To get started with GitHub CLI, please run:  gh auth login\nAlternatively, populate the environment."
NO_NETWORK = 'Get "https://api.github.com/rate_limit": dial tcp: lookup api.github.com: no such host'
GOOD_LIMIT = {"resources": {"core": {"remaining": 4000, "reset": 1800000000}}}


def load(repo, personal=False):
    """Recorded responses; personal=True turns the owner into a personal account (where only write exists)."""
    responses = json.loads((FIXTURES / f"{FIXTURE_OF[repo]}.json").read_text(encoding="utf-8"))["responses"]
    if personal:
        meta = responses[f"repos/{repo}"]["body"]
        responses[f"repos/{repo}"] = {"body": {**meta, "owner": {**meta["owner"], "type": "User"}}}
    return responses


class ReplayGh:
    """Stands in for subprocess.run: answers `gh api` calls from a fixture."""

    def __init__(self, responses=None, overrides=None, limit=GOOD_LIMIT):
        self.responses = {**(responses or {}), **(overrides or {})}
        self.limit = limit
        self.commands = []

    def __call__(self, command, **kwargs):
        self.commands.append(command)
        path = command[4]
        if path == "rate_limit":
            if isinstance(self.limit, Exception):
                raise self.limit
            if isinstance(self.limit, str):
                return subprocess.CompletedProcess(command, 1, "", self.limit)
            return subprocess.CompletedProcess(command, 0, json.dumps(self.limit), "")
        answer = self.responses.get(path)
        if answer is None:
            return subprocess.CompletedProcess(command, 1, "", NOT_FOUND)
        if isinstance(answer, str):  # a raw stderr line
            return subprocess.CompletedProcess(command, 1, "", answer)
        if "body" not in answer:
            return subprocess.CompletedProcess(command, 1, "", answer["stderr"])
        body = [answer["body"]] if "--slurp" in command else answer["body"]
        return subprocess.CompletedProcess(command, 0, json.dumps(body), "")


def run_cli(args, gh=None):
    """(exit code, stdout, stderr) of an in-process run, replaying `gh`."""
    out, err = io.StringIO(), io.StringIO()
    with mock.patch("ajar.api.subprocess.run", gh or ReplayGh()), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(args)
        except SystemExit as stop:
            code = stop.code
    return code, out.getvalue(), err.getvalue()


def check_json(repo, *extra, personal=False):
    code, out, _ = run_cli(["check", repo, "--json", *extra], ReplayGh(load(repo, personal)))
    assert code == 0, out
    return json.loads(out)


def check_text(repo, *extra, personal=False):
    code, out, _ = run_cli(["check", repo, *extra], ReplayGh(load(repo, personal)))
    assert code == 0, out
    return out


def check_details(repo, *extra, personal=False):
    return check_text(repo, "--details", *extra, personal=personal)


INTENT_NAMES = ("prepare-release", "review-only")
SHORT_LIMIT = 27  # about 25; an unconfirmed residual item takes a few more words, and a replaceable
# environment secret in the residual risk one more line
EVIDENCE_LIKE = re.compile(r"\.ya?ml:\d|GET |<-|docs: ")


class ShortOutputTests(unittest.TestCase):
    """The default terminal text: short, with no evidence."""

    def test_short_for_every_fixture_and_intent(self):
        for repo in (AUTO, MANUAL, ORG):
            for intent in INTENT_NAMES:
                lines = check_text(repo, "--intent", intent).rstrip("\n").splitlines()
                self.assertLessEqual(len(lines), SHORT_LIMIT, f"{repo} {intent}")

    def test_no_evidence_in_the_default_output(self):
        for repo in (AUTO, MANUAL, ORG):
            for intent in INTENT_NAMES:
                self.assertIsNone(EVIDENCE_LIKE.search(check_text(repo, "--intent", intent)), f"{repo} {intent}")

    def test_parts_come_in_order_and_point_to_details(self):
        text = check_text(ORG)
        marks = ["WHAT EACH ROLE CAN DO HERE", "RECOMMENDED NOW: triage", "PROTECTIONS", "RESIDUAL RISK",
                 "COULD NOT READ", "add --details"]
        positions = [text.index(mark) for mark in marks]
        self.assertEqual(positions, sorted(positions))
        self.assertTrue(text.startswith(f"{ORG}: "))
        self.assertEqual(text.split("\n\n")[0].count("."), 1)

    def test_one_entry_per_role(self):
        for repo in (AUTO, ORG):
            starts = [line.split(":")[0].split(",")[0].split(" (")[0].strip()
                      for line in check_text(repo).splitlines() if line.startswith("  ") and not line.startswith("    ")]
            for role in ("no role", "triage", "write", "maintain", "admin"):
                self.assertEqual(starts.count(role), 1, f"{repo} {role}")

    def test_admin_is_a_fixed_line(self):
        for repo in (AUTO, MANUAL, ORG):
            for text in (check_text(repo), check_details(repo)):
                self.assertIn("admin: everything, including settings and secrets\n", text, repo)
                self.assertLess(text.index("maintain"), text.index("admin: everything"), repo)
        for text in (check_text(AUTO, personal=True), check_details(AUTO, personal=True)):
            self.assertIn("admin: does not exist on a personal account repository", text)
            self.assertNotIn("admin: everything", text)

    def test_roles_show_what_they_reach(self):
        personal = re.sub(r"\n {4}", " ", check_text(AUTO, personal=True))
        self.assertIn("triage: does not exist on a personal account repository", personal)
        self.assertRegex(personal, r"write \(what a collaborator gets\): organize issues")
        self.assertIn("release automation with a credential", personal)
        auto = re.sub(r"\n {4}", " ", check_text(AUTO))
        self.assertIn("  triage: organize issues and pull requests\n", auto)
        self.assertIn("release automation with a credential", auto.split("write, beyond triage")[1])
        self.assertIn("  maintain: same as write here\n", auto)
        org = check_text(ORG)
        self.assertIn("  triage: organize issues and pull requests\n", org)
        self.assertRegex(re.sub(r"\n {4}", " ", org),
                         r"write, beyond triage: push, merge,[^\n]*unknown \(needs admin to read\): direct push")
        self.assertIn("maintain, where it differs from write: YES for direct push to main, landing code with no "
                      "approval", re.sub(r"\n {4}", " ", org))
        self.assertNotIn("organize issues", org.split("write, beyond triage")[1].split("maintain")[0])

    def test_unknown_and_gated_are_named(self):
        self.assertIn("unknown (needs admin to read): direct push to main", check_text(ORG).replace("\n    ", " "))
        result = build_result(snap({"rel.yml": GATED_TAG}, [], "Organization", environments=[env()]), "prepare-release")
        self.assertIn("after approval: release automation with a credential", render_short(result).replace("\n    ", " "))

    def test_recommendation_and_required_change(self):
        for personal, role_now in ((True, "no role (pull requests from a fork only)"), (False, "triage")):
            text = check_text(AUTO, personal=personal)
            self.assertIn(f"RECOMMENDED NOW: {role_now}\n", text)
            self.assertIn("Smallest role that covers the request: write; move to it after applying the required "
                          "changes", text)
            self.assertIn("- required: move DEMO_PUBLISH_TOKEN to an environment", text)
        self.assertNotIn("Smallest role", check_text(MANUAL))

    def test_protections_always_show(self):
        manual = check_text(MANUAL).replace("\n  ", " ")
        self.assertIn("PROTECTIONS for write (simulated; nothing was changed): add a default branch ruleset", manual)
        self.assertIn("add a tag ruleset for v*; turn on immutable releases", manual)
        small = check_text(ORG, "--intent", "review-only").replace("\n  ", " ")
        self.assertIn("PROTECTIONS if ever raised to write", small)
        self.assertIn("required: put the credentials behind an environment with a required reviewer", small)
        result = build_result(snap({"ci.yml": CI}, [], immutable=True), "prepare-release")
        self.assertIn("already in place: immutable releases is on", render_short(result).replace("\n  ", " "))

    def test_residual_risk_is_one_statement(self):
        residual = next(line for line in check_text(AUTO).replace("\n  ", " ").splitlines() if line.startswith("RESIDUAL RISK"))
        self.assertEqual(residual.count("."), 1)
        self.assertIn("publish a new GitHub Release", residual)

    def test_unread_count_matches_the_result(self):
        unread = check_json(ORG)["unread"]
        admin = sum(1 for item in unread if item["status"] == 403)
        self.assertTrue(admin)
        changing = sum(1 for item in unread if item["impact"]["changes_recommendation"])
        self.assertTrue(changing)
        self.assertIn(f"COULD NOT READ: {len(unread)} item(s), {admin} need admin to read, {changing} could change this; "
                      "unknown never counts as safe", check_text(ORG).replace("\n  ", " "))
        self.assertIn("COULD NOT READ: nothing from the endpoints this tool uses", check_text(AUTO))

    def test_archived_repository_is_stated(self):
        responses = load(MANUAL)
        path = f"repos/{MANUAL}"
        overrides = {path: {"body": {**responses[path]["body"], "archived": True}}}
        _, out, _ = run_cli(["check", MANUAL], ReplayGh(responses, overrides))
        self.assertIn("Archived: GitHub blocks all writes", out)

    def test_alerts_are_kept_short(self):
        open_event = 'on: issues\njobs:\n  a:\n    env:\n      T: ${{ secrets.K }}\n'
        workflows = {f"w{i}.yml": open_event for i in range(4)}
        text = render_short(build_result(snap(workflows, ["K"], "Organization"), "prepare-release"))
        self.assertEqual(text.count("  Also: .github/workflows/"), 2)
        self.assertIn("  Also: 2 more item(s) in --details", text)

    def test_names_read_from_a_repository_cannot_control_the_terminal(self):
        hostile = 'on: push\njobs:\n  "evil\\e[2J\\e]0;title\\a\\u202e":\n    env:\n      T: ${{ secrets.K }}\n'
        result = build_result(snap({"x.yml": hostile}, ["K"]), "prepare-release")
        self.assertNotRegex(render_short(result), r"[\x00-\x09\x0b-\x1f\x7f\u202e]")

    def test_details_and_json_do_not_combine(self):
        code, _, err = run_cli(["check", ORG, "--details", "--json"])
        self.assertEqual(code, 2)
        self.assertIn("not allowed with", err)

    def test_details_is_the_full_report_and_json_ignores_it(self):
        self.assertEqual(check_details(ORG).rstrip("\n"), render_check(check_json(ORG)))
        self.assertGreater(len(check_details(ORG).splitlines()), SHORT_LIMIT)


class DetailsOutputTests(unittest.TestCase):
    """`--details`: the full report, with the evidence behind each line."""

    def test_sections_come_in_the_documented_order(self):
        text = check_details(ORG)
        marks = ["WHAT EACH ROLE CAN DO HERE", "RECOMMENDATION", "PROTECTIONS", "RESIDUAL RISK", "COULD NOT READ"]
        positions = [text.index(mark) for mark in marks]
        self.assertEqual(positions, sorted(positions))
        self.assertTrue(text.startswith(f"{ORG}: "))
        self.assertLess(text.index("\n\n"), positions[0] + 1)

    def test_summary_is_one_paragraph_and_residual_risk_one_statement(self):
        text = check_details(AUTO)
        self.assertEqual(text.split("\n\n")[0].count("."), 1)
        residual = next(b for b in text.split("\n\n") if b.startswith("RESIDUAL RISK"))
        self.assertEqual(residual.count("."), 1)

    def test_same_intent_differs_with_configuration(self):
        auto, manual = check_json(AUTO), check_json(MANUAL)
        self.assertEqual(auto["recommendation"]["decision"], "harden_first")
        self.assertEqual(manual["recommendation"]["decision"], "grant_now")
        self.assertEqual(auto["recommendation"]["role_now"], "triage")
        self.assertEqual(manual["recommendation"]["role_now"], "write")
        personal = check_json(AUTO, personal=True)["recommendation"]
        self.assertEqual((personal["decision"], personal["role_now"]), ("harden_first", None))

    def test_evidence_shows_file_and_line_and_endpoint(self):
        text = check_details(AUTO)
        self.assertIn(".github/workflows/release.yml:4,6,12,15", text)
        self.assertIn("GET .../branches/main: main: protected=false", text)

    def test_protections_show_when_no_change_is_required(self):
        result = check_json(MANUAL)
        self.assertEqual(result["recommendation"]["required_changes"], [])
        self.assertEqual([c["id"] for c in result["protections"]["changes"]],
                         ["default_branch_ruleset", "tag_ruleset", "immutable_releases"])
        text = check_details(MANUAL)
        self.assertIn("Required configuration changes: none", text)
        self.assertIn("add a tag ruleset", text)
        self.assertIn("turn on immutable releases", text)

    def test_protections_show_when_the_recommended_role_is_too_small(self):
        result = check_json(ORG, "--intent", "review-only")
        self.assertEqual(result["recommendation"]["role_now"], "triage")
        self.assertFalse(result["protections"]["applies_to_recommended_role"])
        self.assertTrue(result["protections"]["changes"])
        self.assertIn("If it is ever raised to write", check_details(ORG, "--intent", "review-only"))

    def test_protection_already_active_is_reported_as_in_place(self):
        snapshot = snap({"ci.yml": CI}, [], immutable=True)
        result = build_result(snapshot, "prepare-release")
        self.assertEqual([p["id"] for p in result["protections"]["in_place"]], ["immutable_releases"])
        self.assertIn("Already in place: immutable releases is on", render_check(result))

    def test_unread_items_are_listed_and_unknown_is_not_safe(self):
        result = check_json(ORG)
        whats = [u["what"] for u in result["unread"]]
        self.assertIn("repository secret names", whats)
        self.assertIn("immutable releases", whats)
        text = check_details(ORG)
        self.assertIn("unknown never counts as safe", text)
        self.assertIn("repository secret names (HTTP 403, needs admin to read", text)
        self.assertIn("UNKNOWN (needs admin to read): ", text)

    def test_nothing_unread_is_stated(self):
        self.assertIn("nothing from the endpoints this tool uses", check_details(AUTO))

    def test_text_is_english_ascii_and_about_configuration(self):
        banned = re.compile(r"suspicious|malicious|attacker|trust|bad actor|intruder|shady", re.I)
        for repo in (AUTO, MANUAL, ORG):
            for intent in ("prepare-release", "review-only"):
                for text in (check_details(repo, "--intent", intent), check_text(repo, "--intent", intent)):
                    self.assertTrue(text.isascii(), repo)
                    self.assertIsNone(banned.search(text), repo)
                    self.assertNotRegex(text, r"\b(nao|não|sim|papel|mantenedor|repositório)\b")

    def test_personal_repo_has_no_triage_or_maintain_section(self):
        text = check_details(AUTO, personal=True)
        self.assertIn("triage: does not exist on a personal account repository", text)
        self.assertIn("maintain: does not exist on a personal account repository", text)

    def test_organization_shows_triage_and_maintain_difference(self):
        text = check_details(ORG)
        self.assertIn("triage\n  YES: organize issues", text)
        self.assertIn("write (everything triage can, plus)", text)
        self.assertIn("maintain (same as write, except)", text)

    def test_archived_repository_is_stated(self):
        responses = load(MANUAL)
        path = f"repos/{MANUAL}"
        overrides = {path: {"body": {**responses[path]["body"], "archived": True}}}
        _, out, _ = run_cli(["check", MANUAL, "--details"], ReplayGh(responses, overrides))
        self.assertIn("Archived: GitHub blocks all writes", out)

    def test_names_read_from_a_repository_cannot_control_the_terminal(self):
        hostile = 'on: push\njobs:\n  "evil\\e[2J\\e]0;title\\a\\u202e":\n    env:\n      T: ${{ secrets.K }}\n'
        result = build_result(snap({"x.yml": hostile}, ["K"]), "prepare-release")
        self.assertRegex(json.dumps(result["snapshot"]["workflows"][0]["jobs"][0]["id"]), r"\\u001b")
        text = render_check(result)
        self.assertNotRegex(text, r"[\x00-\x09\x0b-\x1f\x7f\u202e]")


class IntentTests(unittest.TestCase):
    def test_prepare_release_is_the_default(self):
        self.assertEqual(check_json(ORG)["intent"]["id"], "prepare-release")

    def test_review_only_in_organization_is_triage(self):
        for repo in (ORG, AUTO, MANUAL):
            rec = check_json(repo, "--intent", "review-only")["recommendation"]
            self.assertEqual((rec["decision"], rec["smallest_role"], rec["role_now"]), ("grant_now", "triage", "triage"),
                             repo)

    def test_review_only_in_personal_repo_needs_no_role(self):
        result = check_json(AUTO, "--intent", "review-only", personal=True)
        self.assertEqual(result["recommendation"]["decision"], "no_role_needed")
        self.assertIsNone(result["recommendation"]["role_now"])
        self.assertIsNone(result["residual_risk"]["role"])
        self.assertTrue(result["protections"]["required_if_raised"])  # the secret still has to move before write

    def test_unknown_intent_is_a_usage_error(self):
        code, _, err = run_cli(["check", ORG, "--intent", "free text"])
        self.assertEqual(code, 2)
        self.assertIn("invalid choice", err)


class JsonContractTests(unittest.TestCase):
    DOC = (ROOT / "docs" / "json-output.md").read_text(encoding="utf-8")
    TOP = ["schema_version", "ok", "tool", "repository", "collected_at", "intent", "summary", "roles", "alerts",
           "recommendation", "protections", "residual_risk", "unread", "not_visible", "snapshot"]

    def test_top_level_is_stable(self):
        self.assertEqual(list(check_json(ORG)), self.TOP)
        self.assertEqual(check_json(ORG)["schema_version"], 1)

    def test_only_the_timestamp_changes_between_runs(self):
        first, second = check_json(ORG), check_json(ORG)
        for result in (first, second):
            result["collected_at"] = result["snapshot"]["collected_at"] = None
        self.assertEqual(first, second)

    def test_every_id_in_the_output_is_documented(self):
        for key in self.TOP:
            self.assertIn(f"`{key}`", self.DOC)
        for repo in (AUTO, MANUAL, ORG):
            for intent in ("prepare-release", "review-only"):
                result = check_json(repo, "--intent", intent)
                self.assertIn(f"`{result['recommendation']['decision']}`", self.DOC)
                for role in result["roles"].values():
                    for cap in role["capabilities"]:
                        self.assertIn(f"`{cap['id']}`", self.DOC)
                        self.assertIn(f"`{cap['status']}`", self.DOC)
                for change in result["protections"]["changes"] + result["recommendation"]["required_changes"]:
                    self.assertIn(f"`{change['id']}`", self.DOC)

    def test_every_error_kind_and_exit_code_is_documented(self):
        for kind in ("invalid_repository", "bad_snapshot", "gh_missing", "gh_not_logged_in", "gh_outdated", "not_found",
                     "forbidden", "no_default_branch", "rate_limited", "network", "gh_error", "internal_error"):
            self.assertIn(f"`{kind}`", self.DOC)

    def test_every_capability_carries_evidence(self):
        for role in check_json(ORG)["roles"].values():
            for cap in role["capabilities"]:
                self.assertTrue(cap["evidence"], cap["id"])

    def test_output_feeds_back_as_snapshot(self):
        result = check_json(ORG)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "saved.json"
            path.write_text(json.dumps(result), encoding="utf-8")
            gh = ReplayGh()
            code, out, _ = run_cli(["check", "--snapshot", str(path), "--json"], gh)
        self.assertEqual(code, 0)
        self.assertEqual(gh.commands, [])  # no network
        self.assertEqual(json.loads(out)["recommendation"], result["recommendation"])

    def test_no_reviewer_login_reaches_the_output(self):
        responses = load(ORG)
        overrides = {f"repos/{ORG}/environments?per_page=100": {"body": {"environments": [{
            "name": "prod", "protection_rules": [{"type": "required_reviewers", "prevent_self_review": True, "reviewers": [
                {"type": "User", "reviewer": {"login": "some-person-login"}}]}]}]}}}
        _, out, _ = run_cli(["check", ORG, "--json"], ReplayGh(responses, overrides))
        self.assertIn('"prod"', out)
        self.assertNotIn("some-person-login", out)


class FailureTests(unittest.TestCase):
    def assert_clean_failure(self, args, gh, code, message):
        exit_code, out, err = run_cli(args, gh)
        self.assertEqual(exit_code, code)
        self.assertIn(message, err)
        self.assertNotIn("Traceback", out + err)
        self.assertNotIn("RECOMMENDATION", out)  # no verdict out of a failed read
        self.assertLessEqual(err.count("\n"), 1)
        return out

    def assert_falls_back_to_no_login(self, gh, why):
        # Without gh's login, check reads with no login (tests/test_no_login.py); here the network is down.
        down = lambda token, **kw: (lambda path, **k: ApiResult("GET /" + path, False, kind="network",
                                                                error="could not reach the GitHub API"))
        with mock.patch("ajar.access.TokenGet", down):
            exit_code, out, err = run_cli(["check", ORG], gh)
        self.assertEqual(exit_code, 6)
        self.assertNotIn("Traceback", out + err)
        self.assertEqual(out, "")
        note, message = err.strip().splitlines()
        self.assertTrue(note.startswith(why), note)
        self.assertIn("gh auth login", note)
        self.assertIn("Could not reach the GitHub API", message)

    def test_gh_not_installed(self):
        self.assert_falls_back_to_no_login(ReplayGh(limit=FileNotFoundError(2, "No such file")),
                                           "gh is not installed (cli.github.com)")

    def test_gh_not_logged_in(self):
        self.assert_falls_back_to_no_login(ReplayGh(limit=NOT_LOGGED_IN), "gh is not logged in")

    def test_gh_too_old(self):
        self.assert_clean_failure(["check", ORG], ReplayGh(limit="unknown flag: --slurp"), 3, "too old")

    def test_repository_missing_or_private(self):
        self.assert_clean_failure(["check", "acme-demo/nope"], ReplayGh({}), 4, "not found, or it is private")

    def test_repository_forbidden(self):
        gh = ReplayGh({f"repos/{ORG}": "gh: Must have admin rights (HTTP 403)"})
        self.assert_clean_failure(["check", ORG], gh, 4, "refused access")

    def test_rate_limit_before_starting(self):
        limit = {"resources": {"core": {"remaining": 0, "reset": 1800000000}}}
        self.assert_clean_failure(["check", ORG], ReplayGh(load(ORG), limit=limit), 5, "rate limit reached. Try again after")

    def test_rate_limit_on_the_first_read(self):
        gh = ReplayGh(load(ORG), {f"repos/{ORG}": RATE_LIMITED})
        self.assert_clean_failure(["check", ORG], gh, 5, "rate limit reached")

    def test_rate_limit_midway_gives_no_partial_verdict(self):
        for line in (RATE_LIMITED, SECONDARY, "gh: Too many requests (HTTP 429)"):
            gh = ReplayGh(load(ORG), {f"repos/{ORG}/releases?per_page=100": line})
            self.assert_clean_failure(["check", ORG], gh, 5, "Nothing was concluded")

    def test_network_down(self):
        self.assert_clean_failure(["check", ORG], ReplayGh(limit=NO_NETWORK), 6, "Could not reach the GitHub API")

    def test_network_lost_midway_gives_no_partial_verdict(self):
        gh = ReplayGh(load(ORG), {f"repos/{ORG}/rulesets?includes_parents=true&per_page=100": NO_NETWORK})
        self.assert_clean_failure(["check", ORG], gh, 6, "Could not reach the GitHub API")

    def test_server_error_on_one_endpoint_stays_unknown(self):
        gh = ReplayGh(load(ORG), {f"repos/{ORG}/rulesets?includes_parents=true&per_page=100": "gh: Bad gateway (HTTP 502)"})
        code, out, _ = run_cli(["check", ORG, "--json"], gh)
        self.assertEqual(code, 0)
        result = json.loads(out)
        self.assertIn("rulesets", [u["what"] for u in result["unread"]])
        self.assertIsNone(result["snapshot"]["rulesets"])

    def test_timeout_on_one_endpoint_stays_unknown(self):
        responses = load(ORG)

        def slow(command, **kwargs):
            if "releases" in command[4]:
                raise subprocess.TimeoutExpired(command, 1)
            return ReplayGh(responses)(command, **kwargs)

        code, out, _ = run_cli(["check", ORG, "--json"], slow)
        self.assertEqual(code, 0)
        result = json.loads(out)
        self.assertIn("published releases", [u["what"] for u in result["unread"]])
        statuses = {c["id"]: c["status"] for c in result["roles"]["write"]["capabilities"]}
        self.assertEqual(statuses["replace_release_assets"], "unknown")

    def test_unexpected_exception_has_no_traceback(self):
        def broken(*args, **kwargs):
            raise RuntimeError("boom")

        out = self.assert_clean_failure(["check", ORG], broken, 7, "Internal error (RuntimeError)")
        self.assertEqual(out, "")

    def test_invalid_repository_name(self):
        self.assert_clean_failure(["check", "not-a-repo"], ReplayGh(), 2, "invalid repository")
        self.assert_clean_failure(["check", "../x"], ReplayGh(), 2, "invalid repository")
        self.assert_clean_failure(["check", "a/.."], ReplayGh(), 2, "invalid repository")
        self.assert_clean_failure(["check", "a/b\n"], ReplayGh(), 2, "invalid repository")

    def test_missing_arguments_are_a_usage_error(self):
        code, _, err = run_cli(["check"])
        self.assertEqual(code, 2)
        self.assertIn("usage:", err)
        self.assertNotIn("Traceback", err)

    def test_bad_snapshot_file(self):
        self.assert_clean_failure(["check", "--snapshot", "/nonexistent/file.json"], ReplayGh(), 2, "Could not load snapshot")

    def test_json_failure_is_valid_json_with_no_verdict(self):
        for gh, kind, code in ((ReplayGh({}), "not_found", 4), (ReplayGh(limit=NO_NETWORK), "network", 6),
                               (ReplayGh(limit="unknown flag: --slurp"), "gh_outdated", 3)):
            exit_code, out, _ = run_cli(["check", ORG, "--json"], gh)
            result = json.loads(out)
            self.assertEqual(exit_code, code)
            self.assertFalse(result["ok"])
            self.assertEqual((result["error"]["kind"], result["error"]["exit_code"]), (kind, code))
            self.assertNotIn("recommendation", result)


class CredentialSafetyTests(unittest.TestCase):
    def test_every_call_is_a_read_through_gh_api(self):
        gh = ReplayGh(load(ORG))
        run_cli(["check", ORG], gh)
        self.assertGreater(len(gh.commands), 5)
        for command in gh.commands:
            self.assertEqual(command[:4], ["gh", "api", "-X", "GET"])

    def test_source_never_runs_a_gh_auth_command(self):
        for path in (ROOT / "ajar").glob("*.py"):
            self.assertNotRegex(path.read_text(encoding="utf-8"), r"""["']auth["']""", path.name)

    def test_source_never_reads_a_token_variable(self):
        # Only these, none a credential: where apply keeps its undo files, and the write guard of tests/development.
        # And one credential, by the user's decision (03/12/2026): with gh missing or not logged in, the HTTP reader
        # uses GITHUB_TOKEN or GH_TOKEN (ajar/access.py, looping over TOKEN_VARIABLES). Never printed.
        allowed = {("state.py", "STATE_DIR_ENV"), ("state.py", '"XDG_STATE_HOME"'), ("write_api.py", "WRITE_ONLY_TO_ENV"),
                   ("access.py", "name")}
        reads = re.compile(r"environ\[|environ\.get\(|getenv\(")
        for path in (ROOT / "ajar").glob("*.py"):
            text = path.read_text(encoding="utf-8")
            for match in reads.finditer(text):
                argument = re.match(r"\s*([^),\]]+)", text[match.end():]).group(1).strip()
                self.assertIn((path.name, argument), allowed, f"{path.name}: {match.group(0)}{argument}")
        from ajar.state import STATE_DIR_ENV
        from ajar.write_api import WRITE_ONLY_TO_ENV
        for name in (STATE_DIR_ENV, WRITE_ONLY_TO_ENV):
            self.assertNotRegex(name, r"TOKEN|KEY|SECRET|PASS")
        from ajar.access import TOKEN_VARIABLES
        self.assertEqual(TOKEN_VARIABLES, ("GITHUB_TOKEN", "GH_TOKEN"))

    def test_token_like_text_in_an_error_never_reaches_the_output(self):
        fake = "gho_" + "x" * 30
        gh = ReplayGh(load(ORG), {f"repos/{ORG}/tags?per_page=1": f"gh: bad thing {fake} (HTTP 500)"})
        _, out, err = run_cli(["check", ORG, "--json"], gh)
        self.assertNotIn(fake, out + err)
        self.assertIn("[redacted]", out)

    def test_output_never_carries_the_environment_token(self):
        fake = "gho_" + "y" * 30
        with mock.patch.dict(os.environ, {"GH_" + "TOKEN": fake}):
            _, out, err = run_cli(["check", ORG, "--json"], ReplayGh(load(ORG)))
        self.assertNotIn(fake, out + err)

    def test_classify_keeps_status_of_plain_http_errors(self):
        self.assertEqual(classify_failure(1, "gh: Not Found (HTTP 404)"), (404, None, "gh: Not Found (HTTP 404)"))
        self.assertEqual(classify_failure(1, RATE_LIMITED)[1], "rate_limited")
        self.assertEqual(classify_failure(4, NOT_LOGGED_IN)[1], "gh_not_logged_in")
        self.assertEqual(classify_failure(1, "gh: Bad credentials (HTTP 401)")[1], "gh_not_logged_in")
        self.assertEqual(classify_failure(1, NO_NETWORK)[1], "network")


class FixtureSafetyTests(unittest.TestCase):
    TOKEN = re.compile(r"gh[a-z]_[A-Za-z0-9]{6,}|github_pat_|authorization|bearer|x-oauth", re.I)
    EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
    OWN = {"ajar-dev/demo-autorelease", "ajar-dev/demo-manual-release"}

    def files(self):
        return sorted(FIXTURES.glob("*.json"))

    def test_there_are_fixtures_for_own_and_synthetic_repositories(self):
        names = {path.stem for path in self.files()}
        self.assertEqual(names, {"demo-autorelease", "demo-manual-release", "synthetic-gated-release", "synthetic-org",
                                 "synthetic-public-personal", "synthetic-release-gate", "synthetic-tag-release"})

    def test_no_token_or_email_even_inside_workflow_contents(self):
        for path in self.files():
            text = path.read_text(encoding="utf-8")
            decoded = [base64.b64decode(v["body"]["content"]).decode("utf-8")
                       for v in json.loads(text)["responses"].values()
                       if isinstance(v.get("body"), dict) and v["body"].get("content")]
            for chunk in [text, *decoded]:
                self.assertIsNone(self.TOKEN.search(chunk), path.name)
                self.assertIsNone(self.EMAIL.search(chunk), path.name)

    def test_only_own_or_synthetic_repositories(self):
        for path in self.files():
            data = json.loads(path.read_text(encoding="utf-8"))
            if data["source"].startswith("synthetic"):
                self.assertTrue(data["repo"].startswith("acme-demo/"))
            else:
                self.assertIn(data["repo"], self.OWN)
            for key in data["responses"]:
                self.assertTrue(key.startswith(f"repos/{data['repo']}"), key)

    def test_recorder_refuses_other_repositories_and_drops_people(self):
        sys.path.insert(0, str(ROOT / "tests"))
        try:
            import record_fixtures
        finally:
            sys.path.remove(str(ROOT / "tests"))
        self.assertEqual(set(record_fixtures.ALLOWED), self.OWN)
        trimmed = record_fixtures.trim({"name": "main", "protected": False, "commit": {"author": {"email": "a@b.c"}},
                                        "owner": {"type": "User", "login": "x"}, "html_url": "https://x"})
        self.assertEqual(trimmed, {"name": "main", "protected": False, "owner": {"type": "User"}})


class CommandNameTests(unittest.TestCase):
    def test_pyproject_is_the_only_place_that_names_the_command(self):
        section = (ROOT / "pyproject.toml").read_text(encoding="utf-8").split("[project.scripts]\n")[1].split("\n\n")[0]
        commands = re.findall(r"^([\w-]+) = ", section, re.M)
        self.assertEqual(len(commands), 1)
        command = commands[0]
        for path in (ROOT / "ajar").glob("*.py"):
            self.assertNotIn(f"{command} check", path.read_text(encoding="utf-8"), path.name)

    def test_help_follows_how_the_command_was_invoked(self):
        with mock.patch.object(sys, "argv", ["/usr/local/bin/some-other-name"]):
            code, out, _ = run_cli(["--help"])
        self.assertEqual(code, 0)
        self.assertIn("usage: some-other-name", out)

    def test_help_lists_the_intents(self):
        code, out, _ = run_cli(["check", "--help"])
        self.assertEqual(code, 0)
        self.assertIn("prepare-release", out)
        self.assertIn("review-only", out)


@unittest.skipUnless(os.name == "posix", "uses a shell-style fake gh")
class EndToEndTests(unittest.TestCase):
    """The real process and subprocess path, with a fake `gh` first on PATH."""

    def run_tool(self, *args, fixture=None, stderr_line=None):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "gh"
            fake.write_text(f"""#!{sys.executable}
import json, os, sys
path = sys.argv[4]
if path == "rate_limit":
    print(json.dumps({GOOD_LIMIT!r}))
    sys.exit(0)
if os.environ.get("FAKE_STDERR"):
    sys.stderr.write(os.environ["FAKE_STDERR"] + "\\n")
    sys.exit(1)
answers = json.load(open(os.environ["FAKE_FIXTURE"]))["responses"]
answer = answers.get(path)
if answer is None or "body" not in answer:
    sys.stderr.write((answer or {{}}).get("stderr", "gh: Not Found (HTTP 404)") + "\\n")
    sys.exit(1)
print(json.dumps([answer["body"]] if "--slurp" in sys.argv else answer["body"]))
""", encoding="utf-8")
            fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
            environ = {"PATH": tmp, "PYTHONPATH": str(ROOT)}
            if fixture:
                environ["FAKE_FIXTURE"] = str(FIXTURES / f"{fixture}.json")
            if stderr_line:
                environ["FAKE_STDERR"] = stderr_line
            return subprocess.run([sys.executable, "-m", "ajar", *args], env=environ, cwd=tmp,
                                  capture_output=True, text=True, timeout=60)

    def test_terminal_and_json_runs(self):
        proc = self.run_tool("check", ORG, fixture="synthetic-org")
        self.assertEqual((proc.returncode, proc.stderr), (0, ""))
        self.assertIn("RECOMMENDED NOW", proc.stdout)
        self.assertLessEqual(len(proc.stdout.splitlines()), SHORT_LIMIT)
        proc = self.run_tool("check", ORG, "--details", fixture="synthetic-org")
        self.assertEqual((proc.returncode, proc.stderr), (0, ""))
        self.assertIn("RECOMMENDATION", proc.stdout)
        proc = self.run_tool("check", AUTO, "--json", fixture="demo-autorelease")
        self.assertEqual(json.loads(proc.stdout)["recommendation"]["decision"], "harden_first")

    def test_failure_exit_code_and_no_traceback(self):
        proc = self.run_tool("check", ORG, stderr_line=RATE_LIMITED)
        self.assertEqual(proc.returncode, 5)
        self.assertNotIn("Traceback", proc.stdout + proc.stderr)

    def test_gh_missing_from_path(self):
        # Without gh, check reads with no login; the proxy refuses every connection, so nothing leaves this machine.
        environ = {"PATH": "/nonexistent", "PYTHONPATH": str(ROOT), "https_proxy": "http://127.0.0.1:9",
                   "HTTPS_PROXY": "http://127.0.0.1:9", "no_proxy": "", "NO_PROXY": ""}
        proc = subprocess.run([sys.executable, "-m", "ajar", "check", ORG], env=environ, capture_output=True, text=True,
                              timeout=60)
        self.assertEqual(proc.returncode, 6, proc.stderr)
        self.assertIn("gh is not installed (cli.github.com)", proc.stderr)
        self.assertIn("Could not reach the GitHub API", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)


def unread_entry(endpoint, status, what="something"):
    return {"what": what, "endpoint": endpoint, "status": status, "reason": f"gh: test (HTTP {status})"}


def cap_of(result, role, cap_id):
    return next(c for c in result["roles"][role]["capabilities"] if c["id"] == cap_id)


class UnknownReasonTests(unittest.TestCase):
    """Unknown because GitHub answered 403 is said as such; every other unknown keeps its text."""
    SECRETS_EP = "GET /repos/acme/widget/actions/secrets"

    def secrets_unread(self, status_code, **kwargs):
        snapshot = snap({"ci.yml": CI}, None, **kwargs)
        snapshot["unread"].append(unread_entry(self.SECRETS_EP, status_code, "repository secret names"))
        return snapshot

    def test_every_capability_has_the_field_and_old_fields_stay(self):
        result = check_json(ORG)
        for role in result["roles"].values():
            for cap in role["capabilities"]:
                # `assumptions` only when the conclusion rests on something not read (here: Actions, not read).
                self.assertEqual(set(cap) - {"assumptions"},
                                 {"id", "status", "summary", "evidence", "notes", "details", "unknown_reason"})
                self.assertIn(cap.get("assumptions"), (None, ["actions_enabled"]))
                if cap["status"] != "unknown":
                    self.assertIsNone(cap["unknown_reason"])
                self.assertIn(cap["unknown_reason"], (None, "needs_admin", "other"))

    def test_403_on_branch_protection_is_needs_admin(self):
        result = check_json(ORG)
        for cap_id in ("push_default_branch", "land_without_approval"):
            cap = cap_of(result, "write", cap_id)
            self.assertEqual((cap["status"], cap["unknown_reason"]), ("unknown", "needs_admin"), cap_id)

    def test_403_on_the_secret_list_is_needs_admin(self):
        result = build_result(self.secrets_unread(403), "prepare-release")
        cap = cap_of(result, "write", "read_repo_secrets")
        self.assertEqual((cap["status"], cap["unknown_reason"]), ("unknown", "needs_admin"))
        short = render_short(result).replace("\n    ", " ")
        self.assertIn("unknown (needs admin to read): reading secrets", short)
        self.assertIn("UNKNOWN (needs admin to read): read secrets", render_check(result))

    def test_other_failures_keep_the_old_text(self):
        for code in (404, 500, None):
            result = build_result(self.secrets_unread(code), "prepare-release")
            cap = cap_of(result, "write", "read_repo_secrets")
            self.assertEqual((cap["status"], cap["unknown_reason"]), ("unknown", "other"), code)
            self.assertNotIn("needs admin", render_short(result) + render_check(result))
            self.assertIn("unknown: reading secrets", render_short(result).replace("\n    ", " "))

    def test_unknown_not_caused_by_a_read_is_other(self):
        text = "on:\n  push:\n    tags: ['v*']\njobs:\n  ship:\n    environment: ${{ inputs.where }}\n" \
               "    env:\n      T: ${{ secrets.K }}\n"
        result = build_result(snap({"x.yml": text}, ["K"]), "prepare-release")
        cap = cap_of(result, "write", "run_release_automation")
        self.assertEqual((cap["status"], cap["unknown_reason"]), ("unknown", "other"))
        self.assertIn("UNKNOWN: fire release automation", render_check(result))

    def test_a_403_mixed_with_another_uncertainty_is_other(self):
        # The secret list got 403, but an environment that only limits branches is uncertain anyway.
        snapshot = self.secrets_unread(403, environments=[env(reviewers=(), secrets=("IN_ENV",), policy={"x": 1})])
        cap = cap_of(build_result(snapshot, "prepare-release"), "write", "read_repo_secrets")
        self.assertEqual((cap["status"], cap["unknown_reason"]), ("unknown", "other"))

    def test_environment_secrets_403_is_needs_admin(self):
        snapshot = snap({"ci.yml": CI}, [], environments=[env(reviewers=("alice",), secrets=None)])
        snapshot["unread"].append(unread_entry("GET /repos/acme/widget/environments/prod/secrets", 403))
        cap = cap_of(build_result(snapshot, "prepare-release"), "write", "read_repo_secrets")
        self.assertEqual((cap["status"], cap["unknown_reason"]), ("unknown", "needs_admin"))

    def test_internal_marks_never_reach_the_json(self):
        for result in (check_json(ORG), build_result(self.secrets_unread(403), "prepare-release")):
            text = json.dumps({k: v for k, v in result.items() if k != "snapshot"})
            self.assertNotIn('"_unread"', text)
            self.assertNotIn('"_vague"', text)

    def test_unread_section_names_the_403(self):
        text = check_details(ORG)
        self.assertIn("(HTTP 403, needs admin to read, GET .../actions/secrets)", text)


OIDC_RELEASE = """on:
  push:
    tags: ["v*"]
jobs:
  sign:
    runs-on: ubuntu-latest
    permissions:
      contents: write
      id-token: write
    steps:
      - run: ./sign-and-upload.sh
"""


class CredentialPhraseTests(unittest.TestCase):
    """With only the workflow's own token, there are no credentials to move: the job needs the reviewer."""

    def move(self, snapshot):
        rec = recommend(snapshot)
        return next(c for c in rec["config_changes"] if c["id"] == "move_secrets_to_environment")

    def test_token_only_job_is_put_behind_a_reviewer(self):
        snapshot = snap({"rel.yml": OIDC_RELEASE}, [])
        change = self.move(snapshot)
        self.assertTrue(change["params"]["only_workflow_token"])
        self.assertEqual(change["params"]["secrets"], [])
        self.assertTrue(change["text"].startswith("put the job that can write and sign (.github/workflows/rel.yml#sign) "
                                                  "behind an environment with a required reviewer"))
        self.assertNotIn("move", change["text"])
        short = render_short(build_result(snapshot, "prepare-release")).replace("\n  ", " ").replace("  ", " ")
        self.assertNotIn("move the credentials", short)
        self.assertIn("put the job that can write and sign", short)

    def test_short_protection_line_for_a_token_only_job(self):
        snapshot = snap({"rel.yml": OIDC_RELEASE}, [], "Organization")
        small = render_short(build_result(snapshot, "review-only")).replace("\n  ", " ")
        self.assertIn("required: put the job that can write and sign behind an environment with a required reviewer", small)
        self.assertNotIn("put the credentials", small)

    def test_stored_secret_keeps_the_current_phrase(self):
        change = self.move(snap({"rel.yml": TAG_RELEASE}, []))
        self.assertFalse(change["params"]["only_workflow_token"])
        self.assertTrue(change["text"].startswith("move "))
        inherited = OIDC_RELEASE.replace("  sign:\n    runs-on: ubuntu-latest\n",
                                         "  sign:\n    uses: ./.github/workflows/x.yml\n    secrets: inherit\n")
        change = self.move(snap({"rel.yml": inherited}, []))
        self.assertFalse(change["params"]["only_workflow_token"])
        self.assertTrue(change["text"].startswith("move the credentials"))
        listed = self.move(snap({"rel.yml": OIDC_RELEASE}, ["LISTED"]))
        self.assertFalse(listed["params"]["only_workflow_token"])
        self.assertTrue(listed["text"].startswith("move LISTED"))


class FieldTestRegressionTests(unittest.TestCase):
    """Configuration shapes the field test exposed. Synthetic; nothing here comes from another repository."""

    META = {"full_name": "o/r", "owner": {"type": "User"}, "default_branch": "main", "visibility": "public",
            "allow_forking": True, "archived": False}

    def test_repository_without_workflows_is_not_an_unread_item(self):
        api = FakeApi({"repos/o/r": self.META, "repos/o/r/actions/workflows": {"workflows": []}})
        snapshot = read_repository("o/r", get=api)
        self.assertEqual(snapshot["workflows"], [])
        self.assertNotIn(".github/workflows directory", [u["what"] for u in snapshot["unread"]])

    def test_github_dynamic_workflows_do_not_count_as_a_directory(self):
        listed = {"workflows": [{"path": "dynamic/copilot-pull-request-reviewer", "state": "active"}]}
        api = FakeApi({"repos/o/r": self.META, "repos/o/r/actions/workflows": listed})
        self.assertEqual(read_repository("o/r", get=api)["workflows"], [])

    def test_directory_404_with_listed_workflows_stays_unknown(self):
        listed = {"workflows": [{"path": ".github/workflows/x.yml", "state": "active"}]}
        api = FakeApi({"repos/o/r": self.META, "repos/o/r/actions/workflows": listed})
        snapshot = read_repository("o/r", get=api)
        self.assertIsNone(snapshot["workflows"])
        self.assertEqual(status(snapshot, "write", "run_release_automation"), "unknown")

    def test_unlisted_workflow_list_with_directory_404_stays_unknown(self):
        snapshot = read_repository("o/r", get=FakeApi({"repos/o/r": self.META}))
        self.assertIsNone(snapshot["workflows"])

    def test_unparsable_workflow_never_counts_as_no(self):
        snapshot = snap({"broken.yml": "on: [\n  x: 1\n"}, [])
        for cap in ("run_release_automation", "run_credentialed_workflow", "trigger_tag_workflows"):
            self.assertEqual(status(snapshot, "write", cap), "unknown", cap)
        self.assertEqual(status(snapshot, "triage", "run_credentialed_workflow"), "unknown")

    def test_unparsable_workflow_keeps_worst_status_with_others(self):
        snapshot = snap({"broken.yml": "on: [\n", "ok.yml": CI}, [])
        self.assertEqual(status(snapshot, "write", "trigger_tag_workflows"), "yes")
        self.assertEqual(status(snapshot, "write", "run_release_automation"), "unknown")

    def test_pull_request_with_a_secret_counts_for_a_push_role(self):
        text = "on: pull_request\njobs:\n  a:\n    env:\n      T: ${{ secrets.K }}\n"
        self.assertEqual(status(snap({"x.yml": text}, ["K"]), "write", "run_credentialed_workflow"), "yes")

    def test_admin_only_and_timed_events_are_not_fired_by_a_role(self):
        for event in ("branch_protection_rule", "schedule", "workflow_call", "public", "member"):
            text = f"on: {event}\njobs:\n  a:\n    env:\n      T: ${{{{ secrets.K }}}}\n"
            self.assertEqual(status(snap({"x.yml": text}, ["K"]), "write", "run_credentialed_workflow"), "no", event)

    def test_issue_event_with_a_secret_reaches_triage_and_is_alerted(self):
        text = "on: issue_comment\njobs:\n  a:\n    env:\n      T: ${{ secrets.K }}\n"
        snapshot = snap({"x.yml": text}, ["K"], "Organization")
        self.assertEqual(status(snapshot, "triage", "run_credentialed_workflow"), "yes")
        self.assertEqual(status(snapshot, "triage", "read_repo_secrets"), "no")
        self.assertEqual(recommend(snapshot, "review-only")["decision"], "harden_first")
        self.assertIn("fires on issue_comment", analyze(snapshot)["alerts"][0]["message"])

    def test_issue_event_without_a_credential_stays_no_for_triage(self):
        text = "on: issues\njobs:\n  a:\n    runs-on: x\n"
        snapshot = snap({"x.yml": text}, [], "Organization")
        self.assertEqual(status(snapshot, "triage", "run_credentialed_workflow"), "no")
        self.assertEqual(analyze(snapshot)["alerts"], [])

    def test_issue_event_behind_a_reviewer_is_gated_for_triage(self):
        text = "on: issues\njobs:\n  ship:\n    environment: prod\n    env:\n      T: ${{ secrets.SHIP_KEY }}\n"
        snapshot = snap({"x.yml": text}, [], "Organization", environments=[env()])
        self.assertEqual(status(snapshot, "triage", "run_credentialed_workflow"), "gated")

    def test_job_already_behind_a_reviewer_has_nothing_to_move(self):
        rec = recommend(snap({"rel.yml": GATED_TAG}, [], "Organization", environments=[env()]))
        self.assertNotIn("move_secrets_to_environment", [c["id"] for c in rec["config_changes"]])

    def test_secret_only_in_the_list_still_requires_a_move(self):
        rec = recommend(snap({"ci.yml": CI}, ["ONLY_LISTED"]))
        self.assertEqual(rec["decision"], "harden_first")
        move = next(c for c in rec["config_changes"] if c["id"] == "move_secrets_to_environment")
        self.assertEqual(move["params"]["secrets"], ["ONLY_LISTED"])
        self.assertTrue(rec["simulation_after_changes"]["required_changes_clear_high_risk"])

    def test_organization_secret_in_the_list_requires_a_move(self):
        snapshot = snap({"ci.yml": CI}, [], "Organization")
        snapshot["org_secrets"] = ["FROM_ORG"]
        rec = recommend(snapshot)
        self.assertEqual(rec["decision"], "harden_first")
        self.assertTrue(rec["simulation_after_changes"]["required_changes_clear_high_risk"])

    def test_open_environment_secret_requires_a_move(self):
        snapshot = snap({"ci.yml": CI}, [], "Organization", environments=[env(reviewers=(), secrets=("IN_ENV",))])
        rec = recommend(snapshot)
        self.assertEqual(rec["decision"], "harden_first")
        self.assertTrue(rec["simulation_after_changes"]["required_changes_clear_high_risk"])

    def test_required_change_list_is_shortened_in_text_but_not_in_params(self):
        names = [f"SECRET_{n}" for n in range(9)]
        rec = recommend(snap({"ci.yml": CI}, names))
        move = rec["config_changes"][0]
        self.assertIn("and 6 more", move["text"])
        self.assertEqual(move["params"]["secrets"], names)

    def test_workflow_filter_with_plus_becomes_a_ruleset_pattern_with_effect(self):
        text = 'on:\n  push:\n    tags:\n      - "[0-9]+.[0-9]+.[0-9]+"\njobs:\n  a:\n    runs-on: x\n    env:\n      T: ${{ secrets.K }}\n'
        self.assertEqual(ruleset_patterns(["[0-9]+.[0-9]+", "v*"]), ["[0-9]*.[0-9]*", "v*"])
        rec = recommend(snap({"x.yml": text}, ["K"]))
        tag = next(c for c in rec["config_changes"] if c["id"] == "tag_ruleset")
        self.assertEqual(tag["params"]["patterns"], ["[0-9]*.[0-9]*.[0-9]*", "v*"])
        self.assertIn("run_release_automation", [e["id"] for e in tag["effects"]])

    def test_tag_filter_covering_everything_reads_sensibly(self):
        text = "on:\n  push:\n    tags: ['*']\njobs:\n  a:\n    env:\n      T: ${{ secrets.K }}\n"
        rec = recommend(snap({"x.yml": text}, ["K"]))
        self.assertIn("using a tag that already exists", rec["residual_risk"])
        self.assertNotIn("outside *", rec["residual_risk"])

    def test_effects_only_list_improvements(self):
        ruleset = {"id": 1, "name": "tags", "target": "tag", "enforcement": "active", "source_type": "Repository",
                   "endpoint": "GET /repos/acme/widget/rulesets/1", "include": ["~ALL"], "exclude": [],
                   "rules": ["creation"], "bypass_actors": None}
        rec = recommend(snap({"ci.yml": CI}, [], rulesets=[ruleset], tags=True))
        for change in rec["config_changes"]:
            for effect in change["effects"]:
                self.assertNotEqual((effect["before"], effect["after"]), ("unknown", "yes"))

    def test_replace_assets_cites_the_known_fact_first(self):
        cap = next(c for c in analyze(snap(immutable=None, releases=(5, 5)))["capabilities"]["write"]
                   if c["id"] == "replace_release_assets")
        first_api = next(e for e in cap["evidence"] if e["kind"] == "api")
        self.assertIn("5 not locked", first_api["detail"])

    def test_hardened_review_only_personal_repo_still_needs_no_role(self):
        snapshot = snap({"rel.yml": TAG_RELEASE}, ["SHIP_KEY"])
        hardened = apply_hardening(snapshot, recommend(snapshot)["config_changes"])
        self.assertEqual(recommend(hardened, "review-only")["decision"], "no_role_needed")

    def test_bad_yaml_shapes_do_not_crash(self):
        for text in ("", "- a\n- b\n", "on: {push: }\njobs: 3\n", "? [a, b]\n: c\n", "a: *missing\n",
                     "---\nfoo: 1\n---\nbar: 2\n", "[" * 2000):
            self.assertIn("parse_error", parse_workflow("x.yml", text))


class RecordedDemoResultTests(unittest.TestCase):
    """The go/no-go criterion on the two recorded demo fixtures (tests/fixtures), read through the command.
    It used to read saved outputs from results/, which stay out of the public copy."""

    @staticmethod
    def snapshot(repo):
        return check_json(repo)["snapshot"]

    def test_same_request_gets_different_recommendation(self):
        auto, manual = recommend(self.snapshot(AUTO)), recommend(self.snapshot(MANUAL))
        self.assertEqual((auto["decision"], manual["decision"]), ("harden_first", "grant_now"))
        self.assertEqual(manual["recommended_now"], "write")
        self.assertNotEqual(auto["recommended_now"], manual["recommended_now"])

    def test_recorded_lists_were_actually_read(self):
        self.assertEqual(self.snapshot(AUTO)["repo_secrets"], ["DEMO_PUBLISH_TOKEN"])
        self.assertEqual(self.snapshot(MANUAL)["repo_secrets"], [])

    def test_snapshot_without_list_behaves_like_third_party(self):
        auto, manual = self.snapshot(AUTO), self.snapshot(MANUAL)
        auto["repo_secrets"] = manual["repo_secrets"] = None
        self.assertEqual(recommend(auto)["decision"], "harden_first")
        self.assertEqual(recommend(manual)["decision"], "confirm_first")


class DocumentsTests(unittest.TestCase):
    def test_banned_expression_is_absent_from_docs_and_output(self):
        banned = "de " + "verdade"
        # CLAUDE.md (the rule itself lives there) exists only in the private repository: it is checked when
        # present, and the public tree is covered by README.md and docs/.
        private = [ROOT / "CLAUDE.md"] if (ROOT / "CLAUDE.md").exists() else []
        for path in [ROOT / "README.md", *private, *(ROOT / "docs").glob("*.md")]:
            # The only allowed mention is the rule itself, in CLAUDE.md.
            lines = [line for line in path.read_text(encoding="utf-8").lower().splitlines()
                     if not (path.name == "CLAUDE.md" and "nunca usar a expressão" in line)]
            self.assertNotIn(banned, "\n".join(lines), path.name)
        self.assertNotIn(banned, check_text(ORG).lower())


if __name__ == "__main__":
    unittest.main()
