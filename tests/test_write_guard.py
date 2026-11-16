"""The write guard (`write_api.check_write`) is an exact allow-list: method + whole path, nothing wider.

The allowed forms are the ones `apply` and `undo` send (ajar/apply.py: `_ruleset_step`, `_environment_step`,
`_immutable_step`, `execute`, `plan_undo`). Anything else is refused before it reaches `gh`.
"""
import re
import unittest
from pathlib import Path

from ajar.write_api import WriteRefused, check_write
from tests import SANDBOX

ROOT = Path(__file__).resolve().parent.parent
R = f"repos/{SANDBOX}"

ALLOWED = (
    ("POST", f"{R}/rulesets"),
    ("PUT", f"{R}/rulesets/12345"),
    ("DELETE", f"{R}/rulesets/12345"),
    ("PUT", f"{R}/environments/release"),
    ("DELETE", f"{R}/environments/release"),
    ("PUT", f"{R}/environments/my%20env.v2"),
    ("POST", f"{R}/environments/release/deployment-branch-policies"),
    ("DELETE", f"{R}/environments/release/deployment-branch-policies/678"),
    ("PUT", f"{R}/immutable-releases"),
    ("DELETE", f"{R}/immutable-releases"),
)

REFUSED = (
    # The case from the review: the first segment is on the list, the rest is not.
    ("PUT", f"{R}/environments/release/secrets/X"),
    ("DELETE", f"{R}/environments/release/secrets/X"),
    ("PUT", f"{R}/environments/release/variables/X"),
    ("DELETE", f"{R}/environments/release/variables/X"),
    ("PUT", f"{R}/rulesets/1/anything"),
    ("DELETE", f"{R}/rulesets/1/anything"),
    ("PUT", f"{R}/rulesets/%2e%2e/actions/secrets/X"),
    ("PUT", f"{R}/rulesets/%2E%2E/actions/secrets/X"),
    ("PUT", f"{R}/environments/release/actions/anything"),
    ("PUT", f"{R}/environments/secrets"),
    ("PUT", f"{R}/environments/variables"),
    # Right method, wrong shape.
    ("PUT", f"{R}/rulesets"),
    ("POST", f"{R}/rulesets/12345"),
    ("PATCH", f"{R}/rulesets/12345"),
    ("PUT", f"{R}/rulesets/abc"),
    ("PUT", f"{R}/rulesets/"),
    ("PUT", f"{R}/environments"),
    ("PUT", f"{R}/environments/"),
    ("POST", f"{R}/environments/release"),
    ("PUT", f"{R}/environments/release/deployment-branch-policies"),
    ("POST", f"{R}/environments/release/deployment-branch-policies/678"),
    ("DELETE", f"{R}/environments/release/deployment-branch-policies"),
    ("DELETE", f"{R}/environments/release/deployment-branch-policies/x"),
    ("POST", f"{R}/immutable-releases"),
    ("PUT", f"{R}/immutable-releases/x"),
    ("PUT", f"{R}/rulesets/12345\n"),
    # Dots, encoded dots, encoded separators.
    ("PUT", f"{R}/environments/."),
    ("PUT", f"{R}/environments/%2e"),
    ("PUT", f"{R}/environments/%2E%2e"),
    ("DELETE", f"{R}/rulesets/1/%2e%2e/%2e%2e/x"),
    ("PUT", f"{R}/immutable-releases?x=%2e%2E"),
    ("PUT", f"{R}/environments/x%2fsecrets%2fy"),
    ("PUT", f"{R}/environments/x%5csecrets"),
    ("PUT", f"{R}/environments/x%252e"),
    ("PUT", f"{R}/rulesets/1/../../x"),
    # Not this repository, not a repository path, no slash.
    ("PUT", "repos/O/R"),
    ("PUT", "repos/O/R/rulesets"),
    ("PUT", f"repos/{SANDBOX}"),
    ("DELETE", f"repos/{SANDBOX}"),
    ("POST", "repos/ajar-dev/demo-autorelease/rulesets"),
    ("PUT", "repos/ajar-dev/demo-autorelease/environments/release"),
    ("POST", "orgs/ajar-dev/rulesets"),
    ("POST", f"/{R}/rulesets"),
    # Not writes.
    ("GET", f"{R}/rulesets"),
    ("GET", f"{R}/environments/release"),
    ("HEAD", f"{R}/rulesets"),
    ("get", f"{R}/rulesets"),
)


