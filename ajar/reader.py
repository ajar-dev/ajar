"""Collect a repository's configuration into a plain, JSON-serializable snapshot.

Anything that cannot be read becomes None plus an entry in `unread`.
Unknown data is never treated as safe by the calculation.
"""
from __future__ import annotations

import base64
import binascii
import re
from datetime import datetime, timezone
from urllib.parse import quote

from .api import FATAL_KINDS, KIND_RATE, ApiResult, ReadStopped, gh_get, plan_limited
from .workflow_parser import parse_workflow

# Always used with fullmatch, and \Z instead of $: "$" would also accept a newline at the end.
REPO_RE = re.compile(r"\A(?!\.\.?/)[A-Za-z0-9_.-]+/(?!\.\.?\Z)[A-Za-z0-9_.-]+\Z")


NO_CLASSIC_PROTECTION = {"classic": False, "required_approvals": 0, "dismisses_stale": False,
                         "requires_last_push_approval": False, "requires_pull_request": False,
                         "requires_status_checks": False, "restricts_pushers": False}


def no_classic_protection(result) -> bool:
    """GitHub's 404 "Branch not protected": the branch has no classic protection (only rulesets, if any).
    Any other 404, a 403 or an error stays "not read"."""
    return result.status == 404 and "branch not protected" in (result.error or "").lower()


class InvalidRepo(ValueError):
    pass


API_LIMIT_REASON = "GitHub API rate limit reached; not read"


