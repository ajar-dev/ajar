"""The stable result of `check`: the --json output, and what the terminal text is rendered from.

Format documented in docs/json-output.md. Bump SCHEMA_VERSION on any incompatible change.
"""
from __future__ import annotations

import re
import time
from urllib.parse import unquote

from . import __version__
from .capabilities import ROLES, analyze
from .recommend import INTENTS, read_impacts, recommend, required_short

SCHEMA_VERSION = 1
TOOL = {"package": "ajar-cli", "version": __version__}


def _endpoint_key(endpoint: str) -> str:
    return unquote(endpoint or "")


def unknown_reason(cap: dict, unread: list[dict]) -> str | None:
    """Why a capability is unknown, when every read behind it failed for one reason and nothing else is
    uncertain: "api_limit" when each read was left out by GitHub's rate limit; "plan" when each is GitHub's
    "not on this plan" 403; "needs_admin" when each is any other 403, or a 401 from a read made with no login
    (GitHub answers these endpoints only to an account with admin). "other" for any other unknown (a mix
    included); None when the status is known."""
    if cap["status"] != "unknown":
        return None
    by_endpoint = {_endpoint_key(item.get("endpoint")): item for item in unread}
    gaps = [by_endpoint.get(_endpoint_key(endpoint)) or {}
            for item in cap["evidence"] for endpoint in item.get("_unread", [])]
    if not gaps or any(item.get("_vague") for item in cap["evidence"]):
        return "other"
    if all(item.get("limit") for item in gaps):
        return "api_limit"
    if any(item.get("limit") for item in gaps):
        return "other"
    if all(item.get("status") in (401, 403) for item in gaps):
        plan = [bool(item.get("plan")) for item in gaps]
        if all(plan):
            return "plan"
        if not any(plan):
            return "needs_admin"
    return "other"


# The fine-grained token permission that reads each endpoint this tool uses (repository permissions).
# Checked on 14/11/2026 against two sources that agreed on every line: the docs page "Permissions required for
# fine-grained personal access tokens" and the X-Accepted-GitHub-Permissions header of real responses (200 and
# 403) to these endpoints. An endpoint not listed here gets no permission, and the text says "not confirmed".
DOC_FINE_GRAINED = ("https://docs.github.com/en/rest/authentication/"
                    "permissions-required-for-fine-grained-personal-access-tokens")
TOKEN_PERMISSIONS = (
    (re.compile(r"/actions/secrets"), "Secrets: read"),
    (re.compile(r"/actions/organization-secrets"), "Secrets: read"),
    (re.compile(r"/environments/[^/]+/secrets"), "Environments: read"),
    (re.compile(r"/environments/[^/]+/deployment-branch-policies"), "Actions: read"),
    # Docs only (same page, "Repository permissions for Actions", checked 14/11/2026); its header not seen yet.
    (re.compile(r"/environments/[^/]+/deployment_protection_rules"), "Actions: read"),
    (re.compile(r"/environments"), "Actions: read"),
    (re.compile(r"/actions/workflows"), "Actions: read"),
    (re.compile(r"/actions/permissions"), "Administration: read"),
    (re.compile(r"/immutable-releases"), "Administration: read"),
    (re.compile(r"/branches/[^/]+/protection"), "Administration: read"),
    (re.compile(r"/branches/[^/]+"), "Contents: read"),
    (re.compile(r"/rules/branches/[^/]+"), "Metadata: read"),
    (re.compile(r"/rulesets(/\d+)?"), "Metadata: read"),
    (re.compile(r"/tags"), "Metadata: read"),
    (re.compile(r"/releases"), "Contents: read"),
    (re.compile(r"/contents/.*"), "Contents: read"),
    (re.compile(r""), "Metadata: read"),
)
_FINE_GRAINED_403 = re.compile(r"resource not accessible by (personal access token|integration)", re.I)
_ROLE_403 = re.compile(r"must have admin rights|must be an admin|admin access", re.I)


def token_permission(endpoint: str, *names: str) -> str | None:
    """`names`: the repository's canonical name and the one the check was asked for (reads go to the latter,
    and GitHub redirects a renamed or moved repository, so the two can differ)."""
    path = _endpoint_key(endpoint)
    prefix = next((p for p in (f"GET /repos/{name}" for name in names if name) if path.startswith(p)), None)
    if prefix is None:
        return None
    tail = path[len(prefix):]
    return next((permission for pattern, permission in TOKEN_PERMISSIONS if pattern.fullmatch(tail)), None)


