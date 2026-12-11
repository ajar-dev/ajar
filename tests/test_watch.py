"""Ajar watch: the comparison and the issue flow, with no network (a fake gh)."""
import copy
import json
import unittest
from pathlib import Path

import yaml

import importlib.util
import sys

from ajar import core

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("ajar_watch", ROOT / "action" / "ajar_watch.py")
watch = importlib.util.module_from_spec(_spec)
sys.modules["ajar_watch"] = watch  # dataclasses look the module up here
_spec.loader.exec_module(watch)  # the script the Action runs: stdlib only, not part of the package

DEMO = Path(__file__).resolve().parent.parent / "ajar" / "demo_data"


def result(**statuses):
    """A minimal `check --json` object; statuses: 'write.create_tags': 'yes' (default no)."""
    caps = ("create_tags", "run_credentialed_workflow", "push_default_branch")
    roles = {}
    for role in watch.ROLES:
        roles[role] = {"available": True, "capabilities": [
            {"id": c, "status": statuses.get(f"{role}.{c}", "no"), "summary": f"do {c.replace('_', ' ')}"}
            for c in caps]}
    return {"ok": True, "roles": roles}


class FakeGh:
    def __init__(self, repo="acme-demo/app"):
        self.repo, self.items, self.sent = repo, [], []

    def issues(self):
        return copy.deepcopy(self.items)

    def send(self, method, path, payload):
        self.sent.append((method, path, payload))
        if method == "POST" and path.endswith("/issues"):
            item = {"number": 7, "title": payload["title"], "body": payload["body"], "state": "open",
                    "user": {"login": watch.BOT_LOGIN}}
            self.items.insert(0, item)
            return item
        if method == "PATCH":
            self.items[0].update(payload)
        return {}


class CompareTests(unittest.TestCase):
    def test_no_change(self):
        state, summaries = watch.extract(result())
        diff = watch.compare(state, state, summaries)
        self.assertFalse(diff.changed)
        self.assertFalse(diff.refresh)

    def test_changed_item_is_reported_with_both_statuses(self):
        old, _ = watch.extract(result())
        new, summaries = watch.extract(result(**{"write.run_credentialed_workflow": "yes"}))
        diff = watch.compare(old, new, summaries)
        self.assertEqual([(c.role, c.capability, c.before, c.after, c.kind) for c in diff.changes],
                         [("write", "run_credentialed_workflow", "no", "yes", "more")])
        self.assertIn("Write: do run credentialed workflow — was NO, now YES",
                      watch.render_changes(diff))

    def test_item_that_becomes_not_read_is_a_change_never_safe(self):
        old, _ = watch.extract(result())
        new, summaries = watch.extract(result(**{"maintain.create_tags": "unknown"}))
        diff = watch.compare(old, new, summaries)
        self.assertEqual(diff.changes[0].kind, "not_read")
        text = watch.render_changes(diff)
        self.assertIn("was NO, now NOT READ", text)
        self.assertIn("never counted as safe", text)

    def test_yes_to_no_and_not_read_back_to_a_value(self):
        old, _ = watch.extract(result(**{"write.create_tags": "yes", "triage.create_tags": "unknown"}))
        new, summaries = watch.extract(result())
        kinds = {(c.role, c.kind) for c in watch.compare(old, new, summaries).changes}
        self.assertEqual(kinds, {("write", "less"), ("triage", "read_again")})

    def test_gated_to_yes_is_more_access(self):
        old, _ = watch.extract(result(**{"write.create_tags": "gated"}))
        new, summaries = watch.extract(result(**{"write.create_tags": "yes"}))
        self.assertEqual(watch.compare(old, new, summaries).changes[0].kind, "more")

    def test_new_or_missing_ids_are_a_refresh_not_a_change(self):
        old, _ = watch.extract(result())
        new, summaries = watch.extract(result())
        del new["roles"]["write"]["create_tags"]
        diff = watch.compare(old, new, summaries)
        self.assertTrue(diff.refresh)
        self.assertFalse(diff.changed)

    def test_text_from_the_repository_is_made_harmless(self):
        change = watch.Change("write", "x", "no", "yes", "use <b>@everyone</b> #12 `x`\x00")
        line = watch._line(change)
        for raw in ("<", "@", "#12", "`", "\x00"):
            self.assertNotIn(raw, line.split("—")[0].split(": ", 1)[1])

    def test_failed_check_raises(self):
        with self.assertRaises(watch.WatchError):
            watch.extract({"ok": False, "error": {"kind": "rate_limited"}})

    def test_real_demo_reads_before_and_after_differ_for_write(self):
        def load(name):
            return core.check_snapshot(json.loads((DEMO / name).read_text()), "prepare-release")
        old, _ = watch.extract(load("before.json"))
        new, summaries = watch.extract(load("after.json"))
        diff = watch.compare(old, new, summaries)
        self.assertTrue(diff.changed)
        self.assertTrue(all(c.role in watch.ROLES for c in diff.changes))
        self.assertFalse(watch.compare(old, old, summaries).changed)


