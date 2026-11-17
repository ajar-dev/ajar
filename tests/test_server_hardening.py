"""The server's background job, hardened: the cache under threads, and GitHub's limit in the middle of a check.

Cache: `put` runs in the job threads while the request thread calls `get`. The first two tests force the bad
interleaving, so they fail every time without the lock (they do not depend on luck); the third hammers the cache.
Limit: whatever the point where GitHub answers 403/429 for a limit, the job ends as `rate_limited` (503), the
partial read is never delivered as a report, and nothing of it enters the cache.
"""
import io
import json
import os
import subprocess
import sys
import threading
import unittest
import urllib.error
from collections import OrderedDict
from email.message import Message
from pathlib import Path
from unittest import mock

from ajar import core
from tests.test_cli import AUTO
from tests.test_core import fixture_get
from tests.test_server import FAKE_TOKEN, FakeResponse, server, settle
from tests.test_server_jobs import URL, until

if server is not None:
    from fastapi.testclient import TestClient
    from ajar.server.github_http import TokenGet, public_only

ROOT = Path(__file__).resolve().parent.parent
API = "https://api.github.com/"
WAIT = 0.3  # how long a forced meeting waits for a thread that the lock keeps out


def run_threads(*targets):
    """Run each target in its own thread; the exceptions they raised, in order."""
    errors = []

    def wrap(target):
        def run():
            try:
                target()
            except BaseException as error:  # collected, so the test reports it
                errors.append(error)
        return run
    threads = [threading.Thread(target=wrap(target)) for target in targets]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    return errors


def meet(barrier):
    """Wait for the other thread; with the lock it never comes (it is kept out), so give up after WAIT."""
    try:
        barrier.wait(WAIT)
    except threading.BrokenBarrierError:
        pass


@unittest.skipIf(server is None, "the server extra (fastapi) is not installed")
class CacheThreadTests(unittest.TestCase):
    def test_two_threads_reading_the_same_expired_item_do_not_both_remove_it(self):
        """`get` looks at the item, asks the clock and only then deletes. Two readers that both passed the look
        before either deleted make the second `del` fail with KeyError, unless the lock keeps them apart."""
        barrier = threading.Barrier(2)
        state = {"now": 0.0, "slow": False}

        def clock():
            if state["slow"]:
                meet(barrier)  # inside `get`, between the look and the delete
            return state["now"]

        cache = server.Cache(clock)
        cache.put(("a/b", "prepare-release"), 200, {"ok": True})
        state["now"], state["slow"] = server.CACHE_SECONDS + 1, True
        answers = []
        errors = run_threads(*[lambda: answers.append(cache.get(("a/b", "prepare-release")))] * 2)
        self.assertEqual(errors, [])
        self.assertEqual(answers, [None, None])
        self.assertEqual(len(cache.items), 0)

    def test_two_threads_storing_at_once_do_not_evict_each_other_while_one_is_still_placing_its_item(self):
        """With room for one item, both `put`s add theirs before either trims. The first one's trim removes the
        other's item, and the other then asks to move an item that is gone (KeyError), unless the lock keeps
        them apart."""
        barrier, first_done = threading.Barrier(2), threading.Event()

        class Items(OrderedDict):
            def move_to_end(self, key, last=True):
                meet(barrier)  # both items are in
                if key == "b":
                    first_done.wait(WAIT)  # let the thread of "a" trim first
                super().move_to_end(key, last)

        cache = server.Cache(lambda: 0.0)
        cache.items = Items()

        def put_a():
            cache.put("a", 200, {"k": "a"})
            first_done.set()
        with mock.patch.object(server, "CACHE_MAX", 1):
            errors = run_threads(put_a, lambda: cache.put("b", 200, {"k": "b"}))
        self.assertEqual(errors, [])
        self.assertEqual(len(cache.items), 1)

    def test_many_threads_hammering_get_and_put_keep_the_cache_whole(self):
        """Not forced: many threads, tiny size and short life, so items are stored, hit, expired and evicted
        all the time. Every hit must hold the answer stored for that very key, and the size never passes the cap."""
        ticks, keys = iter(range(10 ** 9)), [(f"o/r{i}", "prepare-release") for i in range(20)]
        cache = server.Cache(lambda: next(ticks) / 50)
        wrong = []

        def hammer(seed):
            for i in range(3000):
                key = keys[(seed * 7 + i * 3) % len(keys)]
                if i % 3 == seed % 3:
                    cache.put(key, 200 + seed, {"key": key[0], "by": seed})
                else:
                    hit = cache.get(key)
                    if hit is not None and hit[1]["key"] != key[0]:
                        wrong.append((key, hit))
                if len(cache.items) > 9:  # 8 and the item a `put` has added and not yet trimmed
                    wrong.append(("size", len(cache.items)))

        before = sys.getswitchinterval()
        sys.setswitchinterval(1e-6)
        try:
            with mock.patch.object(server, "CACHE_MAX", 8), mock.patch.object(server, "CACHE_SECONDS", 5):
                errors = run_threads(*[lambda s=s: hammer(s) for s in range(8)])
        finally:
            sys.setswitchinterval(before)
        self.assertEqual(errors, [])
        self.assertEqual(wrong, [])
        self.assertLessEqual(len(cache.items), 8)


