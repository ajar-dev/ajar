"""Terminal text. Short lists, in a fixed order; statements are about the configuration."""
from __future__ import annotations

import re
import textwrap

from .capabilities import (ACTIONS_UNREAD_NOTE, DOC_ENVS, DOC_IMMUTABLE, DOC_IMMUTABLE_ENABLE, DOC_MANAGE_ENVS, DOC_PERSONAL,
                           DOC_RELEASES, DOC_REVIEWS, DOC_ROLES, DOC_SECURE, ROLES)

STATUS = {"yes": "YES", "no": "NO", "gated": "NEEDS APPROVAL", "unknown": "UNKNOWN"}
WIDTH = 100
MAX_FILES = 3
MAX_ALERTS = 5
DOC_LABELS = {
    DOC_ROLES: "repository roles", DOC_PERSONAL: "personal account permissions", DOC_SECURE: "secure use of Actions",
    DOC_ENVS: "deployment environments", DOC_MANAGE_ENVS: "managing environments", DOC_RELEASES: "managing releases",
    DOC_IMMUTABLE: "immutable releases", DOC_IMMUTABLE_ENABLE: "immutable releases", DOC_REVIEWS: "required reviews",
}
# Compact names for the capabilities a role does not have, which share one line.
SHORT = {
    "propose_via_fork": "fork pull requests", "triage_issues_prs": "issue and pull request triage",
    "review_prs": "reviews", "push_branches": "push", "push_default_branch": "direct push to the default branch",
    "merge_prs": "merge", "land_without_approval": "landing unapproved code", "create_tags": "version tags",
    "create_github_release": "releases", "replace_release_assets": "swapping release assets",
    "trigger_tag_workflows": "tag workflows", "run_release_automation": "release automation",
    "run_credentialed_workflow": "credentialed workflows", "read_repo_secrets": "reading secrets",
    "overwrite_repo_secrets": "overwriting secrets", "change_rulesets": "rulesets and branch protection",
    "configure_environments": "environments",
}
BOILERPLATE = "role calculated for this repository"
BASELINE = ("propose_via_fork", "review_prs")  # what any account can do on a public repository
ADMIN_ONLY = ("change_rulesets", "configure_environments")  # NO for every role, so shown once
_REPO_PREFIX = re.compile(r"^GET /repos/[^/]+/[^/]+/")
# Control characters and bidi overrides. Names read from a repository must not reach the terminal raw.
_UNSAFE = re.compile("[\x00-\x09\x0b-\x1f\x7f-\x9f‎‏‪-‮⁦-⁩]")


def sanitize(text: str) -> str:
    return _UNSAFE.sub("?", text)


def _short_endpoint(endpoint: str) -> str:
    """The summary line already names the repository; the full path stays in --json."""
    return _REPO_PREFIX.sub("GET .../", endpoint)


def evidence_line(evidence: dict) -> str:
    detail = f": {evidence['detail']}" if evidence.get("detail") else ""
    if evidence["kind"] == "file":
        return f"{evidence['path']}:{evidence['line']}{detail}"
    if evidence["kind"] == "api":
        return f"{_short_endpoint(evidence['endpoint'])}{detail}"
    return f"docs: {DOC_LABELS.get(evidence['url'], evidence['url'])}"


def _unique(items):
    return list(dict.fromkeys(evidence_line(item) for item in items))


def _brief_evidence(evidence: list[dict]) -> list[str]:
    """File:lines first, then one endpoint or rule, then one docs page. Everything else is in --json."""
    by_file: dict[str, list[int]] = {}
    for item in evidence:
        if item["kind"] == "file":
            by_file.setdefault(item["path"], []).append(item["line"])
    lines = []
    if by_file:
        shown = [f"{path}:{','.join(str(n) for n in sorted(set(numbers)))}"
                 for path, numbers in list(by_file.items())[:MAX_FILES]]
        extra = len(by_file) - MAX_FILES
        lines.append(", ".join(shown) + (f" and {extra} more file(s)" if extra > 0 else ""))
    api = next((e for e in evidence if e["kind"] == "api" and e.get("detail") != BOILERPLATE), None)
    if api:
        lines.append(evidence_line(api))
    if not lines:
        docs = next((e for e in evidence if e["kind"] == "docs"), None)
        if docs:
            lines.append(evidence_line(docs))
    return lines


