from tests.review_helpers import *
import copy
import unittest

from ajar.workflow_parser import parse_workflow

RUN_STEP = "      - run: make test\n"
TOKEN_STEP = "      - run: gh release upload v1 x\n        env:\n          GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}\n"
DYNAMIC_STEP = "      - run: ./p.sh\n        env:\n          T: ${{ secrets[matrix.name] }}\n"
ON_RUN = "  workflow_run:\n    workflows: [CI]\n    types: [completed]"
ENV_WORKFLOW = ("name: W\non:\n  push:\n    tags: ['v*']\njobs:\n  j:\n    runs-on: ubuntu-latest\n"
                "    environment: release\n    steps:\n      - run: ./publish.sh\n        env:\n"
                "          T: ${{ secrets.ENV_TOKEN }}\n")


def repo_body(**changes):
    body = copy.deepcopy(FIXTURE[BASE]["body"])
    owner = changes.pop("owner_type", None)
    if owner:
        body["owner"] = {"type": owner}
    body.update(changes)
    return {BASE: {"body": body}}


def environment(reviewers=False, secrets=()):
    rules = [{"type": "required_reviewers", "reviewers": [{"type": "User"}]}] if reviewers else []
    return {
        f"{BASE}/environments?per_page=100": {"body": {"total_count": 1, "environments": [
            {"name": "release", "protection_rules": rules, "deployment_branch_policy": None}]}},
        f"{BASE}/environments/release/secrets?per_page=100": {"body": {
            "secrets": [{"name": n} for n in secrets], "total_count": len(secrets)}},
    }


NO_REPO_SECRETS = {f"{BASE}/actions/secrets?per_page=100": {"body": {"secrets": [], "total_count": 0}}}
ORG_SECRETS = {f"{BASE}/actions/organization-secrets?per_page=100": {"body": {"secrets": [], "total_count": 0}}}


class H10WorkflowRunTests(unittest.TestCase):
    def test_h10_workflow_run_with_secret_is_unknown_for_triage(self):
        r = responses(workflow(ON_RUN),
                      extra_workflows={"ci.yml": workflow("  pull_request:", RUN_STEP, name="CI")})
        self.assertEqual(status(r, "triage", "run_credentialed_workflow"), "unknown")

    def test_h10_workflow_run_without_credential_stays_no_for_triage(self):
        r = responses(workflow(ON_RUN, RUN_STEP))
        self.assertEqual(status(r, "triage", "run_credentialed_workflow"), "no")

    def test_h10_workflow_run_is_still_yes_for_write(self):
        r = responses(workflow(ON_RUN))
        self.assertEqual(status(r, "write", "run_credentialed_workflow"), "yes")


class H12WorkflowTokenTests(unittest.TestCase):
    def test_h12_token_with_write_permission_is_a_credential_for_triage(self):
        r = responses(workflow(ON_COMMENT, TOKEN_STEP, "permissions:\n  contents: write\n"))
        self.assertEqual(status(r, "triage", "run_credentialed_workflow"), "yes")

    def test_h12_control_read_permission_and_no_secret_is_no_credential(self):
        r = responses(workflow(ON_COMMENT, RUN_STEP, "permissions:\n  contents: read\n"))
        self.assertEqual(status(r, "triage", "run_credentialed_workflow"), "no")

    def test_h12_control_no_permissions_block_records_nothing(self):
        r = responses(workflow(ON_COMMENT, TOKEN_STEP))
        self.assertEqual(status(r, "triage", "run_credentialed_workflow"), "no")

    def test_h12_token_does_not_change_read_repo_secrets(self):
        more = NO_REPO_SECRETS
        r = responses(workflow(ON_COMMENT, TOKEN_STEP, "permissions:\n  contents: write\n"), more=more)
        self.assertEqual(status(r, "write", "read_repo_secrets"), "no")
        self.assertEqual(status(r, "triage", "read_repo_secrets"), "no")

    def test_h12_parser_records_the_write_scope_and_skips_id_token(self):
        parsed = parse_workflow("w.yml", workflow(ON_COMMENT, RUN_STEP, "permissions:\n  contents: write\n"))
        self.assertEqual(parsed["jobs"][0]["token_write_line"], 6)
        self.assertEqual(parsed["jobs"][0]["token_write"], "contents: write")
        oidc = parse_workflow("w.yml", workflow(ON_COMMENT, RUN_STEP, "permissions:\n  id-token: write\n"))
        self.assertNotIn("token_write_line", oidc["jobs"][0])
        text = ("name: W\non:\n  issue_comment:\npermissions: write-all\njobs:\n  j:\n    runs-on: x\n"
                "    permissions:\n      contents: read\n    steps:\n      - run: make\n")
        replaced = parse_workflow("w.yml", text)
        self.assertNotIn("token_write_line", replaced["jobs"][0])


