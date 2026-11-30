"""The check in the background: GET /api/check answers at once with a job id, GET /api/job/<id> gives the
answer. Jobs, cache, limits, restart, errors and the time limit. Without FastAPI (the `server` extra) these
are skipped, like the other server tests."""
import json
import threading
import time
import unittest

from ajar import core
from ajar.api import KIND_RATE
from ajar.output import build_error
from tests.test_cli import AUTO
from tests.test_core import fixture_get
from tests.test_server import FAKE_TOKEN, Clock, Recorder, ok_result, server, settle

if server is not None:
    from fastapi.testclient import TestClient
    from ajar.server.github_http import public_only

URL = "/api/check?repo=acme-demo/widgets&intent=prepare-release"


def until(condition, wait=30.0):  # only how long a condition that never comes is waited for
    end = time.monotonic() + wait
    while not condition():
        if time.monotonic() > end:
            raise AssertionError("waited for a condition that never came")
        time.sleep(0.002)


class Gate:
    """A fake `check` that stays inside until released, and counts how many are inside at once."""

    def __init__(self, answer=None):
        self.release, self.lock = threading.Event(), threading.Lock()
        self.inside = self.most = 0
        self.calls = []
        self.answer = answer or (lambda repo, intent: ok_result(repo))

    def __call__(self, repo, intent, token, deadline):
        with self.lock:
            self.inside += 1
            self.most = max(self.most, self.inside)
            self.calls.append(repo)
        self.release.wait(60)  # a safety net only: every test releases it (make() adds the cleanup); 10 s let the
        #                        jobs end on their own when the test thread was held on a loaded machine
        with self.lock:
            self.inside -= 1
        return self.answer(repo, intent)


