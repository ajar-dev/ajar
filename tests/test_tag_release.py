"""A NO does not rest on the Actions assumption.

Fixture: tests/fixtures/synthetic-tag-release.json (acme-demo/tag-release, public, personal account). Whether
Actions is enabled answers HTTP 403, so it is taken as enabled (unknown never counts as safe). The release
workflow (secret, `v*` tags) was read, and an active tag ruleset with no bypass blocks creating `v*` tags: the
paths exist and are all NO. Assuming Actions on only overstates risk; with Actions off the answer would also be
NO, so neither the JSON `assumptions` key nor the --details phrase appears on these NOs. Where the status would
change if Actions were off (here: an unparsed workflow turns the same capability UNKNOWN), both stay.
"""
import base64
import json
import re
import unittest

from ajar.capabilities import ACTIONS_UNREAD_NOTE
from tests.test_cli import FIXTURES, ReplayGh, run_cli

REPO = "acme-demo/tag-release"
FIXTURE = json.loads((FIXTURES / "synthetic-tag-release.json").read_text(encoding="utf-8"))["responses"]
TAG_CAPS = ("trigger_tag_workflows", "run_release_automation")
PHRASE = "assumes Actions is on"


def run(*args, responses=None):
    code, out, _ = run_cli(["check", REPO, *args], ReplayGh(responses or FIXTURE))
    assert code == 0, out
    return json.loads(out) if "--json" in args else out


def caps(result, role="write"):
    return {cap["id"]: cap for cap in result["roles"][role]["capabilities"]}


def with_broken_workflow():
    """Same repository plus a second workflow whose YAML cannot be parsed."""
    responses = json.loads(json.dumps(FIXTURE))
    base = f"repos/{REPO}"
    responses[f"{base}/actions/workflows?per_page=100"]["body"]["workflows"].append(
        {"path": ".github/workflows/broken.yml", "state": "active"})
    responses[f"{base}/actions/workflows?per_page=100"]["body"]["total_count"] = 2
    responses[f"{base}/contents/.github/workflows?ref=main"]["body"].append(
        {"name": "broken.yml", "path": ".github/workflows/broken.yml", "type": "file"})
    responses[f"{base}/contents/.github/workflows/broken.yml?ref=main"] = {
        "body": {"content": base64.b64encode(b"on: [push\njobs: {").decode(), "encoding": "base64"}}
    return responses


class NoWithActionsUnreadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = run("--json")
        cls.details = re.sub(r"\s+", " ", run("--details"))

    def test_actions_was_not_read_and_the_paths_were(self):
        self.assertIsNone(self.result["snapshot"]["actions"])
        self.assertIn("whether Actions is enabled", [item["what"] for item in self.result["unread"]])
        for cap_id in TAG_CAPS:
            cap = caps(self.result)[cap_id]
            self.assertEqual(cap["status"], "no", cap_id)
            self.assertTrue(cap["details"], cap_id)  # a path exists: the NO comes from the read tag ruleset
            self.assertEqual({p["status"] for p in cap["details"]}, {"no"}, cap_id)

    def test_no_assumptions_key_on_a_no(self):
        """Only reading secrets carries it: a YES through its own workflow, NO with Actions off."""
        for role, data in self.result["roles"].items():
            for cap in data["capabilities"]:
                if role in ("write", "maintain") and cap["id"] == "read_repo_secrets":
                    self.assertEqual((cap["status"], cap.get("assumptions")), ("yes", ["actions_enabled"]))
                else:
                    self.assertNotIn("assumptions", cap, f"{role} {cap['id']}")

    def test_the_note_on_the_read_stays(self):
        """`notes` still says what was not read; only the key and the phrase are about the status."""
        self.assertIn(ACTIONS_UNREAD_NOTE, caps(self.result)["trigger_tag_workflows"]["notes"])

    def test_no_phrase_in_details(self):
        self.assertIn("NO: release automation", self.details)
        self.assertNotIn(f"NO, {PHRASE}", self.details)
        self.assertEqual(self.details.count(PHRASE), 1)
        self.assertIn(f"YES, {PHRASE} (not read): read secrets", self.details)
        self.assertIn("whether Actions is enabled (HTTP 403, token cannot read", self.details)


class UnknownWithActionsUnreadTests(unittest.TestCase):
    """Real UNKNOWN case: the same NO paths plus an unparsed workflow. Actions off would make it NO, so the
    UNKNOWN rests on the assumption and says so."""

    @classmethod
    def setUpClass(cls):
        responses = with_broken_workflow()
        cls.result = run("--json", responses=responses)
        cls.details = re.sub(r"\s+", " ", run("--details", responses=responses))

    def test_unknown_carries_the_assumption(self):
        for cap_id in TAG_CAPS:
            cap = caps(self.result)[cap_id]
            self.assertEqual(cap["status"], "unknown", cap_id)
            self.assertEqual(cap.get("assumptions"), ["actions_enabled"], cap_id)
        self.assertIn(f"UNKNOWN, {PHRASE} (not read)", self.details)


if __name__ == "__main__":
    unittest.main()
