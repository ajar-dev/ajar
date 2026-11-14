"""Deterministic recommendation for a fixed intent. Speaks only about configuration."""
from __future__ import annotations

import copy

from .capabilities import (DOC_ENVS, DOC_IMMUTABLE, DOC_IMMUTABLE_ENABLE, DOC_MANAGE_ENVS, DOC_PROTECTED, DOC_ROLES,
                           DOC_RULESETS, ENVIRONMENTS_PLAN, PROTECTED_PLAN, REVIEWERS_PLAN, ROLES, RULESETS_PLAN,
                           SEVERITY, UNIVERSAL_TAG_PATTERNS, analyze, doc_ev, job_gate, on_free_private,
                           ruleset_patterns, version_tag_patterns)

DEFAULT_INTENT = "prepare-release"
# Fixed intents. In prepare-release, publishing stays with the maintainer.
INTENTS = {
    "prepare-release": {
        "description": "organize issues and pull requests, propose changes, push a branch and merge; no publishing",
        "tasks": {
            "triage_issues_prs": "organize the release's issues and pull requests",
            "propose_via_fork": "propose the version bump and changelog by pull request",
            "push_branches": "push the preparation branch to this repository",
            "merge_prs": "merge the preparation pull requests",
        },
    },
    "review-only": {
        "description": "review and comment on pull requests and organize issues and pull requests; "
                       "no push, no merge, no publishing",
        "tasks": {
            "review_prs": "review and comment on pull requests",
            "triage_issues_prs": "organize issues and pull requests",
        },
    },
}
# These hold a role back: they reach a credential with no human step in between.
HIGH_RISK = ("run_release_automation", "run_credentialed_workflow", "read_repo_secrets")
# These never hold a role back: they are listed with the protections that reduce them.
LISTED_RISKS = ("push_default_branch", "land_without_approval", "create_tags",
                "create_github_release", "replace_release_assets")
SIMULATED_ENV = "release"
ACTIVE = ("yes", "unknown")
PROTECTION_LABELS = {
    "default_branch_ruleset": "the default branch needs an approved pull request",
    "tag_ruleset": "version tags are restricted",
    "immutable_releases": "immutable releases is on",
}


def _caps(analysis, role):
    return {c["id"]: c for c in analysis["capabilities"][role]}


def _smallest_covering(analysis, tasks, public=True):
    """The smallest role that covers the tasks. On a repository that is not public, a role that does not
    exist here is skipped: with no role, a person cannot even see the repository."""
    availability = analysis["role_availability"]
    for role in ROLES:
        if not public and availability[role]["grantable"] is not True:
            continue
        caps = _caps(analysis, role)
        if all(caps[task]["status"] == "yes" for task in tasks):
            return role
    return None


def _is_public(snapshot):
    """Only a repository read as public lets someone with no role see it, fork it or comment."""
    return snapshot["repo"].get("visibility") == "public"


def _high_risk(analysis, role):
    return [c for c in analysis["capabilities"][role] if c["id"] in HIGH_RISK and c["status"] in ACTIVE]


def _has_credential(workflow, job):
    in_job = any(r.get("job") in (None, job["id"]) for r in workflow.get("secret_refs", []))
    return bool(in_job or job.get("oidc_line") or job.get("secrets_inherit_line")
                or any(r.get("job") in (None, job["id"]) for r in workflow.get("all_secrets_refs", [])))


def _few(items, limit=3):
    """A short human list; the complete one stays in the change's `params`."""
    items = list(items)
    if len(items) <= limit:
        return ", ".join(items)
    return f"{', '.join(items[:limit])} and {len(items) - limit} more"


def plan_notes(snapshot):
    """Change id -> why this GitHub plan does not allow it here. Empty unless GitHub answered with its plan
    403 (a repository that is not public, on GitHub Free). Immutable releases is not limited by plan in the
    docs and was read on such a repository, so it never appears here."""
    if not on_free_private(snapshot):
        return {}
    if snapshot["repo"].get("owner_type") == "User":
        rules = "rulesets and branch protection in a private repository need GitHub Pro, or a public repository"
        reviewers = ("required reviewers in a private repository are not on GitHub Free or GitHub Pro; "
                     "they need a public repository")
    else:
        rules = ("rulesets and branch protection in a private repository need GitHub Team or GitHub Enterprise "
                 "Cloud, or a public repository")
        reviewers = "required reviewers in a private repository need GitHub Enterprise Cloud, or a public repository"
    rules_docs = [doc_ev(DOC_RULESETS, RULESETS_PLAN), doc_ev(DOC_PROTECTED, PROTECTED_PLAN)]
    reviewer_docs = [doc_ev(DOC_MANAGE_ENVS, ENVIRONMENTS_PLAN), doc_ev(DOC_ENVS, REVIEWERS_PLAN)]
    return {"default_branch_ruleset": (rules, rules_docs), "tag_ruleset": (rules, rules_docs),
            "move_secrets_to_environment": (reviewers, reviewer_docs)}


