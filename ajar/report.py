"""Terminal text. Short lists, in a fixed order; statements are about the configuration."""
from __future__ import annotations

import re
import textwrap

from .capabilities import (ACTIONS_ASSUMPTION, ACTIONS_UNREAD_NOTE, DOC_ENVS, DOC_IMMUTABLE, DOC_IMMUTABLE_ENABLE,
                           DOC_MANAGE_ENVS, DOC_PERSONAL, DOC_RELEASES, DOC_REVIEWS, DOC_PROTECTED, DOC_ROLES, DOC_RULESETS, DOC_SECURE, ROLES)

STATUS = {"yes": "YES", "no": "NO", "gated": "NEEDS APPROVAL", "unknown": "UNKNOWN"}
NEEDS_ADMIN = "needs admin to read"
ASSUMPTION_TEXT = {ACTIONS_ASSUMPTION: "assumes Actions is on (not read)"}  # --details only, next to the status
NOT_ON_PLAN = "not available on this GitHub plan"
API_LIMIT = "API limit"  # left out: GitHub's rate limit ran out during the read
REASON_TEXT = {"needs_admin": NEEDS_ADMIN, "plan": NOT_ON_PLAN, "api_limit": API_LIMIT}
# When every failed read is the token's own (the account has admin here), "needs admin" would be wrong.
TOKEN_LACKS = "token cannot read"
WIDTH = 100
MAX_FILES = 3
MAX_ALERTS = 5
DOC_LABELS = {
    DOC_ROLES: "repository roles", DOC_PERSONAL: "personal account permissions", DOC_SECURE: "secure use of Actions",
    DOC_ENVS: "deployment environments", DOC_MANAGE_ENVS: "managing environments", DOC_RELEASES: "managing releases",
    DOC_IMMUTABLE: "immutable releases", DOC_IMMUTABLE_ENABLE: "immutable releases", DOC_REVIEWS: "required reviews",
    DOC_RULESETS: "about rulesets", DOC_PROTECTED: "about protected branches",
}
# Compact names for the capabilities a role does not have, which share one line.
SHORT = {
    "propose_via_fork": "fork pull requests", "triage_issues_prs": "issue and pull request triage",
    "review_prs": "reviews", "push_branches": "push", "push_default_branch": "direct push to the default branch",
    "merge_prs": "merge", "land_without_approval": "landing unapproved code", "create_tags": "version tags",
    "create_github_release": "releases", "replace_release_assets": "swapping release assets",
    "trigger_tag_workflows": "tag workflows", "run_release_automation": "release automation",
    "run_credentialed_workflow": "credentialed workflows", "read_repo_secrets": "reading secrets",
    "overwrite_repo_secrets": "overwriting secrets",
    "overwrite_environment_secrets": "replacing environment secrets",
    "change_rulesets": "rulesets and branch protection",
    "configure_environments": "environments",
}
BOILERPLATE = "role calculated for this repository"
# Fixed text, not calculated: the tool recommends up to maintain.
ADMIN_LINE = "admin: everything, including settings and secrets"
ADMIN_PERSONAL = "admin: does not exist on a personal account repository"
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


def _label(cap: dict, admin_text: str = NEEDS_ADMIN) -> str:
    if cap.get("unknown_reason") in REASON_TEXT:
        return f"{STATUS['unknown']} ({_reason_text(cap['unknown_reason'], admin_text)})"
    return STATUS[cap["status"]]


def _unread_status(item: dict) -> str:
    """Why a read failed, as the lists show it: HTTP status, plus what a 403 means."""
    if item.get("limit"):
        return f"{API_LIMIT}, not read"
    status = f"HTTP {item['status']}" if item.get("status") else (item.get("reason") or "no status")
    if item.get("status") == 401:
        status += f", no login; {NEEDS_ADMIN}"
    elif item.get("status") == 403:
        status += f", {NOT_ON_PLAN if item.get('plan') else TOKEN_LACKS if item.get('cause') == 'token' else NEEDS_ADMIN}"
    return status


def _admin_text(result: dict) -> str:
    """The roles' "needs admin to read" label, or the token's, when the account has admin and only the token
    lacks permission for every failed read."""
    return TOKEN_LACKS if result.get("token_advice") else NEEDS_ADMIN


def _reason_text(reason: str, admin_text: str) -> str:
    return admin_text if reason == "needs_admin" else REASON_TEXT[reason]


