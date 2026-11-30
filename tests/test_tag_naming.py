"""How version tags are named here is taken from a tag only when it clearly is a version (lesson 3 of r1).

In the r1 "predicted x real" test (29/11/2026), the first tag listed in ajar-dev/demo-sandbox was 'gt-r1-pw-r6',
made by the test itself. Ajar took version tags as "gt-r*", tested 'gt-r1.0.0' (open) and said maintain could
"create version tags"; creating a v* tag was refused. Now a tag only sets the pattern when it is a clear version
(v1, v1.2.3, 1.2.3, or a name followed by 1.2.3, with an optional semver suffix); anything else makes
`create_tags` unknown, with the tag and the reason in the evidence, and the rest falls back to v*.
"""
import json
import unittest

from ajar.capabilities import analyze, default_tag_pattern
from ajar.core import check_snapshot
from tests.test_environment_lock import snapshot as sandbox_like
from tests.test_release_gate import cap, check, details, tag_ruleset, with_tag

UNCLEAR = "does not look like a version tag"


def pattern(name):
    return default_tag_pattern({"tags": {"any": name is not None, "name": name, "endpoint": "GET /repos/x/y/tags"}})


class TagNamingTests(unittest.TestCase):
    def test_clear_version_tags(self):
        for name, expected in (("v1", "v*"), ("v2.0.0", "v*"), ("v1.2.3-rc.1", "v*"), ("v1.2.3+build.5", "v*"),
                               ("2.4.1", "*"), ("1.0", "*"), ("2026.11.29", "*"), ("1.2.3-beta", "*"),
                               ("release-3.1", "release-*"), ("release-v2.0", "release-v*"),
                               ("pkg/1.2.3", "pkg/*"), (None, "v*")):
            self.assertEqual(pattern(name), expected, name)

    def test_anything_else_is_not_clear(self):
        for name in ("gt-r1-pw-r6", "nightly", "r6", "42", "build-123", "vendor-x", "latest", "v-next",
                     "release-2", "v1.x", "1.2.3-", "release-1..2"):
            self.assertIsNone(pattern(name), name)

    def test_the_r1_tag_makes_create_tags_unknown(self):
        result = check(with_tag("gt-r1-pw-r6"))
        for role in ("write", "maintain"):
            tags = cap(result, "create_tags", role)
            self.assertEqual(tags["status"], "unknown", role)
            self.assertEqual(tags["unknown_reason"], "other")
            self.assertTrue([d for d in details(tags) if "'gt-r1-pw-r6'" in d and UNCLEAR in d], details(tags))
            self.assertNotIn("gt-r", tags["summary"])
        self.assertNotIn("gt-r", json.dumps(tag_ruleset(result)["params"]))
        self.assertNotIn("gt-r*", result["residual_risk"]["text"])

    def test_the_r1_sandbox_case_was_yes_and_is_now_unknown(self):
        """Shaped like the sandbox when maintain was predicted: v* tags blocked by a ruleset, one tag 'gt-r1-pw-r6'."""
        snap = sandbox_like()
        snap["tags"] = {"any": True, "name": "gt-r1-pw-r6", "endpoint": snap["tags"]["endpoint"]}
        for role in ("write", "maintain"):
            tags = next(c for c in analyze(snap)["capabilities"][role] if c["id"] == "create_tags")
            self.assertEqual(tags["status"], "unknown", role)
            self.assertEqual(tags["summary"], "create version tags (examples tested: v1.0.0)")
        snap["tags"]["name"] = "v0.9.0"  # a clear version tag: v* is blocked, so NO
        self.assertEqual(next(c for c in analyze(snap)["capabilities"]["maintain"] if c["id"] == "create_tags")["status"], "no")

    def test_reading_more_would_not_settle_an_unclear_name(self):
        """With the rulesets unread (403), a clear tag leaves create_tags waiting for admin; an unclear one does not."""
        for name, reason in (("gt-r1-pw-r6", "other"), ("v0.9.0", "needs_admin")):
            snap = sandbox_like()
            snap["tags"] = {"any": True, "name": name, "endpoint": snap["tags"]["endpoint"]}
            snap["rulesets"] = None
            snap["unread"] = [{"what": "rulesets", "endpoint": f"{snap['repo']['endpoint']}/rulesets", "status": 403,
                               "reason": "HTTP 403"}]
            tags = next(c for c in check_snapshot(snap)["roles"]["write"]["capabilities"] if c["id"] == "create_tags")
            self.assertEqual((tags["status"], tags["unknown_reason"]), ("unknown", reason), name)

    def test_a_clear_tag_says_nothing_more(self):
        for name in ("v2.0.0", "2.4.1", "release-3.1"):
            tags = cap(check(with_tag(name)), "create_tags")
            self.assertFalse([d for d in details(tags) if UNCLEAR in d], name)


if __name__ == "__main__":
    unittest.main()