def available(plan):
    """The changes this plan allows: only these enter the simulation and the residual risk."""
    return [item for item in plan if item.get("available") is not False]


# What the role could still do, in this order, when the protections that would limit it do not exist here.
_UNPROTECTED = (("run_release_automation", "fire release automation with a credential"),
                ("run_credentialed_workflow", "run a workflow that holds a credential"),
                ("read_repo_secrets", "read secrets"),
                ("push_default_branch", "push to {branch}"),
                ("land_without_approval", "land code with no approval"),
                ("create_tags", "create version tags"),
                ("create_github_release", "publish releases"),
                ("replace_release_assets", "replace release files"))


def plan_precondition(snapshot, plan, status_after, role, unconfirmed):
    """When this GitHub plan does not allow the protections that would limit `role`, the move to `role` waits
    for a plan (or visibility) where they exist, and says what `role` could do without them. None otherwise,
    so results without a plan limit keep their exact shape."""
    blocked = [item["id"] for item in plan if item.get("available") is False]
    if not blocked:
        return None
    personal = snapshot["repo"].get("owner_type") == "User"
    reviewer = "move_secrets_to_environment" in blocked
    if personal:
        needs = "a public repository" if reviewer else "GitHub Pro or a public repository"
    else:
        needs = ("GitHub Enterprise Cloud or a public repository" if reviewer
                 else "GitHub Team or GitHub Enterprise Cloud, or a public repository")
    rules = [kind for cap_id, kind in (("default_branch_ruleset", "branch"), ("tag_ruleset", "tag")) if cap_id in blocked]
    parts = (["the required reviewer"] if reviewer else []) + (
        [f"the {' and '.join(rules)} rule{'s' if len(rules) > 1 else ''}"] if rules else [])
    what = " and ".join(parts)
    branch = (snapshot.get("default_branch") or {}).get("name") or snapshot["repo"].get("default_branch") or "the default branch"
    could = [cap_id for cap_id, _ in _UNPROTECTED if status_after.get(cap_id) == "yes"]
    if "push_default_branch" in could and "land_without_approval" in could:
        could.remove("land_without_approval")  # a direct push already lands code with no approval
    words = {cap_id: text.format(branch=branch) for cap_id, text in _UNPROTECTED}
    if "create_github_release" in could and "replace_release_assets" in could:
        words["replace_release_assets"] = "replace their files"
    texts = [words[c] for c in could]
    listed = (", ".join(texts[:-1]) + " and " + texts[-1]) if len(texts) > 1 else "".join(texts)
    text = f"{needs}, so {what} can exist"
    if unconfirmed:
        text += ", and confirming what could not be read"
    text += f"; on this plan, {role} would be unprotected" + (f": it could {listed}" if listed else "")
    return {"needs": needs, "missing": blocked, "what": what, "unconfirmed": bool(unconfirmed), "unprotected": could,
            "could": listed, "text": text}