class _Reader:
    def __init__(self, full_name: str, get=gh_get, limit_is_gap: bool = False):
        self.base = f"repos/{full_name}"
        self._get = get
        self.unread: list[dict] = []
        self.plan_limited: list[dict] = []
        self.public = True  # set from the repository data; until then no 403 is read as a plan limit
        # With `limit_is_gap`, a rate limit reached after the repository data was read does not stop the read:
        # that read and every later one become unread items marked `limit` (unknown, never safe), and no more
        # requests are sent. The reads are in order of importance, so what is left out is what matters least.
        self.limit_is_gap = limit_is_gap
        self.started = False
        self.limit: ApiResult | None = None

    def get(self, path: str, paginate: bool = False) -> ApiResult:
        if self.limit is not None:
            return ApiResult("GET /" + path.split("?")[0], False, status=self.limit.status, kind=KIND_RATE,
                             error=self.limit.error, data=self.limit.data)
        result = self._get(path, paginate=paginate)
        if result.kind == KIND_RATE and self.limit_is_gap and self.started:
            self.limit = result
        return result

    def limited(self, result: ApiResult) -> bool:
        return result.kind == KIND_RATE and self.limit is not None

    def fetch(self, what: str, path: str, paginate: bool = False, feature: str | None = None) -> ApiResult:
        result = self.get(path, paginate=paginate)
        if not result.ok and not self.absent_on_plan(what, result, feature):
            self.record_failure(what, result)
        return result

    def absent_on_plan(self, what: str, result: ApiResult, feature: str | None) -> bool:
        """The plan's 403 on a feature whose absence is itself the answer (rulesets, branch protection): per the
        docs they exist only in public repositories on GitHub Free, so none can apply. Recorded apart, not unread."""
        if feature is None or self.public or not plan_limited(result):
            return False
        self.plan_limited.append({"what": what, "feature": feature, "endpoint": result.endpoint,
                                  "status": result.status, "reason": result.error})
        return True

    def has_plan_limit(self, feature: str) -> bool:
        return any(item["feature"] == feature for item in self.plan_limited)

    def record_failure(self, what: str, result: ApiResult) -> None:
        if self.limited(result):
            reset = (result.data or {}).get("reset") if isinstance(result.data, dict) else None
            self.unread.append({"what": what, "endpoint": result.endpoint, "status": result.status,
                                "reason": API_LIMIT_REASON, "limit": True, **({"reset": reset} if reset else {})})
            return
        if result.kind in FATAL_KINDS:
            raise ReadStopped(result)
        item = {
            "what": what,
            "endpoint": result.endpoint,
            "status": result.status,
            "reason": result.error,
        }
        if not self.public and plan_limited(result):
            item["plan"] = True  # the plan lacks this feature here; admin rights would not change the answer
        self.unread.append(item)

    def contents_readable(self, ref: str) -> bool:
        """Does a content read of this repository, at this ref, work? Proves that a 404 inside it is an absence."""
        root = self.get(f"{self.base}/contents/?ref={quote(ref, safe='')}", paginate=False)
        if root.kind in FATAL_KINDS and not self.limited(root):
            raise ReadStopped(root)
        return root.ok and isinstance(root.data, list)

    def workflows(self, ref: str) -> list[dict] | None:
        states: dict[str, str] = {}
        listed = self.fetch("workflow states", f"{self.base}/actions/workflows?per_page=100", True)
        if listed.ok:
            states = {w["path"]: w.get("state") for w in listed.data.get("workflows", [])}
        directory = self.get(f"{self.base}/contents/.github/workflows?ref={quote(ref, safe='')}", paginate=False)
        listed_from_dir = any(p.startswith(".github/workflows/") for p in states)
        if directory.status == 404 and listed.ok and not listed_from_dir:
            return []  # no directory, and GitHub lists no workflow from it (only its own dynamic ones, if any)
        if directory.status == 404 and not listed_from_dir and self.contents_readable(ref):
            return []  # another content read of the same ref worked, so the 404 means the directory is absent
        if not directory.ok or not isinstance(directory.data, list):
            self.record_failure(".github/workflows directory", directory)
            return None
        workflows = []
        for entry in directory.data:
            path = entry.get("path", "")
            if entry.get("type") != "file" or not path.endswith((".yml", ".yaml")):
                continue
            content = self.fetch(f"file {path}",
                                 f"{self.base}/contents/{quote(path)}?ref={quote(ref, safe='')}")
            if not content.ok:
                workflows.append({"path": path, "state": states.get(path), "unreadable": True,
                                  "triggers": [], "jobs": [], "secret_refs": [],
                                  "github_token_lines": [], "all_secrets_lines": [],
                                  "all_secrets_refs": [], "parse_error": content.error})
                continue
            try:
                text = base64.b64decode(content.data.get("content", "")).decode("utf-8")
            except (binascii.Error, UnicodeDecodeError, ValueError):
                self.unread.append({"what": f"content of {path}", "endpoint": content.endpoint,
                                    "status": 200, "reason": "could not decode"})
                workflows.append({"path": path, "state": states.get(path), "unreadable": True,
                                  "triggers": [], "jobs": [], "secret_refs": [],
                                  "github_token_lines": [], "all_secrets_lines": [],
                                  "all_secrets_refs": [], "parse_error": "unreadable content"})
                continue
            workflow = parse_workflow(path, text, states.get(path))
            if workflow["parse_error"]:
                self.unread.append({"what": f"structure of {path}", "endpoint": content.endpoint,
                                    "status": 200, "reason": workflow["parse_error"]})
            workflows.append(workflow)
        return workflows

    def environments(self) -> list[dict] | None:
        listed = self.fetch("environments", f"{self.base}/environments?per_page=100", True)
        if not listed.ok:
            return None
        environments = []
        for raw in listed.data.get("environments", []):
            name = raw.get("name", "")
            encoded = quote(name, safe="")
            reviewers, wait_timer, prevent_self_review = [], 0, False
            for rule in raw.get("protection_rules") or []:
                if rule.get("type") == "required_reviewers":
                    prevent_self_review = bool(rule.get("prevent_self_review"))
                    # Only the kind of reviewer: the output talks about configuration, not people.
                    reviewers += [item.get("type") or "?" for item in rule.get("reviewers") or []]
                elif rule.get("type") == "wait_timer":
                    wait_timer = rule.get("wait_timer") or 0
            policy = raw.get("deployment_branch_policy")
            patterns = None
            if policy and policy.get("custom_branch_policies"):
                custom = self.fetch(f"branch/tag rules of environment {name}",
                                    f"{self.base}/environments/{encoded}/deployment-branch-policies?per_page=100",
                                    True)
                if custom.ok:
                    patterns = [{"name": p.get("name"), "type": p.get("type")}
                                for p in custom.data.get("branch_policies", [])]
            # Custom deployment protection rules (an app that approves or rejects) are a gate the environment
            # list does not show. Read only where it decides the answer: a branch/tag limit with no reviewer.
            custom_rules = None
            if policy and policy.get("custom_branch_policies") and not reviewers:
                custom = self.fetch(f"custom deployment protection rules of environment {name}",
                                    f"{self.base}/environments/{encoded}/deployment_protection_rules")
                if custom.ok:
                    custom_rules = [{"app": (r.get("app") or {}).get("slug"), "enabled": r.get("enabled")}
                                    for r in custom.data.get("custom_deployment_protection_rules") or []]
            secrets = self.fetch(f"secret names of environment {name}",
                                 f"{self.base}/environments/{encoded}/secrets?per_page=100", True)
            environment = {
                "name": name,
                "endpoint": f"GET /{self.base}/environments",
                "reviewers": reviewers,
                "prevent_self_review": prevent_self_review,
                "wait_timer": wait_timer,
                "can_admins_bypass": raw.get("can_admins_bypass"),
                "branch_policy": policy,
                "branch_patterns": patterns,
                "secrets": [s["name"] for s in secrets.data.get("secrets", [])] if secrets.ok else None,
            }
            if custom_rules is not None:  # only when read, so results without it keep their exact shape
                environment["custom_rules"] = custom_rules
            environments.append(environment)
        return environments

    def rulesets(self) -> list[dict] | None:
        listed = self.fetch("rulesets", f"{self.base}/rulesets?includes_parents=true&per_page=100", True,
                            feature="rulesets")
        if not listed.ok:
            return [] if self.has_plan_limit("rulesets") else None
        rulesets = []
        for raw in listed.data or []:
            endpoint = f"{self.base}/rulesets/{raw['id']}"
            detail = self.fetch(f"details of ruleset {raw.get('name')}", endpoint)
            ref_name = ((detail.data or {}).get("conditions") or {}).get("ref_name") or {} if detail.ok else {}
            entry = {
                "id": raw["id"],
                "name": raw.get("name"),
                "target": raw.get("target"),
                "enforcement": raw.get("enforcement"),
                "source_type": raw.get("source_type"),
                "endpoint": "GET /" + endpoint,
                "include": ref_name.get("include") if detail.ok else None,
                "exclude": ref_name.get("exclude") if detail.ok else None,
                "rules": [r.get("type") for r in detail.data.get("rules", [])] if detail.ok else None,
                # Per the REST docs, only returned to callers with write access to the ruleset.
                "bypass_actors": detail.data.get("bypass_actors") if detail.ok else None,
            }
            # Environments a "require deployments to succeed" rule names (None: listed without them). Only when
            # the rule is there, so results without it keep their exact shape.
            deploy = [r for r in detail.data.get("rules", []) if r.get("type") == "required_deployments"] \
                if detail.ok else []
            if deploy:
                names = [(r.get("parameters") or {}).get("required_deployment_environments") for r in deploy]
                entry["required_deployments"] = (None if any(not isinstance(n, list) for n in names)
                                                 else sorted({e for n in names for e in n}))
            rulesets.append(entry)
        return rulesets

    def default_branch(self, branch: str) -> dict:
        encoded = quote(branch, safe="")
        summary = self.fetch(f"branch {branch}", f"{self.base}/branches/{encoded}")
        rules = self.fetch(f"active rules on branch {branch}", f"{self.base}/rules/branches/{encoded}?per_page=100",
                           True, feature="branch_rules")
        no_rules = not rules.ok and self.has_plan_limit("branch_rules")
        info = {
            "name": branch,
            "endpoint": f"GET /{self.base}/branches/{branch}",
            "rules_endpoint": f"GET /{self.base}/rules/branches/{branch}",
            "protected": summary.data.get("protected") if summary.ok else None,
            "protection": None,
            "active_rules": ([{"type": r.get("type"), "ruleset_id": r.get("ruleset_id"),
                               "parameters": r.get("parameters")} for r in rules.data]
                             if rules.ok else [] if no_rules else None),
        }
        if info["protected"]:  # details need admin rights and may come back 403
            detail = self.get(f"{self.base}/branches/{encoded}/protection", paginate=False)
            if detail.ok:
                reviews = detail.data.get("required_pull_request_reviews") or {}
                info["protection"] = {
                    "classic": True,
                    "required_approvals": reviews.get("required_approving_review_count", 0),
                    "dismisses_stale": bool(reviews.get("dismiss_stale_reviews")),
                    "requires_last_push_approval": bool(reviews.get("require_last_push_approval")),
                    "requires_pull_request": "required_pull_request_reviews" in detail.data,
                    "requires_status_checks": "required_status_checks" in detail.data,
                    "restricts_pushers": "restrictions" in detail.data,
                }
            elif no_classic_protection(detail) or \
                    self.absent_on_plan(f"classic protection of branch {branch}", detail, "classic_protection"):
                # A known state: GitHub says so itself (no classic protection, or none on this plan here).
                info["protection"] = dict(NO_CLASSIC_PROTECTION)
            elif (summary.data.get("protection") or {}).get("enabled") is False:
                # The branch itself says protection.enabled=false (read; it stays true under classic protection):
                # no classic protection, so the 403 on the details does not leave it unread.
                info["protection"] = {**NO_CLASSIC_PROTECTION, "read_from": "branch"}
            else:
                self.record_failure(f"classic protection of branch {branch}", detail)
        return info

    def release_state(self) -> dict:
        """Tags, published releases and the immutable releases setting."""
        state = {"tags": None, "releases": None, "immutable_releases": None}
        tags = self.fetch("existing tags", f"{self.base}/tags?per_page=1")
        if tags.ok:
            state["tags"] = {"any": bool(tags.data), "endpoint": f"GET /{self.base}/tags"}
            name = (tags.data[0] or {}).get("name") if tags.data and isinstance(tags.data, list) else None
            if isinstance(name, str) and name:  # the first tag listed: shows how tags are named here
                state["tags"]["name"] = name
        releases = self.fetch("published releases", f"{self.base}/releases?per_page=100", True)
        if releases.ok:
            items = releases.data or []
            state["releases"] = {"count": len(items),
                                 "mutable": sum(1 for r in items if r.get("immutable") is not True),
                                 "endpoint": f"GET /{self.base}/releases"}
        # The docs say 404 means "not enabled", but this endpoint answered 200 with enabled=false
        # when tested. So 403/404 stay unknown instead of being read as a setting.
        immutable = self.fetch("immutable releases", f"{self.base}/immutable-releases")
        if immutable.ok:
            state["immutable_releases"] = {"enabled": immutable.data.get("enabled"),
                                           "enforced_by_owner": immutable.data.get("enforced_by_owner"),
                                           "endpoint": f"GET /{self.base}/immutable-releases"}
        return state