def _capability_lines(capabilities: list[dict], admin_text: str = NEEDS_ADMIN) -> list[str]:
    lines = []
    merged: list[dict] = []
    for cap in capabilities:
        if cap["status"] == "no":
            continue
        previous = merged[-1] if merged else None
        if previous and previous["status"] == cap["status"] and \
                previous.get("unknown_reason") == cap.get("unknown_reason") and \
                previous.get("assumptions") == cap.get("assumptions") and \
                _brief_evidence(previous["evidence"]) == _brief_evidence(cap["evidence"]):
            previous["summary"] += f"; {cap['summary']}"
        else:
            merged.append(dict(cap))
    for cap in merged:
        assumed = "".join(f", {ASSUMPTION_TEXT[a]}" for a in cap.get("assumptions", []))
        lines += _wrap(cap["summary"], f"  {_label(cap, admin_text)}{assumed}: ", "    ")
        for item in _brief_evidence(cap["evidence"]):
            lines += _wrap(item, "    <- ", "       ")
        notes = [n for n in cap["notes"] if n != ACTIONS_UNREAD_NOTE]  # said by the assumption next to the status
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


def _admin_line(roles: dict) -> str:
    """No calculation: on a personal account only the owner has admin; elsewhere it reaches everything."""
    return ADMIN_PERSONAL if roles["triage"]["available"] is False else ADMIN_LINE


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
        lines += _capability_lines(capabilities, _admin_text(result))
    lines.append(_admin_line(roles))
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
    if change.get("available") is False:  # never offered as if it could be applied
        return lines + _wrap(f"{change['plan_note']}; left out of the simulation", f"    {NOT_ON_PLAN}: ", "      ")
    if change.get("effects"):
        effects = "; ".join(f"{SHORT.get(e['id'], e['summary'])} {STATUS[e['before']]} -> {STATUS[e['after']]}"
                            for e in change["effects"])
        lines += _wrap(effects, "    effect: ", "      ")
    if change.get("limit"):
        lines += _wrap(change["limit"], "    limit: ", "      ")
    return lines


def _changing_reads(result: dict) -> list[str]:
    """Failed reads that could change the recommendation, each with what would change; reads the role waits
    for together are one entry."""
    entries, seen = [], set()
    for item in result.get("unread") or []:
        impact = item.get("impact") or {}
        if not impact.get("changes_recommendation") or item["what"] in seen:
            continue
        names = [item["what"], *impact.get("together_with", [])]
        seen.update(names)
        together = "together, " if len(names) > 1 else ""
        entries.append(f"{' and '.join(names)} ({together}if {impact['if']}: {impact['then']})")
    return entries


def _recommendation_lines(rec: dict, result: dict | None = None) -> list[str]:
    lines = [f"  Smallest role that covers the request: {rec['smallest_role'] or 'none confirmed'}"]
    lines += _wrap(rec["recommended_now"], "  Recommended now: ", "    ")
    if rec.get("plan_warning"):
        lines += _wrap(rec["plan_warning"]["text"], "  Warning: ", "    ")
    if rec["role_after_condition"]:
        lines += _wrap(rec["condition"], f"  Move to {rec['role_after_condition']} after: ", "    ")
    reads = _changing_reads(result or {})
    if reads:
        lines += _wrap("; ".join(reads), "  Reading could change this: ", "    ")
    if rec["required_changes"]:
        lines.append("  Required configuration changes:")
        for change in rec["required_changes"]:
            lines += _change_lines(change)
    elif rec.get("plan_precondition"):  # "none" would read as if nothing stood between now and the role
        pre = rec["plan_precondition"]
        lines += _wrap(f"none that this GitHub plan allows; {pre['what']} need {pre['needs']} first "
                       "(see PROTECTIONS)", "  Required configuration changes: ", "    ")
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
    applied = "every change this GitHub plan allows here" if residual.get("plan_excluded") else "all changes applied"
    who = f" ({residual['role']}, {applied})" if residual["role"] else ""
    return _wrap(residual["text"] or "none calculated", f"RESIDUAL RISK{who}: ", "  ")