def _hardening_plan(snapshot, analysis, role):
    caps = _caps(analysis, role)
    plan = []
    # A job already behind a required reviewer has nothing to move.
    credentialed = [(w, j) for w in snapshot.get("workflows") or [] for j in w.get("jobs", [])
                    if _has_credential(w, j) and job_gate(snapshot, w, j)[0] != "gated"]
    listed = set(snapshot.get("repo_secrets") or []) | set(snapshot.get("org_secrets") or [])
    for environment in snapshot.get("environments") or []:
        if not environment["reviewers"] and not environment.get("branch_policy"):
            listed |= set(environment.get("secrets") or [])
    if (credentialed or listed) and any(caps[c]["status"] in ACTIVE for c in HIGH_RISK):
        names = sorted({r["name"] for w, j in credentialed for r in w.get("secret_refs", [])
                        if r.get("job") in (None, j["id"])} | listed)
        jobs = sorted({f"{w['path']}#{j['id']}" for w, j in credentialed})
        # No stored secret anywhere: the jobs only have their own workflow token (and OIDC), so there is
        # nothing to move; what needs the reviewer is the job itself.
        stored = bool(names) or any(j.get("secrets_inherit_line") or
                                    any(r.get("job") in (None, j["id"]) for r in w.get("all_secrets_refs", []))
                                    for w, j in credentialed)
        if stored:
            text = f"move {_few(names) or 'the credentials'} to an environment with a required reviewer and prevent self-review"
            if jobs:
                text += f", and make {_few(jobs)} use that environment"
        else:
            which = "the job that can write and sign" if len(jobs) == 1 else "the jobs that can write and sign"
            text = (f"put {which} ({_few(jobs)}) behind an environment with a required reviewer "
                    "and prevent self-review")
        plan.append({
            "id": "move_secrets_to_environment",
            "required": True,
            "text": text,
            "limit": "the job keeps waiting for approval; the approver must be someone else",
            "params": {"secrets": names, "jobs": jobs, "only_workflow_token": not stored},
            "evidence": [doc_ev(DOC_ENVS, "a job cannot access environment secrets until one of the required reviewers approves it"),
                         doc_ev(DOC_ENVS, "users who initiate a deployment cannot approve the deployment job")]
                        + caps["run_release_automation"]["evidence"][:2],
        })
    if caps["push_default_branch"]["status"] in ACTIVE or caps["land_without_approval"]["status"] in ACTIVE:
        plan.append({
            "id": "default_branch_ruleset",
            "required": False,
            "text": "add a default branch ruleset: pull request with 1 approval, old approvals dismissed on push, "
                    "no bypass for write/maintain",
            "limit": "does not cover what is uploaded as a release asset",
            "params": {"required_approvals": 1, "dismiss_stale_reviews_on_push": True, "bypass_actors": []},
            "evidence": caps["push_default_branch"]["evidence"][:2]
                        + [doc_ev(DOC_ROLES, "Push to protected branches: maintain or higher; does not apply to rulesets")],
        })
    if caps["create_tags"]["status"] in ACTIVE:
        patterns = ruleset_patterns(version_tag_patterns(snapshot))
        plan.append({
            "id": "tag_ruleset",
            "required": False,
            "text": f"add a tag ruleset restricting creation of {', '.join(patterns)}, no bypass for write/maintain",
            "limit": "does not stop a release with a tag outside this pattern or a tag that already exists",
            "params": {"patterns": patterns, "bypass_actors": []},
            "evidence": caps["create_tags"]["evidence"][:2],
        })
    setting = snapshot.get("immutable_releases")
    if caps["replace_release_assets"]["status"] in ACTIVE and not (setting and setting.get("enabled")):
        plan.append({
            "id": "immutable_releases",
            "required": False,
            "text": "turn on immutable releases",
            "limit": "applies to future releases only; does not stop a new release",
            "params": {},
            "evidence": caps["replace_release_assets"]["evidence"]
                        + [doc_ev(DOC_IMMUTABLE, "Only the assets and tag are locked."),
                           doc_ev(DOC_IMMUTABLE_ENABLE, "immutability will only apply to future releases")],
        })
    notes = plan_notes(snapshot)
    for item in plan:  # keys only when the plan says no, so other results keep their exact shape
        if item["id"] in notes:
            note, docs = notes[item["id"]]
            item.update(available=False, plan_note=note, evidence=item["evidence"] + docs)
    return plan


