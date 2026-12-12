"""`apply` and `undo` against a fake GitHub (no network): plan, confirmation, refusals, partial failure, undo.

The fake stands in for `subprocess.run`, so the real `gh api` commands (reads and writes) are built and
checked. It starts from the recorded demo-autorelease answers, relabelled as the sandbox repository.
"""
import contextlib
import copy
import io
import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ajar import apply as ap
from ajar import reader
from ajar.core import check_snapshot
from ajar import cli
from ajar.state import UndoFile, state_dir
from ajar.write_api import WRITE_ONLY_TO_ENV, WriteRefused, check_write, gh_send
from tests import SANDBOX
from tests.test_cli import AUTO, GOOD_LIMIT, load

ROOT = Path(__file__).resolve().parent.parent
ME = 4242
OTHER = 777


def _relabel(value, old, new):
    return json.loads(json.dumps(value).replace(old, new))


class FakeGitHub:
    """A stateful GitHub behind `gh api`: rulesets, environments and immutable releases change on write."""

    def __init__(self, repo=SANDBOX, admin=True, fail=None, immutable=False, interrupt_at=None):
        self.repo = repo
        self.static = _relabel(load(AUTO), AUTO, repo)
        meta_key = f"repos/{repo}"
        self.static[meta_key]["body"]["permissions"] = {"admin": admin, "maintain": True, "push": True,
                                                        "triage": True, "pull": True}
        self.rulesets, self.envs, self.env_secrets, self.policies = {}, {}, {}, {}
        self.immutable = immutable
        self.writes, self.reads = [], []
        self.fail = fail or (lambda method, path, count: False)
        self.interrupt_at = interrupt_at
        self.next_id = 100

    # --- helpers that tests use to set up a starting state
    def add_ruleset(self, body, source_type="Repository"):
        self.next_id += 1
        self.rulesets[self.next_id] = {**copy.deepcopy(body), "id": self.next_id, "source_type": source_type,
                                       "source": self.repo}
        return self.next_id

    def add_env(self, name, reviewers=(), prevent=False, wait=0, policy=None, rules=()):
        self.envs[name] = self._env_raw(name, {"reviewers": [{"type": "User", "id": r} for r in reviewers],
                                               "prevent_self_review": prevent, "wait_timer": wait,
                                               "deployment_branch_policy": policy, "can_admins_bypass": True})
        for rule_name, rule_type in rules:
            self._add_policy(name, {"name": rule_name, "type": rule_type})

    def _add_policy(self, env, body):
        self.next_id += 1
        self.policies.setdefault(env, {})[self.next_id] = {"id": self.next_id, "name": body["name"],
                                                           "type": body.get("type", "branch")}
        return self.policies[env][self.next_id]

    def env_rules(self, name):
        return sorted((p["name"], p["type"]) for p in self.policies.get(name, {}).values())

    @staticmethod
    def _env_raw(name, body):
        rules = []
        if body.get("wait_timer"):
            rules.append({"type": "wait_timer", "wait_timer": body["wait_timer"]})
        if body.get("reviewers"):
            rules.append({"type": "required_reviewers", "prevent_self_review": bool(body.get("prevent_self_review")),
                          "reviewers": [{"type": r["type"], "reviewer": {"id": r["id"], "login": f"user{r['id']}"}}
                                        for r in body["reviewers"]]})
        return {"name": name, "protection_rules": rules, "deployment_branch_policy": body.get("deployment_branch_policy"),
                "can_admins_bypass": body.get("can_admins_bypass", True)}

    # --- the GitHub side
    def _active_branch_rules(self):
        rules = []
        for rid, r in self.rulesets.items():
            include = r["conditions"]["ref_name"]["include"]
            if r["target"] == "branch" and r["enforcement"] == "active" and \
                    ("~DEFAULT_BRANCH" in include or "refs/heads/main" in include or "~ALL" in include):
                rules += [{"type": rule["type"], "ruleset_id": rid, "parameters": rule.get("parameters")}
                          for rule in r["rules"]]
        return rules

    def read(self, path):
        base = f"repos/{self.repo}"
        plain = path.split("?")[0]
        if path == "rate_limit":
            return 200, GOOD_LIMIT
        if path == "user":
            return 200, {"id": ME, "login": "maintainer-login"}
        if plain == f"{base}/rulesets":
            return 200, [{k: r[k] for k in ("id", "name", "target", "enforcement", "source_type")}
                         for r in self.rulesets.values()]
        if plain.startswith(f"{base}/rulesets/"):
            rid = int(plain.rsplit("/", 1)[1])
            return (200, copy.deepcopy(self.rulesets[rid])) if rid in self.rulesets else (404, None)
        if plain == f"{base}/rules/branches/main":
            return 200, self._active_branch_rules()
        if plain == f"{base}/branches/main":  # like GitHub: protected=true also when only a ruleset covers it
            body = copy.deepcopy(self.static[path]["body"])
            body["protected"] = bool(self._active_branch_rules())
            return 200, body
        if plain == f"{base}/branches/main/protection":
            return 404, {"message": "Branch not protected"}
        if plain == f"{base}/actions/permissions/workflow":  # the setting the check reads when a rule needs approvals
            return 200, {"default_workflow_permissions": "read", "can_approve_pull_request_reviews": False}
        if plain == f"{base}/environments":
            return 200, {"total_count": len(self.envs), "environments": list(copy.deepcopy(self.envs).values())}
        if plain.startswith(f"{base}/environments/"):
            rest = plain[len(f"{base}/environments/"):]
            name, _, tail = rest.partition("/")
            if name not in self.envs:
                return 404, None
            if tail == "secrets":
                names = self.env_secrets.get(name, [])
                return 200, {"total_count": len(names), "secrets": [{"name": n} for n in names]}
            if tail == "deployment-branch-policies":
                listed = list(copy.deepcopy(self.policies.get(name, {})).values())
                return 200, {"total_count": len(listed), "branch_policies": listed}
            if tail.startswith("deployment-branch-policies/"):
                found = self.policies.get(name, {}).get(int(tail.rsplit("/", 1)[1]))
                return (200, copy.deepcopy(found)) if found else (404, None)
            return 200, copy.deepcopy(self.envs[name])
        if plain == f"{base}/immutable-releases":
            return 200, {"enabled": self.immutable, "enforced_by_owner": False}
        answer = self.static.get(path)
        if answer is None or "body" not in answer:
            return 404, None
        return 200, answer["body"]

    def write(self, method, path, body):
        base = f"repos/{self.repo}"
        plain = path.split("?")[0]
        if plain == f"{base}/rulesets" and method == "POST":
            rid = self.add_ruleset(body)
            return 201, copy.deepcopy(self.rulesets[rid])
        if plain.startswith(f"{base}/rulesets/"):
            rid = int(plain.rsplit("/", 1)[1])
            if rid not in self.rulesets:
                return 404, None
            if method == "DELETE":
                del self.rulesets[rid]
                return 204, None
            self.rulesets[rid] = {**copy.deepcopy(body), "id": rid, "source_type": "Repository", "source": self.repo}
            return 200, copy.deepcopy(self.rulesets[rid])
        if plain.startswith(f"{base}/environments/"):
            name, _, tail = plain[len(f"{base}/environments/"):].partition("/")
            if tail == "deployment-branch-policies" and method == "POST":
                policy = (self.envs.get(name) or {}).get("deployment_branch_policy") or {}
                if not policy.get("custom_branch_policies"):
                    return 422, None  # GitHub takes branch/tag rules only with custom_branch_policies on
                return 200, copy.deepcopy(self._add_policy(name, body))
            if tail.startswith("deployment-branch-policies/") and method == "DELETE":
                found = self.policies.get(name, {}).pop(int(tail.rsplit("/", 1)[1]), None)
                return (204, None) if found else (404, None)
            if tail:
                return 404, None
            if method == "DELETE":
                self.envs.pop(name, None)
                self.policies.pop(name, None)
                return 204, None
            policy = body.get("deployment_branch_policy")
            if policy is not None and policy.get("protected_branches") == policy.get("custom_branch_policies"):
                return 422, None  # exactly one of the two must be true
            if not (policy or {}).get("custom_branch_policies"):
                self.policies.pop(name, None)
            self.envs[name] = self._env_raw(name, body)
            return 200, copy.deepcopy(self.envs[name])
        if plain == f"{base}/immutable-releases":
            self.immutable = method == "PUT"
            return 204, None
        return 404, None

    def __call__(self, command, **kwargs):
        assert command[:3] == ["gh", "api", "-X"], command
        method, path = command[3], command[4]
        if method == "GET":
            self.reads.append(path)
            status, body = self.read(path)
            if status != 200:
                message = body.get("message") if isinstance(body, dict) else "Not Found"
                return subprocess.CompletedProcess(command, 1, "", f"gh: {message} (HTTP {status})")
            if "--slurp" in command:
                body = [body]
            return subprocess.CompletedProcess(command, 0, json.dumps(body), "")
        body = json.loads(kwargs["input"]) if "--input" in command else None
        self.writes.append((method, path, body))
        if self.interrupt_at is not None and len(self.writes) == self.interrupt_at:
            raise KeyboardInterrupt
        if self.fail(method, path, len(self.writes)):
            return subprocess.CompletedProcess(command, 1, "", "gh: Validation Failed (HTTP 422)")
        status, data = self.write(method, path, body)
        if status >= 400:
            return subprocess.CompletedProcess(command, 1, "", f"gh: Not Found (HTTP {status})")
        return subprocess.CompletedProcess(command, 0, json.dumps(data) if data is not None else "", "")