# --- GitHub's limit in the middle of a check ------------------------------------------------------

PRIMARY = (403, {"message": "API rate limit exceeded for user ID 1."}, {"X-RateLimit-Remaining": "0"})
PRIMARY_NO_TEXT = (403, {"message": "Forbidden"}, {"X-RateLimit-Remaining": "0"})
SECONDARY = (403, {"message": "You have exceeded a secondary rate limit. Please wait a few minutes."},
             {"Retry-After": "60"})
SECONDARY_NO_TEXT = (403, {"message": "Please slow down"}, {"Retry-After": "60"})
TOO_MANY = (429, {"message": "slow down"}, {"Retry-After": "60"})
PAGED = ("actions/workflows", "rulesets", "environments")  # lists the demo reads page by page
LIMITS = {"primary 403": PRIMARY, "primary 403 without the words": PRIMARY_NO_TEXT, "secondary 403": SECONDARY,
          "secondary 403 without the words": SECONDARY_NO_TEXT, "429": TOO_MANY}


def http_error(url, status, body, headers):
    message = Message()
    for key, value in headers.items():
        message[key] = value
    return urllib.error.HTTPError(url, status, "error", message, io.BytesIO(json.dumps(body).encode()))


class LimitingOpener:
    """The recorded reads of a demo, served through the HTTP client. From the `limit_at`-th request on (1 is the
    first one the check makes), every request gets `limit`. With `page_two`, the first answer for a path that has
    that text points to a second page, and the second page is where the limit comes."""

    def __init__(self, repo, limit=None, limit_at=None, page_two=None):
        self.get, self.limit, self.limit_at, self.page_two = fixture_get(repo), limit, limit_at, page_two
        self.requests = self.second_pages = 0
        self.lock = threading.Lock()

    def open(self, request, timeout=None):
        with self.lock:
            self.requests += 1
            count = self.requests
        url = request.full_url
        if self.limit and ((self.limit_at and count >= self.limit_at) or (self.page_two and "page=2" in url)):
            self.second_pages += "page=2" in url
            raise http_error(url, *self.limit)
        result = self.get(url[len(API):].replace("&page=2", ""))
        if not result.ok:
            raise http_error(url, result.status or 404, {"message": result.error or "Not Found"}, {})
        headers = {}
        if self.page_two and self.page_two in url and "page=2" not in url:
            headers["Link"] = f'<{url}&page=2>; rel="next"'
        return FakeResponse(200, result.data, headers)


def check_through(opener):
    def check(repo, intent, token, deadline):
        return core.check_repository(repo, intent, get=public_only(TokenGet(token, deadline, opener=opener), repo))
    return check