def read_access(item: dict, repo: dict) -> dict:
    """Who could read a read that failed with HTTP 403: `cause` is "plan" (GitHub does not offer it on this
    plan here; no token changes that), "token" (the account has admin here, so the token lacks the
    permission), "account" (the account lacks the role the read needs) or "not_confirmed". Empty for other
    failures. `permission` is the fine-grained permission that reads it, when known. A read left out by the
    rate limit gets `cause` "api_limit"; a 401 to a read made with no login gets "no_login"."""
    if item.get("limit"):
        when = f" after {time.strftime('%H:%M UTC', time.gmtime(item['reset']))}" if item.get("reset") else " later"
        return {"cause": "api_limit", "how_to_read": f"log in with gh auth login (or set GITHUB_TOKEN), or run the "
                                                     f"check again{when}"}
    if item.get("status") == 401:
        return {"cause": "no_login", "how_to_read": "GitHub shows this only to a logged-in account with admin on "
                                                    "this repository: run gh auth login (or set GITHUB_TOKEN) with "
                                                    "such an account"}
    if item.get("status") != 403:
        return {}
    asked = (repo.get("endpoint") or "").removeprefix("GET /repos/")  # the name the reads were made with
    permission = token_permission(item.get("endpoint"), repo.get("full_name") or "", asked)
    if item.get("plan"):
        return {"cause": "plan", "how_to_read": "GitHub does not offer this on this plan here; no token or role changes that"}
    reason, admin = item.get("reason") or "", repo.get("viewer_admin")
    needs = permission or "a permission that is not confirmed"
    if _ROLE_403.search(reason) or (admin is False and "personal access token" in reason.lower()
                                    and permission == "Administration: read"):
        cause, text = "account", (f"this account has no admin on this repository; only a token from an account "
                                  f"that has it, with {needs}, can read it")
    elif admin is True and _FINE_GRAINED_403.search(reason):
        cause, text = "token", f"your token lacks {needs}; this account has admin here, so a token with it can read it"
    else:
        cause, text = "not_confirmed", ("not confirmed whether the token or the account is missing it; "
                                        + (f"the token permission that reads it is {permission}" if permission
                                           else "the token permission that reads it is not confirmed either"))
    return {"cause": cause, **({"permission": permission} if permission else {}), "how_to_read": text}


def _unread_items(unread: list[dict], repo: dict, impacts: dict) -> list[dict]:
    """The failed reads, each with who could read it and whether reading it could change the recommendation."""
    items = []
    for item in unread:
        extra = read_access(item, repo)
        if item.get("endpoint") in impacts:
            extra["impact"] = impacts[item["endpoint"]]
        items.append({**item, **extra})
    return items


def token_advice(unread: list[dict], full_name: str) -> str | None:
    """One line for the token, when every 403 that is not the plan's is the token's own."""
    blocked = [u for u in unread if u.get("status") == 403 and u.get("cause") != "plan"]
    if not blocked or any(u.get("cause") != "token" for u in blocked):
        return None
    permissions = sorted({u["permission"] for u in blocked if u.get("permission")})
    if not permissions or len(permissions) < len({u.get("permission") for u in blocked}):
        return None
    return (f"add {', '.join(permissions)} to your fine-grained token for {full_name} (repository permissions, "
            "keeping the ones it has), or create one with them, and run the check again")


def _public(value):
    """A copy without the calculation's internal marks (keys starting with "_")."""
    if isinstance(value, dict):
        return {k: _public(v) for k, v in value.items() if not (isinstance(k, str) and k.startswith("_"))}
    if isinstance(value, list):
        return [_public(v) for v in value]
    return value


def _capability(cap: dict, unread: list[dict]) -> dict:
    out = {"id": cap["id"], "status": cap["status"], "summary": cap["summary"], "evidence": cap["evidence"],
           "notes": cap["notes"], "details": cap["details"], "unknown_reason": unknown_reason(cap, unread)}
    if cap.get("assumptions"):
        out["assumptions"] = cap["assumptions"]
    return out


def _summary(full_name: str, intent: str, rec: dict) -> str:
    role = rec["smallest_role_covering_request"]
    now = rec["recommended_now"]
    pre = rec.get("plan_precondition")
    if pre and rec["decision"] == "confirm_first":  # not only the unknowns stand between now and the role
        return (f"{full_name}: {role} covers {intent}, but this GitHub plan does not allow {pre['what']} here, so "
                f"{role} would be unprotected, and part of the configuration could not be read; "
                f"recommended now: {now}.")
    waiting = rec.get("waiting_for")
    changes = [c for c in rec["config_changes"] if c["required"] and waiting and c["id"] in waiting["changes"]]
    if waiting and changes and rec["decision"] == "confirm_first":
        # The role waits for a required change; reading more is a second, separate reason, named only
        # when a capability that stays open after the change depends on it.
        reads = len(waiting["reads"])
        return (f"{full_name}: {role} covers {intent} but waits for {'; '.join(required_short(c) for c in changes)}"
                + (f" and {reads} failed read{'s' if reads > 1 else ''}" if reads else "")
                + f"; recommended now: {now}.")
    if waiting and waiting["reads"] and rec["decision"] == "harden_first":
        return (f"{full_name}: {role} covers {intent} but reaches credentials with no approval step, and "
                + (f"{len(waiting['reads'])} failed reads also hold" if len(waiting["reads"]) > 1 else "1 failed read also holds")
                + f" it back; recommended now: {now}.")
    warning = rec.get("plan_warning")
    if warning and rec["decision"] == "grant_now":
        return (f"{full_name}: {role} covers {intent} and reaches no credential here; recommended: {now}, "
                f"but {warning['text']}.")
    texts = {
        "grant_now": f"{role} covers {intent} and reaches no credential here; recommended: {now}, with the protections below.",
        "confirm_first": f"{role} covers {intent}, but part of the configuration could not be read; recommended now: {now}.",
        "harden_first": f"{role} covers {intent} but reaches credentials with no approval step; recommended now: {now}.",
        "no_role_needed": f"{intent} needs no role on this personal account repository; recommended: {now}.",
        "no_role_confirmed": f"no role could be confirmed to cover {intent}; recommended now: {now}.",
    }
    return f"{full_name}: {texts[rec['decision']]}"