def _unread_lines(result: dict) -> list[str]:
    lines = ["COULD NOT READ (unknown never counts as safe)"]
    for item in result["unread"]:
        lines += _wrap(f"{item['what']} ({_unread_status(item)}, {_short_endpoint(item['endpoint'])})", "  - ", "    ")
        if item.get("how_to_read") and item.get("cause") != "plan":
            lines += _wrap(item["how_to_read"], "    to read it: ", "      ")
        if (item.get("impact") or {}).get("text"):
            lines += _wrap(item["impact"]["text"], "    effect: ", "      ")
    if result.get("token_advice"):
        lines += _wrap(result["token_advice"], "  Token: ", "    ")
    if not result["unread"]:
        lines.append("  - nothing from the endpoints this tool uses")
    if result.get("plan_limited"):
        lines += _wrap("; ".join(f"{item['what']} ({_short_endpoint(item['endpoint'])})" for item in result["plan_limited"]),
                       f"  Not available on this GitHub plan here (HTTP 403), so none applies: ", "    ")
    if result.get("not_visible"):
        lines += _wrap("; ".join(result["not_visible"]), "  Out of reach of this read: ", "    ")
    return lines


def render_check(result: dict) -> str:
    """The full report (--details), in the documented order."""
    head = _wrap(result["summary"], "", "  ")
    if result["repository"].get("archived"):
        head += _wrap("Archived: GitHub blocks all writes until an admin unarchives it; "
                      "this describes the configuration if it is.", "  ", "  ")
    sections = [head, _roles_section(result),
                ["RECOMMENDATION", *_recommendation_lines(result["recommendation"], result)],
                _protection_lines(result["protections"]),
                _residual_lines(result["residual_risk"]),
                _unread_lines(result)]
    return sanitize("\n\n".join("\n".join(section) for section in sections))


# The short report: one line per role, no evidence. Everything left out is in --details and --json.
SHORT_ROLE = {**SHORT, "triage_issues_prs": "organize issues and pull requests",
              "run_release_automation": "release automation with a credential",
              "land_without_approval": "landing code with no approval", "trigger_tag_workflows": "workflows fired by tags"}
# Unknown splits in two: what a 403 kept from this account, and every other unknown.
_SHORT_GROUPS = (("yes", None, ""), ("gated", None, "after approval: "),
                 ("unknown", "needs_admin", "unknown ({admin}): "),
                 ("unknown", "plan", f"unknown ({NOT_ON_PLAN}): "), ("unknown", "api_limit", f"unknown ({API_LIMIT}): "),
                 ("unknown", "other", "unknown: "),
                 ("no", None, "no: "))
_LONG_GROUPS = (("yes", None, "YES"), ("gated", None, "NEEDS APPROVAL"),
                ("unknown", "needs_admin", "UNKNOWN ({admin})"), ("unknown", "plan", f"UNKNOWN ({NOT_ON_PLAN})"),
                ("unknown", "api_limit", f"UNKNOWN ({API_LIMIT})"),
                ("unknown", "other", "UNKNOWN"), ("no", None, "NO"))


def _in_group(cap: dict, status: str, reason: str | None) -> bool:
    if cap["status"] != status:
        return False
    actual = cap.get("unknown_reason") if cap.get("unknown_reason") in REASON_TEXT else "other"
    return reason is None or actual == reason
MAX_SHORT_ALERTS = 2
DETAILS_HINT = "Evidence for each line (file:line, endpoints, docs) and the full report: add --details."


def _short_name(cap: dict, branch: str | None) -> str:
    if cap["id"] == "push_default_branch" and branch:
        return f"direct push to {branch}"
    return SHORT_ROLE.get(cap["id"], cap["summary"])


def _status_groups(capabilities: list[dict], branch: str | None, admin_text: str = NEEDS_ADMIN) -> str:
    """'a, b; after approval: c; unknown: d', from the statuses present, in a fixed order."""
    parts = []
    for status, reason, label in _SHORT_GROUPS:
        names = [_short_name(c, branch) for c in capabilities if _in_group(c, status, reason)]
        if names:
            parts.append(label.format(admin=admin_text) + ", ".join(names))
    return "; ".join(parts)


