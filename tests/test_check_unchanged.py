"""What the check says did not change. The site's saved reports (web/site/mock/*.json) are real `check --json`
outputs of the two demos, written before the check ran in the background. The check run over the recorded
reads of the same demos must give exactly that JSON, apart from the time of the reading, whether it is run
directly or comes back from a background job of the server."""
import json
import unittest
from pathlib import Path

from ajar import core
from tests.test_cli import AUTO, MANUAL
from tests.test_core import fixture_get
from tests.test_server import FAKE_TOKEN, server, settle

MOCK = Path(__file__).resolve().parents[1] / "web" / "site" / "mock"
DEMOS = ((AUTO, "demo-autorelease.json"), (MANUAL, "demo-manual-release.json"))

if server is not None:
    from fastapi.testclient import TestClient
    from ajar.server.github_http import public_only


def without_time(result):
    result = json.loads(json.dumps(result))
    result.pop("collected_at", None)
    result["snapshot"].pop("collected_at", None)
    return result


class CheckOutputUnchangedTests(unittest.TestCase):
    def saved(self, name):
        return without_time(json.loads((MOCK / name).read_text(encoding="utf-8")))

    def test_the_check_gives_the_saved_json_of_each_demo(self):
        for repo, name in DEMOS:
            result = core.check_repository(repo, "prepare-release", get=fixture_get(repo))
            self.assertEqual(without_time(result), self.saved(name), repo)

    @unittest.skipIf(server is None, "the server extra (fastapi) is not installed")
    def test_the_answer_of_a_background_job_is_that_same_json(self):
        def check(repo, intent, token, deadline):
            return core.check_repository(repo, intent, get=public_only(fixture_get(repo), repo))
        app = server.create_app(token=FAKE_TOKEN, check=check)
        client = TestClient(app, client=("203.0.113.9", 50000), raise_server_exceptions=False)
        for repo, name in DEMOS:
            started = client.get(f"/api/check?repo={repo}&intent=prepare-release")
            self.assertEqual(started.status_code, 202)
            done = settle(client, started)
            self.assertEqual(done.status_code, 200)
            self.assertEqual(without_time(done.json()), self.saved(name), repo)
            self.assertEqual(without_time(client.get(f"/api/check?repo={repo}&intent=prepare-release").json()),
                             self.saved(name), repo)  # and the cached copy


if __name__ == "__main__":
    unittest.main()