class H13HeadCheckoutTests(unittest.TestCase):
    def test_h13_pull_request_target_with_head_checkout_and_secret_is_unknown_for_triage(self):
        r = responses(workflow(ON_PRT, HEAD_CHECKOUT))
        self.assertEqual(status(r, "triage", "read_repo_secrets"), "unknown")

    def test_h13_control_pull_request_target_without_head_checkout_stays_no(self):
        r = responses(workflow(ON_PRT))
        self.assertEqual(status(r, "triage", "read_repo_secrets"), "no")

    def test_h13_control_other_triage_constants_stay_no(self):
        r = responses(workflow(ON_PRT, HEAD_CHECKOUT))
        self.assertEqual(status(r, "triage", "push_branches"), "no")
        self.assertEqual(status(r, "triage", "overwrite_repo_secrets"), "no")

    def test_h13_run_credentialed_workflow_is_yes_for_triage(self):
        r = responses(workflow(ON_PRT, HEAD_CHECKOUT))
        self.assertEqual(status(r, "triage", "run_credentialed_workflow"), "yes")

    def test_h13_parser_records_only_the_head_checkout(self):
        parsed = parse_workflow("w.yml", workflow(ON_PRT, HEAD_CHECKOUT))
        self.assertEqual(parsed["jobs"][0]["checks_out_untrusted_head"], 10)
        plain = parse_workflow("w.yml", workflow(ON_PRT))
        self.assertNotIn("checks_out_untrusted_head", plain["jobs"][0])


class H15DynamicSecretTests(unittest.TestCase):
    def test_h15_dynamic_secret_name_is_a_credential_for_triage(self):
        r = responses(workflow(ON_COMMENT, DYNAMIC_STEP))
        self.assertEqual(status(r, "triage", "run_credentialed_workflow"), "yes")

    def test_h15_parser_tells_dynamic_from_literal_names(self):
        parsed = parse_workflow("w.yml", workflow(ON_COMMENT, DYNAMIC_STEP))
        self.assertEqual([(r["job"], r.get("dynamic")) for r in parsed["all_secrets_refs"]], [("j", True)])
        self.assertEqual(parsed["secret_refs"], [])
        fmt = parse_workflow("w.yml", workflow(
            ON_COMMENT, "      - run: ./p.sh\n        env:\n          T: ${{ secrets[format('{0}_KEY', inputs.env)] }}\n"))
        self.assertEqual(len(fmt["all_secrets_refs"]), 1)
        literal = parse_workflow("w.yml", workflow(
            ON_COMMENT, "      - run: ./p.sh\n        env:\n          T: ${{ secrets['PUBLISH_TOKEN'] }}\n"))
        self.assertEqual(literal["all_secrets_refs"], [])
        self.assertEqual([r["name"] for r in literal["secret_refs"]], ["PUBLISH_TOKEN"])


class H18EnvironmentSecretTests(unittest.TestCase):
    def test_h18_org_environment_without_secrets_is_unknown(self):
        more = {**repo_body(owner_type="Organization"), **ORG_SECRETS, **environment(reviewers=True)}
        r = responses(workflow(ON_TAG), more=more)
        self.assertEqual(status(r, "write", "overwrite_environment_secrets"), "unknown")
        self.assertEqual(status(r, "maintain", "overwrite_environment_secrets"), "unknown")

    def test_h18_control_no_environment_configured_stays_no(self):
        more = {**repo_body(owner_type="Organization"), **ORG_SECRETS}
        r = responses(workflow(ON_TAG), more=more)
        self.assertEqual(status(r, "write", "overwrite_environment_secrets"), "no")

    def test_h18_personal_repository_environment_without_secrets_is_unknown(self):
        r = responses(workflow(ON_TAG), more=environment())
        self.assertEqual(status(r, "write", "overwrite_environment_secrets"), "unknown")


class H19ReviewersPlanTests(unittest.TestCase):
    def test_h19_private_repository_reviewer_is_not_gated(self):
        more = {**repo_body(private=True, visibility="private"), **NO_REPO_SECRETS,
                **environment(reviewers=True, secrets=["ENV_TOKEN"])}
        r = responses(ENV_WORKFLOW, more=more)
        self.assertEqual(status(r, "write", "read_repo_secrets"), "unknown")
        self.assertEqual(status(r, "write", "run_release_automation"), "unknown")

    def test_h19_control_public_repository_keeps_gated(self):
        more = {**NO_REPO_SECRETS, **environment(reviewers=True, secrets=["ENV_TOKEN"])}
        r = responses(ENV_WORKFLOW, more=more)
        self.assertEqual(status(r, "write", "read_repo_secrets"), "gated")
        self.assertEqual(status(r, "write", "run_release_automation"), "gated")


if __name__ == "__main__":
    unittest.main()