def run(args, fake, answers=()):
    """(exit code, stdout, stderr, prompts shown) of an in-process run against `fake`."""
    out, err = io.StringIO(), io.StringIO()
    prompts, queue = [], list(answers)

    def typed(prompt=""):
        prompts.append(prompt)
        if not queue:
            raise EOFError
        return queue.pop(0)

    with mock.patch("subprocess.run", fake), mock.patch("builtins.input", typed), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(args)
    return code, out.getvalue(), err.getvalue(), prompts


def undo_files():
    folder = state_dir() / "undo"
    return sorted(folder.glob("*.json")) if folder.exists() else []


def newest_undo():
    files = undo_files()
    return files[-1] if files else None


CONFIRM = f"apply {SANDBOX}"


class Isolated(unittest.TestCase):
    """Each test gets its own state folder, so "the newest undo file" is always this test's."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="ajar-test-state-")
        self.addCleanup(folder.cleanup)
        patcher = mock.patch.dict(os.environ, {"AJAR_STATE_DIR": folder.name})
        patcher.start()
        self.addCleanup(patcher.stop)


class PlanTests(Isolated):
    def test_plan_lists_every_change_and_writes_nothing(self):
        fake = FakeGitHub()
        before = len(undo_files())
        code, out, err, prompts = run(["apply", SANDBOX, "--plan"], fake)
        self.assertEqual((code, fake.writes, prompts), (0, [], []))
        self.assertEqual(len(undo_files()), before)
        self.assertIn("Nothing was changed (--plan).", out)
        for text in ('ruleset "ajar: protect default branch"', 'ruleset "ajar: protect release tags"',
                     'environment "release"', "immutable releases"):
            self.assertIn(text, out)
        self.assertEqual(out.count("   Why: "), 4)
        self.assertEqual(out.count("   API: "), 6)
        self.assertIn(f"API: POST /repos/{SANDBOX}/environments/release/deployment-branch-policies (branch main)", out)
        self.assertIn(f"API: POST /repos/{SANDBOX}/environments/release/deployment-branch-policies (tag v*)", out)
        self.assertIn("deployable only from the protected refs (branch main and tags v*)", out)
        self.assertEqual(out.count("   Reversible: "), 4)
        self.assertIn(f"API: POST /repos/{SANDBOX}/rulesets", out)
        self.assertIn(f"API: PUT /repos/{SANDBOX}/environments/release", out)
        self.assertIn(f"API: PUT /repos/{SANDBOX}/immutable-releases", out)
        self.assertIn("Asked separately", out)
        self.assertIn("partly: ajar undo turns it off", out)
        self.assertIn("After applying:", out)
        self.assertIn("Recreate DEMO_PUBLISH_TOKEN as a secret of environment", out)
        self.assertIn("is written to a local file after applying", out)
        self.assertIn("push to the default branch (yes -> no)", out)
        self.assertNotIn("maintainer-login", out + err)

    def test_plan_uses_the_checks_own_recommendation(self):
        fake = FakeGitHub()
        with mock.patch("subprocess.run", fake):
            plan = ap.prepare(SANDBOX)
        self.assertTrue(plan["ok"])
        self.assertEqual([s["id"] for s in plan["steps"]],
                         ["default_branch_ruleset", "tag_ruleset", "move_secrets_to_environment"])
        self.assertEqual(plan["immutable"]["id"], "immutable_releases")
        self.assertEqual(plan["before"]["recommendation"]["decision"], "harden_first")
        tag = plan["steps"][1]["body"]
        self.assertEqual(tag["conditions"]["ref_name"]["include"], ["refs/tags/v*"])
        self.assertEqual({r["type"] for r in tag["rules"]}, {"creation", "update", "deletion"})
        for step in plan["steps"][:2]:
            ids = {a["actor_id"] for a in step["body"]["bypass_actors"]}
            self.assertEqual(ids, {5})  # admin only: no bypass for write (4) or maintain (2)
        env = plan["steps"][2]["body"]
        self.assertEqual((env["reviewers"], env["prevent_self_review"]), ([{"type": "User", "id": ME}], True))
        self.assertEqual(env["deployment_branch_policy"], {"protected_branches": False, "custom_branch_policies": True})
        self.assertEqual(plan["steps"][2]["policies"], [{"name": "main", "type": "branch"}, {"name": "v*", "type": "tag"}])
        self.assertEqual(plan["manual"]["secrets"], ["DEMO_PUBLISH_TOKEN"])

    def test_suggested_patch_points_the_job_at_the_environment(self):
        fake = FakeGitHub()
        with mock.patch("subprocess.run", fake):
            plan = ap.prepare(SANDBOX)
        patch = plan["manual"]["patch"]["text"]
        self.assertIn("--- a/.github/workflows/release.yml", patch)
        self.assertIn("+    environment: release\n", patch)
        self.assertEqual([l for l in patch.splitlines() if l.startswith("+") and not l.startswith("+++")],
                         ["+    environment: release"])
        self.assertEqual(plan["manual"]["patch"]["left_to_maintainer"], [])

    def test_inline_job_is_left_to_the_maintainer(self):
        text = "jobs:\n  publish: {runs-on: x}\n"
        self.assertIsNone(ap._insert_environment(text, 2))
        text = "jobs:\n  publish:\n    runs-on: x\n    steps: []\n"
        self.assertEqual(ap._insert_environment(text, 2),
                         "jobs:\n  publish:\n    environment: release\n    runs-on: x\n    steps: []\n")


class ConfirmationTests(Isolated):
    def test_wrong_or_missing_confirmation_cancels_with_no_write(self):
        for answers in ([], ["yes"], [CONFIRM + " "], [CONFIRM.upper()], ["apply"], [f"apply {AUTO}"]):
            fake = FakeGitHub()
            before = len(undo_files())
            code, out, err, prompts = run(["apply", SANDBOX], fake, answers)
            self.assertEqual(code, ap.EXIT_CANCELLED, answers)
            self.assertEqual(fake.writes, [], answers)
            self.assertIn("Cancelled. Nothing was changed.", out)
            self.assertEqual(len(prompts), 1, "immutable must not be asked after a cancel")
            self.assertEqual(len(undo_files()), before)

    def test_there_is_no_flag_to_skip_the_confirmation(self):
        for flag in ("--yes", "-y", "--force", "--no-confirm"):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                cli.main(["apply", SANDBOX, flag])

    def test_immutable_needs_its_own_confirmation(self):
        fake = FakeGitHub()
        code, out, _, prompts = run(["apply", SANDBOX], fake, [CONFIRM, CONFIRM])
        self.assertEqual(code, 0)
        self.assertFalse(fake.immutable, "the general confirmation must not turn on immutable releases")
        self.assertEqual(len(prompts), 2)
        self.assertIn('Type "immutable"', prompts[1])
        self.assertIn("cannot be fully undone", out)
        self.assertIn("Immutable releases left off; the rest stays applied.", out)
        self.assertEqual(len(fake.rulesets), 2)
        self.assertIn("release", fake.envs)
        record = json.loads(newest_undo().read_text())
        self.assertEqual([a["type"] for a in record["actions"]],
                         ["ruleset", "ruleset", "environment", "deployment_policy", "deployment_policy"])
        self.assertEqual(fake.env_rules("release"), [("main", "branch"), ("v*", "tag")])
        self.assertEqual(fake.envs["release"]["deployment_branch_policy"],
                         {"protected_branches": False, "custom_branch_policies": True})
        self.assertEqual([(a["name"], a["policy_type"], a["environment_change"]) for a in record["actions"][3:]],
                         [("main", "branch", "created"), ("v*", "tag", "created")])
        self.assertTrue(all(isinstance(a["policy_id"], int) for a in record["actions"][3:]))

    def test_typed_immutable_turns_it_on_and_is_recorded(self):
        fake = FakeGitHub()
        code, out, _, _ = run(["apply", SANDBOX], fake, [CONFIRM, "immutable"])
        self.assertEqual(code, 0)
        self.assertTrue(fake.immutable)
        self.assertEqual(fake.writes[-1][:2], ("PUT", f"repos/{SANDBOX}/immutable-releases"))
        record = json.loads(newest_undo().read_text())
        self.assertEqual(record["actions"][-1], {"type": "immutable_releases", "item": "immutable_releases",
                                                 "change": "enabled", "previous": {"enabled": False}, "undone": False})
        self.assertTrue(record["complete"])


class RefusalTests(Isolated):
    def test_not_admin_is_refused_before_reading_or_writing(self):
        fake = FakeGitHub(admin=False)
        code, out, err, prompts = run(["apply", SANDBOX], fake, [CONFIRM])
        self.assertEqual((code, fake.writes, prompts), (ap.EXIT_NOT_ADMIN, [], []))
        self.assertIn("not an admin", err)
        self.assertIn("nothing was changed", err)
        self.assertNotIn(f"repos/{SANDBOX}/rulesets?includes_parents=true&per_page=100", fake.reads)
        code, _, err, _ = run(["apply", SANDBOX, "--plan"], FakeGitHub(admin=False))
        self.assertEqual(code, ap.EXIT_NOT_ADMIN)

    def test_guard_refuses_any_repository_but_the_sandbox(self):
        self.assertEqual(os.environ.get(WRITE_ONLY_TO_ENV), SANDBOX)
        fake = FakeGitHub(repo=AUTO)
        code, out, err, _ = run(["apply", AUTO], fake, [f"apply {AUTO}", "immutable"])
        self.assertEqual(code, ap.EXIT_WRITE_FAILED)
        self.assertEqual(fake.writes, [], "a refused write must never reach gh")
        self.assertIn("allows writes only to ajar-dev/demo-sandbox", out)
        with mock.patch("subprocess.run", fake), self.assertRaises(WriteRefused):
            ap.sender(AUTO)("POST", f"repos/{AUTO}/rulesets", {})
        self.assertEqual(fake.writes, [])

    def test_guard_refuses_paths_outside_the_repository_and_secrets(self):
        for method, path in (("POST", "orgs/ajar-dev/rulesets"), ("PUT", f"repos/{AUTO}/environments/release"),
                             ("PUT", f"repos/{SANDBOX}/actions/secrets/DEMO_PUBLISH_TOKEN"),
                             ("PUT", f"repos/{SANDBOX}/contents/.github/workflows/release.yml"),
                             ("DELETE", f"repos/{SANDBOX}"), ("PUT", f"repos/{SANDBOX}/../demo-autorelease/rulesets"),
                             ("GET", f"repos/{SANDBOX}/rulesets"), ("POST", f"repos/{SANDBOX}/collaborators/x")):
            with self.assertRaises(WriteRefused, msg=path):
                check_write(SANDBOX, method, path)
        check_write(SANDBOX, "POST", f"repos/{SANDBOX}/rulesets")
        with mock.patch.dict(os.environ, {WRITE_ONLY_TO_ENV: "someone/else"}), self.assertRaises(WriteRefused):
            check_write(SANDBOX, "POST", f"repos/{SANDBOX}/rulesets")

    def test_guard_checks_the_prefix_itself_not_only_the_first_segment(self):
        """Paths whose segment after `repos/<this repo>/`'s length reads "rulesets": only the prefix and `..`
        checks stop them (another repository with a name as long as the sandbox's, and a climb out of it)."""
        owner, name = SANDBOX.split("/")
        prefix = f"repos/{SANDBOX}/"
        for path in (f"repos/{owner}/{'x' * len(name)}/rulesets", f"repos/{'y' * len(owner)}/{name}/environments/release",
                     f"repos/{SANDBOX}/rulesets/../../demo-autorelease/rulesets",
                     f"repos/{SANDBOX}/environments/../../../{AUTO}/environments/release"):
            # The segment check alone would let each of these through.
            self.assertIn(path[len(prefix):].split("/")[0], ("rulesets", "environments"), path)
            with self.assertRaises(WriteRefused, msg=path):
                check_write(SANDBOX, "PUT", path)

    def test_gh_send_builds_the_write_command(self):
        seen = []

        def fake_run(command, **kwargs):
            seen.append((command, kwargs.get("input")))
            return subprocess.CompletedProcess(command, 0, '{"id": 5}', "")
        with mock.patch("subprocess.run", fake_run):
            result = gh_send("POST", f"repos/{SANDBOX}/rulesets", {"name": "x"})
            gh_send("DELETE", f"repos/{SANDBOX}/rulesets/5")
        self.assertEqual((result.ok, result.data), (True, {"id": 5}))
        self.assertEqual(seen[0], (["gh", "api", "-X", "POST", f"repos/{SANDBOX}/rulesets", "--input", "-"], '{"name": "x"}'))
        self.assertEqual(seen[1], (["gh", "api", "-X", "DELETE", f"repos/{SANDBOX}/rulesets/5"], None))


class ExistingItemTests(Isolated):
    def test_equal_ajar_ruleset_and_reviewer_are_skipped(self):
        fake = FakeGitHub()
        with mock.patch("subprocess.run", fake):
            plan = ap.prepare(SANDBOX)
        fake.add_ruleset(plan["steps"][1]["body"])  # the tag ruleset already there, as Ajar would make it
        fake.rulesets[fake.next_id]["enforcement"] = "evaluate"  # but not enforced: must be reset, not duplicated
        fake.add_env("release", reviewers=(ME,), prevent=True, policy=dict(ap.CUSTOM_POLICY),
                     rules=[("main", "branch"), ("v*", "tag")])
        with mock.patch("subprocess.run", fake):
            plan = ap.prepare(SANDBOX)
        ids = {s["id"]: s for s in plan["steps"]}
        self.assertEqual(ids["tag_ruleset"]["action"], "update")
        self.assertEqual(ids["tag_ruleset"]["previous"]["enforcement"], "evaluate")
        self.assertNotIn("move_secrets_to_environment", ids)
        self.assertTrue(any("already has you as required reviewer" in s["text"] for s in plan["skipped"]))
        self.assertIsNotNone(plan["manual"], "the manual steps still show: the job does not use it yet")

    def test_ajar_ruleset_with_the_same_settings_is_not_rewritten(self):
        """The branch rules could not be read, so the check still asks for the default branch ruleset; the
        ruleset itself reads back exactly as Ajar would make it, so apply skips it instead of a PUT."""
        fake = FakeGitHub()
        rid = fake.add_ruleset(ap.default_branch_body())
        real = fake.read
        fake.read = lambda path: (403, None) if path.split("?")[0] == f"repos/{SANDBOX}/rules/branches/main" else real(path)
        with mock.patch("subprocess.run", fake):
            plan = ap.prepare(SANDBOX)
        self.assertIn(f"repos/{SANDBOX}/rulesets/{rid}", fake.reads, "the existing ruleset was read back")
        self.assertNotIn("default_branch_ruleset", [s["id"] for s in plan["steps"]])
        self.assertIn(f'ruleset "{ap.NAME_DEFAULT_BRANCH}" already exists with these settings (skipped)',
                      [s["text"] for s in plan["skipped"]])
        code, _, _, _ = run(["apply", SANDBOX], fake, [CONFIRM])
        self.assertEqual(code, 0)
        self.assertFalse(any(p == f"repos/{SANDBOX}/rulesets/{rid}" or (b or {}).get("name") == ap.NAME_DEFAULT_BRANCH
                             for _, p, b in fake.writes), "the equal ruleset is neither rewritten nor duplicated")
        self.assertEqual(sorted(r["name"] for r in fake.rulesets.values()), [ap.NAME_DEFAULT_BRANCH, ap.NAME_TAGS])

    def test_protections_already_in_place_are_skipped(self):
        fake = FakeGitHub(immutable=True)
        fake.add_ruleset(ap.default_branch_body())
        fake.add_ruleset(ap.tag_body(["v*"]))
        code, out, _, prompts = run(["apply", SANDBOX, "--plan"], fake)
        self.assertEqual((code, fake.writes), (0, []))
        self.assertNotIn(f"POST /repos/{SANDBOX}/rulesets", out)
        self.assertNotIn("immutable-releases", out)
        self.assertIn("Skipped:", out)
        self.assertIn("default branch ruleset: the check finds the default branch already needs an approved pull request", out)
        self.assertIn("version tags already restricted", out)
        self.assertIn("immutable releases: already on", out)

    def test_existing_environment_keeps_its_rules_and_reviewers(self):
        fake = FakeGitHub()
        fake.add_env("release", reviewers=(OTHER,), prevent=False, wait=5)
        with mock.patch("subprocess.run", fake):
            plan = ap.prepare(SANDBOX)
        step = next(s for s in plan["steps"] if s["id"] == "move_secrets_to_environment")
        self.assertEqual(step["action"], "update")
        self.assertEqual(step["body"]["reviewers"], [{"type": "User", "id": OTHER}, {"type": "User", "id": ME}])
        self.assertEqual((step["body"]["wait_timer"], step["body"]["prevent_self_review"]), (5, True))
        self.assertEqual(step["previous"]["reviewers"], [{"type": "User", "id": OTHER}])
        self.assertFalse(step["previous"]["prevent_self_review"])

    def test_admin_reads_denied_are_warned_about(self):
        fake = FakeGitHub()
        real = fake.read
        fake.read = lambda path: (403, None) if path.split("?")[0] == f"repos/{SANDBOX}/immutable-releases" else real(path)
        fake_403 = FakeGitHub.__call__

        def call(command, **kwargs):
            result = fake_403(fake, command, **kwargs)
            if command[3] == "GET" and command[4] == f"repos/{SANDBOX}/immutable-releases":
                return subprocess.CompletedProcess(command, 1, "", "gh: Must have admin rights to Repository. (HTTP 403)")
            return result
        code, out, _, _ = run(["apply", SANDBOX, "--plan"], call)
        self.assertEqual(code, 0)
        self.assertIn("Warning: 1 read(s) came back HTTP 403 although this account is an admin", out)
        self.assertIn("immutable releases: its current state could not be read", out)
        self.assertNotIn("immutable-releases", out.split("Skipped:")[0])

    def test_unread_rulesets_are_not_written(self):
        fake = FakeGitHub()
        real = fake.read
        fake.read = lambda path: (403, None) if path.split("?")[0] == f"repos/{SANDBOX}/rulesets" else real(path)
        with mock.patch("subprocess.run", fake):
            plan = ap.prepare(SANDBOX)
        self.assertNotIn("default_branch_ruleset", [s["id"] for s in plan["steps"]])
        self.assertTrue(any("does not write what it could not read" in s["text"] for s in plan["skipped"]))


class FailureTests(Isolated):
    def test_failure_midway_stops_and_keeps_a_partial_undo(self):
        fake = FakeGitHub(fail=lambda method, path, count: count == 2)
        code, out, _, prompts = run(["apply", SANDBOX], fake, [CONFIRM, "immutable"])
        self.assertEqual(code, ap.EXIT_WRITE_FAILED)
        self.assertEqual(len(fake.writes), 2, "nothing after the failed call is sent")
        self.assertEqual(len(prompts), 1, "immutable is not asked after a failure")
        self.assertNotIn("release", fake.envs)
        self.assertFalse(fake.immutable)
        self.assertIn("STOPPED:", out)
        self.assertIn("HTTP 422", out)
        self.assertIn("To revert what was done:", out)
        path = newest_undo()
        record = json.loads(path.read_text())
        self.assertEqual([a["name"] for a in record["actions"]], [ap.NAME_DEFAULT_BRANCH])
        self.assertEqual(record["failed"]["item"], "tag_ruleset")
        self.assertFalse(record["complete"])
        code, out, _, _ = run(["undo", str(path)], fake, [f"undo {SANDBOX}"])
        self.assertEqual(code, 0)
        self.assertEqual(fake.rulesets, {})

    def test_undo_file_is_written_before_the_next_call(self):
        fake = FakeGitHub(interrupt_at=3)  # stopped hard while the environment is being sent
        code, _, _, _ = run(["apply", SANDBOX], fake, [CONFIRM])
        self.assertEqual(code, 130)
        record = json.loads(newest_undo().read_text())
        self.assertEqual([a["name"] for a in record["actions"]], [ap.NAME_DEFAULT_BRANCH, ap.NAME_TAGS])
        self.assertTrue(all(isinstance(a["ruleset_id"], int) for a in record["actions"]))

    def test_undo_file_is_private_and_outside_the_repository(self):
        run(["apply", SANDBOX], FakeGitHub(), [CONFIRM])
        path = newest_undo()
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertNotIn(str(ROOT), str(path.resolve()))
        self.assertIn("ajar-dev-demo-sandbox-", path.name)


class UndoTests(Isolated):
    def test_full_cycle_before_after_and_back(self):
        fake = FakeGitHub()
        with mock.patch("subprocess.run", fake):
            initial = ap.prepare(SANDBOX)["before"]
        code, out, _, _ = run(["apply", SANDBOX], fake, [CONFIRM, "immutable"])
        self.assertEqual(code, 0)
        self.assertIn("Before -> after (the check ran again):", out)
        self.assertIn("- write: push directly to the default branch (main): yes -> no", out)
        self.assertIn("- write: fire release automation with a credential (tag or release): yes -> no", out)
        self.assertIn("- write: create version tags (examples tested: v1.0.0): yes -> no", out)
        self.assertIn("Still open: write can read secrets", out)
        self.assertIn("DEMO_PUBLISH_TOKEN is still a repository secret", out)
        self.assertIn("Recreate DEMO_PUBLISH_TOKEN as a secret of environment \"release\"", out)
        self.assertIn("Ajar never applies it", out)
        self.assertIn("To undo: ", out)
        patches = sorted((state_dir() / "patches").glob("*.patch"))
        self.assertIn("+    environment: release", patches[-1].read_text())
        self.assertNotIn("maintainer-login", out)
        path = newest_undo()
        code, out, _, prompts = run(["undo", str(path)], fake, ["no"])
        self.assertEqual((code, len(fake.rulesets)), (ap.EXIT_CANCELLED, 2), "a wrong undo confirmation changes nothing")
        writes = len(fake.writes)
        code, out, _, _ = run(["undo", str(path)], fake, [f"undo {SANDBOX}"])
        self.assertEqual(code, 0)
        self.assertIn("Releases published while it was on stay immutable", out)
        self.assertEqual((fake.rulesets, fake.envs, fake.immutable, fake.policies), ({}, {}, False, {}))
        self.assertEqual([w[0] for w in fake.writes[writes:]], ["DELETE"] * 4)
        with mock.patch("subprocess.run", fake):
            again = ap.prepare(SANDBOX)["before"]
        self.assertEqual(again["roles"], initial["roles"])
        self.assertTrue(json.loads(path.read_text())["undone_at"])
        code, out, _, _ = run(["undo", str(path)], fake, [])
        self.assertEqual((code, len(fake.writes)), (0, writes + 4))
        self.assertIn("already undone", out)

    def test_undo_reverts_only_what_ajar_did(self):
        fake = FakeGitHub()
        theirs = fake.add_ruleset({"name": "team: main", "target": "branch", "enforcement": "disabled",
                                   "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
                                   "rules": [{"type": "deletion"}], "bypass_actors": []})
        run(["apply", SANDBOX], fake, [CONFIRM])
        fake.env_secrets["release"] = ["DEMO_PUBLISH_TOKEN"]  # the maintainer did manual step 1
        tag_id = next(i for i, r in fake.rulesets.items() if r["name"] == ap.NAME_TAGS)
        fake.rulesets[tag_id]["name"] = "renamed by the maintainer"
        code, out, _, _ = run(["undo", str(newest_undo())], fake, [f"undo {SANDBOX}"])
        self.assertEqual(code, 0)
        self.assertEqual(set(fake.rulesets), {theirs, tag_id})
        self.assertIn("release", fake.envs, "an environment holding secrets Ajar did not create is never deleted")
        self.assertIn("holds secrets now", out)
        self.assertIn("Ajar leaves it alone", out)
        deleted = [w[1] for w in fake.writes if w[0] == "DELETE"]
        self.assertEqual(deleted, [f"repos/{SANDBOX}/rulesets/{theirs + 1}"])

    def test_undo_sends_only_ids_and_names_that_are_in_the_undo_file(self):
        fake = FakeGitHub()
        fake.add_env("release", reviewers=(OTHER,), policy=dict(ap.CUSTOM_POLICY),
                     rules=[("main", "branch"), ("release/*", "branch")])
        run(["apply", SANDBOX], fake, [CONFIRM])
        record = json.loads(newest_undo().read_text())
        base = f"repos/{SANDBOX}"
        mine = {f"{base}/rulesets/{a['ruleset_id']}" for a in record["actions"] if a["type"] == "ruleset"}
        mine |= {f"{base}/environments/release/deployment-branch-policies/{a['policy_id']}"
                 for a in record["actions"] if a["type"] == "deployment_policy"}
        mine |= {f"{base}/immutable-releases" for a in record["actions"] if a["type"] == "immutable_releases"}
        # Things that are not in the file: the same name with another id, another Ajar-looking name, a rule with
        # the same name and type as a recorded one, and another environment with a rule.
        first = next(a for a in record["actions"] if a["type"] == "ruleset")
        same_name = fake.add_ruleset(fake.rulesets[first["ruleset_id"]])
        other_name = fake.add_ruleset({**fake.rulesets[first["ruleset_id"]], "name": "ajar: not in the file"})
        same_rule = fake._add_policy("release", {"name": "v*", "type": "tag"})["id"]
        fake.add_env("staging", policy=dict(ap.CUSTOM_POLICY), rules=[("main", "branch")])
        writes = len(fake.writes)
        code, _, _, _ = run(["undo", str(newest_undo())], fake, [f"undo {SANDBOX}"])
        self.assertEqual(code, 0)
        sent = fake.writes[writes:]
        deletes = {path for method, path, _ in sent if method == "DELETE"}
        self.assertEqual(deletes, mine, "undo sends a DELETE for exactly what the undo file records, nothing else")
        for method, path, _ in sent:
            self.assertTrue(path in mine or path == f"{base}/environments/release", (method, path))
        for rid in (same_name, other_name):
            self.assertIn(rid, fake.rulesets)
        self.assertIn(same_rule, fake.policies["release"])
        self.assertIn("staging", fake.envs)
        self.assertEqual(fake.env_rules("staging"), [("main", "branch")])

    def test_undo_does_not_guess_between_two_rulesets_with_the_same_name(self):
        fake = FakeGitHub()
        run(["apply", SANDBOX], fake, [CONFIRM])
        path = newest_undo()
        record = json.loads(path.read_text())
        first = next(a for a in record["actions"] if a["type"] == "ruleset" and a["name"] == ap.NAME_DEFAULT_BRANCH)
        twin = fake.add_ruleset(fake.rulesets[first["ruleset_id"]])
        first["ruleset_id"] = None  # the create answer had no id: undo must look it up by name
        path.write_text(json.dumps(record))
        writes = len(fake.writes)
        code, out, _, _ = run(["undo", str(path)], fake, [f"undo {SANDBOX}"])
        self.assertIn("more than one ruleset has this name", out)
        self.assertIn(twin, fake.rulesets)
        self.assertEqual([p for m, p, _ in fake.writes[writes:] if m == "DELETE" and "/rulesets/" in p
                          and p.endswith(f"/{twin}")], [])
        self.assertEqual(sum(1 for r in fake.rulesets.values() if r["name"] == ap.NAME_DEFAULT_BRANCH), 2)

    def test_undo_puts_back_what_it_changed(self):
        fake = FakeGitHub()
        fake.add_env("release", reviewers=(OTHER,), prevent=False, wait=5)
        before_env = copy.deepcopy(fake.envs["release"])
        run(["apply", SANDBOX], fake, [CONFIRM])
        self.assertEqual(len(fake.envs["release"]["protection_rules"][1]["reviewers"]), 2)
        self.assertEqual(fake.env_rules("release"), [("main", "branch"), ("v*", "tag")])
        run(["undo", str(newest_undo())], fake, [f"undo {SANDBOX}"])
        self.assertEqual(fake.envs["release"], before_env)
        self.assertEqual(fake.env_rules("release"), [])

    def test_undo_file_must_be_ajars(self):
        record = {"format": ap.UNDO_FORMAT, "version": ap.UNDO_VERSION, "repo": SANDBOX, "actions": []}
        ap.validate_record(record)
        for bad in ({**record, "format": "x"}, {**record, "repo": "x"},
                    {**record, "actions": [{"type": "ruleset", "name": "team: main", "change": "created", "ruleset_id": 1}]},
                    {**record, "actions": [{"type": "environment", "name": "production", "change": "created"}]},
                    {**record, "actions": [{"type": "secret", "name": "X"}]}):
            with self.assertRaises(ap.BadUndoFile):
                ap.validate_record(bad)
        fake = FakeGitHub()
        bad = state_dir() / "bad.json"
        bad.write_text(json.dumps({**record, "actions": [{"type": "ruleset", "name": "team: main", "change": "created",
                                                          "ruleset_id": 1}]}))
        code, _, err, _ = run(["undo", str(bad)], fake, [f"undo {SANDBOX}"])
        self.assertEqual((code, fake.writes), (2, []))
        self.assertIn("would not have created", err)

    def test_undo_failure_stops_and_can_continue(self):
        fake = FakeGitHub()
        run(["apply", SANDBOX], fake, [CONFIRM])
        writes = len(fake.writes)
        fake.fail = lambda method, path, count: count == writes + 1
        path = newest_undo()
        code, out, _, _ = run(["undo", str(path)], fake, [f"undo {SANDBOX}"])
        self.assertEqual(code, ap.EXIT_WRITE_FAILED)
        self.assertEqual(len(fake.writes), writes + 1)
        self.assertIn("Run the same undo again", out)
        fake.fail = lambda method, path, count: False
        code, out, _, _ = run(["undo", str(path)], fake, [f"undo {SANDBOX}"])
        self.assertEqual((code, fake.rulesets, fake.envs), (0, {}, {}))


class BranchPolicyTests(Isolated):
    """The environment deploys only from the protected refs: the default branch and the version tags."""

    def plan_env(self, fake):
        with mock.patch("subprocess.run", fake):
            plan = ap.prepare(SANDBOX)
        return next((s for s in plan["steps"] if s["id"] == "move_secrets_to_environment"), None), plan

    def test_reviewer_already_there_still_gets_the_branch_rules(self):
        fake = FakeGitHub()
        fake.add_env("release", reviewers=(ME,), prevent=True)
        step, _ = self.plan_env(fake)
        self.assertEqual(step["action"], "update")
        self.assertEqual(step["body"]["deployment_branch_policy"], ap.CUSTOM_POLICY)
        self.assertEqual(step["policies"], [{"name": "main", "type": "branch"}, {"name": "v*", "type": "tag"}])
        self.assertIsNone(step["previous"]["deployment_branch_policy"])
        self.assertIn("deployments allowed only from branch main and tags v*", step["what"])

    def test_existing_custom_rules_are_kept_and_only_missing_ones_added(self):
        fake = FakeGitHub()
        fake.add_env("release", reviewers=(OTHER,), policy=dict(ap.CUSTOM_POLICY),
                     rules=[("main", "branch"), ("release/*", "branch")])
        before_env = copy.deepcopy(fake.envs["release"])
        step, _ = self.plan_env(fake)
        self.assertEqual(step["policies"], [{"name": "v*", "type": "tag"}])
        self.assertEqual(step["body"]["deployment_branch_policy"], ap.CUSTOM_POLICY)
        self.assertIn("adds tags v* to the branches and tags it may deploy from", step["what"])
        code, _, _, _ = run(["apply", SANDBOX], fake, [CONFIRM])
        self.assertEqual(code, 0)
        self.assertEqual(fake.env_rules("release"), [("main", "branch"), ("release/*", "branch"), ("v*", "tag")])
        writes = len(fake.writes)
        code, out, _, _ = run(["undo", str(newest_undo())], fake, [f"undo {SANDBOX}"])
        self.assertEqual(code, 0)
        self.assertEqual(fake.env_rules("release"), [("main", "branch"), ("release/*", "branch")])
        self.assertEqual(fake.envs["release"], before_env)
        undo_writes = [(m, p.rsplit("/", 2)[-2]) for m, p, _ in fake.writes[writes:]]
        self.assertIn(("DELETE", "deployment-branch-policies"), undo_writes)
        self.assertEqual(sum(1 for m, p, _ in fake.writes[writes:] if "deployment-branch-policies" in p), 1)

    def test_protected_branches_only_is_left_as_it_is(self):
        fake = FakeGitHub()
        fake.add_env("release", policy={"protected_branches": True, "custom_branch_policies": False})
        step, _ = self.plan_env(fake)
        self.assertEqual(step["policies"], [])
        self.assertEqual(step["body"]["deployment_branch_policy"],
                         {"protected_branches": True, "custom_branch_policies": False})
        self.assertIn("stay limited to protected branches", step["what"])

    def test_unreadable_custom_rules_are_not_written(self):
        fake = FakeGitHub()
        fake.add_env("release", reviewers=(ME,), prevent=True, policy=dict(ap.CUSTOM_POLICY), rules=[("main", "branch")])
        real = fake.read
        fake.read = lambda path: (403, None) if path.split("?")[0].endswith("/deployment-branch-policies") else real(path)
        step, plan = self.plan_env(fake)
        self.assertIsNone(step)
        self.assertTrue(any("those rules could not be read" in s["text"] for s in plan["skipped"]))

    def test_tag_patterns_come_from_the_workflows(self):
        fake = FakeGitHub()
        with mock.patch("subprocess.run", fake):
            snapshot = ap.prepare(SANDBOX)["before"]["snapshot"]
        snapshot = copy.deepcopy(snapshot)
        snapshot["repo"]["default_branch"] = "trunk"
        snapshot["workflows"][0]["triggers"].append({"event": "push", "tags": ["release-[0-9]+"], "line": 1})
        self.assertEqual(ap.deployment_policies(snapshot),
                         [{"name": "trunk", "type": "branch"}, {"name": "release-[0-9]*", "type": "tag"},
                          {"name": "v*", "type": "tag"}])

    def test_failed_rule_stops_and_undo_removes_the_environment(self):
        fake = FakeGitHub(fail=lambda method, path, count: path.endswith("deployment-branch-policies") and count == 5)
        code, out, _, prompts = run(["apply", SANDBOX], fake, [CONFIRM, "immutable"])
        self.assertEqual(code, ap.EXIT_WRITE_FAILED)
        self.assertEqual(len(fake.writes), 5)
        self.assertEqual(len(prompts), 1)
        self.assertIn("STOPPED: POST /repos/ajar-dev/demo-sandbox/environments/release/deployment-branch-policies", out)
        record = json.loads(newest_undo().read_text())
        self.assertEqual(record["failed"]["item"], "environment_branch_policy")
        self.assertEqual([a["type"] for a in record["actions"]], ["ruleset", "ruleset", "environment", "deployment_policy"])
        code, _, _, _ = run(["undo", str(newest_undo())], fake, [f"undo {SANDBOX}"])
        self.assertEqual((code, fake.rulesets, fake.envs, fake.policies), (0, {}, {}, {}))
        self.assertTrue(json.loads(newest_undo().read_text())["undone_at"])

    def test_failed_first_rule_sends_no_other_rule(self):
        """The branch rule (write 4) fails: the tag rule after it in the same environment is never sent."""
        fake = FakeGitHub(fail=lambda method, path, count: path.endswith("deployment-branch-policies") and count == 4)
        code, out, _, _ = run(["apply", SANDBOX], fake, [CONFIRM, "immutable"])
        self.assertEqual(code, ap.EXIT_WRITE_FAILED)
        self.assertEqual(len(fake.writes), 4, "nothing after the failed rule is sent")
        self.assertEqual(fake.writes[-1][2], {"name": "main", "type": "branch"})
        self.assertEqual(fake.env_rules("release"), [])
        record = json.loads(newest_undo().read_text())
        self.assertEqual(record["failed"]["item"], "environment_branch_policy")
        self.assertEqual([a["type"] for a in record["actions"]], ["ruleset", "ruleset", "environment"])

    def test_rules_stay_with_an_environment_that_stays(self):
        fake = FakeGitHub()
        run(["apply", SANDBOX], fake, [CONFIRM])
        fake.env_secrets["release"] = ["DEMO_PUBLISH_TOKEN"]
        code, out, _, _ = run(["undo", str(newest_undo())], fake, [f"undo {SANDBOX}"])
        self.assertEqual(code, 0)
        self.assertEqual(fake.env_rules("release"), [("main", "branch"), ("v*", "tag")],
                         "an environment left in place must not lose its branch rules (it could deploy from anywhere)")
        self.assertFalse(any("deployment-branch-policies" in p for m, p, _ in fake.writes if m == "DELETE"))
        record = json.loads(newest_undo().read_text())
        self.assertEqual([a["undone"] for a in record["actions"]], [True, True, False, False, False])

    def test_rule_changed_by_the_maintainer_is_left_alone(self):
        fake = FakeGitHub()
        fake.add_env("release", reviewers=(OTHER,))
        run(["apply", SANDBOX], fake, [CONFIRM])
        rid = next(i for i, p in fake.policies["release"].items() if p["name"] == "v*")
        fake.policies["release"][rid]["name"] = "v[0-9]*"
        code, out, _, _ = run(["undo", str(newest_undo())], fake, [f"undo {SANDBOX}"])
        self.assertEqual(code, 0)
        self.assertIn('tag rule "v*" of environment "release" was changed since; Ajar leaves it alone', out)
        self.assertFalse(any(p.endswith(f"/{rid}") for m, p, _ in fake.writes if m == "DELETE"))

    def test_undo_file_rule_must_be_ajars(self):
        record = {"format": ap.UNDO_FORMAT, "version": ap.UNDO_VERSION, "repo": SANDBOX, "actions": []}
        good = {"type": "deployment_policy", "environment": "release", "name": "v*", "policy_type": "tag",
                "environment_change": "updated", "policy_id": 3}
        ap.validate_record({**record, "actions": [good]})
        for bad in ({**good, "environment": "production"}, {**good, "policy_type": "x"},
                    {**good, "environment_change": "x"}, {**good, "name": None}):
            with self.assertRaises(ap.BadUndoFile):
                ap.validate_record({**record, "actions": [bad]})


class ClassicProtectionTests(Isolated):
    """A default branch protected only by a ruleset: GitHub's 404 "Branch not protected" is a known state."""

    def after_apply(self, fake):
        run(["apply", SANDBOX], fake, [CONFIRM])
        with mock.patch("subprocess.run", fake):
            return ap.check_repository(SANDBOX, get=ap.gh_get)

    def test_branch_not_protected_is_not_unread_and_changes_no_result(self):
        fake = FakeGitHub()
        result = self.after_apply(fake)
        branch = result["snapshot"]["default_branch"]
        self.assertTrue(branch["protected"])
        self.assertEqual(branch["protection"], reader.NO_CLASSIC_PROTECTION)
        self.assertEqual(result["snapshot"]["unread"], [])
        self.assertIn(f"repos/{SANDBOX}/branches/main/protection", fake.reads)
        # Same statuses as when the 404 was counted as not read (protection None).
        old = copy.deepcopy(result["snapshot"])
        old["default_branch"]["protection"] = None
        statuses = lambda snap: {role: {c["id"]: c["status"] for c in check_snapshot(snap)["roles"][role]["capabilities"]}
                                 for role in ("triage", "write", "maintain")}
        self.assertEqual(statuses(result["snapshot"]), statuses(old))
        self.assertEqual(statuses(result["snapshot"])["write"]["push_default_branch"], "no")

    def test_other_failures_stay_unread(self):
        for status, message in ((404, "Not Found"), (403, "Must have admin rights to Repository.")):
            fake = FakeGitHub()
            real = fake.read
            fake.read = lambda path, real=real, status=status, message=message: (
                (status, {"message": message}) if path == f"repos/{SANDBOX}/branches/main/protection" else real(path))
            result = self.after_apply(fake)
            self.assertIsNone(result["snapshot"]["default_branch"]["protection"], message)
            self.assertEqual([u["what"] for u in result["snapshot"]["unread"]], ["classic protection of branch main"])
            self.assertEqual(result["snapshot"]["unread"][0]["status"], status)

    def test_classic_protection_still_read_when_present(self):
        fake = FakeGitHub()
        real = fake.read
        fake.read = lambda path: ((200, {"required_pull_request_reviews": {"required_approving_review_count": 1}})
                                  if path == f"repos/{SANDBOX}/branches/main/protection" else real(path))
        protection = self.after_apply(fake)["snapshot"]["default_branch"]["protection"]
        self.assertEqual((protection["classic"], protection["required_approvals"], protection["requires_pull_request"]),
                         (True, 1, True))


if __name__ == "__main__":
    unittest.main()