class CommentTextTests(unittest.TestCase):
    """The comment: plain first line, risk before relief, repository name only when it has the right shape."""

    @staticmethod
    def diff(old, new, branch="main"):
        o, _ = watch.extract(old)
        n, summaries = watch.extract(new)
        d = watch.compare(o, n, summaries)
        d.branch = branch
        return d

    def test_repository_name_is_used_when_valid_and_never_a_placeholder_otherwise(self):
        d = self.diff(result(), result(**{"write.create_tags": "yes"}))
        good = watch.render_changes(d, None, "acme-demo/app.v2")
        self.assertIn("`ajar check acme-demo/app.v2`", good)
        for bad in (None, "", "acme-demo", "a/b/c", "a/b\n", "a b/c", "a/`b`", "$(x)/y", "a/b;rm"):
            text = watch.render_changes(d, None, bad)
            self.assertIn("Ajar's `check` command on this repository", text)
            self.assertNotIn("ajar check ", text)
            self.assertNotIn("OWNER", text)
            self.assertNotIn("repository's name", text)

    def test_flow_passes_the_repository_to_the_comment(self):
        gh = FakeGh("acme-demo/app")
        watch.run_watch(result(), gh)
        watch.run_watch(result(**{"write.create_tags": "yes"}), gh)
        self.assertIn("`ajar check acme-demo/app`", gh.sent[-2][2]["body"])

    def test_first_line_names_role_branch_and_what_it_was(self):
        d = self.diff(result(**{"write.push_default_branch": "unknown"}),
                      result(**{"write.push_default_branch": "yes"}))
        first = watch.render_changes(d).splitlines()[0]
        self.assertEqual(first, "Write can now push directly to main without anyone's approval (before: not read)")

    def test_branch_name_is_checked_before_it_goes_into_the_text(self):
        d = self.diff(result(), result(**{"write.push_default_branch": "yes"}), branch="main`<b>@x")
        first = watch.render_changes(d).splitlines()[0]
        self.assertIn("push directly to the default branch without", first)
        self.assertNotIn("<", first)

    def test_same_change_for_two_roles_is_one_sentence(self):
        d = self.diff(result(), result(**{"write.push_default_branch": "yes", "maintain.push_default_branch": "yes"}))
        self.assertTrue(watch.headline(d).startswith("Write and Maintain can now push directly to main"))

    def test_not_read_to_yes_is_a_risk_not_good_news(self):
        d = self.diff(result(**{"write.create_tags": "unknown"}), result(**{"write.create_tags": "yes"}))
        self.assertEqual(d.changes[0].kind, "more")
        text = watch.render_changes(d)
        self.assertIn("**More access than before**", text)
        self.assertNotIn("Could be read this time", text)
        self.assertNotIn("Now read", text)

    def test_not_read_to_no_or_needs_approval_is_a_separate_relief_section(self):
        d = self.diff(result(**{"write.create_tags": "unknown", "triage.create_tags": "unknown"}),
                      result(**{"write.create_tags": "gated"}))
        self.assertEqual({c.kind for c in d.changes}, {"read_again"})
        self.assertIn("Now read: not possible, or only with approval", watch.render_changes(d))

    def test_sections_come_in_risk_order_and_serious_items_first(self):
        old = result(**{"write.create_tags": "yes", "maintain.create_tags": "yes",
                        "triage.run_credentialed_workflow": "unknown", "write.push_default_branch": "yes"})
        new = result(**{"write.create_tags": "no", "maintain.create_tags": "unknown",
                        "triage.run_credentialed_workflow": "no", "write.push_default_branch": "yes",
                        "write.run_credentialed_workflow": "yes", "maintain.push_default_branch": "yes"})
        text = watch.render_changes(self.diff(old, new))
        heads = [text.index(h) for h in ("**More access than before**", "**Could not be read this time",
                                         "**Less access than before**", "**Now read:")]
        self.assertEqual(heads, sorted(heads))
        self.assertLess(text.index("run credentialed workflow — was NO, now YES"),
                        text.index("do push default branch — was NO, now YES"))
        self.assertTrue(text.startswith("Write can now run a workflow that uses a credential (before: no)"))

    def test_less_access_never_leads_when_something_is_more_or_not_read(self):
        d = self.diff(result(**{"write.create_tags": "yes", "write.push_default_branch": "yes"}),
                      result(**{"write.create_tags": "no", "write.push_default_branch": "unknown"}))
        first = watch.render_changes(d).splitlines()[0]
        self.assertTrue(first.startswith("Ajar could not read whether Write can push directly to main"))
        self.assertIn("never counted as safe", first)

    def test_old_warnings_are_kept(self):
        d = self.diff(result(), result(**{"write.create_tags": "yes"}))
        text = watch.render_changes(d)
        self.assertIn("what the Action's own token can see", text)
        self.assertIn("NOT READ is never counted as safe", text)
        self.assertIn("does not say who changed something", text)

    def test_demo_json_ruleset_removed(self):
        """with-ruleset -> without it, in the shape the Action gets from `ajar check --json`."""
        def load(name):
            return core.check_snapshot(json.loads((DEMO / name).read_text()), "prepare-release")
        before, after = load("after.json"), load("before.json")  # protected, then unprotected
        d = self.diff(before, after)
        d.branch = watch._default_branch(after)
        text = watch.render_changes(d, None, after["repository"]["full_name"])
        self.assertEqual(d.branch, "main")
        self.assertIn(after["repository"]["full_name"], text)
        self.assertTrue(text.splitlines()[0].startswith("Write and Maintain can now ") or
                        text.splitlines()[0].startswith("Write can now "))
        self.assertIn("(before: no)", text.splitlines()[0])
        self.assertNotIn("repository's name", text)
        self.assertLess(text.find("**More access"), text.find("**Less access") if "**Less access" in text else 10**9)


