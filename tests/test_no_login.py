"""check without gh's login: GITHUB_TOKEN/GH_TOKEN, or no token at all (public data, 60 requests per hour).

No network: GitHub is a fake opener that answers from the recorded fixtures, as a visitor with no login
would get them (401 on what only admins read), and can run out of requests after N reads.
"""
import contextlib
import io
import json
import os
import re
import unittest
import urllib.error
from email.message import Message
from pathlib import Path
from unittest import mock

from ajar import access as access_mod
from ajar import cli
from ajar.api import KIND_AUTH, KIND_MISSING, KIND_NETWORK, KIND_RATE, ApiResult
from ajar.core import check_repository
from ajar.reader import read_repository
from ajar.report import render_check, render_short
from ajar.server import github_http
from ajar.server.github_http import API_ROOT, TokenGet

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
RESET = 1800000000  # 2027-01-15 08:00 UTC
# What GitHub answers 401 to a request with no login (each needs admin on the repository).
ADMIN_ONLY = re.compile(r"/(actions/secrets|actions/organization-secrets|actions/permissions|immutable-releases|"
                        r"branches/[^/]+/protection|environments/[^/]+/secrets)$")
SECRET = "ghp" "_" + "x" * 36  # a token-shaped value that must never be printed


def fixture(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


class _Response:
    def __init__(self, body, headers):
        self.status, self._body, self.headers = 200, json.dumps(body).encode(), headers

    def read(self, n=-1):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeGitHub:
    """An opener for TokenGet that answers from a fixture. `budget`: requests allowed before the rate limit."""

    def __init__(self, name, budget=None, logged_in=False):
        self.data, self.budget, self.logged_in = fixture(name), budget, logged_in
        self.sent, self.headers = 0, []

    def _error(self, url, status, message, headers=None):
        head = Message()
        for key, value in (headers or {}).items():
            head[key] = value
        return urllib.error.HTTPError(url, status, "error", head, io.BytesIO(json.dumps({"message": message}).encode()))

    def open(self, request, timeout=None):
        key = request.full_url[len(API_ROOT):]
        self.headers.append(dict(request.header_items()))
        if key == "rate_limit":  # free: GitHub does not count it
            left = 60 if self.budget is None else max(self.budget - self.sent, 0)
            return _Response({"resources": {"core": {"remaining": left, "reset": RESET}}}, Message())
        self.sent += 1
        if self.budget is not None and self.sent > self.budget:
            raise self._error(request.full_url, 403, "API rate limit exceeded for 203.0.113.9.",
                              {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(RESET)})
        if not self.logged_in and ADMIN_ONLY.search("/" + key.split("?")[0]):
            raise self._error(request.full_url, 401, "Requires authentication")
        answer = self.data["responses"].get(key)
        if answer is None or "body" not in answer:
            status = int(re.search(r"HTTP (\d+)", (answer or {}).get("stderr", "(HTTP 404)")).group(1))
            raise self._error(request.full_url, status, "Not Found" if status == 404 else "error")
        return _Response(answer["body"], Message())


class _Rejecting:
    def open(self, request, timeout=None):
        raise urllib.error.HTTPError(request.full_url, 401, "error", Message(), io.BytesIO(b'{"message": "Bad credentials"}'))


def anonymous(name, budget=None):
    github = FakeGitHub(name, budget)
    return TokenGet(None, opener=github, user_agent="ajar-cli"), github


def run(name, budget=None, mode="anonymous"):
    get, github = anonymous(name, budget)
    return check_repository(fixture(name)["repo"], get=get, access=mode), github


def statuses(result):
    return {(role, cap["id"]): cap["status"] for role, data in result["roles"].items()
            for cap in data.get("capabilities", [])}


class PickTests(unittest.TestCase):
    """Which way to GitHub: gh when logged in; else GITHUB_TOKEN/GH_TOKEN; else no token."""

    def gh(self, kind=None):
        return lambda path, **kw: ApiResult("GET /" + path, kind is None, data={}, status=200 if kind is None else None,
                                            kind=kind)

    def test_gh_logged_in_is_used_as_today(self):
        gh = self.gh()
        picked = access_mod.pick({"GITHUB_TOKEN": SECRET}, gh=gh)
        self.assertEqual((picked.mode, picked.get, picked.note), ("gh", gh, None))
        for kind in (KIND_NETWORK, KIND_RATE):  # the check itself reports these
            self.assertEqual(access_mod.pick({}, gh=self.gh(kind)).mode, "gh")

    def test_token_variable_without_gh_login(self):
        made = []
        http = lambda token, **kw: made.append(token) or "http-get"
        for kind in (KIND_MISSING, KIND_AUTH):
            for name in ("GITHUB_TOKEN", "GH_TOKEN"):
                picked = access_mod.pick({name: f" {SECRET} "}, gh=self.gh(kind), http=http)
                self.assertEqual((picked.mode, picked.variable, picked.get), ("token", name, "http-get"))
                self.assertIn(name, picked.note)
                self.assertNotIn(SECRET, picked.note)
                self.assertNotIn(SECRET, repr(picked))
        self.assertEqual(set(made), {SECRET})

    def test_no_token_at_all_is_anonymous(self):
        made = []
        http = lambda token, **kw: made.append(token) or "http-get"
        picked = access_mod.pick({"GITHUB_TOKEN": "  ", "GH_TOKEN": ""}, gh=self.gh(KIND_MISSING), http=http)
        self.assertEqual((picked.mode, made), ("anonymous", [None]))
        self.assertIn("60 requests per hour", picked.note)
        self.assertIn("gh auth login", picked.note)


class HttpReaderTests(unittest.TestCase):
    def test_no_authorization_header_without_a_token(self):
        get, github = anonymous("demo-autorelease")
        self.assertTrue(get("repos/ajar-dev/demo-autorelease").ok)
        self.assertNotIn("Authorization", github.headers[-1])
        with_token = FakeGitHub("demo-autorelease")
        TokenGet(SECRET, opener=with_token)("repos/ajar-dev/demo-autorelease")
        self.assertEqual(with_token.headers[-1]["Authorization"], f"Bearer {SECRET}")

    def test_401_with_no_login_is_an_unread_item_but_a_rejected_token_stops(self):
        get, _ = anonymous("demo-autorelease")
        result = get("repos/ajar-dev/demo-autorelease/actions/secrets?per_page=100")
        self.assertEqual((result.ok, result.status, result.kind), (False, 401, None))
        opener = FakeGitHub("demo-autorelease")
        rejected = TokenGet(SECRET, opener=opener, rejected="GitHub rejected the token in GH_TOKEN")
        result = rejected("repos/ajar-dev/demo-autorelease/actions/secrets?per_page=100")
        self.assertEqual((result.kind, result.error), (KIND_AUTH, "GitHub rejected the token in GH_TOKEN"))

    def test_rate_limit_keeps_the_reset_time(self):
        get, _ = anonymous("demo-autorelease", budget=0)
        result = get("repos/ajar-dev/demo-autorelease")
        self.assertEqual((result.kind, result.data), (KIND_RATE, {"reset": RESET}))


class AnonymousCheckTests(unittest.TestCase):
    def test_full_read_marks_what_needs_admin(self):
        result, github = run("demo-autorelease")
        self.assertTrue(result["ok"])
        self.assertLessEqual(github.sent, 60)
        no_login = [u for u in result["unread"] if u["status"] == 401]
        self.assertEqual(sorted(u["what"] for u in no_login), sorted(u["what"] for u in result["unread"]))
        self.assertTrue(no_login)
        for item in no_login:
            self.assertEqual(item["cause"], "no_login")
            self.assertIn("gh auth login", item["how_to_read"])
        short = render_short(result)
        self.assertIn("need admin to read (no login was used)", short)
        self.assertIn("HTTP 401, no login; needs admin to read", render_check(result))
        swap = next(c for c in result["roles"]["write"]["capabilities"] if c["id"] == "replace_release_assets")
        self.assertEqual((swap["status"], swap["unknown_reason"]), ("unknown", "needs_admin"))

    def test_the_same_answers_as_gh_where_both_could_read(self):
        """Every capability is what gh (logged in, admin) gives, or unknown: never something else."""
        logged = FakeGitHub("demo-autorelease", logged_in=True)
        with_login = check_repository("ajar-dev/demo-autorelease", get=TokenGet(SECRET, opener=logged), access="token")
        without, _ = run("demo-autorelease")
        for key, status in statuses(without).items():
            self.assertIn(status, (statuses(with_login)[key], "unknown"), key)

    def test_limit_mid_read_never_turns_an_unread_item_safe(self):
        for name in ("demo-autorelease", "synthetic-org", "demo-manual-release"):
            full, github = run(name)
            for budget in range(1, github.sent):
                cut, sent = run(name, budget)
                self.assertTrue(cut["ok"], (name, budget))
                self.assertEqual(sent.sent, budget + 1, "no request after the first limited one")
                limited = [u for u in cut["unread"] if u.get("limit")]
                self.assertTrue(limited, (name, budget))
                for key, status in statuses(cut).items():
                    self.assertIn(status, (statuses(full)[key], "unknown"), (name, budget, key))
                if cut["recommendation"]["decision"] != full["recommendation"]["decision"]:
                    self.assertIn(cut["recommendation"]["decision"], ("confirm_first", "no_role_confirmed"))
                self.assertIn("API limit", " ".join(render_short(cut).split()))

    def test_limit_text_says_how_to_fix_it(self):
        cut, _ = run("demo-autorelease", budget=3)
        item = next(u for u in cut["unread"] if u.get("limit"))
        self.assertEqual((item["cause"], item["reset"]), ("api_limit", RESET))
        short = render_short(cut)
        self.assertRegex(short, r"\d+ not read because GitHub's API limit ran out")
        self.assertIn("To read the rest: log in with gh auth login (or set GITHUB_TOKEN), or run the check again "
                      "after 08:00 UTC.", " ".join(short.split()))
        self.assertIn("unknown (API limit)", short)
        self.assertIn("API limit, not read", render_check(cut))

    def test_limit_before_the_repository_is_read_stops_with_a_short_message(self):
        for budget in (0,):
            result, _ = run("demo-autorelease", budget)
            self.assertFalse(result["ok"])
            error = result["error"]
            self.assertEqual((error["kind"], error["exit_code"]), ("rate_limited", 5))
            self.assertIn("(60 per hour) is used up", error["message"])
            self.assertIn("gh auth login (or set GITHUB_TOKEN)", error["message"])
            self.assertIn("08:00 UTC", error["message"])
            self.assertIn("'ajar demo' works offline", error["message"])

    def test_with_gh_a_limit_still_stops_the_read(self):
        get, _ = anonymous("demo-autorelease", budget=4)
        result = check_repository("ajar-dev/demo-autorelease", get=get, access="gh")
        self.assertEqual(result["error"]["kind"], "rate_limited")
        with self.assertRaises(Exception):
            read_repository("ajar-dev/demo-autorelease", get=anonymous("demo-autorelease", budget=4)[0])

    def test_private_or_missing_repository_says_no_login_was_used(self):
        result, _ = run("demo-autorelease")
        get, _ = anonymous("demo-autorelease")
        missing = check_repository("ajar-dev/nothing-here", get=get, access="anonymous")
        self.assertEqual(missing["error"]["exit_code"], 4)
        self.assertIn("no login was used", missing["error"]["message"])


class CliTests(unittest.TestCase):
    def run_cli(self, args, environ, github):
        out, err = io.StringIO(), io.StringIO()
        no_network = mock.patch.object(github_http._OPENER, "open",  # a request that escapes the fake fails
                                       side_effect=AssertionError("a real request to GitHub"))
        no_gh = mock.patch("ajar.api.subprocess.run", side_effect=FileNotFoundError(2, "No such file"))
        http = mock.patch("ajar.access.TokenGet", lambda token, **kw: TokenGet(token, opener=github, **kw))
        with no_network, no_gh, http, mock.patch.dict(os.environ, environ, clear=True), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(args)
        return code, out.getvalue(), err.getvalue()

    def test_without_gh_or_token_the_check_runs_and_says_so(self):
        github = FakeGitHub("demo-autorelease")
        code, out, err = self.run_cli(["check", "ajar-dev/demo-autorelease"], {}, github)
        self.assertEqual(code, 0, err)
        self.assertIn("gh is not installed (cli.github.com) and no GITHUB_TOKEN is set", err)
        self.assertIn("RECOMMENDED NOW: triage", out)
        self.assertIn("need admin to read (no login was used)", out)
        self.assertTrue(all("Authorization" not in h for h in github.headers))

    def test_token_from_the_environment_is_used_and_never_printed(self):
        github = FakeGitHub("demo-autorelease", logged_in=True)
        code, out, err = self.run_cli(["check", "ajar-dev/demo-autorelease", "--json"], {"GH_TOKEN": SECRET}, github)
        self.assertEqual(code, 0, err)
        self.assertIn("reading with the token in GH_TOKEN", err)
        self.assertNotIn(SECRET, out + err)
        self.assertTrue(all(h.get("Authorization") == f"Bearer {SECRET}" for h in github.headers))
        self.assertEqual(json.loads(out)["recommendation"]["decision"], "harden_first")

    def test_rejected_token_names_the_variable_not_the_value(self):
        github = FakeGitHub("demo-autorelease", logged_in=True)
        rejecting = lambda token, **kw: TokenGet(token, opener=_Rejecting(), **kw)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("ajar.api.subprocess.run", side_effect=FileNotFoundError(2, "No such file")), \
                mock.patch("ajar.access.TokenGet", rejecting), mock.patch.dict(os.environ, {"GITHUB_TOKEN": SECRET},
                                                                              clear=True), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["check", "ajar-dev/demo-autorelease"])
        self.assertEqual(code, 3)
        self.assertIn("GitHub rejected the token in GITHUB_TOKEN (HTTP 401)", err.getvalue())
        self.assertNotIn(SECRET, out.getvalue() + err.getvalue())

    def test_limit_used_up_is_a_short_message_and_exit_5(self):
        code, out, err = self.run_cli(["check", "ajar-dev/demo-autorelease"], {}, FakeGitHub("demo-autorelease", 0))
        self.assertEqual(code, 5)
        self.assertNotIn("Traceback", out + err)
        self.assertEqual(len(err.strip().splitlines()), 2)  # the note and the message


if __name__ == "__main__":
    unittest.main()