@unittest.skipIf(server is None, "the server extra (fastapi) is not installed")
class LimitInTheMiddleTests(unittest.TestCase):
    def app(self, opener):
        app = server.create_app(token=FAKE_TOKEN, check=check_through(opener))
        return TestClient(app, client=("203.0.113.7", 50000), raise_server_exceptions=False)

    def assertLimitEnded(self, client, opener, label):
        """The job ended as the limit error, with no report anywhere in the body, and nothing was cached: the
        same check asked again starts a new job and reads again."""
        started = client.get(URL.replace("acme-demo/widgets", AUTO))
        self.assertEqual(started.status_code, 202, label)
        done = settle(client, started)
        body = done.json()
        self.assertEqual(done.status_code, 503, label)
        self.assertEqual(body["ok"], False, label)
        self.assertEqual(body["error"]["kind"], "rate_limited", label)
        self.assertNotIn("roles", body, label)
        self.assertNotIn("unread", json.dumps(body), label)
        self.assertNotIn(FAKE_TOKEN, json.dumps(body), label)
        reads = opener.requests
        again = client.get(URL.replace("acme-demo/widgets", AUTO))
        self.assertEqual(again.status_code, 202, f"{label}: the limit answer was served from the cache")
        settle(client, again)
        self.assertGreater(opener.requests, reads, f"{label}: the second check did not read again")

    def test_the_demo_has_the_reads_the_sweep_below_assumes(self):
        opener = LimitingOpener(AUTO)
        result = check_through(opener)(AUTO, "prepare-release", FAKE_TOKEN, None)
        self.assertTrue(result["ok"])
        self.assertGreaterEqual(opener.requests, 16)

    def test_a_limit_at_any_read_ends_the_job_as_rate_limited_and_stays_out_of_the_cache(self):
        total = LimitingOpener(AUTO)
        check_through(total)(AUTO, "prepare-release", FAKE_TOKEN, None)
        for name, limit in LIMITS.items():
            for at in range(1, total.requests + 1):  # 1 is the free `rate_limit` call that opens the check
                opener = LimitingOpener(AUTO, limit, limit_at=at)
                self.assertLimitEnded(self.app(opener), opener, f"{name} at read {at}")

    def test_a_limit_on_the_second_page_of_a_list_is_the_same(self):
        for name, limit in LIMITS.items():
            for path in PAGED:
                opener = LimitingOpener(AUTO, limit, page_two=path)
                client = self.app(opener)
                self.assertLimitEnded(client, opener, f"{name} on page 2 of {path}")
                self.assertGreaterEqual(opener.second_pages, 1, f"the check never asked for page 2 of {path}")

    def test_without_a_limit_the_same_check_is_cached(self):
        opener = LimitingOpener(AUTO)
        client = self.app(opener)
        settle(client, client.get(URL.replace("acme-demo/widgets", AUTO)))
        reads = opener.requests
        cached = client.get(URL.replace("acme-demo/widgets", AUTO))
        self.assertEqual(cached.status_code, 200)
        self.assertEqual(opener.requests, reads)


@unittest.skipIf(server is None, "the server extra (fastapi) is not installed")
class SingleProcessTests(unittest.TestCase):
    """Jobs, cache and limits are in the memory of one process, so more than one is refused at the start."""

    def test_what_the_start_asks_for_is_read_from_the_environment_and_the_command_line(self):
        cases = [({}, [], 1), ({"WEB_CONCURRENCY": "4"}, [], 4), ({"UVICORN_WORKERS": "3"}, [], 3),
                 ({}, ["--workers", "2"], 2), ({}, ["--workers=5"], 5), ({}, ["-w", "2"], 2), ({}, ["-w3"], 3),
                 ({"WEB_CONCURRENCY": "1"}, ["--workers", "2"], 2), ({"WEB_CONCURRENCY": "x"}, [], 1),
                 ({"WEB_CONCURRENCY": ""}, ["--port", "8000"], 1), ({}, ["--workers"], 1)]
        for environ, argv, expected in cases:
            self.assertEqual(server.requested_workers(environ, argv), expected, (environ, argv))

    def test_more_than_one_process_is_refused_with_a_clear_message_and_one_is_not(self):
        for environ, argv in (({"WEB_CONCURRENCY": "2"}, []), ({"UVICORN_WORKERS": "2"}, []), ({}, ["--workers", "2"])):
            with self.assertRaises(SystemExit) as stopped:
                server.refuse_many_processes(environ, argv)
            self.assertIn("single process", str(stopped.exception), (environ, argv))
        for environ, argv in (({}, []), ({"WEB_CONCURRENCY": "1"}, []), ({"UVICORN_WORKERS": "1"}, ["--workers", "1"])):
            server.refuse_many_processes(environ, argv)

    def test_both_entry_points_refuse_before_starting(self):
        for name in ("WEB_CONCURRENCY", "UVICORN_WORKERS"):
            env = {**os.environ, name: "2", "PORT": "8799"}
            for command in (["-m", "ajar.server"], ["-c", "import app"]):
                done = subprocess.run([sys.executable, *command], cwd=ROOT, env=env, capture_output=True, text=True,
                                      timeout=60)
                self.assertNotEqual(done.returncode, 0, (name, command))
                self.assertIn("single process", done.stderr, (name, command))


if __name__ == "__main__":
    unittest.main()