class StateTests(unittest.TestCase):
    def test_roundtrip(self):
        state, _ = watch.extract(result())
        body = watch.render_body(state, None)
        self.assertEqual(watch.parse_state(body), state)

    def test_no_marker_is_none_and_tampered_marker_is_an_error(self):
        self.assertIsNone(watch.parse_state("hello"))
        for bad in ('{"v":1,"roles":{"write":{"x":"safe"}}}', '{"v":1,"roles":{"admin":{}}}',
                    '{"v":2,"roles":{}}', '{"v":1,"roles":{"write":{"X y":"yes"}}}', '{nope}'):
            with self.assertRaises(watch.WatchError):
                watch.parse_state(f"<!-- ajar-watch-state: {bad} -->")

    def test_last_marker_wins(self):
        a, _ = watch.extract(result())
        b, _ = watch.extract(result(**{"write.create_tags": "yes"}))
        body = watch._state_comment(a) + "\n" + watch._state_comment(b)
        self.assertEqual(watch.parse_state(body), b)

    def test_state_has_only_ids_and_statuses(self):
        state, _ = watch.extract(result())
        self.assertEqual(set(state), {"v", "roles"})
        self.assertEqual(set(state["roles"]), set(watch.ROLES))


class FlowTests(unittest.TestCase):
    def test_first_run_opens_the_issue_and_closes_it(self):
        gh = FakeGh()
        outcome, _ = watch.run_watch(result(), gh)
        self.assertEqual(outcome, "baseline")
        self.assertEqual([(m, p.rsplit("/", 1)[-1]) for m, p, _ in gh.sent], [("POST", "issues"), ("PATCH", "7")])
        self.assertEqual(gh.items[0]["state"], "closed")

    def test_second_run_with_no_change_writes_nothing(self):
        gh = FakeGh()
        watch.run_watch(result(), gh)
        gh.sent.clear()
        outcome, diff = watch.run_watch(result(), gh)
        self.assertEqual(outcome, "unchanged")
        self.assertEqual(gh.sent, [])

    def test_change_comments_updates_the_body_and_reopens(self):
        gh = FakeGh()
        watch.run_watch(result(), gh)
        gh.sent.clear()
        outcome, diff = watch.run_watch(result(**{"write.create_tags": "yes"}), gh, "https://example/run/1")
        self.assertEqual(outcome, "changed")
        self.assertEqual([m for m, _, _ in gh.sent], ["POST", "PATCH"])  # comment first, then the new state
        self.assertTrue(gh.sent[0][1].endswith("/comments"))
        self.assertEqual(gh.items[0]["state"], "open")
        self.assertIn("was NO, now YES", gh.items[0]["body"])
        # the new state is the baseline now: the same read again changes nothing
        gh.sent.clear()
        self.assertEqual(watch.run_watch(result(**{"write.create_tags": "yes"}), gh)[0], "unchanged")
        self.assertEqual(gh.sent, [])

    def test_failed_comment_keeps_the_old_state(self):
        gh = FakeGh()
        watch.run_watch(result(), gh)
        real = gh.send

        def broken(method, path, payload):
            if path.endswith("/comments"):
                raise watch.WatchError("boom")
            return real(method, path, payload)
        gh.send = broken
        with self.assertRaises(watch.WatchError):
            watch.run_watch(result(**{"write.create_tags": "yes"}), gh)
        gh.send = real
        self.assertEqual(watch.run_watch(result(**{"write.create_tags": "yes"}), gh)[0], "changed")

    def test_failed_check_touches_nothing(self):
        gh = FakeGh()
        with self.assertRaises(watch.WatchError):
            watch.run_watch({"ok": False, "error": {"kind": "network"}}, gh)
        self.assertEqual(gh.sent, [])

    def test_issue_without_state_stops(self):
        gh = FakeGh()
        gh.items = [{"number": 3, "title": watch.TITLE, "body": "edited", "user": {"login": watch.BOT_LOGIN}}]
        with self.assertRaises(watch.WatchError):
            watch.run_watch(result(), gh)

    def test_only_the_bots_own_issue_counts(self):
        mine = {"number": 1, "title": watch.TITLE, "user": {"login": watch.BOT_LOGIN}}
        self.assertIsNone(watch.find_issue([{**mine, "user": {"login": "someone"}}]))
        self.assertIsNone(watch.find_issue([{**mine, "pull_request": {}}]))
        self.assertIsNone(watch.find_issue([{**mine, "title": "other"}]))
        self.assertEqual(watch.find_issue([mine])["number"], 1)

    def test_refresh_is_quiet(self):
        gh = FakeGh()
        watch.run_watch(result(), gh)
        newer = result()
        newer["roles"]["write"]["capabilities"].append({"id": "brand_new", "status": "no", "summary": "x"})
        gh.sent.clear()
        self.assertEqual(watch.run_watch(newer, gh)[0], "refreshed")
        self.assertEqual([m for m, _, _ in gh.sent], ["PATCH"])
        self.assertNotIn("state", gh.sent[0][2])  # not reopened


