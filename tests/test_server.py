"""Web server, with no network: validation, cache, limits, error mapping and no token in any reply.

Needs the `server` extra (FastAPI). Without it these tests are skipped: run the suite with
`.venv/bin/python -m unittest discover -s tests -t .` to include them.
"""
import io
import json
import logging
import os
import threading
import time
import unittest
from unittest import mock
import urllib.error
from email.message import Message

from ajar import core
from ajar.api import KIND_AUTH, KIND_NETWORK, KIND_RATE, ApiResult
from ajar.output import build_error
from tests.test_cli import AUTO, MANUAL, GOOD_LIMIT
from tests.test_core import fixture_get

try:
    from fastapi.testclient import TestClient

    from ajar.server import app as server
    from ajar.server.github_http import QueryTimeout, TokenGet, public_only
except ImportError:  # the `server` extra is not installed
    server = None

FAKE_TOKEN = "not-a-real-token-test-value-only"


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def ok_result(repo="acme-demo/widgets", visibility="public"):
    return {"schema_version": 1, "ok": True, "repository": {"full_name": repo, "visibility": visibility},
            "roles": {}, "unread": []}


def settle(client, response, wait=30.0):  # only how long a broken job is waited for (5 s was tight under load)
    """The final answer for a reply that may be "pending": follow its job id on /api/job/<id> until it ends."""
    end = time.monotonic() + wait
    while response.status_code == 202 and response.json().get("pending"):
        if time.monotonic() > end:
            raise AssertionError("the job never finished")
        time.sleep(0.002)
        response = client.get(f"/api/job/{response.json()['job']}")
    return response


class Recorder:
    """A fake `check` that records calls and returns what it is told."""

    def __init__(self, answer=None):
        self.calls = []
        self.answer = answer or (lambda repo, intent: ok_result(repo))

    def __call__(self, repo, intent, token, deadline):
        self.calls.append((repo, intent, token))
        return self.answer(repo, intent)


