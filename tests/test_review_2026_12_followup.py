from tests.review_helpers import *
"""Review 2026-12 follow-up: H13 broadening, H18 personal owner, H9 allowlist, H2 simulated rule, H17 kinds."""

from ajar import capabilities
from ajar.workflow_parser import parse_workflow

ACTOR = {"bypass_mode": "always"}
ON_RUN = "  workflow_run:\n    workflows: [CI]\n    types: [completed]"
ON_CREATE = "  create:"
WRITE_TOP = "permissions:\n  contents: write\n"
SECRET_ENV = "      - run: npm ci\n        env:\n          T: ${{ secrets.PUBLISH_TOKEN }}\n"


def checkout(key, value, tail=SECRET_ENV):
    return f"      - uses: actions/checkout@v4\n        with:\n          {key}: {value}\n{tail}"


RUN_HEAD = checkout("ref", "${{ github.event.workflow_run.head_sha }}")
RUN_PRS = checkout("ref", "${{ github.event.workflow_run.pull_requests[0].head.sha }}")
COMMENT_HEAD = checkout("ref", "refs/pull/${{ github.event.issue.number }}/head")
FORK_REPO = checkout("repository", "${{ github.event.pull_request.head.repo.full_name }}")
ALL_SECRETS_HEAD = checkout("ref", "${{ github.event.pull_request.head.sha }}",
                            "      - run: ./x.sh\n        env:\n          ALL: ${{ toJSON(secrets) }}\n")
DYNAMIC_HEAD = checkout("ref", "${{ github.event.pull_request.head.sha }}",
                        "      - run: ./x.sh\n        env:\n          T: ${{ secrets[matrix.name] }}\n")
TOKEN_HEAD = checkout("ref", "${{ github.event.pull_request.head.sha }}", "      - run: npm ci\n")
TOKEN_CONSTANTS = ("push_branches", "push_default_branch", "create_tags", "create_github_release")


class H13BroadeningTests(unittest.TestCase):
    def test_h13_workflow_run_head_checkout_is_unknown_for_triage(self):
        for steps in (RUN_HEAD, RUN_PRS):
            with self.subTest(steps):
                r = responses(workflow(ON_RUN, steps))
                self.assertEqual(status(r, "triage", "read_repo_secrets"), "unknown")

    def test_h13_issue_comment_head_checkout_is_unknown_for_triage(self):
        r = responses(workflow(ON_COMMENT, COMMENT_HEAD))
        self.assertEqual(status(r, "triage", "read_repo_secrets"), "unknown")

    def test_h13_fork_repository_checkout_without_ref_is_unknown(self):
        r = responses(workflow(ON_PRT, FORK_REPO))
        self.assertEqual(status(r, "triage", "read_repo_secrets"), "unknown")

    def test_h13_unnamed_credentials_count(self):
        for steps in (ALL_SECRETS_HEAD, DYNAMIC_HEAD):
            with self.subTest(steps):
                r = responses(workflow(ON_PRT, steps))
                self.assertEqual(status(r, "triage", "read_repo_secrets"), "unknown")

    def test_h13_write_token_with_head_checkout_makes_push_constants_unknown(self):
        r = responses(workflow(ON_PRT, TOKEN_HEAD, WRITE_TOP))
        for cap in TOKEN_CONSTANTS + ("read_repo_secrets",):
            with self.subTest(cap):
                self.assertEqual(status(r, "triage", cap), "unknown")
        self.assertEqual(status(r, "triage", "overwrite_repo_secrets"), "no")
        self.assertEqual(status(r, "triage", "merge_prs"), "no")

    def test_h13_control_write_token_without_head_checkout_stays_no(self):
        r = responses(workflow(ON_PRT, "      - run: npm ci\n", WRITE_TOP))
        for cap in TOKEN_CONSTANTS + ("read_repo_secrets",):
            with self.subTest(cap):
                self.assertEqual(status(r, "triage", cap), "no")

    def test_h13_control_head_checkout_with_secret_but_no_write_token_keeps_constants_no(self):
        r = responses(workflow(ON_PRT, HEAD_CHECKOUT))
        for cap in TOKEN_CONSTANTS:
            with self.subTest(cap):
                self.assertEqual(status(r, "triage", cap), "no")

    def test_h13_control_head_checkout_without_credential_stays_no(self):
        r = responses(workflow(ON_PRT, TOKEN_HEAD))
        self.assertEqual(status(r, "triage", "read_repo_secrets"), "no")
        self.assertEqual(status(r, "triage", "push_branches"), "no")

    def test_h13_parser_markers(self):
        for on, steps in ((ON_RUN, RUN_HEAD), (ON_RUN, RUN_PRS), (ON_COMMENT, COMMENT_HEAD), (ON_PRT, FORK_REPO)):
            with self.subTest(steps):
                text = workflow(on, steps)
                lines = text.splitlines()
                expected = 1 + max(i for i, line in enumerate(lines) if "uses: actions/checkout" in line)  # the second step
                parsed = parse_workflow("w.yml", text)
                self.assertEqual(parsed["jobs"][0].get("checks_out_untrusted_head"), expected)
        own = parse_workflow("w.yml", workflow(ON_PRT, checkout("repository", "acme-demo/other")))
        self.assertNotIn("checks_out_untrusted_head", own["jobs"][0])