def read_repository(full_name: str, get=gh_get, limit_is_gap: bool = False) -> dict:
    if not isinstance(full_name, str) or not REPO_RE.fullmatch(full_name):
        raise InvalidRepo(f"invalid repository: {full_name!r} (use OWNER/REPO)")
    reader = _Reader(full_name, get, limit_is_gap)
    snapshot = {
        "repo": None,
        "collected_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "workflows": None,
        "environments": None,
        "rulesets": None,
        "repo_secrets": None,
        "org_secrets": None,
        "actions": None,
        "default_branch": None,
        "tags": None,
        "releases": None,
        "immutable_releases": None,
        "unread": reader.unread,
    }
    meta = reader.fetch("repository data", reader.base)
    if not meta.ok:
        return snapshot
    reader.started = True
    data = meta.data
    canonical = data.get("full_name")
    if isinstance(canonical, str) and REPO_RE.fullmatch(canonical):
        # GitHub redirects a renamed or moved repository: only this first read goes to the typed name.
        # Every other read and every endpoint the snapshot records uses the canonical name, which is also
        # the one capabilities.py and recommend.py build their endpoints from.
        reader.base = f"repos/{canonical}"
    owner_type = (data.get("owner") or {}).get("type")
    branch = data.get("default_branch")
    snapshot["repo"] = {
        "full_name": data.get("full_name"),
        "endpoint": "GET /" + reader.base,
        "owner_type": owner_type,
        "default_branch": branch,
        "visibility": data.get("visibility"),
        "allow_forking": data.get("allow_forking"),
        "archived": data.get("archived"),
    }
    reader.public = data.get("visibility") == "public"
    if not branch:
        reader.unread.append({"what": "default branch", "endpoint": snapshot["repo"]["endpoint"],
                              "status": 200, "reason": "the repository reports no default branch"})
        return snapshot
    snapshot["workflows"] = reader.workflows(branch)
    snapshot["environments"] = reader.environments()
    snapshot["rulesets"] = reader.rulesets()
    snapshot["default_branch"] = reader.default_branch(branch)
    snapshot.update(reader.release_state())
    secrets = reader.fetch("repository secret names", f"{reader.base}/actions/secrets?per_page=100", True)
    if secrets.ok:
        snapshot["repo_secrets"] = [s["name"] for s in secrets.data.get("secrets", [])]
    if owner_type == "Organization":
        org = reader.fetch("organization secret names visible to the repository",
                           f"{reader.base}/actions/organization-secrets?per_page=100", True)
        if org.ok:
            snapshot["org_secrets"] = [s["name"] for s in org.data.get("secrets", [])]
    else:
        snapshot["org_secrets"] = []  # a user-owned repository has no organization secrets
    actions = reader.fetch("whether Actions is enabled", f"{reader.base}/actions/permissions")
    if actions.ok:
        snapshot["actions"] = {"enabled": actions.data.get("enabled"),
                               "endpoint": f"GET /{reader.base}/actions/permissions"}
    # "Allow GitHub Actions to create and approve pull requests": read only where it decides an answer (the
    # default branch requires an approval), and recorded only when the read was attempted (None: it failed).
    branch_info = snapshot["default_branch"] or {}
    needs_approval = any(
        r.get("type") == "pull_request"
        and ((r.get("parameters") or {}).get("required_approving_review_count") or 0) >= 1
        for r in branch_info.get("active_rules") or []
    ) or ((branch_info.get("protection") or {}).get("required_approvals") or 0) >= 1
    if needs_approval:
        approval_path = f"{reader.base}/actions/permissions/workflow"
        approval = reader.fetch("whether GitHub Actions can approve pull requests", approval_path)
        can_approve = None
        if approval.ok:
            value = approval.data.get("can_approve_pull_request_reviews") if isinstance(approval.data, dict) else None
            if isinstance(value, bool):
                can_approve = value
            else:
                reader.unread.append({"what": "whether GitHub Actions can approve pull requests",
                                      "endpoint": "GET /" + approval_path, "status": 200,
                                      "reason": "the answer has no can_approve_pull_request_reviews"})
        snapshot["actions_pr_approval"] = {"can_approve": can_approve, "endpoint": "GET /" + approval_path}
    if reader.plan_limited:  # only when present, so results without it keep their exact shape
        snapshot["plan_limited"] = reader.plan_limited
    # Whether the account running the check has admin here (GitHub's `permissions` in the repository data):
    # it tells a token that lacks a permission from an account that lacks the role. Kept only when a read
    # failed with a 403 that is not the plan's, so results without one keep their exact shape.
    viewer_admin = (data.get("permissions") or {}).get("admin")
    if isinstance(viewer_admin, bool) and any(u.get("status") == 403 and not u.get("plan") and not u.get("limit")
                                             for u in reader.unread):
        snapshot["repo"]["viewer_admin"] = viewer_admin
    return snapshot