@unittest.skipIf(server is None, "the server extra (fastapi) is not installed")
class ServerTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.responses = []

    def make(self, check=None, token=FAKE_TOKEN, **kwargs):
        self.check = check or Recorder()
        kwargs.setdefault("clock", self.clock)
        app = server.create_app(token=token, check=self.check, **kwargs)
        return app

    def client(self, app, ip="203.0.113.1"):
        return TestClient(app, client=(ip, 50000), raise_server_exceptions=False)

    def get(self, client, url, **kwargs):
        """The final answer: a check that started in the background is followed to its end."""
        response = settle(client, client.get(url, **kwargs))
        self.responses.append(response)
        return response

    def tearDown(self):
        # No reply in any test carries the token, in the body or a header.
        for response in self.responses:
            self.assertNotIn(FAKE_TOKEN, response.text)
            self.assertNotIn(FAKE_TOKEN, json.dumps(dict(response.headers)))

    # Input validation
    def test_repository_format(self):
        good = ["ajar-dev/demo-autorelease", "a/b", "A1/.github", "x-y/re.po_name-1", "o" * 39 + "/r"]
        bad = [None, "", "a", "a/b/c", "/b", "a/", "-a/b", "a-/b", "a_b/c", "a b/c", "a/b c", "a/.", "a/..",
               "o" * 40 + "/r", "a/" + "r" * 101, "a/b?x=1", "a/b#x", "a\\b", "../etc", "a/%2e%2e", "ä/b", "a/b\n"]
        for value in good:
            self.assertEqual(server.valid_repo(value), value, value)
        for value in bad:
            self.assertIsNone(server.valid_repo(value), value)

    def test_invalid_input_is_400_with_a_short_message(self):
        client = self.client(self.make())
        cases = [
            ("/api/check?intent=prepare-release", "invalid_repository"),
            ("/api/check?repo=a/b/c&intent=prepare-release", "invalid_repository"),
            ("/api/check?repo=..%2Fx&intent=prepare-release", "invalid_repository"),
            ("/api/check?repo=a/b", "invalid_intent"),
            ("/api/check?repo=a/b&intent=publish", "invalid_intent"),
            ("/api/check?repo=a/b&intent=PREPARE-RELEASE", "invalid_intent"),
        ]
        for url, kind in cases:
            response = self.get(client, url)
            self.assertEqual(response.status_code, 400, url)
            body = response.json()
            self.assertEqual(body["ok"], False)
            self.assertEqual(body["error"]["kind"], kind)
            self.assertLess(len(body["error"]["message"]), 80)
        self.assertEqual(self.check.calls, [])

    def test_only_get(self):
        client = self.client(self.make())
        response = client.post("/api/check?repo=a/b&intent=prepare-release")
        self.assertEqual(response.status_code, 405)
        self.assertEqual(self.check.calls, [])

    def test_health_says_only_ok(self):
        response = self.get(self.client(self.make()), "/api/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_success_returns_the_core_result_unchanged(self):
        for repo in (AUTO, MANUAL):
            for intent in ("prepare-release", "review-only"):
                expected = core.check_repository(repo, intent, get=fixture_get(repo))
                app = self.make(check=lambda r, i, t, d: core.check_repository(r, i, get=public_only(fixture_get(r), r)))
                response = self.get(self.client(app), f"/api/check?repo={repo}&intent={intent}")
                self.assertEqual(response.status_code, 200)
                got = response.json()
                for item in (got, expected):
                    item.pop("collected_at", None)
                    item["snapshot"].pop("collected_at", None)
                self.assertEqual(got, json.loads(json.dumps(expected)))

    # Cache
    def test_cache_by_repo_and_intent_for_ten_minutes(self):
        client = self.client(self.make())
        url = "/api/check?repo=acme-demo/widgets&intent=prepare-release"
        first = self.get(client, url)
        second = self.get(client, url.replace("acme-demo/widgets", "ACME-demo/Widgets"))
        self.assertEqual(first.json(), second.json())
        self.assertEqual(len(self.check.calls), 1)
        self.get(client, url.replace("prepare-release", "review-only"))
        self.assertEqual(len(self.check.calls), 2)
        self.clock.now += 599
        self.get(client, url)
        self.assertEqual(len(self.check.calls), 2)
        self.clock.now += 2
        self.get(client, url)
        self.assertEqual(len(self.check.calls), 3)

    def test_transient_failures_are_not_cached(self):
        for kind in ("rate_limited", "network", "gh_error"):
            check = Recorder(lambda r, i, kind=kind: build_error(kind, "x", 5, r))
            client = self.client(self.make(check=check))
            for _ in range(2):
                self.get(client, "/api/check?repo=a/b&intent=prepare-release")
            self.assertEqual(len(check.calls), 2, kind)

    def test_not_found_is_cached(self):
        check = Recorder(lambda r, i: build_error("not_found", "x", 4, r))
        client = self.client(self.make(check=check))
        for _ in range(2):
            self.assertEqual(self.get(client, "/api/check?repo=a/b&intent=prepare-release").status_code, 404)
        self.assertEqual(len(check.calls), 1)

    # Limits
    def test_per_ip_limit(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AJAR_PER_IP_LIMIT", None)
            app = self.make()
        client = self.client(app, "198.51.100.7")
        for n in range(30):
            self.assertEqual(self.get(client, f"/api/check?repo=a/r{n}&intent=prepare-release").status_code, 200)
        blocked = self.get(client, "/api/check?repo=a/other&intent=prepare-release")
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked.json()["error"]["kind"], "too_many_requests")
        self.assertEqual(blocked.json()["error"]["message"], server.MESSAGES["too_many_requests"])
        self.assertEqual(blocked.headers.get("Retry-After"), "60")
        # Cached and invalid requests do not count and still answer; another address is not affected.
        self.assertEqual(self.get(client, "/api/check?repo=a/r0&intent=prepare-release").status_code, 200)
        self.assertEqual(self.get(client, "/api/check?repo=a/b/c&intent=prepare-release").status_code, 400)
        self.assertEqual(self.get(self.client(app, "198.51.100.8"), "/api/check?repo=a/other&intent=prepare-release").status_code, 200)
        self.clock.now += 61
        self.assertEqual(self.get(client, "/api/check?repo=a/other2&intent=prepare-release").status_code, 200)
        self.assertEqual(len(self.check.calls), 32)

    def test_per_ip_limit_counts_only_reads_and_comes_from_the_environment(self):
        with mock.patch.dict(os.environ, {"AJAR_PER_IP_LIMIT": "2"}):
            app = self.make()
        client = self.client(app, "198.51.100.9")
        self.assertEqual(self.get(client, "/api/check?repo=a/p0&intent=prepare-release").status_code, 200)
        for _ in range(5):  # cache hits: never counted
            self.assertEqual(self.get(client, "/api/check?repo=a/p0&intent=prepare-release").status_code, 200)
        self.clock.now += 20
        self.assertEqual(self.get(client, "/api/check?repo=a/p1&intent=prepare-release").status_code, 200)
        blocked = self.get(client, "/api/check?repo=a/p2&intent=prepare-release")
        self.assertEqual((blocked.status_code, blocked.json()["error"]["kind"]), (429, "too_many_requests"))
        self.assertEqual(blocked.headers.get("Retry-After"), "40")  # the first read leaves the window in 40 s
        self.assertEqual(len(self.check.calls), 2)

    def test_daily_limit_by_utc_day(self):
        wall = Clock()
        wall.now = 1_700_000_000.0 - 1_700_000_000.0 % 86400 + 86400 - 100  # 100 s before 00:00 UTC
        with mock.patch.dict(os.environ, {"AJAR_DAILY_LIMIT": "3"}):
            app = self.make(wall_clock=wall)
        for n in range(3):
            client = self.client(app, f"10.3.{n}.1")
            self.assertEqual(self.get(client, f"/api/check?repo=a/d{n}&intent=prepare-release").status_code, 200)
        client = self.client(app, "10.3.9.1")
        blocked = self.get(client, "/api/check?repo=a/d9&intent=prepare-release")
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked.json()["error"], {"kind": "daily_limit", "message": server.MESSAGES["daily_limit"]})
        self.assertEqual(blocked.headers.get("Retry-After"), "100")
        self.assertLess(len(server.MESSAGES["daily_limit"]), 80)
        # A cache hit still answers and is not counted; the blocked check counted nowhere.
        self.assertEqual(self.get(client, "/api/check?repo=a/d1&intent=prepare-release").status_code, 200)
        self.assertEqual(len(self.check.calls), 3)
        # The hourly window has room, but the day does not, even an hour later.
        self.clock.now += 3601
        wall.now += 50
        self.assertEqual(self.get(client, "/api/check?repo=a/d9&intent=prepare-release").json()["error"]["kind"], "daily_limit")
        wall.now += 51  # past 00:00 UTC: a new day
        self.assertEqual(self.get(client, "/api/check?repo=a/d9&intent=prepare-release").status_code, 200)
        self.assertEqual(len(self.check.calls), 4)

    def test_daily_limit_default_is_1000(self):
        wall = Clock()
        wall.now = 1_700_000_000.0 - 1_700_000_000.0 % 86400 + 10
        with mock.patch.dict(os.environ, {}, clear=False):
            for name in ("AJAR_DAILY_LIMIT", "AJAR_HOURLY_LIMIT", "AJAR_PER_IP_LIMIT"):
                os.environ.pop(name, None)
            app = self.make(wall_clock=wall, global_limit=100000, ip_limit=100000)
        client = self.client(app)
        for n in range(1000):
            self.assertEqual(self.get(client, f"/api/check?repo=a/x{n}&intent=prepare-release").status_code, 200)
        self.assertEqual(client.get("/api/check?repo=a/x-last&intent=prepare-release").json()["error"]["kind"], "daily_limit")

    def test_hourly_limit_answers_with_retry_after(self):
        app = self.make(global_limit=1)
        self.assertEqual(self.get(self.client(app, "10.4.0.1"), "/api/check?repo=a/h0&intent=prepare-release").status_code, 200)
        self.clock.now += 600
        blocked = self.get(self.client(app, "10.4.0.2"), "/api/check?repo=a/h1&intent=prepare-release")
        self.assertEqual((blocked.status_code, blocked.json()["error"]["kind"]), (429, "busy"))
        self.assertEqual(blocked.headers.get("Retry-After"), "3000")

    def test_new_limits_bad_values_use_the_default_and_warn(self):
        for name, read, default in (("AJAR_PER_IP_LIMIT", server.per_ip_limit, 30),
                                    ("AJAR_DAILY_LIMIT", server.daily_limit, 1000)):
            self.assertEqual(read(None), default, name)
            self.assertEqual(read(" 7 "), 7, name)
            for bad in ("", "  ", "0", "-5", "abc", "1.5", "1e9", "²"):
                with self.assertLogs("ajar.server", level="WARNING") as logs:
                    self.assertEqual(read(bad), default, (name, bad))
                self.assertIn(name, logs.output[0])
            # And the server starts with the default.
            with mock.patch.dict(os.environ, {name: "nope"}), self.assertLogs("ajar.server", level="WARNING"):
                app = self.make()
            self.assertEqual(self.get(self.client(app), "/api/check?repo=a/v&intent=prepare-release").status_code, 200)

    def test_global_limit_counts_only_reads_from_github(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AJAR_HOURLY_LIMIT", None)
            app = self.make()
        for n in range(200):
            client = self.client(app, f"10.0.{n // 10}.1")
            self.assertEqual(self.get(client, f"/api/check?repo=a/r{n}&intent=prepare-release").status_code, 200)
        client = self.client(app, "10.9.9.9")
        blocked = self.get(client, "/api/check?repo=a/new&intent=prepare-release")
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked.json()["error"]["kind"], "busy")
        self.assertEqual(self.get(client, "/api/check?repo=a/r5&intent=prepare-release").status_code, 200)  # cached
        self.assertEqual(len(self.check.calls), 200)
        self.clock.now += 3601
        self.assertEqual(self.get(client, "/api/check?repo=a/new&intent=prepare-release").status_code, 200)

    def test_global_limit_comes_from_the_environment(self):
        with mock.patch.dict(os.environ, {"AJAR_HOURLY_LIMIT": "3"}):
            app = self.make()
        for n in range(3):
            client = self.client(app, f"10.1.{n}.1")
            self.assertEqual(self.get(client, f"/api/check?repo=a/e{n}&intent=prepare-release").status_code, 200)
        blocked = self.get(self.client(app, "10.1.9.1"), "/api/check?repo=a/e9&intent=prepare-release")
        self.assertEqual((blocked.status_code, blocked.json()["error"]["kind"]), (429, "busy"))
        self.assertEqual(len(self.check.calls), 3)

    def test_token_comes_from_the_environment_or_the_local_env_file(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / "env"
            self.assertIsNone(server.server_token({}, env_file))  # no file: no token
            env_file.write_text(f"GENHACKS_ANTHROPIC_KEY=other\nexport AJAR_GITHUB_TOKEN='{FAKE_TOKEN}'\n")
            env_file.chmod(0o600)
            self.assertEqual(server.server_token({}, env_file), FAKE_TOKEN)
            self.assertEqual(server.server_token({"AJAR_GITHUB_TOKEN": " from-env "}, env_file), "from-env")
            self.assertEqual(server.server_token({"AJAR_GITHUB_TOKEN": "  "}, env_file), FAKE_TOKEN)
            env_file.chmod(0o644)  # readable by others: refused, and the log never shows the value
            with self.assertLogs("ajar.server", level="WARNING") as logs:
                self.assertIsNone(server.server_token({}, env_file))
            self.assertNotIn(FAKE_TOKEN, "\n".join(logs.output))
            env_file.write_text("GENHACKS_ANTHROPIC_KEY=other\n")
            env_file.chmod(0o600)
            with self.assertLogs("ajar.server", level="WARNING"):
                self.assertIsNone(server.server_token({}, env_file))

    def test_root_app_py_is_built_like_python_m_ajar_server(self):
        # `uvicorn app:app` (root app.py) and `python -m ajar.server` both use create_app_from_env:
        # token from server_token(), hourly limit from AJAR_HOURLY_LIMIT, same limits and cache.
        import importlib
        import sys
        recorder, real_create = Recorder(), server.create_app

        def spy(**kwargs):
            return real_create(check=recorder, clock=self.clock, **kwargs)

        sys.modules.pop("app", None)
        with mock.patch.object(server, "server_token", return_value=FAKE_TOKEN), \
                mock.patch.object(server, "create_app", side_effect=spy), \
                mock.patch.dict(os.environ, {"AJAR_HOURLY_LIMIT": "2"}):
            root = importlib.import_module("app")
        sys.modules.pop("app", None)
        client = self.client(root.app)
        for n in range(2):
            self.assertEqual(self.get(client, f"/api/check?repo=a/f{n}&intent=prepare-release").status_code, 200)
        blocked = self.get(self.client(root.app, "10.2.0.1"), "/api/check?repo=a/f9&intent=prepare-release")
        self.assertEqual((blocked.status_code, blocked.json()["error"]["kind"]), (429, "busy"))
        self.assertEqual([call[2] for call in recorder.calls], [FAKE_TOKEN, FAKE_TOKEN])
        with mock.patch.object(server, "server_token", return_value=None), \
                mock.patch.dict(os.environ, {"AJAR_GITHUB_TOKEN": ""}), \
                self.assertLogs("ajar.server", level="WARNING"):
            app = server.create_app_from_env()
        self.assertEqual(self.get(self.client(app), "/api/check?repo=a/b&intent=prepare-release").status_code, 503)

    def test_hourly_limit_default_and_bad_values(self):
        self.assertEqual(server.GLOBAL_LIMIT, 200)
        self.assertEqual(server.hourly_limit(None), 200)
        self.assertEqual(server.hourly_limit(""), 200)
        self.assertEqual(server.hourly_limit(" 50 "), 50)
        with self.assertLogs("ajar.server", level="WARNING"):
            for bad in ("0", "-5", "abc", "1.5", "1e9", "²"):
                self.assertEqual(server.hourly_limit(bad), 200, bad)

    # Error mapping
    def test_core_errors_become_short_public_errors(self):
        cases = {
            "not_found": (404, "not_found"), "forbidden": (403, "forbidden"),
            "no_default_branch": (422, "no_default_branch"), "rate_limited": (503, "rate_limited"),
            "gh_not_logged_in": (503, "gh_not_logged_in"), "network": (502, "github_unreachable"),
            "gh_missing": (500, "internal_error"), "gh_outdated": (500, "internal_error"),
            "gh_error": (500, "internal_error"), "invalid_repository": (400, "invalid_repository"),
        }
        for core_kind, (status, kind) in cases.items():
            message = f"Repository a/b failed at /srv/app/ajar/core.py with {FAKE_TOKEN}"
            check = Recorder(lambda r, i, k=core_kind: build_error(k, message, 4, r, [{"endpoint": "GET /x"}]))
            response = self.get(self.client(self.make(check=check)), "/api/check?repo=a/b&intent=prepare-release")
            self.assertEqual(response.status_code, status, core_kind)
            self.assertEqual(response.json(), {"schema_version": 1, "ok": False,
                                               "error": {"kind": kind, "message": server.MESSAGES[kind]}})
            self.assertNotIn("/home/", response.text)

    def test_not_found_message(self):
        check = Recorder(lambda r, i: build_error("not_found", "x", 4, r))
        response = self.get(self.client(self.make(check=check)), "/api/check?repo=a/b&intent=prepare-release")
        self.assertEqual(response.json()["error"]["message"], "Repository not found or not public.")

    def test_a_result_that_is_not_public_is_not_returned(self):
        for visibility in ("private", "internal", None):
            check = Recorder(lambda r, i, v=visibility: ok_result(r, v))
            response = self.get(self.client(self.make(check=check)), "/api/check?repo=a/b&intent=prepare-release")
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json()["error"]["kind"], "not_found")

    def test_exception_is_logged_without_token_and_hidden_from_reply(self):
        def boom(repo, intent):
            raise RuntimeError(f"failure at /srv/app/ajar/reader.py token={FAKE_TOKEN}")
        app = self.make(check=Recorder(boom))
        with self.assertLogs("ajar.server", level="ERROR") as logs:
            response = self.get(self.client(app), "/api/check?repo=a/b&intent=prepare-release")
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["error"]["kind"], "internal_error")
        for text in ("Traceback", "reader.py", "/home/", "RuntimeError"):
            self.assertNotIn(text, response.text)
        logged = "\n".join(logs.output)
        self.assertIn("RuntimeError", logged)
        self.assertNotIn(FAKE_TOKEN, logged)

    def test_timeout(self):
        """Real clock, 0.2 s limit. The check stays inside until the test has its answer, so the limit is always
        what ends it: with a fixed sleep(1), a test thread held for more than 0.8 s on a loaded machine polled
        only after the check had answered, and got 200 (30/11/2026)."""
        release = threading.Event()
        self.addCleanup(release.set)

        def slow(repo, intent):
            release.wait(60)  # longer than settle() waits; the cleanup lets it go
            return ok_result(repo)
        app = self.make(check=Recorder(slow), clock=time.monotonic, query_timeout=0.2)
        response = self.get(self.client(app), "/api/check?repo=a/b&intent=prepare-release")
        self.assertEqual(response.status_code, 504)
        self.assertEqual(response.json()["error"]["kind"], "timeout")
        self.assertFalse(release.is_set())  # the check was still inside: the time limit gave the 504

    def test_query_timeout_from_the_reader(self):
        def stop(repo, intent):
            raise QueryTimeout()
        response = self.get(self.client(self.make(check=Recorder(stop))), "/api/check?repo=a/b&intent=prepare-release")
        self.assertEqual(response.status_code, 504)

    def test_without_a_token_nothing_is_read(self):
        app = self.make(token="")
        response = self.get(self.client(app), "/api/check?repo=a/b&intent=prepare-release")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["kind"], "gh_not_logged_in")
        self.assertEqual(self.check.calls, [])

    def test_the_token_reaches_the_check_only(self):
        self.get(self.client(self.make()), "/api/check?repo=a/b&intent=prepare-release")
        self.assertEqual(self.check.calls, [("a/b", "prepare-release", FAKE_TOKEN)])

    # Site and headers
    def test_site_is_served_and_nothing_else(self):
        client = self.client(self.make())
        index = self.get(client, "/")
        self.assertEqual(index.status_code, 200)
        self.assertIn("<title>Ajar", index.text)
        for path in ("/js/app.js", "/js/config.js", "/css/site.css", "/data/panel.json", "/mock/demo-autorelease.json"):
            self.assertEqual(self.get(client, path).status_code, 200, path)
        for path in ("/package.json", "/package-lock.json", "/README.md", "/tests/motion.test.mjs", "/tools/pack-sprites.py",
                     "/docs", "/redoc", "/openapi.json", "/js/../../../README.md", "/js/%2e%2e/%2e%2e/%2e%2e/README.md"):
            self.assertEqual(self.get(client, path).status_code, 404, path)

    # Site cache (blue/green slot swap + Cloudflare: docs/deploy.md, "Cache do site")
    def test_index_revalidates_and_loads_versioned_paths(self):
        app = self.make()
        version = app.state.site_version
        client = self.client(app)
        for path in ("/", "/index.html"):
            page = self.get(client, path)
            self.assertEqual(page.status_code, 200)
            self.assertEqual(page.headers["cache-control"], "no-cache", path)
            self.assertIn(f'src="/v/{version}/js/app.js"', page.text)
            self.assertIn(f'href="/v/{version}/css/site.css"', page.text)
            self.assertIn(f'src="/v/{version}/assets/scene/sky.webp"', page.text)
            self.assertNotRegex(page.text, r'(src|href)="(\./)?(assets|css|js|data|mock)/')
            self.assertIn('href="#home"', page.text)
            again = self.get(client, path, headers={"If-None-Match": page.headers["etag"]})
            self.assertEqual(again.status_code, 304)
        gallery = self.get(client, "/animations.html")
        self.assertEqual(gallery.headers["cache-control"], "no-cache")
        self.assertIn(f'src="/v/{version}/js/animation-gallery.js"', gallery.text)

    def test_versioned_file_has_long_cache_and_the_right_content(self):
        app = self.make()
        version = app.state.site_version
        client = self.client(app)
        for relative in ("js/scene.js", "js/motion.js", "css/site.css", "assets/scene/sky.webp", "data/panel.json"):
            response = self.get(client, f"/v/{version}/{relative}")
            self.assertEqual(response.status_code, 200, relative)
            self.assertEqual(response.headers["cache-control"], "public, max-age=31536000, immutable")
            self.assertEqual(response.content, (server.SITE_DIR / relative).read_bytes(), relative)
            self.assertEqual(response.headers["x-content-type-options"], "nosniff")
        self.assertIn("javascript", self.get(client, f"/v/{version}/js/app.js").headers["content-type"])
        # Another version (the other slot during a swap, or an old page): served, never kept long.
        other = self.get(client, "/v/0123456789ab/js/scene.js")
        self.assertEqual(other.status_code, 200)
        self.assertEqual(other.headers["cache-control"], "no-cache")

    def test_old_paths_still_work_and_revalidate(self):
        client = self.client(self.make())
        for path in ("/js/app.js", "/js/scene.js", "/css/site.css", "/assets/favicon.svg", "/mock/demo-autorelease.json"):
            response = self.get(client, path)
            self.assertEqual(response.status_code, 200, path)
            self.assertEqual(response.headers["cache-control"], "no-cache", path)

    def test_version_changes_when_a_site_file_changes(self):
        import shutil
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"
            shutil.copytree(server.SITE_DIR, site, ignore=shutil.ignore_patterns("node_modules", "tests", "tools"))
            first = server.site_version(site)
            self.assertRegex(first, r"^[0-9a-f]{12}$")
            self.assertEqual(server.site_version(site), first)
            self.assertEqual(server.site_version(site), server.site_version(server.SITE_DIR))
            motion = site / "js" / "motion.js"
            motion.write_text(motion.read_text() + "\n// changed\n")
            second = server.site_version(site)
            self.assertNotEqual(second, first)
            (site / "assets" / "new.txt").write_text("x")
            self.assertNotEqual(server.site_version(site), second)
            app = self.make(site_dir=site)
            self.assertEqual(app.state.site_version, server.site_version(site))
            page = self.get(self.client(app), "/")
            self.assertIn(f'src="/v/{app.state.site_version}/js/app.js"', page.text)

    def test_versioned_paths_never_leave_the_site_folders(self):
        app = self.make()
        version = app.state.site_version
        client = self.client(app)
        for path in (f"/v/{version}/js/%2e%2e/%2e%2e/%2e%2e/README.md", f"/v/{version}/js/%2e%2e/index.html",
                     f"/v/{version}/js/%2e%2e/package.json", f"/v/{version}/%2e%2e/%2e%2e/README.md",
                     "/v/%2e%2e/%2e%2e/%2e%2e/README.md", "/v/%2e%2e/js/app.js", "/v/./js/app.js",
                     f"/v/{version}/index.html", f"/v/{version}/package.json", f"/v/{version}/tests/motion.test.mjs",
                     f"/v/{version}/tools/pack-sprites.py", f"/v/{version}//etc/passwd", f"/v/{version}/js",
                     f"/v/{version}/js/", f"/v/{version}/js/%5c..%5c..%5cREADME.md", f"/v/{version}/js/nothing.js",
                     "/v/a%2fb/js/app.js", "/v/x.y/js/app.js", "/v/" + "a" * 65 + "/js/app.js"):
            response = self.get(client, path)
            self.assertEqual(response.status_code, 404, path)
            self.assertNotIn("immutable", response.headers.get("cache-control", ""), path)
        self.assertIsNone(server.site_file(server.SITE_DIR, "js/../../../README.md"))
        self.assertIsNone(server.site_file(server.SITE_DIR, "/etc/passwd"))
        self.assertIsNotNone(server.site_file(server.SITE_DIR, "js/app.js"))

    def test_same_origin_only_and_security_headers(self):
        client = self.client(self.make())
        response = self.get(client, "/api/check?repo=a/b&intent=prepare-release", headers={"Origin": "https://evil.example"})
        self.assertNotIn("access-control-allow-origin", response.headers)
        self.assertEqual(response.headers["cache-control"], "no-store")
        page = self.get(client, "/")
        self.assertIn("frame-ancestors 'none'", page.headers["content-security-policy"])
        self.assertEqual(page.headers["x-content-type-options"], "nosniff")
        preflight = client.options("/api/check", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
        self.assertNotIn("access-control-allow-origin", preflight.headers)


class FakeResponse:
    def __init__(self, status, body, headers=None):
        self.status, self._body = status, json.dumps(body).encode() if not isinstance(body, bytes) else body
        self.headers = Message()
        for key, value in (headers or {}).items():
            self.headers[key] = value

    def read(self, n=-1):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeOpener:
    """Answers by URL; records the URL and headers of every request."""

    def __init__(self, routes):
        self.routes, self.seen = routes, []

    def open(self, request, timeout=None):
        self.seen.append((request.full_url, dict(request.header_items())))
        answer = self.routes[request.full_url]
        if isinstance(answer, Exception):
            raise answer
        status, body, headers = answer
        if status >= 300:
            msg = Message()
            for key, value in (headers or {}).items():
                msg[key] = value
            raise urllib.error.HTTPError(request.full_url, status, "error", msg, io.BytesIO(json.dumps(body).encode()))
        return FakeResponse(status, body, headers)


API = "https://api.github.com/"


@unittest.skipIf(server is None, "the server extra (fastapi) is not installed")
class TokenGetTests(unittest.TestCase):
    def test_success_and_auth_header(self):
        opener = FakeOpener({API + "repos/a/b": (200, {"full_name": "a/b"}, {})})
        result = TokenGet(FAKE_TOKEN, opener=opener)("repos/a/b")
        self.assertTrue(result.ok)
        self.assertEqual(result.data, {"full_name": "a/b"})
        self.assertEqual(result.endpoint, "GET /repos/a/b")
        headers = {k.lower(): v for k, v in opener.seen[0][1].items()}
        self.assertEqual(headers["authorization"], f"Bearer {FAKE_TOKEN}")

    def test_pagination_follows_link_and_merges(self):
        first, second = API + "repos/a/b/tags?per_page=1", API + "repositories/1/tags?per_page=1&page=2"
        opener = FakeOpener({
            first: (200, {"total_count": 2, "workflows": [1]}, {"Link": f'<{second}>; rel="next", <{second}>; rel="last"'}),
            second: (200, {"total_count": 2, "workflows": [2]}, {}),
        })
        result = TokenGet(FAKE_TOKEN, opener=opener)("repos/a/b/tags?per_page=1", paginate=True)
        self.assertEqual(result.data, {"total_count": 2, "workflows": [1, 2]})

    def test_failures_match_the_gh_kinds(self):
        cases = {
            404: ((404, {"message": "Not Found"}, {}), None, "Not Found (HTTP 404)"),
            403: ((403, {"message": "Resource not accessible"}, {}), None, "Resource not accessible (HTTP 403)"),
            401: ((401, {"message": "Bad credentials"}, {}), KIND_AUTH, None),
            429: ((429, {"message": "slow down"}, {}), KIND_RATE, None),
            4031: ((403, {"message": "API rate limit exceeded"}, {}), KIND_RATE, None),
            4032: ((403, {"message": "x"}, {"X-RateLimit-Remaining": "0"}), KIND_RATE, None),
        }
        for name, (answer, kind, error) in cases.items():
            result = TokenGet(FAKE_TOKEN, opener=FakeOpener({API + "repos/a/b": answer}))("repos/a/b")
            self.assertFalse(result.ok, name)
            self.assertEqual(result.kind, kind, name)
            self.assertEqual(result.status, answer[0], name)
            if error:
                self.assertEqual(result.error, error, name)

    def test_network_failure_stops_the_read(self):
        opener = FakeOpener({API + "rate_limit": urllib.error.URLError("no such host")})
        self.assertEqual(TokenGet(FAKE_TOKEN, opener=opener)("rate_limit").kind, KIND_NETWORK)

    def test_token_in_an_error_message_is_redacted(self):
        opener = FakeOpener({API + "repos/a/b": (422, {"message": f"bad {FAKE_TOKEN}"}, {})})
        result = TokenGet(FAKE_TOKEN, opener=opener)("repos/a/b")
        self.assertNotIn(FAKE_TOKEN, result.error)

    def test_token_shaped_text_is_redacted_even_when_it_is_not_ours(self):
        # Built at run time so no token-shaped literal sits in the source.
        other = "gh" + "o_" + "z" * 30
        opener = FakeOpener({API + "repos/a/b": (422, {"message": f"bad {other}"}, {})})
        result = TokenGet(FAKE_TOKEN, opener=opener)("repos/a/b")
        self.assertNotIn(other, result.error)
        self.assertIn("[redacted]", result.error)

    def test_redirects_stay_on_api_github_com(self):
        inside = FakeOpener({
            API + "repos/old/name": (301, {}, {"Location": API + "repositories/7"}),
            API + "repositories/7": (200, {"full_name": "new/name"}, {}),
        })
        self.assertEqual(TokenGet(FAKE_TOKEN, opener=inside)("repos/old/name").data, {"full_name": "new/name"})
        outside = FakeOpener({API + "repos/a/b": (302, {}, {"Location": "https://evil.example/steal"})})
        result = TokenGet(FAKE_TOKEN, opener=outside)("repos/a/b")
        self.assertFalse(result.ok)
        self.assertEqual([url for url, _ in outside.seen], [API + "repos/a/b"])

    def test_deadline_stops_the_read(self):
        clock = Clock()
        get = TokenGet(FAKE_TOKEN, deadline=clock.now - 1, opener=FakeOpener({}), clock=clock)
        with self.assertRaises(QueryTimeout):
            get("repos/a/b")

    def test_private_repository_reads_as_not_found_and_stops(self):
        seen = []

        def get(path, paginate=False, timeout=None):
            seen.append(path)
            if path == "rate_limit":
                return ApiResult("GET /rate_limit", True, data=GOOD_LIMIT, status=200)
            if path == "repos/a/secret":  # visibility missing or not public both count as not public
                return ApiResult("GET /repos/a/secret", True, data={"private": True, "visibility": "private",
                                                                     "default_branch": "main", "owner": {"type": "User"}}, status=200)
            return ApiResult("GET /" + path, True, data={}, status=200)
        result = core.check_repository("a/secret", get=public_only(get, "a/secret"))
        self.assertEqual(result["error"]["kind"], "not_found")
        self.assertEqual(seen, ["rate_limit", "repos/a/secret"])


if __name__ == "__main__":
    unittest.main()