def env_snapshot(owner_type, environments):
    repo = {"full_name": REPO, "endpoint": f"GET /repos/{REPO}"}
    if owner_type:
        repo["owner_type"] = owner_type
    return {"repo": repo, "environments": environments}


EMPTY_ENV = [{"name": "release", "endpoint": "GET env", "reviewers": [], "secrets": []}]


class H18PersonalOwnerTests(unittest.TestCase):
    def test_h18_personal_or_missing_owner_with_empty_environment_is_unknown(self):
        for owner in ("User", None):
            with self.subTest(owner):
                result = capabilities.environment_secret_state(env_snapshot(owner, EMPTY_ENV), "write")
                self.assertEqual(result[0], "unknown")
                self.assertTrue(any(e.get("_vague") for e in result[2]))

    def test_h18_control_no_environment_configured_stays_no(self):
        for owner in ("User", None, "Organization"):
            with self.subTest(owner):
                self.assertEqual(capabilities.environment_secret_state(env_snapshot(owner, []), "write")[0], "no")

    def test_h18_control_organization_with_empty_environment_is_still_unknown(self):
        result = capabilities.environment_secret_state(env_snapshot("Organization", EMPTY_ENV), "write")
        self.assertEqual(result[0], "unknown")


class H09AllowlistTests(unittest.TestCase):
    def test_h09_unknown_actor_type_is_unknown(self):
        r = responses(**pr_ruleset([{"actor_type": "SomethingNew", "actor_id": 1, **ACTOR}]))
        self.assertEqual(status(r, "write", "push_default_branch"), "unknown")

    def test_h09_control_organization_admin_is_no_bypass(self):
        r = responses(**pr_ruleset([{"actor_type": "OrganizationAdmin", "actor_id": 1, **ACTOR}]))
        self.assertEqual(status(r, "write", "push_default_branch"), "no")

    def test_h09_control_role_bypass_wins_over_an_unknown_actor(self):
        r = responses(**pr_ruleset([{"actor_type": "SomethingNew", "actor_id": 1, **ACTOR},
                                    {"actor_type": "RepositoryRole", "actor_id": 4, **ACTOR}]))
        self.assertEqual(status(r, "write", "push_default_branch"), "yes")

    def test_h09_bypass_state_directly(self):
        state = capabilities._bypass_state
        self.assertEqual(state({"bypass_actors": [{"actor_type": "SomethingNew"}]}, "write"), "unknown")
        self.assertEqual(state({"bypass_actors": [{}]}, "write"), "unknown")
        self.assertEqual(state({"bypass_actors": [{"actor_type": "OrganizationAdmin", "actor_id": 1}]}, "write"), "none")
        self.assertEqual(state({"bypass_actors": [{"actor_type": "RepositoryRole", "actor_id": 5}]}, "write"), "none")
        self.assertEqual(state({"bypass_actors": []}, "write"), "none")
        self.assertEqual(state({"bypass_actors": [{"actor_type": "Team", "actor_id": 7}]}, "maintain"), "unknown")


