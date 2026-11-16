"""`apply`, `apply --plan` and `undo` when the name typed is not the canonical one, and the second layer that does
not depend on any redirect: a write is recorded as done only if GitHub's answer has the shape that write gets.

GitHub answers a renamed or moved repository with a redirect. Ajar does not write through one: the typed name is
compared (ignoring case) with the `full_name` GitHub reports, and a different name is refused before any write.
`RedirectingGitHub` models the old name: reads follow the redirect (so `full_name` is the canonical one); a write
sent to it would come back as the GET of that path (the assumption, not verified against GitHub: a client that
follows a 301 on a POST/PUT/DELETE resends it as a GET without the body). The tests require that no write is sent.
The write lock (AJAR_WRITE_ONLY_TO) is off in the refusal tests: it would refuse the old name on its own, and a
user's machine has no such lock.
"""
import json
import os
import unittest
from unittest import mock

from ajar import apply as ap
from ajar.core import EXIT_REPO
from ajar.write_api import WRITE_ONLY_TO_ENV
from tests import SANDBOX
from tests.test_apply import CONFIRM, FakeGitHub, Isolated, newest_undo, run, undo_files

TYPED = "old-owner/old-name"
MESSAGE = (f"{TYPED} is now called {SANDBOX}. GitHub redirects the old name, and Ajar does not write through a "
           f"redirect. Use the current name, {SANDBOX}. Nothing was changed.")