class GuardTests(unittest.TestCase):
    def test_writes_only_to_issues_of_its_own_repository(self):
        calls = []
        gh = watch.Gh("acme-demo/app", run=lambda *a, **k: calls.append(a) or None)
        for path in ("repos/other/app/issues", "repos/acme-demo/app/rulesets", "repos/acme-demo/app/issues/x",
                     "repos/acme-demo/app/contents/a.txt", "orgs/acme-demo/members"):
            with self.assertRaises(watch.WatchError):
                gh.send("POST", path, {})
        self.assertEqual(calls, [])

    def test_bad_repository_name(self):
        with self.assertRaises(watch.WatchError):
            watch.Gh("not a repo")


class ActionFilesTests(unittest.TestCase):
    """The files people copy stay inside the rules: own token only, minimal permissions, no secrets."""
    root = Path(__file__).resolve().parent.parent

    def test_example_workflow(self):
        text = (self.root / "examples" / "ajar-watch.yml").read_text()
        code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
        self.assertIn("contents: read", code)
        self.assertIn("issues: write", code)
        for banned in ("secrets.", "pull_request_target", "actions/checkout", "pull_request:", "write-all",
                       "contents: write", "member"):
            self.assertNotIn(banned, code)
        for needed in ("branch_protection_rule", "workflow_dispatch", "schedule", ".github/workflows/**"):
            self.assertIn(needed, code)

    def test_action_has_no_secrets_and_no_inline_inputs_in_scripts(self):
        text = (self.root / "action.yml").read_text()
        self.assertNotIn("secrets.", text)
        self.assertNotIn("actions/checkout", text)
        self.assertIn("default: ${{ github.token }}", text)
        for block in text.split("run: |")[1:]:
            script = block.split("\n    - name:")[0]
            self.assertNotIn("${{", script)  # inputs reach scripts only through env

    def test_default_install_is_the_actions_own_checkout_not_main(self):
        text = (self.root / "action.yml").read_text()
        self.assertNotIn("main.zip", text)
        self.assertNotIn("archive/refs/heads", text)
        data = yaml.safe_load(text)
        self.assertEqual(data["inputs"]["ajar-source"]["default"], "")
        install = next(s for s in data["runs"]["steps"] if s["name"] == "Install Ajar")["run"]
        self.assertIn('"${AJAR_SOURCE:-$GITHUB_ACTION_PATH}"', install)
        self.assertNotIn("http", install)

    def test_example_is_pinned_text_not_main(self):
        text = (self.root / "examples" / "ajar-watch.yml").read_text()
        code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
        self.assertNotIn("ajar-dev/ajar@main", code)
        self.assertIn("ajar-dev/ajar@", code)


if __name__ == "__main__":
    unittest.main()
