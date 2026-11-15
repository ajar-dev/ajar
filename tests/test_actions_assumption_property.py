"""Property: whatever would change with Actions off carries the Actions assumption while Actions is unread.

For every synthetic fixture and every saved demo, the analysis runs twice: with whether Actions is enabled not
read (taken as enabled: unknown never counts as safe) and with it read and disabled. Every capability whose
status differs between the two runs rests on the assumption, so in the unread run it must have "actions_enabled"
in `assumptions`, and --details must say it next to the status. The converse holds too (the decided rule:
assumptions only where Actions off would change the status), so a capability whose status is the same must not
carry it.

Sources: tests/fixtures/*.json (recorded responses; Actions varied at the response, so the reader is in the
path) and the saved results web/site/mock/*.json and web/site/tests/fixtures/*.json (Actions varied in the
snapshot).
"""
import json
import re
import unittest
from pathlib import Path

from ajar import core
from ajar.api import ApiResult, classify_failure
from ajar.capabilities import ACTIONS_ASSUMPTION
from ajar.report import render_check
from tests.test_cli import GOOD_LIMIT
from tests.test_core import quietly

ROOT = Path(__file__).resolve().parent.parent
RECORDED = sorted((ROOT / "tests" / "fixtures").glob("*.json"))
SAVED = sorted((ROOT / "web" / "site" / "mock").glob("*.json")) + \
    sorted((ROOT / "web" / "site" / "tests" / "fixtures").glob("*.json"))
ACTIONS_WHAT = "whether Actions is enabled"
FORBIDDEN = "gh: Resource not accessible by personal access token (HTTP 403)"
PHRASE = "assumes Actions is on (not read)"
LABEL = {"yes": "YES", "gated": "NEEDS APPROVAL", "unknown": "UNKNOWN"}


def _get(responses):
    def get(path, paginate=False, timeout=None):
        endpoint = "GET /" + path.split("?")[0]
        if path == "rate_limit":
            return ApiResult(endpoint, True, data=GOOD_LIMIT, status=200)
        answer = responses.get(path)
        if answer is None or "body" not in answer:
            status, kind, message = classify_failure(1, (answer or {}).get("stderr", "gh: Not Found (HTTP 404)"))
            return ApiResult(endpoint, False, status=status, error=message, kind=kind)
        return ApiResult(endpoint, True, data=answer["body"], status=200)
    return get


def recorded_pair(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    repo, responses = data["repo"], data["responses"]
    key = f"repos/{repo}/actions/permissions"
    unread = {**responses, key: {"http_status": 403, "stderr": FORBIDDEN}}
    off = {**responses, key: {"body": {"enabled": False}}}
    return (quietly(core.check_repository, repo, get=_get(unread)),
            quietly(core.check_repository, repo, get=_get(off)))


def saved_pair(path):
    snapshot = json.loads(path.read_text(encoding="utf-8"))["snapshot"]
    full_name = snapshot["repo"]["full_name"]
    endpoint = f"GET /repos/{full_name}/actions/permissions"
    others = [item for item in snapshot.get("unread") or [] if item.get("what") != ACTIONS_WHAT]
    unread = {**snapshot, "actions": None,
              "unread": others + [{"what": ACTIONS_WHAT, "endpoint": endpoint, "status": 403,
                                   "reason": "Resource not accessible by personal access token (HTTP 403)"}]}
    off = {**snapshot, "actions": {"enabled": False, "endpoint": endpoint}, "unread": others}
    return core.check_snapshot(json.loads(json.dumps(unread))), core.check_snapshot(json.loads(json.dumps(off)))


def statuses(result):
    return {(role, cap["id"]): cap for role, data in result["roles"].items() for cap in data["capabilities"]}


def violations(unread, off):
    """(missing, extra): capabilities that differ without the assumption, and the same ones that carry it."""
    before, after = statuses(unread), statuses(off)
    assert before.keys() == after.keys()
    missing, extra = [], []
    for key, cap in before.items():
        assumed = ACTIONS_ASSUMPTION in (cap.get("assumptions") or [])
        changes = cap["status"] != after[key]["status"]
        if changes and not assumed:
            missing.append(f"{key[0]} {key[1]}: {cap['status']} -> {after[key]['status']} with Actions off")
        elif assumed and not changes:
            extra.append(f"{key[0]} {key[1]}: {cap['status']} either way, but carries the assumption")
    return missing, extra


SOURCES = [(p, recorded_pair) for p in RECORDED] + [(p, saved_pair) for p in SAVED]


class ActionsAssumptionPropertyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pairs = {str(p.relative_to(ROOT)): build(p) for p, build in SOURCES}

    def test_sources_were_found(self):
        self.assertGreaterEqual(len(RECORDED), 6)
        self.assertGreaterEqual(len(SAVED), 5)

    def test_both_runs_read_what_they_should(self):
        for name, (unread, off) in self.pairs.items():
            self.assertTrue(unread["ok"] and off["ok"], name)
            self.assertIsNone(unread["snapshot"]["actions"], name)
            self.assertIs(off["snapshot"]["actions"]["enabled"], False, name)
            self.assertIn(ACTIONS_WHAT, [item["what"] for item in unread["unread"]], name)

    def test_every_status_that_changes_carries_the_assumption(self):
        missing = {name: violations(*pair)[0] for name, pair in self.pairs.items()}
        missing = {name: items for name, items in missing.items() if items}
        self.assertEqual(missing, {}, "status changes with Actions off, but no 'actions_enabled' in assumptions:\n"
                         + "\n".join(f"  {name}: {item}" for name, items in missing.items() for item in items))

    def test_no_assumption_where_the_status_stays(self):
        extra = {name: violations(*pair)[1] for name, pair in self.pairs.items()}
        extra = {name: items for name, items in extra.items() if items}
        self.assertEqual(extra, {}, "assumption on a status Actions off would not change:\n"
                         + "\n".join(f"  {name}: {item}" for name, items in extra.items() for item in items))

    def test_the_property_is_not_empty(self):
        """At least one source has a capability that changes, so the property measures something."""
        changed = [name for name, (unread, off) in self.pairs.items()
                   if any(cap["status"] != statuses(off)[key]["status"] for key, cap in statuses(unread).items())]
        self.assertGreaterEqual(len(changed), len(self.pairs) - 1, changed)

    def test_details_says_it_next_to_each_assumed_status(self):
        for name, (unread, _) in self.pairs.items():
            text = re.sub(r"\s+", " ", render_check(unread))
            assumed = [(key, cap) for key, cap in statuses(unread).items() if cap.get("assumptions")]
            if assumed:
                self.assertIn(PHRASE, text, name)
            # The report hides some lines (tag workflows under release automation; maintain "same as write"):
            # wherever an assumed capability's line is shown, the phrase is next to its status.
            for (role, cap_id), cap in assumed:
                label = LABEL[cap["status"]]
                bare = rf"(?<![A-Z ]){re.escape(label)}: [^<]*?{re.escape(cap['summary'])}"
                self.assertNotRegex(text, bare, f"{name} {role} {cap_id}: shown without the phrase")
            self.assertNotIn(f"NO, {PHRASE}", text, name)

    def test_with_actions_off_nothing_carries_it(self):
        for name, (_, off) in self.pairs.items():
            for key, cap in statuses(off).items():
                self.assertNotIn("assumptions", cap, f"{name} {key}")


if __name__ == "__main__":
    unittest.main()
