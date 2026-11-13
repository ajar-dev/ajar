"""The core as a library: called directly, with no command line in between.

A web version will call `ajar.core` the same way, with its own `get` for the API.
"""
import ast
import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

from ajar import core
from ajar.api import KIND_RATE, ApiResult, classify_failure
from tests.test_cli import AUTO, GOOD_LIMIT, MANUAL, ORG, RATE_LIMITED, ReplayGh, check_json, load
from tests.test_ajar import FakeApi

ROOT = Path(__file__).resolve().parent.parent
CORE_MODULES = ("api", "workflow_parser", "reader", "capabilities", "recommend", "output", "core",
                "apply", "write_api", "state")
TERMINAL_CALLS = {"print", "input", "exit", "quit", "breakpoint"}
TERMINAL_MODULES = {"argparse", "ajar.cli", "ajar.report", ".cli", ".report", "cli", "report"}


def fixture_get(repo):
    """A plain `get` built from a fixture, the way a web version would bring its own fetcher."""
    responses = load(repo)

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


def quietly(function, *args, **kwargs):
    """Call with stdout/stderr captured; fail on any output or SystemExit."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        result = function(*args, **kwargs)
    assert (out.getvalue(), err.getvalue()) == ("", ""), "the core wrote to the terminal"
    return result


def without_time(result):
    result = json.loads(json.dumps(result))
    result.pop("collected_at", None)
    result["snapshot"].pop("collected_at", None)
    return result


class CoreLibraryTests(unittest.TestCase):
    def test_core_gives_the_same_result_as_the_command(self):
        for repo in (AUTO, MANUAL, ORG):
            for intent in ("prepare-release", "review-only"):
                direct = quietly(core.check_repository, repo, intent, get=fixture_get(repo))
                self.assertTrue(direct["ok"])
                self.assertEqual(without_time(direct), without_time(check_json(repo, "--intent", intent)), repo)

    def test_core_runs_with_no_gh_process(self):
        with mock.patch("ajar.api.subprocess.run", side_effect=AssertionError("gh was called")):
            result = quietly(core.check_repository, AUTO, get=fixture_get(AUTO))
        self.assertEqual(result["recommendation"]["decision"], "harden_first")

    def test_progress_callback_is_optional_and_called_once(self):
        seen = []
        quietly(core.check_repository, ORG, get=fixture_get(ORG), on_read_start=seen.append)
        self.assertEqual(seen, [ORG])

    def test_failures_come_back_as_data(self):
        missing = quietly(core.check_repository, "acme-demo/nothing-here", get=FakeApi({"rate_limit": GOOD_LIMIT}))
        self.assertEqual((missing["ok"], missing["error"]["kind"], missing["error"]["exit_code"]),
                         (False, "not_found", core.EXIT_REPO))
        self.assertNotIn("roles", missing)
        invalid = quietly(core.check_repository, "not a repo", get=FakeApi({"rate_limit": GOOD_LIMIT}))
        self.assertEqual((invalid["error"]["kind"], invalid["error"]["exit_code"]), ("invalid_repository", core.EXIT_USAGE))
        limited = {"resources": {"core": {"remaining": 0, "reset": 1800000000}}}
        stopped = quietly(core.check_repository, ORG, get=FakeApi({"rate_limit": limited}))
        self.assertEqual((stopped["error"]["kind"], stopped["error"]["exit_code"]), (KIND_RATE, core.EXIT_RATE))

    def test_read_stopped_midway_is_data_too(self):
        with mock.patch("ajar.api.subprocess.run", ReplayGh(load(ORG), {f"repos/{ORG}/releases?per_page=100": RATE_LIMITED})):
            result = quietly(core.check_repository, ORG)
        self.assertEqual(result["error"]["kind"], KIND_RATE)
        self.assertNotIn("recommendation", result)

    def test_snapshot_in_result_out(self):
        saved = check_json(MANUAL)
        again = quietly(core.check_snapshot, saved["snapshot"], "prepare-release")
        self.assertEqual(again, saved)
        unreadable = quietly(core.check_snapshot, {"repo": None, "unread": [{"status": 404}]}, repo=MANUAL)
        self.assertEqual(unreadable["error"]["kind"], "not_found")

    def test_core_modules_have_no_terminal_code(self):
        for name in CORE_MODULES:
            tree = ast.parse((ROOT / "ajar" / f"{name}.py").read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    func = node.func
                    called = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
                    self.assertNotIn(called, TERMINAL_CALLS, f"{name}.py:{node.lineno}")
                if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "sys":
                    self.fail(f"{name}.py:{node.lineno} uses sys.{node.attr}")
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                        ["." * node.level + (node.module or "")]
                    for imported in names:
                        self.assertNotIn(imported, TERMINAL_MODULES, f"{name}.py:{node.lineno}")


if __name__ == "__main__":
    unittest.main()
