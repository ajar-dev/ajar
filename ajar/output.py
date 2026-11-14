"""The stable result of `check`: the --json output, and what the terminal text is rendered from.

Format documented in docs/json-output.md. Bump SCHEMA_VERSION on any incompatible change.
"""
from __future__ import annotations

from urllib.parse import unquote

from . import __version__
from .capabilities import ROLES, analyze
from .recommend import INTENTS, recommend

SCHEMA_VERSION = 1
TOOL = {"package": "ajar-cli", "version": __version__}


def _endpoint_key(endpoint: str) -> str:
    return unquote(endpoint or "")


def unknown_reason(cap: dict, unread: list[dict]) -> str | None:
    """Why a capability is unknown, when every read behind it failed with HTTP 403 and nothing else is
    uncertain: "plan" when each 403 is GitHub's "not on this plan" answer, "needs_admin" when none is.
    "other" for any other unknown (a mix of both included); None when the status is known."""
    if cap["status"] != "unknown":
        return None
    by_endpoint = {_endpoint_key(item.get("endpoint")): item for item in unread}
    gaps = [by_endpoint.get(_endpoint_key(endpoint)) or {}
            for item in cap["evidence"] for endpoint in item.get("_unread", [])]
    if gaps and not any(item.get("_vague") for item in cap["evidence"]) and \
            all(item.get("status") == 403 for item in gaps):
        plan = [bool(item.get("plan")) for item in gaps]
        if all(plan):
            return "plan"
        if not any(plan):
            return "needs_admin"
    return "other"


def _public(value):
    """A copy without the calculation's internal marks (keys starting with "_")."""
    if isinstance(value, dict):
        return {k: _public(v) for k, v in value.items() if not (isinstance(k, str) and k.startswith("_"))}
    if isinstance(value, list):
        return [_public(v) for v in value]
    return value


def _capability(cap: dict, unread: list[dict]) -> dict:
    return {"id": cap["id"], "status": cap["status"], "summary": cap["summary"], "evidence": cap["evidence"],
            "notes": cap["notes"], "details": cap["details"], "unknown_reason": unknown_reason(cap, unread)}


def _summary(full_name: str, intent: str, rec: dict) -> str:
    role = rec["smallest_role_covering_request"]
    now = rec["recommended_now"]
    pre = rec.get("plan_precondition")
    if pre and rec["decision"] == "confirm_first":  # not only the unknowns stand between now and the role
        return (f"{full_name}: {role} covers {intent}, but this GitHub plan does not allow {pre['what']} here, so "
                f"{role} would be unprotected, and part of the configuration could not be read; "
                f"recommended now: {now}.")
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
        "unread": analysis["unread"],
        "not_visible": rec["not_visible"],
    }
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
