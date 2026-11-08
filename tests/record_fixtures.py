"""Record real API answers of the project's own demo repositories into tests/fixtures/.

Run by hand, with network: python3 tests/record_fixtures.py
Read-only. Refuses any other repository, because third-party configuration must never enter
this repository. Only the fields the reader uses are kept, so no commit authors, emails or URLs.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from effperm.api import gh_get  # noqa: E402
from effperm.reader import read_repository  # noqa: E402

ALLOWED = ("MuriloDPV/demo-autorelease", "MuriloDPV/demo-manual-release")
KEEP = {"full_name", "owner", "type", "default_branch", "visibility", "allow_forking", "archived", "workflows", "path",
        "state", "name", "content", "encoding", "environments", "protection_rules", "reviewers", "wait_timer",
        "prevent_self_review", "can_admins_bypass", "deployment_branch_policy", "protected_branches",
        "custom_branch_policies", "branch_policies", "secrets", "protected", "enabled", "enforced_by_owner", "immutable",
        "id", "target", "enforcement", "source_type", "conditions", "ref_name", "include", "exclude", "rules",
        "bypass_actors", "actor_id", "actor_type", "bypass_mode", "ruleset_id", "parameters", "total_count",
        "required_approving_review_count", "dismiss_stale_reviews_on_push", "require_last_push_approval"}


def trim(value):
    """Keep only allow-listed keys. Everything else in a response is dropped."""
    if isinstance(value, dict):
        return {k: trim(v) for k, v in value.items() if k in KEEP}
    if isinstance(value, list):
        return [trim(item) for item in value]
    return value


def record(full_name):
    responses = {}

    def recording_get(path, paginate=False):
        result = gh_get(path, paginate=paginate)
        if result.ok:
            responses[path] = {"body": trim(result.data)}
        else:
            responses[path] = {"http_status": result.status, "stderr": result.error}
        return result

    read_repository(full_name, get=recording_get)
    return {"source": "recorded from the project's own demo repository", "repo": full_name, "responses": responses}


def main():
    for full_name in ALLOWED:
        path = ROOT / "tests" / "fixtures" / (full_name.split("/")[1] + ".json")
        path.write_text(json.dumps(record(full_name), indent=1, sort_keys=True) + "\n", encoding="utf-8")
        print(f"recorded {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