def _short_roles(result: dict) -> list[str]:
    lines = ["WHAT EACH ROLE CAN DO HERE"]
    roles = result["roles"]
    branch = result["repository"].get("default_branch")
    statuses = {r: {c["id"]: c["status"] for c in roles[r]["capabilities"]} for r in ROLES}
    public = result["repository"].get("visibility") == "public"
    if public:
        lines.append("  no role (any account): pull requests from a fork; reviews and comments")
    for role in ROLES:
        data = roles[role]
        if data["available"] is False:
            lines.append(f"  {role}: does not exist on a personal account repository")
            continue
        capabilities = [c for c in data["capabilities"]
                        if not (public and c["id"] in BASELINE) and c["id"] not in ADMIN_ONLY]
        # Same rule as the full report: with a credential it is the release automation item.
        if statuses[role]["run_release_automation"] != "no" or statuses[role]["trigger_tag_workflows"] == "no":
            capabilities = [c for c in capabilities if c["id"] != "trigger_tag_workflows"]
        title = role
        if role == "write" and roles["triage"]["available"] is not False:
            title, capabilities = "write, beyond triage", [c for c in capabilities if statuses["triage"][c["id"]] != "yes"]
        elif role == "write":
            title = "write (what a collaborator gets)"
        if role == "maintain":
            capabilities = [c for c in capabilities if statuses["write"][c["id"]] != c["status"]]
            if not capabilities:
                lines.append("  maintain: same as write here")
                continue
            title = "maintain, where it differs from write"
            text = "; ".join(f"{label.format(admin=_admin_text(result))} for " + ", ".join(_short_name(c, branch) for c in capabilities
                                                         if _in_group(c, status, reason))
                             for status, reason, label in _LONG_GROUPS
                             if any(_in_group(c, status, reason) for c in capabilities))
        else:
            text = _status_groups([c for c in capabilities if c["status"] != "no"], branch,
                                  _admin_text(result)) or "nothing more"
        lines += _wrap(text, f"  {title}: ", "    ")
    lines.append(f"  {_admin_line(roles)}")
    alerts = result["alerts"]
    for alert in alerts[:MAX_SHORT_ALERTS]:
        lines += _wrap(alert["message"], "  Also: ", "    ")
    if len(alerts) > MAX_SHORT_ALERTS:
        lines.append(f"  Also: {len(alerts) - MAX_SHORT_ALERTS} more item(s) in --details")
    return lines


# A change this plan does not allow, named in the short report's "not available" list.
SHORT_UNAVAILABLE = {"default_branch_ruleset": "the default branch ruleset", "tag_ruleset": "the tag ruleset",
                     "move_secrets_to_environment": "the environment with a required reviewer"}
SHORT_REQUIRED_UNAVAILABLE = {"move_secrets_to_environment": "credentials behind a required reviewer"}


def _short_change(change: dict) -> str:
    params = change.get("params") or {}
    if change["id"] == "default_branch_ruleset":
        return "add a default branch ruleset (pull request with 1 approval)"
    if change["id"] == "tag_ruleset" and params.get("patterns"):
        return f"add a tag ruleset for {', '.join(params['patterns'])}"
    if change["id"] == "move_secrets_to_environment":
        if params.get("only_workflow_token"):
            jobs = "the job" if len(params.get("jobs") or []) == 1 else "the jobs"
            return f"required: put {jobs} that can write and sign behind an environment with a required reviewer"
        return "required: put the credentials behind an environment with a required reviewer"
    return change["text"]


def _short_recommendation(rec: dict) -> list[str]:
    lines = _wrap(rec["recommended_now"], "RECOMMENDED NOW: ", "  ")
    if rec.get("plan_warning"):
        lines += _wrap(rec["plan_warning"]["text"], "  Warning: ", "    ")
    smallest = rec["smallest_role"]
    blocked = any(c.get("available") is False for c in rec["required_changes"])
    if smallest and smallest != rec["role_now"]:
        pre = rec.get("plan_precondition")
        if pre:  # the full sentence, with what the role could do, is in --details
            condition = f"{pre['needs']}, so {pre['what']} can exist" + (
                ", and confirming what could not be read" if pre["unconfirmed"] else "")
        else:
            condition = "the required change below" if blocked else rec["condition"]
        after = f"; move to it after {condition}" if rec["role_after_condition"] == smallest and condition else ""
        lines += _wrap(f"{smallest}{after}", "  Smallest role that covers the request: ", "    ")
    if rec.get("plan_precondition"):  # the required reviewer is named in the line above
        return lines
    for change in rec["required_changes"]:
        text = (f"{SHORT_REQUIRED_UNAVAILABLE.get(change['id'], change['text'])} ({NOT_ON_PLAN})"
                if change.get("available") is False else change["text"])
        lines += _wrap(text, "  - required: ", "    ")
    return lines