class RedirectingGitHub(FakeGitHub):
    """`TYPED` redirects to SANDBOX. A write sent to the typed name is answered as the GET of that path."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.static[f"repos/{TYPED}"] = self.static[f"repos/{SANDBOX}"]
        self.writes_as_get = []

    def __call__(self, command, **kwargs):
        method, path = command[3], command[4]
        if not path.startswith(f"repos/{TYPED}"):
            return super().__call__(command, **kwargs)
        canonical = path.replace(f"repos/{TYPED}", f"repos/{SANDBOX}", 1)
        if method != "GET":
            self.writes_as_get.append((method, path))
            command = ["gh", "api", "-X", "GET", canonical]
            kwargs = {}
        else:
            command = [*command[:4], canonical, *command[5:]]
        return super().__call__(command, **kwargs)


class CaseInsensitiveGitHub(FakeGitHub):
    """GitHub ignores the case of a repository name in a path: the same repository, no redirect."""

    def __call__(self, command, **kwargs):
        command = [part.replace(self.typed, SANDBOX, 1) if part.startswith(f"repos/{self.typed}") else part
                   for part in command]
        return super().__call__(command, **kwargs)

    typed = SANDBOX.upper()


class Unlocked(Isolated):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop(WRITE_ONLY_TO_ENV, None)


class OldNameRefusalTests(Unlocked):
    def test_apply_with_the_old_name_is_refused_before_any_write(self):
        fake = RedirectingGitHub()
        before = len(undo_files())
        code, out, err, prompts = run(["apply", TYPED], fake, [f"apply {TYPED}", "immutable"])
        self.assertEqual(code, EXIT_REPO)
        self.assertEqual((fake.writes, fake.writes_as_get, prompts), ([], [], []))
        self.assertEqual(len(undo_files()), before, "no undo file")
        self.assertIn(MESSAGE, err)
        self.assertEqual(out, "", "no plan is shown for a name that is refused")

    def test_plan_with_the_old_name_is_refused(self):
        fake = RedirectingGitHub()
        code, out, err, _ = run(["apply", TYPED, "--plan"], fake)
        self.assertNotEqual(code, 0)
        self.assertEqual((fake.writes, fake.writes_as_get), ([], []))
        self.assertIn(MESSAGE, err)
        self.assertNotIn("Nothing was changed (--plan).", out)
        with mock.patch("subprocess.run", fake):
            plan = ap.prepare(TYPED)
        self.assertFalse(plan["ok"])
        self.assertEqual(plan["error"]["message"], MESSAGE)

    def test_undo_of_a_file_written_under_the_old_name_is_refused(self):
        real = FakeGitHub()  # the protections exist (applied earlier, under the canonical name)
        run(["apply", SANDBOX], real, [CONFIRM])
        path = newest_undo()
        record = json.loads(path.read_text())
        record["repo"] = TYPED
        path.write_text(json.dumps(record))
        fake = RedirectingGitHub()
        fake.rulesets, fake.envs, fake.policies = real.rulesets, real.envs, real.policies
        code, out, err, prompts = run(["undo", str(path)], fake, [f"undo {TYPED}"])
        self.assertNotEqual(code, 0)
        self.assertEqual((fake.writes, fake.writes_as_get, prompts), ([], [], []))
        self.assertIn(MESSAGE, err)
        self.assertTrue(fake.rulesets, "the rulesets are still on GitHub")
        self.assertIsNone(json.loads(path.read_text())["undone_at"])

    def test_the_refusal_has_the_exit_code_of_a_repository_that_cannot_be_used(self):
        code, _, _, _ = run(["apply", TYPED, "--plan"], RedirectingGitHub())
        self.assertEqual(code, EXIT_REPO)

    def test_a_name_that_github_did_not_confirm_is_refused_too(self):
        fake = FakeGitHub()
        del fake.static[f"repos/{SANDBOX}"]["body"]["full_name"]
        code, _, err, _ = run(["apply", SANDBOX], fake, [CONFIRM])
        self.assertNotEqual(code, 0)
        self.assertEqual(fake.writes, [])
        self.assertIn("did not say what", err)


class CaseOnlyTests(Unlocked):
    def test_a_name_that_differs_only_in_case_is_accepted(self):
        typed = SANDBOX.upper()
        self.assertNotEqual(typed, SANDBOX)
        fake = CaseInsensitiveGitHub()
        code, out, err, _ = run(["apply", typed, "--plan"], fake)
        self.assertEqual((code, err), (0, ""), out)
        code, out, err, _ = run(["apply", typed], fake, [f"apply {typed}"])
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(fake.rulesets), 2)
        self.assertTrue(fake.writes and all(path.startswith(f"repos/{SANDBOX}/") for _, path, _ in fake.writes))


class LockedTests(Isolated):
    def test_with_the_sandbox_lock_the_typed_name_is_refused_before_any_write(self):
        fake = RedirectingGitHub()
        code, out, err, _ = run(["apply", TYPED], fake, [f"apply {TYPED}"])
        self.assertEqual(fake.writes_as_get, [])
        self.assertNotEqual(code, 0)


# --- the second layer: what GitHub answered ---------------------------------------------------------------------

class Answering(FakeGitHub):
    """A fake whose answer to a write is changed by `rewrite(method, path, data)` (the write itself is done)."""

    def __init__(self, rewrite, **kwargs):
        super().__init__(**kwargs)
        self.rewrite = rewrite

    def write(self, method, path, body):
        status, data = super().write(method, path, body)
        return status, self.rewrite(method, path, data)


def _record():
    return json.loads(newest_undo().read_text())


class UnexpectedAnswerTests(Isolated):
    def test_ruleset_answer_without_an_id_is_not_recorded_as_created(self):
        for answer in ({}, [], None, {"id": "7"}, {"id": True}, {"name": "ajar: protect default branch"}):
            with self.subTest(answer=answer):
                fake = Answering(lambda m, p, d, a=answer: a if m == "POST" and p.endswith("/rulesets") else d)
                code, out, _, prompts = run(["apply", SANDBOX], fake, [CONFIRM, "immutable"])
                record = _record()
                self.assertEqual(code, ap.EXIT_WRITE_FAILED)
                self.assertEqual(record["failed"]["item"], "default_branch_ruleset")
                self.assertEqual(record["failed"]["error"], "unexpected response")
                self.assertTrue(record["failed"]["uncertain"])
                self.assertEqual(record["actions"], [], "nothing is recorded as created")
                self.assertNotIn("created", json.dumps(record["actions"]))
                self.assertEqual(len(fake.writes), 1, "the run stops: nothing after it is sent")
                self.assertEqual(len(prompts), 1, "immutable is not asked after a failure")
                self.assertIn("STOPPED:", out)
                self.assertIn("unexpected response", out)
                self.assertFalse(record["complete"])

    def test_environment_answer_with_another_name_is_not_recorded(self):
        for answer in ({"name": "other"}, {}, None, []):
            with self.subTest(answer=answer):
                fake = Answering(lambda m, p, d, a=answer: a if m == "PUT" and p.endswith("/environments/release") else d)
                code, _, _, _ = run(["apply", SANDBOX], fake, [CONFIRM])
                record = _record()
                self.assertEqual(code, ap.EXIT_WRITE_FAILED)
                self.assertEqual(record["failed"]["item"], "move_secrets_to_environment")
                self.assertEqual(record["failed"]["error"], "unexpected response")
                self.assertEqual([a["type"] for a in record["actions"]], ["ruleset", "ruleset"])
                self.assertNotIn("environment", [a["type"] for a in record["actions"]])
                self.assertEqual(len(fake.writes), 3)

    def test_branch_rule_answer_without_an_id_is_not_recorded(self):
        fake = Answering(lambda m, p, d: {"name": "main"} if p.endswith("/deployment-branch-policies") else d)
        code, _, _, _ = run(["apply", SANDBOX], fake, [CONFIRM])
        record = _record()
        self.assertEqual(code, ap.EXIT_WRITE_FAILED)
        self.assertEqual(record["failed"]["item"], "environment_branch_policy")
        self.assertEqual(record["failed"]["error"], "unexpected response")
        self.assertEqual([a["type"] for a in record["actions"]], ["ruleset", "ruleset", "environment"])
        self.assertEqual(len(fake.writes), 4, "the second rule is not sent")

    def test_immutable_answer_with_a_body_is_not_recorded(self):
        fake = Answering(lambda m, p, d: {"enabled": False} if p.endswith("/immutable-releases") else d)
        code, out, _, _ = run(["apply", SANDBOX], fake, [CONFIRM, "immutable"])
        record = _record()
        self.assertEqual(code, ap.EXIT_WRITE_FAILED)
        self.assertEqual(record["failed"]["item"], "immutable_releases")
        self.assertNotIn("immutable_releases", [a["type"] for a in record["actions"]])
        self.assertFalse(record["complete"])

    def test_legitimate_answers_still_end_as_a_success(self):
        fake = FakeGitHub()
        code, out, _, _ = run(["apply", SANDBOX], fake, [CONFIRM, "immutable"])
        record = _record()
        self.assertEqual(code, 0, out)
        self.assertIsNone(record["failed"])
        self.assertTrue(record["complete"])
        self.assertEqual([a["type"] for a in record["actions"]],
                         ["ruleset", "ruleset", "environment", "deployment_policy", "deployment_policy",
                          "immutable_releases"])
        self.assertTrue(all(isinstance(a["ruleset_id"], int) for a in record["actions"] if a["type"] == "ruleset"))
        self.assertTrue(all(isinstance(a["policy_id"], int) for a in record["actions"] if a["type"] == "deployment_policy"))


class UndoAnswerTests(Isolated):
    def _applied(self):
        real = Answering(lambda method, path, data: data)
        run(["apply", SANDBOX], real, [CONFIRM, "immutable"])
        return real, newest_undo()

    def test_a_failed_delete_does_not_write_undone_at(self):
        real, path = self._applied()
        writes = len(real.writes)
        real.fail = lambda method, p, count: method == "DELETE" and p.endswith("/immutable-releases")
        code, out, _, _ = run(["undo", str(path)], real, [f"undo {SANDBOX}"])
        record = json.loads(path.read_text())
        self.assertEqual(code, ap.EXIT_WRITE_FAILED)
        self.assertIsNone(record["undone_at"])
        self.assertFalse(all(a["undone"] for a in record["actions"]))
        self.assertTrue(real.immutable)
        self.assertEqual(len(real.writes), writes + 1, "the undo stops at the failed call")
        self.assertTrue(record["undo_failed"])

    def test_a_delete_answered_with_a_body_is_not_proof_and_is_not_marked_undone(self):
        real, path = self._applied()
        real.rewrite = lambda method, p, data: [{"id": 1}] if method == "DELETE" else data
        code, out, _, _ = run(["undo", str(path)], real, [f"undo {SANDBOX}"])
        record = json.loads(path.read_text())
        self.assertEqual(code, ap.EXIT_WRITE_FAILED)
        self.assertIsNone(record["undone_at"])
        self.assertEqual(record["undo_failed"]["error"], "unexpected response")
        self.assertFalse(any(a["undone"] for a in record["actions"]), "the first DELETE was not proven: none is marked")

    def test_a_successful_undo_still_writes_undone_at(self):
        real, path = self._applied()
        code, _, _, _ = run(["undo", str(path)], real, [f"undo {SANDBOX}"])
        record = json.loads(path.read_text())
        self.assertEqual(code, 0)
        self.assertTrue(record["undone_at"])
        self.assertTrue(all(a["undone"] for a in record["actions"]))


if __name__ == "__main__":
    unittest.main()