class AllowListTests(unittest.TestCase):
    def test_every_form_apply_and_undo_send_is_allowed(self):
        for method, path in ALLOWED:
            with self.subTest(method=method, path=path):
                check_write(SANDBOX, method, path)

    def test_a_query_is_refused_even_on_an_allowed_path(self):
        # No write that `apply` or `undo` sends has a query (`?per_page=100` is only on reads).
        for method, path in ALLOWED:
            for query in ("?x=1", "?", "?per_page=100"):
                with self.subTest(method=method, path=path + query), self.assertRaisesRegex(WriteRefused, "query"):
                    check_write(SANDBOX, method, path + query)
        with self.assertRaises(WriteRefused):
            check_write(SANDBOX, "PUT", f"{R}/environments/release/secrets/X?x=1")

    def test_everything_else_is_refused(self):
        for method, path in REFUSED:
            with self.subTest(method=method, path=path), self.assertRaises(WriteRefused):
                check_write(SANDBOX, method, path)

    def test_a_refusal_never_names_a_form_as_allowed(self):
        for method, path in REFUSED:
            with self.subTest(method=method, path=path):
                try:
                    check_write(SANDBOX, method, path)
                except WriteRefused as refused:
                    self.assertTrue(str(refused).startswith(("refused:", "not a write method")), str(refused))

    def test_encoded_dot_is_refused_by_its_own_check_in_any_position_and_case(self):
        for path in (f"{R}/rulesets/%2e", f"{R}/rulesets/%2E", f"{R}/rulesets/1%2e", f"{R}/environments/%2e%2E",
                     f"{R}/environments/a%2Eb", f"{R}/rulesets?q=%2e", f"{R}/environments/release/%2e/x"):
            with self.subTest(path=path), self.assertRaisesRegex(WriteRefused, "encoded dot"):
                check_write(SANDBOX, "PUT", path)

    def test_encoded_separators_are_refused_by_their_own_check(self):
        for path in (f"{R}/environments/a%2fb", f"{R}/environments/a%2Fb", f"{R}/environments/a%5Cb",
                     f"{R}/environments/a%25b"):
            with self.subTest(path=path), self.assertRaisesRegex(WriteRefused, "encoded slash"):
                check_write(SANDBOX, "PUT", path)

    def test_the_other_repository_stays_refused_under_the_write_only_to_guard(self):
        with self.assertRaises(WriteRefused):
            check_write("ajar-dev/demo-autorelease", "POST", "repos/ajar-dev/demo-autorelease/rulesets")


class SourceTests(unittest.TestCase):
    """Nothing in the package sends a write except through write_api.py (and `guarded`, in apply and cli)."""

    FORWARDING = (
        re.compile(r"from \.write_api import [\w, ]*\bgh_send\b[\w, ]*"),  # apply.py: the import
        re.compile(r"def sender\(repo: str, send=gh_send\):"),            # apply.py: `sender` = guarded(repo, gh_send)
    )

    def test_no_write_command_outside_write_api(self):
        files = [p for p in (ROOT / "ajar").rglob("*.py") if p.name != "write_api.py"]
        self.assertTrue(any(p.name == "apply.py" for p in files))
        send_lines = 0
        for path in files:
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
                where = f"{path.relative_to(ROOT)}:{number}: {line.strip()}"
                self.assertNotIn("gh api -X", line, where)
                # `["gh", "api", "-X", METHOD, ...]` is fine only for GET (ajar/api.py).
                self.assertIsNone(re.search(r'"-X"\s*,\s*(?!"GET"|\s)', line), where)
                if "gh_send" in line:
                    send_lines += 1
                    self.assertEqual(path.name, "apply.py", where)
                    self.assertTrue(any(f.fullmatch(line.strip()) for f in self.FORWARDING), where)
        self.assertEqual(send_lines, 2, "apply.py: the import and `sender`, nothing else")

    def test_sender_is_the_guarded_forward(self):
        text = (ROOT / "ajar" / "apply.py").read_text(encoding="utf-8")
        self.assertIn("def sender(repo: str, send=gh_send):\n    return guarded(repo, send)", text)

    def test_cli_sends_only_through_sender(self):
        text = (ROOT / "ajar" / "cli.py").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"\bap\.sender\(", text)), 2)
        self.assertNotIn("write_api", text)


if __name__ == "__main__":
    unittest.main()