@unittest.skipIf(server is None, "the server extra (fastapi) is not installed")
class JobTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.responses = []

    def tearDown(self):
        for response in self.responses:
            self.assertNotIn(FAKE_TOKEN, response.text)
            self.assertNotIn(FAKE_TOKEN, json.dumps(dict(response.headers)))

    def make(self, check, **kwargs):
        kwargs.setdefault("clock", self.clock)
        if isinstance(check, Gate):
            self.addCleanup(check.release.set)
        return server.create_app(token=FAKE_TOKEN, check=check, **kwargs)

    def client(self, app, ip="203.0.113.1"):
        return TestClient(app, client=(ip, 50000), raise_server_exceptions=False)

    def get(self, client, url):
        response = client.get(url)
        self.responses.append(response)
        return response

    def start(self, client, url=URL):
        response = self.get(client, url)
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()

    def poll(self, client, job):
        return self.get(client, f"/api/job/{job['job']}")

    def final(self, client, job):
        response = settle(client, self.poll(client, job))
        self.responses.append(response)
        return response

    # Starting
    def test_the_start_answers_at_once_with_an_id_while_the_check_is_still_running(self):
        gate = Gate()
        client = self.client(self.make(gate))
        job = self.start(client)
        self.assertEqual(set(job), {"schema_version", "ok", "pending", "job", "state"})
        self.assertTrue(job["pending"])
        until(lambda: gate.inside == 1)
        waiting = self.poll(client, job)
        self.assertEqual((waiting.status_code, waiting.json()["state"]), (202, "running"))
        self.assertEqual(waiting.json()["job"], job["job"])
        gate.release.set()
        done = self.final(client, job)
        self.assertEqual((done.status_code, done.json()["ok"]), (200, True))

    def test_the_answer_is_the_core_result_unchanged(self):
        def real(repo, intent, token, deadline):
            return core.check_repository(repo, intent, get=public_only(fixture_get(repo), repo))
        client = self.client(self.make(real))
        done = self.final(client, self.start(client, f"/api/check?repo={AUTO}&intent=prepare-release"))
        expected = json.loads(json.dumps(core.check_repository(AUTO, "prepare-release", get=fixture_get(AUTO))))
        got = done.json()
        for item in (got, expected):
            item.pop("collected_at", None)
            item["snapshot"].pop("collected_at", None)
        self.assertEqual((done.status_code, got), (200, expected))

    # Cache
    def test_a_finished_check_is_cached_like_before_and_a_cache_hit_starts_no_job(self):
        check = Recorder()
        client = self.client(self.make(check))
        first = self.final(client, self.start(client))
        again = self.get(client, URL)
        self.assertEqual((again.status_code, again.json()), (200, first.json()))
        self.assertEqual(len(check.calls), 1)
        self.clock.now += 601  # the cache lasts ten minutes
        self.start(client)

    def test_a_failure_that_may_pass_is_not_cached_but_a_missing_repository_is(self):
        client = self.client(self.make(Recorder(lambda r, i: build_error(KIND_RATE, "x", 5, r))))
        self.assertEqual(self.final(client, self.start(client)).status_code, 503)
        self.start(client)  # asked again: a new job, not a stored failure
        missing = Recorder(lambda r, i: build_error("not_found", "x", 4, r))
        client = self.client(self.make(missing))
        self.assertEqual(self.final(client, self.start(client)).status_code, 404)
        self.assertEqual(self.get(client, URL).status_code, 404)  # answered from the cache
        self.assertEqual(len(missing.calls), 1)

    # Limits
    def test_asking_for_a_job_never_counts_in_the_ip_hourly_or_daily_limits(self):
        client = self.client(self.make(Recorder(), ip_limit=1, global_limit=1, day_limit=1))
        job = self.start(client)
        for _ in range(40):
            self.assertIn(self.poll(client, job).status_code, (200, 202))
        self.assertEqual(self.final(client, job).status_code, 200)
        for _ in range(10):  # nor does the finished job, fetched again and again
            self.assertEqual(self.poll(client, job).status_code, 200)
        blocked = self.get(client, "/api/check?repo=acme-demo/other&intent=prepare-release")
        self.assertEqual((blocked.status_code, blocked.json()["error"]["kind"]), (429, "too_many_requests"))

    def test_the_same_check_asked_twice_at_once_shares_one_job_and_counts_once(self):
        gate = Gate()
        app = self.make(gate, ip_limit=2)
        one, other = self.client(app, "198.51.100.1"), self.client(app, "198.51.100.2")
        first = self.start(one)
        second = self.start(other, URL.replace("acme-demo/widgets", "ACME-demo/Widgets"))
        self.assertEqual(second["job"], first["job"])
        self.assertEqual(self.start(one)["job"], first["job"])
        until(lambda: gate.inside == 1)
        gate.release.set()
        self.assertEqual(self.final(one, first).json(), self.final(other, second).json())
        self.assertEqual(len(gate.calls), 1)
        # Counted once in all: this address still has its second check, and only the second.
        self.assertEqual(self.get(one, "/api/check?repo=acme-demo/a&intent=prepare-release").status_code, 202)
        self.assertEqual(self.get(one, "/api/check?repo=acme-demo/b&intent=prepare-release").status_code, 429)

    def test_the_same_repository_with_another_intent_is_another_job(self):
        gate = Gate()
        client = self.client(self.make(gate))
        one, two = self.start(client), self.start(client, URL.replace("prepare-release", "review-only"))
        self.assertNotEqual(one["job"], two["job"])

    def test_too_many_jobs_at_once_answers_busy_without_counting(self):
        gate = Gate()
        client = self.client(self.make(gate, max_jobs=2, ip_limit=3))
        self.start(client, "/api/check?repo=acme-demo/a&intent=prepare-release")
        self.start(client, "/api/check?repo=acme-demo/b&intent=prepare-release")
        busy = self.get(client, "/api/check?repo=acme-demo/c&intent=prepare-release")
        self.assertEqual((busy.status_code, busy.json()["error"]["kind"]), (503, "server_busy"))
        self.assertEqual(busy.json()["error"]["message"], server.MESSAGES["server_busy"])
        self.assertTrue(busy.headers.get("Retry-After"))
        # A job already running is still reachable, and the busy answer used no check of the three.
        self.assertEqual(self.get(client, "/api/check?repo=acme-demo/a&intent=prepare-release").status_code, 202)
        gate.release.set()
        until(lambda: gate.inside == 0 and len(gate.calls) == 2)
        until(lambda: self.get(client, "/api/check?repo=acme-demo/a&intent=prepare-release").status_code == 200)
        self.assertEqual(self.get(client, "/api/check?repo=acme-demo/c&intent=prepare-release").status_code, 202)
        self.assertEqual(self.get(client, "/api/check?repo=acme-demo/d&intent=prepare-release").status_code, 429)

    def test_only_a_few_checks_read_github_at_once_and_the_others_wait_their_turn(self):
        gate = Gate()
        client = self.client(self.make(gate, max_jobs=10, ip_limit=100))
        jobs = [self.start(client, f"/api/check?repo=acme-demo/r{n}&intent=prepare-release") for n in range(7)]
        until(lambda: gate.inside == server.MAX_PARALLEL)
        time.sleep(0.05)
        self.assertEqual(gate.inside, server.MAX_PARALLEL)
        states = sorted(self.poll(client, job).json()["state"] for job in jobs)
        self.assertEqual(states, ["queued"] * 3 + ["running"] * 4)
        gate.release.set()
        for job in jobs:
            self.assertEqual(self.final(client, job).status_code, 200)
        self.assertEqual((gate.most, len(gate.calls)), (server.MAX_PARALLEL, 7))

    # Time to live, restart
    def test_a_finished_job_can_be_fetched_until_its_time_to_live_ends(self):
        client = self.client(self.make(Recorder(), job_ttl=60))
        job = self.start(client)
        first = self.final(client, job)
        self.clock.now += 59
        self.assertEqual(self.poll(client, job).json(), first.json())
        self.clock.now += 2
        gone = self.poll(client, job)
        self.assertEqual((gone.status_code, gone.json()["error"]["kind"]), (410, "job_lost"))

    def test_after_a_restart_the_old_id_gets_a_clear_error_and_the_check_can_be_started_again(self):
        gate = Gate()
        before = self.client(self.make(gate))
        job = self.start(before)
        after = self.client(self.make(Recorder()))  # a new process: nothing in memory
        lost = self.poll(after, job)
        self.assertEqual((lost.status_code, lost.json()["error"]["kind"]), (410, "job_lost"))
        self.assertEqual(lost.json()["error"]["message"], server.MESSAGES["job_lost"])
        self.assertLess(len(lost.json()["error"]["message"]), 80)
        self.assertEqual(self.final(after, self.start(after)).status_code, 200)

    def test_ids_that_are_not_ids_are_the_same_clear_error(self):
        client = self.client(self.make(Recorder()))
        for text in ("x", "a" * 15, "a" * 65, "a b" * 8, "ä" * 20, "%00" * 8):
            response = self.get(client, f"/api/job/{text}")
            self.assertEqual((response.status_code, response.json()["error"]["kind"]), (410, "job_lost"), text)
        self.assertEqual(self.get(client, "/api/job/..%2f..%2fetc").status_code, 404)  # a slash never reaches the lookup
        self.assertEqual(self.get(client, "/api/job/AAAAAAAAAAAAAAAAAAAAAA").status_code, 410)

    # Errors and the time limit
    def test_a_crash_in_the_check_is_a_short_error_without_the_token_and_not_cached(self):
        def crash(repo, intent):
            raise RuntimeError(f"boom {FAKE_TOKEN}")
        check = Recorder(crash)
        client = self.client(self.make(check))
        with self.assertLogs("ajar.server", level="ERROR") as logs:
            done = self.final(client, self.start(client))
        self.assertEqual((done.status_code, done.json()["error"]["kind"]), (500, "internal_error"))
        self.assertNotIn("boom", done.text)
        self.assertNotIn(FAKE_TOKEN, "\n".join(logs.output))
        self.start(client)
        until(lambda: len(check.calls) == 2)

    def test_a_check_past_its_time_ends_as_a_timeout_and_a_late_answer_is_dropped(self):
        gate = Gate()
        client = self.client(self.make(gate, query_timeout=30))
        job = self.start(client)
        until(lambda: gate.inside == 1)
        self.clock.now += 29
        self.assertEqual(self.poll(client, job).status_code, 202)
        self.clock.now += 2
        late = self.poll(client, job)
        self.assertEqual((late.status_code, late.json()["error"]["kind"]), (504, "timeout"))
        gate.release.set()
        until(lambda: gate.inside == 0)
        self.assertEqual(self.poll(client, job).status_code, 504)  # the late answer changed nothing
        self.assertEqual(self.get(client, URL).status_code, 202)   # and nothing was cached: a new job

    def test_the_time_to_read_starts_when_the_check_gets_its_turn(self):
        gate = Gate()
        client = self.client(self.make(gate, query_timeout=30, max_jobs=10, ip_limit=100))
        jobs = [self.start(client, f"/api/check?repo=acme-demo/r{n}&intent=prepare-release") for n in range(5)]
        until(lambda: gate.inside == server.MAX_PARALLEL)
        self.clock.now += 20
        gate.release.set()  # the first four end; the fifth only now gets its turn
        for job in jobs:
            self.assertEqual(self.final(client, job).status_code, 200)

    def test_the_reader_running_out_of_time_is_a_timeout(self):
        from ajar.server.github_http import QueryTimeout

        def stop(repo, intent):
            raise QueryTimeout()
        client = self.client(self.make(Recorder(stop)))
        self.assertEqual(self.final(client, self.start(client)).status_code, 504)

    def test_without_a_token_no_job_starts(self):
        check = Recorder()
        app = server.create_app(token="", check=check, clock=self.clock)
        response = self.get(self.client(app), URL)
        self.assertEqual((response.status_code, response.json()["error"]["kind"]), (503, "gh_not_logged_in"))
        self.assertEqual(check.calls, [])


if __name__ == "__main__":
    unittest.main()