def _short_protections(protections: dict) -> list[str]:
    listed = list(protections["changes"])
    if protections["applies_to_recommended_role"]:
        head = f"PROTECTIONS for {protections['for_role']} (simulated; nothing was changed): "
    else:
        listed = protections["required_if_raised"] + listed
        head = f"PROTECTIONS if ever raised to {protections['for_role']} (simulated; nothing was changed): "
    changes = [_short_change(c) for c in listed if c.get("available") is not False]
    blocked = [SHORT_UNAVAILABLE.get(c["id"], c["text"]) for c in listed if c.get("available") is False]
    text = "; ".join(changes) if changes or blocked else "none available for this configuration"
    if blocked:
        text += ("; " if changes else "") + f"{NOT_ON_PLAN} here, so left out: " + ", ".join(blocked)
    if protections["in_place"]:
        text += "; already in place: " + "; ".join(item["text"] for item in protections["in_place"])
    return _wrap(text, head, "  ")


def _short_unread(result: dict) -> list[str]:
    count = len(result["unread"])
    if not count:
        return ["COULD NOT READ: nothing from the endpoints this tool uses"]
    limited = [item for item in result["unread"] if item.get("limit")]
    forbidden = [item for item in result["unread"] if item.get("status") in (401, 403) and not item.get("plan")
                 and not item.get("limit")]  # HTTP 403, or 401 with no login
    token = [item for item in forbidden if item.get("cause") == "token"]
    admin = len(forbidden) - len(token)
    plan = sum(1 for item in result["unread"] if item.get("status") == 403 and item.get("plan"))
    no_login = any(item.get("status") == 401 for item in forbidden)
    permissions = sorted({item["permission"] for item in token if item.get("permission")})
    parts = ([f"{len(token)} need a token permission ({', '.join(permissions)})" if permissions
              else f"{len(token)} need a token permission"] if token else []) \
        + ([f"{admin} need admin to read" + (" (no login was used)" if no_login else "")] if admin else []) \
        + ([f"{plan} {NOT_ON_PLAN}"] if plan else []) \
        + ([f"{len(limited)} not read because GitHub's API limit ran out"] if limited else [])
    changing = sum(1 for item in result["unread"] if (item.get("impact") or {}).get("changes_recommendation"))
    if changing:
        parts.append(f"{changing} could change this")  # which, and how: --details
    if parts:
        text = f"{count} item(s), {', '.join(parts)}; unknown never counts as safe" + (
            "" if changing else " (see --details)")
    else:
        text = f"{count} item(s); unknown never counts as safe (listed with --details)"
    lines = _wrap(text, "COULD NOT READ: ", "  ")
    if limited and limited[0].get("how_to_read"):  # one line: how to read what the limit left out
        lines += _wrap(limited[0]["how_to_read"] + ".", "  To read the rest: ", "    ")
    return lines


def _short_plan(result: dict) -> list[str]:
    names = {"rulesets": "rulesets", "branch_rules": "branch rules", "classic_protection": "classic protection"}
    items = [names.get(item.get("feature"), item["what"]) for item in result.get("plan_limited") or []]
    return _wrap(", ".join(dict.fromkeys(items)) + "; none applies here",
                 f"{NOT_ON_PLAN.upper()}: ", "  ") if items else []


def render_short(result: dict) -> str:
    """The default report: summary, one line per role, recommendation, protections, residual risk, unread count."""
    head = _wrap(result["summary"], "", "  ")
    if result["repository"].get("archived"):
        head += _wrap("Archived: GitHub blocks all writes until an admin unarchives it; "
                      "this describes the configuration if it is.", "  ", "  ")
    sections = [head, _short_roles(result),
                _short_recommendation(result["recommendation"]) + _short_protections(result["protections"])
                + _residual_lines(result["residual_risk"]) + _short_unread(result) + _short_plan(result),
                [DETAILS_HINT]]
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
    lines = _wrap(rec["recommended_now"], "Recommended now: ", "  ")
    for change in rec["config_changes"] + rec["protections_if_raised"]:
        lines += _change_lines(change)
    lines += _wrap(rec["residual_risk"] or "none calculated", "Residual risk: ", "  ")
    return sanitize("\n".join(lines))
