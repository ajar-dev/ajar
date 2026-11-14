"""Private and internal repositories, and the 404 on the workflows directory. Offline, synthetic data only.

The fixtures here are built from the synthetic organization fixture, renamed to a fictional repository.
"""
import json
import unittest

from ajar import capabilities, core
from ajar.api import KIND_RATE, ApiResult, ReadStopped, classify_failure
from ajar.reader import read_repository
from ajar.recommend import recommend
from tests.test_ajar import snap
from tests.test_cli import AUTO, MANUAL, ORG, RATE_LIMITED, check_json, load

REPO = "acme-demo/private-app"
FORBIDDEN = {"stderr": "gh: Resource not accessible by personal access token (HTTP 403)"}
NOT_FOUND = {"stderr": "gh: Not Found (HTTP 404)"}
ROOT_LISTING = {"body": [{"name": "README.md", "path": "README.md", "type": "file"},
                         {"name": "src", "path": "src", "type": "dir"}]}
WORKFLOWS_DIR = f"repos/{REPO}/contents/.github/workflows?ref=main"
WORKFLOW_LIST = f"repos/{REPO}/actions/workflows?per_page=100"
ROOT = f"repos/{REPO}/contents/?ref=main"


def responses(owner="User", visibility="private", allow_forking=True, workflows=True, **overrides):
    """The synthetic organization fixture as `acme-demo/private-app`, with another owner and visibility."""
    renamed = json.loads(json.dumps(load(ORG)).replace(ORG, REPO))
    meta = renamed[f"repos/{REPO}"]["body"]
    renamed[f"repos/{REPO}"] = {"body": {**meta, "visibility": visibility, "private": visibility != "public",
                                         "allow_forking": allow_forking, "owner": {**meta["owner"], "type": owner}}}
    if not workflows:  # no workflow directory on the default branch, read with a token that cannot list workflows
        for key in [k for k in renamed if k.startswith(f"repos/{REPO}/contents/.github/workflows")]:
            del renamed[key]
        renamed[WORKFLOWS_DIR] = NOT_FOUND
        renamed[WORKFLOW_LIST] = FORBIDDEN
    renamed.update(overrides)
    return renamed


def getter(answers):
    def get(path, paginate=False, timeout=None):
        endpoint = "GET /" + path.split("?")[0]
        answer = answers.get(path, NOT_FOUND)
        if "body" not in answer:
            status, kind, message = classify_failure(1, answer["stderr"])
            return ApiResult(endpoint, False, status=status, error=message, kind=kind)
        return ApiResult(endpoint, True, data=answer["body"], status=200)
    return get


def check(answers, intent="prepare-release"):
    return core.check_snapshot(read_repository(REPO, getter(answers)), intent, REPO)


def cap(result, role, cap_id):
    return next(c for c in result["roles"][role]["capabilities"] if c["id"] == cap_id)


class WorkflowDirectoryTests(unittest.TestCase):
    def test_404_with_a_working_content_read_means_no_workflow_files(self):
        snapshot = read_repository(REPO, getter(responses(workflows=False, **{ROOT: ROOT_LISTING})))
        self.assertEqual(snapshot["workflows"], [])
        self.assertNotIn(".github/workflows directory", [u["what"] for u in snapshot["unread"]])
        result = core.check_snapshot(snapshot, "prepare-release", REPO)
        for cap_id in ("run_release_automation", "run_credentialed_workflow", "trigger_tag_workflows"):
            self.assertEqual(cap(result, "write", cap_id)["status"], "no", cap_id)
        # A new workflow on a new branch still reaches the secrets: the unread secret list keeps it unknown.
        secrets = cap(result, "write", "read_repo_secrets")
        self.assertEqual((secrets["status"], secrets["unknown_reason"]), ("unknown", "needs_admin"))
        self.assertIn("workflows on other branches", result["not_visible"])

    def test_404_without_proof_stays_unread(self):
        for root in (NOT_FOUND, FORBIDDEN, {"body": {"type": "file"}}):
            snapshot = read_repository(REPO, getter(responses(workflows=False, **{ROOT: root})))
            self.assertIsNone(snapshot["workflows"], root)
            self.assertIn(".github/workflows directory", [u["what"] for u in snapshot["unread"]])
            result = core.check_snapshot(snapshot, "prepare-release", REPO)
            self.assertEqual(cap(result, "write", "run_release_automation")["status"], "unknown")

    def test_listed_workflows_keep_the_404_unread(self):
        listed = {"body": {"total_count": 1, "workflows": [{"path": ".github/workflows/ship.yml", "state": "active"}]}}
        snapshot = read_repository(REPO, getter(responses(workflows=False, **{ROOT: ROOT_LISTING, WORKFLOW_LIST: listed})))
        self.assertIsNone(snapshot["workflows"])

    def test_proof_read_only_happens_after_the_404(self):
        seen = []
        get = getter(responses(**{ROOT: ROOT_LISTING}))
        read_repository(REPO, lambda path, **kw: seen.append(path) or get(path, **kw))
        self.assertNotIn(ROOT, seen)

    def test_rate_limit_on_the_proof_read_stops_everything(self):
        with self.assertRaises(ReadStopped) as stopped:
            read_repository(REPO, getter(responses(workflows=False, **{ROOT: {"stderr": RATE_LIMITED}})))
        self.assertEqual(stopped.exception.result.kind, KIND_RATE)


class SecretSourceTests(unittest.TestCase):
    def test_secret_overwrite_cites_the_secrets_pages(self):
        result = check_json(AUTO)
        item = cap(result, "write", "overwrite_repo_secrets")
        self.assertEqual(item["status"], "yes")
        self.assertEqual(item["summary"], "create or overwrite repository-level secrets (via REST API)")
        self.assertEqual([e["url"] for e in item["evidence"] if e["kind"] == "docs"], [capabilities.DOC_REST_SECRETS, capabilities.DOC_USE_SECRETS])
        self.assertIn("collaborator access", item["evidence"][0]["detail"])



if __name__ == "__main__":
    unittest.main()