def simulated_snapshot(**extra):
    rule = {"type": "pull_request", "bypass_actors": [],
            "parameters": {"required_approving_review_count": 1, "require_last_push_approval": True}}
    return {"repo": {"full_name": REPO, "endpoint": f"GET /repos/{REPO}", "default_branch": "main"},
            "default_branch": {"name": "main", "simulated_rules": [rule]}, **extra}


class H02SimulatedRuleTests(unittest.TestCase):
    def land(self, snapshot):
        return capabilities.land_without_approval_state(snapshot, "write")

    def test_h02_simulated_rule_with_actions_approval_true_or_unread_is_unknown(self):
        for value in (True, None):
            with self.subTest(value):
                result = self.land(simulated_snapshot(actions_pr_approval={"can_approve": value}))
                self.assertEqual(result[0], "unknown")
                self.assertTrue(result[1][0].get("_vague") or result[1][0].get("_unread"))

    def test_h02_control_simulated_rule_with_approval_off_or_key_absent_is_no(self):
        self.assertEqual(self.land(simulated_snapshot(actions_pr_approval={"can_approve": False}))[0], "no")
        self.assertEqual(self.land(simulated_snapshot())[0], "no")

    def test_h02_control_default_push_is_still_no_under_the_simulated_rule(self):
        snapshot = simulated_snapshot(actions_pr_approval={"can_approve": True})
        self.assertEqual(capabilities.default_push_state(snapshot, "write")[0], "no")


class H17CreateKindTests(unittest.TestCase):
    def test_h17_create_with_tags_blocked_and_branches_open(self):
        r = responses(workflow(ON_CREATE), [ruleset(1, "tag", ["~ALL"], ["creation", "update", "deletion"])])
        self.assertEqual(status(r, "write", "run_release_automation"), "yes")
        self.assertEqual(status(r, "write", "run_credentialed_workflow"), "yes")
        self.assertEqual(status(r, "write", "trigger_tag_workflows"), "no")

    def test_h17_create_with_tags_and_branches_blocked_is_no_everywhere(self):
        r = responses(workflow(ON_CREATE), [ruleset(1, "tag", ["~ALL"], ["creation", "update", "deletion"]),
                                            ruleset(2, "branch", ["~ALL"], ["creation", "update", "deletion"])])
        self.assertEqual(status(r, "write", "run_release_automation"), "no")
        self.assertEqual(status(r, "write", "run_credentialed_workflow"), "no")
        self.assertEqual(status(r, "write", "trigger_tag_workflows"), "no")

    def test_h17_control_create_with_branches_blocked_and_tags_open(self):
        r = responses(workflow(ON_CREATE), [ruleset(2, "branch", ["~ALL"], ["creation"])])
        self.assertEqual(status(r, "write", "trigger_tag_workflows"), "yes")
        self.assertEqual(status(r, "write", "run_release_automation"), "yes")
        self.assertEqual(status(r, "write", "run_credentialed_workflow"), "no")

    def test_h17_create_result_kinds(self):
        snapshot = {"repo": {"full_name": REPO, "default_branch": "main"}, "rulesets": [], "tags": None}
        kinds = [k for k, _, _ in capabilities._trigger_state(snapshot, "w.yml", {"event": "create", "line": 3}, "write")]
        self.assertEqual(sorted(set(kinds)), ["create", "tag"])


if __name__ == "__main__":
    unittest.main()