def _wrap(text: str, first: str, rest: str) -> list[str]:
    return textwrap.wrap(text, WIDTH, initial_indent=first, subsequent_indent=rest,
                         break_long_words=False, break_on_hyphens=False) or [first.rstrip()]


def _capability_lines(capabilities: list[dict]) -> list[str]:
    lines = []
    merged: list[dict] = []
    for cap in capabilities:
        if cap["status"] == "no":
            continue
        previous = merged[-1] if merged else None
        if previous and previous["status"] == cap["status"] and \
                _brief_evidence(previous["evidence"]) == _brief_evidence(cap["evidence"]):
            previous["summary"] += f"; {cap['summary']}"
        else:
            merged.append(dict(cap))
    for cap in merged:
        lines += _wrap(cap["summary"], f"  {STATUS[cap['status']]}: ", "    ")
        for item in _brief_evidence(cap["evidence"]):
            lines += _wrap(item, "    <- ", "       ")
        notes = [n for n in cap["notes"] if n != ACTIONS_UNREAD_NOTE]  # already under COULD NOT READ
        if notes and (cap["status"] == "unknown" or cap["id"] == "read_repo_secrets"):
            lines += _wrap(notes[0], "    note: ", "       ")
    groups: dict[str, list[str]] = {}
    for cap in capabilities:
        if cap["status"] == "no":
            key = next(iter(_brief_evidence(cap["evidence"])), "")
            groups.setdefault(key, []).append(SHORT.get(cap["id"], cap["summary"]))
    for key, names in groups.items():
        lines += _wrap(", ".join(names), "  NO: ", "    ")
        if key:
            lines += _wrap(key, "    <- ", "       ")
    return lines


def _roles_section(result: dict) -> list[str]:
    lines = ["WHAT EACH ROLE CAN DO HERE"]
    roles = result["roles"]
    statuses = {r: {c["id"]: c["status"] for c in roles[r]["capabilities"]} for r in ROLES}
    public = result["repository"].get("visibility") == "public"
    hidden = set(BASELINE) if public else set()
    if public:
        baseline = {c["id"]: c for c in roles["triage"]["capabilities"] if c["id"] in BASELINE}
        lines.append("no role (any account, public repository)")
        lines += _wrap("; ".join(baseline[c]["summary"] for c in BASELINE), "  YES: ", "    ")
        lines += _wrap(evidence_line(baseline["propose_via_fork"]["evidence"][0]), "    <- ", "       ")
    for role in ROLES:
        data = roles[role]
        if data["available"] is False:
            lines.append(f"{role}: does not exist on a personal account repository")
            continue
        title, capabilities = role, [c for c in data["capabilities"] if c["id"] not in hidden]
        if role == "write":
            if roles["triage"]["available"] is False:
                title += " (what a collaborator gets here)"
            else:
                title += " (everything triage can, plus)"
                capabilities = [c for c in capabilities if statuses["triage"][c["id"]] != "yes"
                                and c["id"] not in ADMIN_ONLY]
        if role == "maintain":
            capabilities = [c for c in capabilities if statuses["write"][c["id"]] != c["status"]]
            if not capabilities:
                lines.append("maintain: same as write here")
                continue
            title += " (same as write, except)"
        # With a credential it is the release automation line; with none, it adds nothing to act on.
        if statuses[role]["run_release_automation"] != "no" or statuses[role]["trigger_tag_workflows"] == "no":
            capabilities = [c for c in capabilities if c["id"] != "trigger_tag_workflows"]
        lines.append(title)
        lines += _capability_lines(capabilities)
    alerts = result["alerts"]
    if alerts:
        lines.append("Also in this configuration")
        for alert in alerts[:MAX_ALERTS]:
            lines += _wrap(alert["message"], "  - ", "    ")
        if len(alerts) > MAX_ALERTS:
            lines.append(f"  - and {len(alerts) - MAX_ALERTS} more (see --json)")
    return lines


def _change_lines(change: dict) -> list[str]:
    lines = _wrap(change["text"], "  - ", "    ")
    if change.get("effects"):
        effects = "; ".join(f"{SHORT.get(e['id'], e['summary'])} {STATUS[e['before']]} -> {STATUS[e['after']]}"
                            for e in change["effects"])
        lines += _wrap(effects, "    effect: ", "      ")
    if change.get("limit"):
        lines += _wrap(change["limit"], "    limit: ", "      ")
    return lines


