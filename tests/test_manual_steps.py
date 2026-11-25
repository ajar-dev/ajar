"""The "Left to you" steps of `apply` show only what is really left, read from the repository.

Seen on 22/11/2026 in the sandbox: the secret already lived only in environment "release" and the publish job
already had `environment: release`, yet the plan and the end of `apply` asked for all three manual steps.
A step whose state could not be read keeps showing, marked "Not confirmed": nothing is hidden for lack of a read.
"""
import base64
import json
import unittest
from pathlib import Path
from unittest import mock

from ajar import apply as ap
from ajar import core
from ajar.apply_report import render_manual, render_plan
from ajar.report import render_short
from tests import SANDBOX
from tests.test_actions_assumption_property import _get
from tests.test_apply import FakeGitHub, Isolated, run
from tests.test_core import quietly

SECRET = "DEMO_PUBLISH_TOKEN"
SECRETS_PATH = f"repos/{SANDBOX}/actions/secrets?per_page=100"
RELEASE_PATH = f"repos/{SANDBOX}/contents/.github/workflows/release.yml?ref=main"
ENV_SECRETS = f"repos/{SANDBOX}/environments/release/secrets"


def sandbox_state(fake: FakeGitHub) -> FakeGitHub:
    """The sandbox as on 22/11/2026, before apply: the secret only in environment "release" (no reviewers,
    no branch rules), no repository secret, and the publish job already with `environment: release`."""
    fake.static[SECRETS_PATH]["body"] = {"total_count": 0, "secrets": []}
    body = fake.static[RELEASE_PATH]["body"]
    text = base64.b64decode(body["content"]).decode()
    assert "    environment:" not in text
    text = text.replace("    runs-on: ubuntu-latest\n", "    runs-on: ubuntu-latest\n    environment: release\n", 1)
    body["content"] = base64.b64encode(text.encode()).decode()
    fake.add_env("release")
    fake.env_secrets["release"] = [SECRET]
    return fake


class Unreadable(FakeGitHub):
    """Answers 403 for the paths it is given, like a token without that permission."""

    def __init__(self, denied, **kwargs):
        super().__init__(**kwargs)
        self.denied = denied

    def read(self, path):
        if any(path.split("?")[0] == d.split("?")[0] for d in self.denied):
            return 403, {"message": "Resource not accessible by personal access token"}
        return super().read(path)


def _plan(fake):
    with mock.patch("subprocess.run", fake):
        return ap.prepare(SANDBOX)