def apply_hardening(snapshot, plan):
    """Return a copy of the snapshot as if the plan had been applied. Nothing is sent to GitHub."""
    result = copy.deepcopy(snapshot)
    ids = {item["id"] for item in plan}
    if "move_secrets_to_environment" in ids:
        moved = set(result.get("repo_secrets") or []) | set(result.get("org_secrets") or [])
        for workflow in result.get("workflows") or []:
            for job in workflow.get("jobs", []):
                if _has_credential(workflow, job) and job_gate(result, workflow, job)[0] != "gated":
                    job.update(environment=SIMULATED_ENV, environment_line=job["line"], environment_dynamic=False)
                    moved |= {r["name"] for r in workflow.get("secret_refs", []) if r.get("job") in (None, job["id"])}
        environments = result["environments"] if result.get("environments") is not None else []
        environments = [e for e in environments if e["name"] != SIMULATED_ENV]
        for environment in environments:
            if not environment["reviewers"] and not environment.get("branch_policy"):
                moved |= set(environment.get("secrets") or [])
                environment["secrets"] = [] if environment.get("secrets") is not None else None
        environments.append({"name": SIMULATED_ENV, "endpoint": "simulated", "reviewers": ["<required reviewer>"],
                             "prevent_self_review": True, "wait_timer": 0, "can_admins_bypass": False,
                             "branch_policy": None, "branch_patterns": None, "secrets": sorted(moved)})
        result["environments"] = environments
        if result.get("repo_secrets") is not None:  # an unread list stays unread: unknown is not safe
            result["repo_secrets"] = [n for n in result["repo_secrets"] if n not in moved]
        if result.get("org_secrets") is not None:
            result["org_secrets"] = [n for n in result["org_secrets"] if n not in moved]
    rulesets = result.get("rulesets")
    branch_info = result.get("default_branch") or {}
    if "default_branch_ruleset" in ids and (rulesets is None or branch_info.get("active_rules") is None):
        # The real rules stay unread, but the new rule still binds: it has no bypass, so it only restricts.
        branch_info["simulated_rules"] = [{"type": "pull_request", "bypass_actors": [],
                                           "parameters": {"required_approving_review_count": 1,
                                                          "dismiss_stale_reviews_on_push": True,
                                                          "require_last_push_approval": True}}]
        result["default_branch"] = branch_info
    if rulesets is not None:  # unread rulesets stay unread
        if "tag_ruleset" in ids:
            rulesets.append({"id": -1, "name": "simulated: tags", "target": "tag", "enforcement": "active",
                             "endpoint": "simulated", "include": [f"refs/tags/{p}" for p in ruleset_patterns(version_tag_patterns(result))],
                             "exclude": [], "rules": ["creation", "update", "deletion"], "bypass_actors": []})
        if "default_branch_ruleset" in ids:
            rulesets.append({"id": -2, "name": "simulated: default branch", "target": "branch", "enforcement": "active",
                             "endpoint": "simulated", "include": ["~DEFAULT_BRANCH"], "exclude": [],
                             "rules": ["pull_request"], "bypass_actors": []})
            active = result["default_branch"].get("active_rules")
            if active is not None:
                active.append({"type": "pull_request", "ruleset_id": -2,
                               "parameters": {"required_approving_review_count": 1,
                                              "dismiss_stale_reviews_on_push": True,
                                              "require_last_push_approval": True}})
    if "immutable_releases" in ids:
        result["immutable_releases"] = {"enabled": True, "enforced_by_owner": False, "endpoint": "simulated"}
    return result


def _with_effects(snapshot, analysis, plan, role):
    """Measure each change alone by recomputing, rather than asserting what it does."""
    before = _caps(analysis, role)
    for item in plan:
        if item.get("available") is False:  # not simulated: the plan does not allow it here
            item["effects"] = []
            continue
        after = _caps(analyze(apply_hardening(snapshot, [item])), role)
        item["effects"] = [{"id": c, "summary": before[c]["summary"], "before": before[c]["status"],
                            "after": after[c]["status"]}
                           for c in HIGH_RISK + LISTED_RISKS if SEVERITY[after[c]["status"]] < SEVERITY[before[c]["status"]]]
    return plan


def _residual_risk(after, role, patterns):
    """One line with what the role can still do once every change is applied."""
    caps = _caps(after, role)
    confirmed, maybe = [], []  # "yes" items are stated; "unknown" items never are

    def add(cap_id, text, unconfirmed_text=None):
        status = caps[cap_id]["status"]
        if status == "yes":
            confirmed.append(text)
        elif status == "unknown":
            maybe.append(unconfirmed_text or f"{text} (not confirmed)")

    tags = ("a tag that already exists" if set(patterns) & UNIVERSAL_TAG_PATTERNS
            else f"a tag outside {', '.join(patterns)} or one that exists")
    publish = f" a new GitHub Release with assets using {tags}, and the assets need not match the code"
    add("create_github_release", "publish" + publish, "publish (not confirmed)" + publish)
    add("replace_release_assets", "replace assets of published releases that are not locked")
    add("land_without_approval", "land code on the default branch with no approval")
    for cap_id in HIGH_RISK:
        add(cap_id, caps[cap_id]["summary"])
    if maybe:
        return (f"{role} may still be able to " + "; ".join(maybe)
                + ("; it can still " + "; ".join(confirmed) if confirmed else "") + ".")
    return f"{role} can still " + "; ".join(confirmed) + "." if confirmed else None


