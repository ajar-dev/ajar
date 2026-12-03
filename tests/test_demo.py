"""`ajar demo`: the video's scenario (ajar-dev/demo-sandbox before and after the fix) from recorded reads,
with no network, no gh and no token, printed exactly as `check` prints it, plus one line saying it is a demo."""
import contextlib
import io
import json
import re
import unittest
from pathlib import Path
from unittest import mock

from ajar import cli, demo

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "ajar" / "demo_data"


def run(args):
    out, err = io.StringIO(), io.StringIO()
    never = AssertionError("ajar demo must not run gh")
    with mock.patch("ajar.api.subprocess.run", side_effect=never), mock.patch.dict("os.environ", {}, clear=True), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(args)
    return code, out.getvalue(), err.getvalue()


def check_from_snapshot(name, *extra):
    """What `check --snapshot FILE` prints for the same recorded read."""
    code, out, err = run(["check", "--snapshot", str(DATA / f"{name}.json"), *extra])
    assert code == 0, err
    return out


class DemoTests(unittest.TestCase):
    def test_runs_with_no_network_no_gh_and_no_token(self):
        code, out, err = run(["demo"])  # gh would raise; tests/__init__.py refuses any HTTP request
        self.assertEqual((code, err), (0, ""))
        self.assertIn("RECOMMENDED NOW: triage", out)
        self.assertIn("RECOMMENDED NOW: write", out)

    def test_one_line_says_it_is_a_demo_with_recorded_data(self):
        _, out, _ = run(["demo"])
        first, *rest = out.splitlines()
        self.assertTrue(first.startswith("DEMO with recorded data: two saved reads of ajar-dev/demo-sandbox"))
        self.assertIn("no network, no token", first)
        self.assertFalse([line for line in rest if re.search(r"(?i)demo with|recorded|saved read", line)])

    def test_each_step_prints_exactly_what_check_prints(self):
        for extra in ([], ["--details"]):
            _, out, _ = run(["demo", *extra])
            body = out.split("\n", 1)[1]
            steps = re.split(r"\n\$ [^\n]*check ajar-dev/demo-sandbox[^\n]*\n", body)
            self.assertEqual(steps[0], "")
            self.assertEqual(steps[1:], [check_from_snapshot("before", *extra), check_from_snapshot("after", *extra)])
            commands = re.findall(r"(?m)^\$ .*$", out)
            self.assertEqual(len(commands), 2)
            self.assertIn("apply ajar-dev/demo-sandbox", commands[1])

    def test_before_write_reaches_the_release_secret_and_after_it_does_not(self):
        (_, before), (_, after) = demo.results("ajar")
        caps = lambda result: {c["id"]: c["status"] for c in result["roles"]["write"]["capabilities"]}
        self.assertEqual(before["recommendation"]["decision"], "harden_first")
        self.assertEqual(caps(before)["read_repo_secrets"], "yes")
        self.assertEqual(caps(before)["run_release_automation"], "yes")
        self.assertIn("reaches credentials with no approval step", before["summary"])
        self.assertEqual((after["recommendation"]["decision"], after["recommendation"]["recommended_now"]),
                         ("grant_now", "write"))
        self.assertEqual(caps(after)["read_repo_secrets"], "no")
        self.assertEqual(caps(after)["run_release_automation"], "no")
        for result in (before, after):
            self.assertEqual(result["unread"], [])  # read with admin: nothing unknown in the demo

    def test_recorded_reads_are_only_the_sandbox_and_name_nobody(self):
        for path in sorted(DATA.glob("*.json")):
            text = path.read_text(encoding="utf-8")
            data = json.loads(text)
            self.assertEqual(data["repo"]["full_name"], "ajar-dev/demo-sandbox")
            for endpoint in re.findall(r"GET /repos/([^/\"]+/[^/\"]+)", text):
                self.assertEqual(endpoint, "ajar-dev/demo-sandbox", path.name)
            self.assertNotRegex(text, r'(?i)"login"|murilo|gh[p]_|github_pat_|gho_|@[a-z0-9-]+\.[a-z]')
        self.assertEqual(sorted(p.name for p in DATA.glob("*.json")),
                         ["after.json", "before.json"])
        self.assertEqual(demo.repo(), "ajar-dev/demo-sandbox")

    def test_recorded_reads_ship_with_the_package(self):
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertRegex(pyproject, r'\[tool\.setuptools\.package-data\]\s*(#[^\n]*\n\s*)*ajar = \["demo_data/\*\.json"\]')
        self.assertEqual(demo.snapshot("before")["collected_at"], "2026-11-29T22:18:07Z")


if __name__ == "__main__":
    unittest.main()
