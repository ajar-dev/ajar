"""A NEEDS APPROVAL that rests on the Actions assumption says so.

Fixture: tests/fixtures/synthetic-gated-release.json (acme-demo/gated-release, public, personal account). Whether
Actions is enabled answers HTTP 403, so it is taken as enabled (unknown never counts as safe). The release
workflow fires on `v*` tags, no ruleset blocks creating them, and its job reaches the secret only through
environment 'release', which needs a required reviewer: firing the release automation is NEEDS APPROVAL. With
Actions off it would be NO, so the NEEDS APPROVAL rests on the assumption: the JSON `assumptions` key and the
--details phrase appear. With Actions read and enabled, the same NEEDS APPROVAL stands on what was read and
neither appears.
"""
import json
import re
import unittest

from ajar.capabilities import ACTIONS_UNREAD_NOTE
from tests.test_cli import FIXTURES, ReplayGh, run_cli

REPO = "acme-demo/gated-release"
FIXTURE = json.loads((FIXTURES / "synthetic-gated-release.json").read_text(encoding="utf-8"))["responses"]
TAG_CAPS = ("trigger_tag_workflows", "run_release_automation")
PHRASE = "assumes Actions is on"
ACTIONS_ENABLED = {f"repos/{REPO}/actions/permissions": {"body": {"enabled": True}}}


def run(*args, responses=None):
    code, out, _ = run_cli(["check", REPO, *args], ReplayGh(responses or FIXTURE))
    assert code == 0, out
    return json.loads(out) if "--json" in args else re.sub(r"\s+", " ", out)


def caps(result, role="write"):
    return {cap["id"]: cap for cap in result["roles"][role]["capabilities"]}


class GatedWithActionsUnreadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = run("--json")
        cls.details = run("--details")

    def test_actions_was_not_read_and_the_gate_was(self):
        self.assertIsNone(self.result["snapshot"]["actions"])
        self.assertIn("whether Actions is enabled", [item["what"] for item in self.result["unread"]])
        for cap_id in TAG_CAPS:
            cap = caps(self.result)[cap_id]
            self.assertEqual(cap["status"], "gated", cap_id)
            self.assertEqual({p["status"] for p in cap["details"]}, {"gated"}, cap_id)

    def test_needs_approval_carries_the_assumption(self):
        for cap_id in TAG_CAPS:
            cap = caps(self.result)[cap_id]
            self.assertEqual(cap.get("assumptions"), ["actions_enabled"], cap_id)
            self.assertIn(ACTIONS_UNREAD_NOTE, cap["notes"], cap_id)

    def test_details_says_it_next_to_needs_approval(self):
        self.assertIn(f"NEEDS APPROVAL, {PHRASE} (not read): fire release automation with a credential",
                      self.details)
        self.assertIn("'release' needs approval from a required reviewer", self.details)


class GatedWithActionsReadTests(unittest.TestCase):
    """Actions read and enabled: the same NEEDS APPROVAL stands on what was read; no assumption anywhere."""

    @classmethod
    def setUpClass(cls):
        responses = {**FIXTURE, **ACTIONS_ENABLED}
        cls.result = run("--json", responses=responses)
        cls.details = run("--details", responses=responses)

    def test_same_status_without_the_key(self):
        self.assertEqual(self.result["snapshot"]["actions"]["enabled"], True)
        for cap_id in TAG_CAPS:
            self.assertEqual(caps(self.result)[cap_id]["status"], "gated", cap_id)
        for role, data in self.result["roles"].items():
            for cap in data["capabilities"]:
                self.assertNotIn("assumptions", cap, f"{role} {cap['id']}")

    def test_no_phrase_in_details(self):
        self.assertIn("NEEDS APPROVAL: fire release automation with a credential", self.details)
        self.assertNotIn(PHRASE, self.details)


if __name__ == "__main__":
    unittest.main()
