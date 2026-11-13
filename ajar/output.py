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
    """Why a capability is unknown: "needs_admin" when every read behind it failed with HTTP 403 and
    nothing else is uncertain; "other" for any other unknown; None when the status is known."""
    if cap["status"] != "unknown":
        return None
    status_by_endpoint = {_endpoint_key(item.get("endpoint")): item.get("status") for item in unread}
    gaps = [endpoint for item in cap["evidence"] for endpoint in item.get("_unread", [])]
    if gaps and not any(item.get("_vague") for item in cap["evidence"]) and \
            all(status_by_endpoint.get(_endpoint_key(endpoint)) == 403 for endpoint in gaps):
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
        },
        "protections": {
            "for_role": "write",
            "applies_to_recommended_role": covers_with_write,
            "changes": [c for c in (changes if covers_with_write else raised) if not c["required"]],
            "required_if_raised": [c for c in raised if c["required"]],
            "in_place": rec["protections_in_place"],
        },
        "residual_risk": {"role": rec["residual_role"], "text": rec["residual_risk"]},
        "unread": analysis["unread"],
        "not_visible": rec["not_visible"],
    }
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