def _no_role_caps(snapshot, analysis):
    """What an account with no role can do: nothing at all unless the repository is public."""
    triage = _caps(analysis, "triage")
    public = (snapshot["repo"].get("visibility") == "public")
    return {"propose_via_fork": triage["propose_via_fork"],
            "review_prs": {**triage["review_prs"], "status": "yes" if public else "unknown"}}


def recommend(snapshot, intent=DEFAULT_INTENT):
    """Pick the role for a fixed intent from computed capabilities only."""
    tasks = INTENTS[intent]["tasks"]
    analysis = analyze(snapshot)
    if not analysis["readable"]:
        return {"intent": intent, "decision": "unreadable", "unread": analysis["unread"]}
    availability = analysis["role_availability"]
    public = _is_public(snapshot)
    covering = _smallest_covering(analysis, tasks, public)
    role_exists = covering is not None and availability[covering]["grantable"] is not False
    risks = _high_risk(analysis, covering) if role_exists else []
    confirmed = [c for c in risks if c["status"] == "yes"]

    if covering is None:
        decision = "no_role_confirmed"
    elif not role_exists:
        decision = "no_role_needed"
    elif confirmed:
        decision = "harden_first"
    elif risks:
        decision = "confirm_first"
    else:
        decision = "grant_now"

    fallback = "triage" if availability["triage"]["grantable"] is True else None
    role_now = covering if decision == "grant_now" else fallback
    caps_now = _caps(analysis, role_now) if role_now else _no_role_caps(snapshot, analysis)
    tasks_covered = [t for t in tasks if t in caps_now and caps_now[t]["status"] == "yes"]
    tasks_left = [tasks[t] for t in tasks if t not in tasks_covered]

    plan, simulation, residual = [], None, None
    if role_exists:
        plan = _with_effects(snapshot, analysis, _hardening_plan(snapshot, analysis, covering), covering)
        after = analyze(apply_hardening(snapshot, available(plan)))
        required_only = analyze(apply_hardening(snapshot, [i for i in available(plan) if i["required"]]))
        remaining = _high_risk(after, covering)
        simulation = {
            "role": covering,
            "fully_verified": not remaining,
            "required_changes_clear_high_risk": not _high_risk(required_only, covering),
            "still_open": [{"id": c["id"], "status": c["status"], "summary": c["summary"]} for c in remaining],
            "status_before": {c: _caps(analysis, covering)[c]["status"] for c in HIGH_RISK + LISTED_RISKS},
            "status_after": {c: _caps(after, covering)[c]["status"] for c in HIGH_RISK + LISTED_RISKS},
        }
        residual = _residual_risk(after, covering, ruleset_patterns(version_tag_patterns(snapshot)))
    # Protections show even when the recommended role is too small to be affected by them.
    raised_plan = []
    if covering != "write":
        raised_plan = _with_effects(snapshot, analysis, _hardening_plan(snapshot, analysis, "write"), "write")
    planned_for = plan if covering == "write" else raised_plan
    residual_role = covering
    if residual is None:
        if decision == "no_role_needed":
            residual_role = None
            residual = "with no role, contributions stay as pull requests and reviews that the maintainer acts on."
        elif covering == "triage":
            residual = "triage can still close, label and assign issues and pull requests; it reaches no code, tag, release or secret."
        elif covering is None:
            residual_role = "write"
            residual = _residual_risk(analyze(apply_hardening(snapshot, available(raised_plan))), "write",
                                      ruleset_patterns(version_tag_patterns(snapshot)))
    in_place = [{"id": key, "text": text} for key, text in PROTECTION_LABELS.items()
                if key not in {item["id"] for item in planned_for}]

    open_reads = [u["what"] for u in analysis["unread"]]
    blocked_required = any(i["required"] and i.get("available") is False for i in plan)
    precondition = None
    if decision in ("harden_first", "confirm_first") and simulation:
        unconfirmed = any(c["status"] == "unknown" for c in simulation["still_open"])
        precondition = plan_precondition(snapshot, plan, simulation["status_after"], covering, unconfirmed)
    if precondition:
        # The protections that would limit the role do not exist on this plan: confirming the unknowns or
        # applying what the plan allows does not make the move safe.
        condition = precondition["text"]
    elif decision == "harden_first" and blocked_required:
        condition = "applying the required changes, which are not available on this GitHub plan here"
    elif decision == "harden_first":
        condition = "applying the required changes"
        if simulation and not simulation["required_changes_clear_high_risk"]:
            condition += " and confirming what could not be read"
    elif decision == "confirm_first":
        condition = "confirming what could not be read"
        condition += ("; the required change is not available on this GitHub plan here" if blocked_required
                      else "; the required change applies if it is confirmed" if any(i["required"] for i in plan)
                      else "; no configuration change is a precondition")
    else:
        condition = None

    # Everything the chosen role reaches here, so the maintainer sees the real extent.
    if role_now:
        unlocks = [{"id": c["id"], "status": c["status"], "summary": c["summary"], "evidence": c["evidence"]}
                   for c in analysis["capabilities"][role_now] if c["status"] in ("yes", "unknown", "gated")]
    else:
        unlocks = [{"id": c["id"], "status": c["status"], "summary": c["summary"], "evidence": c["evidence"]}
                   for c in caps_now.values()]

    availability_note = None
    if availability["triage"]["grantable"] is not True:
        if not public and availability["write"]["grantable"] is True:
            text = ("this repository is private and on a personal account: only collaborator (= write) exists, "
                    "with no triage or maintain, and a person with no role cannot see the repository or fork it. "
                    "So the smallest possible role is collaborator (write)"
                    + (", which goes past this request" if covering == "write" and "push_branches" not in tasks else "")
                    + ", with the protections. Smaller roles would require moving the repository to an organization."
                    + (" Some of those protections are not available on this GitHub plan here."
                       if len(available(planned_for)) < len(planned_for) else ""))
        elif not public:
            text = ("this repository is not public and the roles that exist here could not be confirmed; "
                    "a person with no role cannot see the repository or fork it.")
        elif decision == "no_role_needed":
            text = ("this repository is on a personal account: only collaborator (= write) exists, which goes past this request. "
                    "Reviews and comments on a public repository need no role; labels and assignment stay with the maintainer.")
        else:
            text = ("this repository is on a personal account: only collaborator (= write) exists, with no triage or maintain. "
                    "Alternative with no access granted: the maintainer does the merges and receives contributions by pull request. "
                    "Smaller roles would require moving the repository to an organization.")
        availability_note = {"text": text, "evidence": availability["triage"]["evidence"]}

    if role_now:
        recommended_now = role_now
    elif not public:
        # Never "no role" here: with no role, a person cannot see a private repository, let alone fork it.
        # Kept short: the role note (always present here) explains why and what the smallest role is.
        recommended_now = "no access yet; the maintainer keeps doing the work"
    elif decision == "no_role_needed":
        recommended_now = "no role (public reviews and comments need none)"
    else:
        recommended_now = "no role (pull requests from a fork only)"
    return {
        "intent": intent,
        "decision": decision,
        "smallest_role_covering_request": covering,
        "role_now": role_now,
        "recommended_now": recommended_now,
        "recommended_after_condition": covering if decision in ("harden_first", "confirm_first") else None,
        "upgrade_condition": condition,
        "plan_precondition": precondition,
        "open_reads": open_reads,
        "unlocks_now": unlocks,
        "tasks_left_with_maintainer": tasks_left,
        "what_blocks_larger_role": [{"id": c["id"], "status": c["status"], "summary": c["summary"],
                                     "details": c["details"], "evidence": c["evidence"]} for c in risks],
        "larger_role_unlocks": [] if not role_exists else [
            {"id": c["id"], "status": c["status"], "summary": c["summary"], "evidence": c["evidence"]}
            for c in analysis["capabilities"][covering]
            if c["status"] in ("yes", "unknown", "gated") and c["id"] not in tasks],
        "config_changes": plan,
        "protections_if_raised": raised_plan,
        "protections_in_place": in_place,
        "simulation_after_changes": simulation,
        "residual_risk": residual,
        "residual_role": residual_role,
        "availability_note": availability_note,
        "not_visible": ["processes outside GitHub", "workflows on other branches", "reusable workflows called by a job",
                        "custom roles and team permissions"],
    }