def _recommendation_lines(rec: dict) -> list[str]:
    lines = [f"  Smallest role that covers the request: {rec['smallest_role'] or 'none confirmed'}",
             f"  Recommended now: {rec['recommended_now']}"]
    if rec["role_after_condition"]:
        lines += _wrap(rec["condition"], f"  Move to {rec['role_after_condition']} after: ", "    ")
    if rec["required_changes"]:
        lines.append("  Required configuration changes:")
        for change in rec["required_changes"]:
            lines += _change_lines(change)
    else:
        lines.append("  Required configuration changes: none")
    if rec["tasks_left_with_maintainer"]:
        lines += _wrap("; ".join(rec["tasks_left_with_maintainer"]), "  Stays with the maintainer for now: ", "    ")
    if rec["role_note"]:
        lines += _wrap(rec["role_note"]["text"], "  Note: ", "    ")
    return lines


def _protection_lines(protections: dict) -> list[str]:
    changes = protections["changes"]
    if protections["applies_to_recommended_role"]:
        lines = [f"PROTECTIONS for {protections['for_role']} (simulated; nothing was changed)"]
    else:
        lines = ["PROTECTIONS (simulated; nothing was changed)",
                 "  The recommended role has no push, tag, release or secret access, so none changes its risk."]
        if changes or protections["required_if_raised"]:
            lines.append(f"  If it is ever raised to {protections['for_role']}:")
        for change in protections["required_if_raised"]:
            lines += _change_lines({**change, "text": f"required: {change['text']}"})
    for change in changes:
        lines += _change_lines(change)
    if protections["in_place"]:
        lines += _wrap("; ".join(item["text"] for item in protections["in_place"]), "  Already in place: ", "    ")
    if not changes and not protections["in_place"] and not protections["required_if_raised"]:
        lines.append("  None available for this configuration")
    return lines


def _residual_lines(residual: dict) -> list[str]:
    who = f" ({residual['role']}, all changes applied)" if residual["role"] else ""
    return _wrap(residual["text"] or "none calculated", f"RESIDUAL RISK{who}: ", "  ")


def _unread_lines(result: dict) -> list[str]:
    lines = ["COULD NOT READ (unknown never counts as safe)"]
    for item in result["unread"]:
        status = f"HTTP {item['status']}" if item.get("status") else (item.get("reason") or "no status")
        lines += _wrap(f"{item['what']} ({status}, {_short_endpoint(item['endpoint'])})", "  - ", "    ")
    if not result["unread"]:
        lines.append("  - nothing from the endpoints this tool uses")
    if result.get("not_visible"):
        lines += _wrap("; ".join(result["not_visible"]), "  Out of reach of this read: ", "    ")
    return lines


def render_check(result: dict) -> str:
    """The full report, in the documented order."""
    head = _wrap(result["summary"], "", "  ")
    if result["repository"].get("archived"):
        head += _wrap("Archived: GitHub blocks all writes until an admin unarchives it; "
                      "this describes the configuration if it is.", "  ", "  ")
    sections = [head, _roles_section(result),
                ["RECOMMENDATION", *_recommendation_lines(result["recommendation"])],
                _protection_lines(result["protections"]),
                _residual_lines(result["residual_risk"]),
                _unread_lines(result)]
    return sanitize("\n\n".join("\n".join(section) for section in sections))


def render_analysis(analysis: dict) -> str:
    """Capabilities and unread items only, with every piece of evidence."""
    if not analysis["readable"]:
        lines = ["Repository not read."]
    else:
        lines = [f"# {analysis['repo']} (owner: {analysis['owner_type']})"]
        for role in ROLES:
            lines.append(f"\n## {role}")
            for cap in analysis["capabilities"][role]:
                lines.append(f"- {cap['summary']}: {STATUS[cap['status']]}")
                lines += [f"  - evidence: {line}" for line in _unique(cap["evidence"])]
    lines += _unread_lines({"unread": analysis["unread"]})
    return sanitize("\n".join(lines))


def render_recommendation(rec: dict) -> str:
    """The recommendation alone, as `recommend` returns it."""
    if rec["decision"] == "unreadable":
        return "Repository not read."
    lines = [f"Recommended now: {rec['recommended_now']}"]
    for change in rec["config_changes"] + rec["protections_if_raised"]:
        lines += _change_lines(change)
    lines.append(f"Residual risk: {rec['residual_risk']}")
    return sanitize("\n".join(lines))