class ManualStepsTests(Isolated):
    def test_sandbox_state_asks_for_none_of_the_three(self):
        plan = _plan(sandbox_state(FakeGitHub()))
        self.assertEqual(plan["before"]["recommendation"]["decision"], "harden_first",
                         "the environment has no reviewer: write still reaches the credential")
        self.assertIn("move_secrets_to_environment", [s["id"] for s in plan["steps"]])
        self.assertEqual({k: s["status"] for k, s in plan["manual"]["steps"].items()},
                         {"recreate_secret": "done", "use_environment": "done", "delete_repo_secret": "done"})
        self.assertFalse(ap.manual_left(plan["manual"]))
        self.assertEqual(render_manual(plan["manual"], None), [])
        self.assertIsNone(plan["manual"]["patch"]["text"])
        self.assertEqual(plan["manual"]["patch"]["left_to_maintainer"], [],
                         "a job already on environment release is not a note to change it to release")
        text = render_plan(plan)
        self.assertNotIn("Left to you", text)
        self.assertNotIn("After applying:", text)

    def test_sandbox_state_apply_ends_without_left_to_you(self):
        fake = sandbox_state(FakeGitHub())
        code, out, _, _ = run(["apply", SANDBOX], fake, answers=[f"apply {SANDBOX}", "no"])
        self.assertEqual(code, 0)
        self.assertNotIn("Left to you", out)
        self.assertNotIn("Suggested workflow patch", out)
        self.assertIn("No role reaches a credential without an approval step any more.", out)

    def test_old_state_still_asks_for_all_three(self):
        plan = _plan(FakeGitHub())  # repository secret, job with no environment, no environment
        self.assertEqual({k: s["status"] for k, s in plan["manual"]["steps"].items()},
                         {"recreate_secret": "missing", "use_environment": "missing", "delete_repo_secret": "missing"})
        lines = render_manual(plan["manual"], None)
        self.assertEqual(lines[0], "Left to you (Ajar does not touch workflow files or secrets, and never reads a "
                                   "secret value):")
        self.assertTrue(lines[1].startswith(f'1. Recreate {SECRET} as a secret of environment "release"'))
        self.assertTrue(lines[2].startswith('2. Point .github/workflows/release.yml#publish at the environment'))
        self.assertTrue(lines[3].startswith(f"3. Once a run through the environment works, delete the repository "
                                            f"secret {SECRET}"))
        self.assertNotIn("Not confirmed", "\n".join(lines))
        self.assertIn("Left to you", render_plan(plan))

    def test_only_the_steps_still_missing_show(self):
        fake = sandbox_state(FakeGitHub())
        fake.static[SECRETS_PATH]["body"] = {"total_count": 1, "secrets": [{"name": SECRET}]}  # not deleted yet
        plan = _plan(fake)
        lines = render_manual(plan["manual"], None)
        self.assertEqual(len(lines), 2, lines)
        self.assertTrue(lines[1].startswith(f"1. Once a run through the environment works, delete the repository "
                                            f"secret {SECRET}"))

    def test_unread_secret_lists_keep_their_steps_marked_not_confirmed(self):
        fake = sandbox_state(Unreadable([SECRETS_PATH, ENV_SECRETS]))
        plan = _plan(fake)
        steps = plan["manual"]["steps"]
        self.assertEqual(steps["recreate_secret"], {"status": "unconfirmed", "items": [SECRET], "unconfirmed": [SECRET]})
        self.assertEqual(steps["delete_repo_secret"], {"status": "unconfirmed", "items": [SECRET], "unconfirmed": [SECRET]})
        self.assertEqual(steps["use_environment"]["status"], "done")  # the workflow was read: really done
        self.assertTrue(ap.manual_left(plan["manual"]))
        lines = render_manual(plan["manual"], None)
        self.assertEqual(len(lines), 3, lines)
        self.assertIn('Not confirmed: Ajar could not read the secret names of environment "release"', lines[1])
        self.assertIn("Not confirmed: Ajar could not read the repository secret names", lines[2])
        self.assertIn("Left to you", render_plan(plan))

    def test_unread_environments_keep_the_secret_step(self):
        fake = sandbox_state(Unreadable([f"repos/{SANDBOX}/environments"]))
        plan = _plan(fake)
        self.assertEqual(plan["manual"]["steps"]["recreate_secret"]["status"], "unconfirmed")
        self.assertIn("Not confirmed", "\n".join(render_manual(plan["manual"], None)))

    def test_environment_why_with_every_step_done_mentions_no_pending_step(self):
        plan = _plan(sandbox_state(FakeGitHub()))  # seen in the sandbox on 23/11/2026
        why = next(s for s in plan["steps"] if s["id"] == "move_secrets_to_environment")["why"]
        self.assertNotIn("once you finish", why)
        self.assertIn("the manual steps are already done (the job uses the environment and the secret lives only "
                      "there, as read from the repository)", why)
        self.assertNotIn("once you finish the manual steps", render_plan(plan))

    def test_environment_why_still_warns_when_a_step_is_missing_or_unconfirmed(self):
        for fake in (FakeGitHub(), sandbox_state(Unreadable([SECRETS_PATH, ENV_SECRETS]))):
            plan = _plan(fake)
            why = next(s for s in plan["steps"] if s["id"] == "move_secrets_to_environment")["why"]
            self.assertIn("once you finish the manual steps (the job uses the environment and the secret lives only "
                          "there)", why)
            self.assertNotIn("already done", why)
            self.assertIn("once you finish the manual steps", render_plan(plan))

    def _required_text(self, result):
        change = next(c for c in result["recommendation"]["required_changes"] if c["id"] == "move_secrets_to_environment")
        return change["text"]

    def test_check_in_the_sandbox_state_asks_only_for_the_reviewer(self):
        result = _plan(sandbox_state(FakeGitHub()))["before"]  # the check before apply, as seen on 25/11/2026
        text = self._required_text(result)
        self.assertEqual(text, 'add a required reviewer to environment "release" and prevent self-review (it already '
                               f"holds {SECRET} and .github/workflows/release.yml#publish already uses it)")
        self.assertNotIn("move ", text)
        self.assertNotIn("use that environment", text)
        self.assertIn("required: add a required reviewer to environment", render_short(result))
        self.assertEqual(json.loads(json.dumps(result))["recommendation"]["required_changes"][0]["text"], text)

    def test_check_of_the_recorded_demo_autorelease_still_asks_to_move_and_use(self):
        data = json.loads((Path(__file__).parent / "fixtures" / "demo-autorelease.json").read_text(encoding="utf-8"))
        result = quietly(core.check_repository, data["repo"], get=_get(data["responses"]))
        self.assertEqual(self._required_text(result),
                         f"move {SECRET} to an environment with a required reviewer and prevent self-review, and make "
                         ".github/workflows/release.yml#publish use that environment")
        self.assertEqual(self._required_text(_plan(FakeGitHub())["before"]),
                         f"move {SECRET} to an environment with a required reviewer and prevent self-review, and make "
                         ".github/workflows/release.yml#publish use that environment")

    def test_check_with_unread_secret_lists_keeps_the_move_marked_not_confirmed(self):
        text = self._required_text(_plan(sandbox_state(Unreadable([SECRETS_PATH, ENV_SECRETS])))["before"])
        self.assertTrue(text.startswith(f'move {SECRET} to environment "release", add a required reviewer to it and '
                                        "prevent self-review"), text)
        self.assertIn('not confirmed: Ajar could not read the secret names of environment "release"', text)
        self.assertIn(".github/workflows/release.yml#publish already uses it", text)  # the workflow was read

    def test_check_with_the_secret_moved_but_still_a_repository_secret(self):
        fake = sandbox_state(FakeGitHub())
        fake.static[SECRETS_PATH]["body"] = {"total_count": 1, "secrets": [{"name": SECRET}]}
        text = self._required_text(_plan(fake)["before"])
        self.assertTrue(text.startswith('add a required reviewer to environment "release"'), text)
        self.assertTrue(text.endswith(f", and delete the repository secret {SECRET}"), text)

    def test_a_missing_item_wins_over_an_unread_one(self):
        state = ap._step_state(["A", "B"], {"A": ap.UNCONFIRMED, "B": ap.MISSING}.get)
        self.assertEqual(state, {"status": "missing", "items": ["A", "B"], "unconfirmed": ["A"]})
        state = ap._step_state(["A", "B"], {"A": ap.DONE, "B": ap.UNCONFIRMED}.get)
        self.assertEqual(state, {"status": "unconfirmed", "items": ["B"], "unconfirmed": ["B"]})

    def test_job_on_another_or_dynamic_environment_is_still_missing(self):
        snapshot = {"workflows": [{"path": "w.yml", "jobs": [
            {"id": "a", "environment": "prod", "environment_dynamic": False},
            {"id": "b", "environment": "${{ inputs.env }}", "environment_dynamic": True},
            {"id": "c", "environment": "release", "environment_dynamic": False}]}]}
        self.assertEqual(ap._job_uses_environment(snapshot, "w.yml#a"), ap.MISSING)
        self.assertEqual(ap._job_uses_environment(snapshot, "w.yml#b"), ap.MISSING)
        self.assertEqual(ap._job_uses_environment(snapshot, "w.yml#c"), ap.DONE)
        self.assertEqual(ap._job_uses_environment(snapshot, "w.yml#z"), ap.UNCONFIRMED)
        self.assertEqual(ap._job_uses_environment({"workflows": None}, "w.yml#c"), ap.UNCONFIRMED)


if __name__ == "__main__":
    unittest.main()