def build_result(snapshot: dict, intent: str) -> dict:
    """Assumes a readable snapshot (`analyze(snapshot)["readable"]`)."""
    analysis = analyze(snapshot)
    rec = recommend(snapshot, intent)
    repo = snapshot["repo"]
    availability = analysis["role_availability"]
    changes = rec["config_changes"]
    raised = rec["protections_if_raised"]
    covers_with_write = rec["smallest_role_covering_request"] == "write"
    unread = snapshot.get("unread") or []
    # Changes this plan does not allow here: left out of the simulation behind the residual risk.
    excluded = [c["id"] for c in (changes if rec["smallest_role_covering_request"] else raised)
                if c.get("available") is False]
    result = {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "tool": TOOL,
        "repository": {key: repo.get(key) for key in ("full_name", "owner_type", "default_branch", "visibility", "archived")},
        "collected_at": snapshot.get("collected_at"),
        "intent": {"id": intent, "description": INTENTS[intent]["description"],
                   "tasks": [{"capability": cap, "text": text} for cap, text in INTENTS[intent]["tasks"].items()]},
        "summary": _summary(repo["full_name"], intent, rec),
        "roles": {
            role: {"available": availability[role]["grantable"], "note": availability[role]["note"],
                   "availability_evidence": availability[role]["evidence"],
                   "capabilities": [_capability(c, unread) for c in analysis["capabilities"][role]]}
            for role in ROLES
        },
        "alerts": analysis["alerts"],
        "recommendation": {
            "decision": rec["decision"],
            "smallest_role": rec["smallest_role_covering_request"],
            "role_now": rec["role_now"],
            "recommended_now": rec["recommended_now"],
            "role_after_condition": rec["recommended_after_condition"],
            "condition": rec["upgrade_condition"],
            "required_changes": [c for c in changes if c["required"]],
            "blocked_by": rec["what_blocks_larger_role"],
            "tasks_left_with_maintainer": rec["tasks_left_with_maintainer"],
            "unlocks_now": rec["unlocks_now"],
            "role_note": rec["availability_note"],
            "simulation": rec["simulation_after_changes"],
            # only when the plan says no, so other results keep their exact shape
            **({"plan_precondition": rec["plan_precondition"]} if rec.get("plan_precondition") else {}),
            **({"plan_warning": rec["plan_warning"]} if rec.get("plan_warning") else {}),
            # only with failed reads or a confirm_first, so the demos keep their exact shape
            **({"waiting_for": rec["waiting_for"]} if rec.get("waiting_for") and (
                rec["waiting_for"]["reads"] or rec["waiting_for"]["unresolved"] or rec["decision"] == "confirm_first")
               else {}),
        },
        "protections": {
            "for_role": "write",
            "applies_to_recommended_role": covers_with_write,
            "changes": [c for c in (changes if covers_with_write else raised) if not c["required"]],
            "required_if_raised": [c for c in raised if c["required"]],
            "in_place": rec["protections_in_place"],
        },
        "residual_risk": {"role": rec["residual_role"], "text": rec["residual_risk"],
                          **({"plan_excluded": excluded} if excluded else {})},
        "unread": _unread_items(analysis["unread"], repo, read_impacts(snapshot, intent, rec)),
        "not_visible": rec["not_visible"],
    }
    advice = token_advice(result["unread"], repo["full_name"])
    if advice:  # only when every failed read is the token's own
        result["token_advice"] = advice
    if snapshot.get("plan_limited"):  # only when GitHub said so, so other results keep their exact shape
        result["plan_limited"] = snapshot["plan_limited"]
    return {**_public(result), "snapshot": snapshot}


def build_error(kind: str, message: str, exit_code: int, repo: str | None = None, unread: list | None = None) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": False,
        "tool": TOOL,
        "repository": {"full_name": repo},
        "error": {"kind": kind, "message": message, "exit_code": exit_code},
        "unread": unread or [],
    }
