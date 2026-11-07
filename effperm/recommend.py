"""Deterministic recommendation for a fixed request. Speaks only about configuration."""
from __future__ import annotations

import copy

from .capabilities import ROLES, DOC_ENVS, DOC_ROLES, analyze, api_ev, doc_ev

REQUEST = "só preciso de ajuda pra preparar a próxima versão"
# What "prepare" means here. Publishing is deliberately outside the request.
REQUEST_TASKS = {
    "triage_issues_prs": "organizar issues e pull requests da versão",
    "propose_via_fork": "propor mudança de versão e changelog por pull request",
    "push_branches": "subir a branch de preparação no próprio repositório",
    "merge_prs": "fazer merge dos pull requests de preparação",
}
# Beyond preparing: reaches a credential or publishes with no human step in between.
HIGH_RISK = ("run_release_automation", "run_credentialed_workflow", "read_repo_secrets")
SIMULATED_ENV = "release"


def _caps(analysis, role):
    return {c["id"]: c for c in analysis["capabilities"][role]}


def _smallest_covering(analysis):
    for role in ROLES:
        caps = _caps(analysis, role)
        if all(caps[task]["status"] == "yes" for task in REQUEST_TASKS):
            return role
    return None


def _high_risk(analysis, role):
    return [c for c in analysis["capabilities"][role] if c["id"] in HIGH_RISK and c["status"] in ("yes", "unknown")]


def _hardening_plan(snapshot, analysis, role):
    caps = _caps(analysis, role)
    plan = []
    credentialed = [(w, j) for w in snapshot.get("workflows") or [] for j in w.get("jobs", [])
                    if _has_credential(w, j)]
    ungated = caps["run_release_automation"]["status"] in ("yes", "unknown") \
        or caps["run_credentialed_workflow"]["status"] in ("yes", "unknown")
    if credentialed and ungated:
        names = sorted({r["name"] for w, _ in credentialed for r in w.get("secret_refs", [])})
        where = ", ".join(sorted({f"{w['path']}#{j['id']}" for w, j in credentialed}))
        plan.append({
            "id": "move_secrets_to_environment",
            "text": f"mover {', '.join(names) or 'as credenciais'} para um environment com required reviewer "
                    f"e prevent self-review, e fazer {where} usar esse environment",
            "evidence": [doc_ev(DOC_ENVS, "a job cannot access environment secrets until one of the required reviewers approves it"),
                         doc_ev(DOC_ENVS, "users who initiate a deployment cannot approve the deployment job")]
                        + caps["run_release_automation"]["evidence"][:2],
        })
    if caps["run_release_automation"]["status"] in ("yes", "unknown") or caps["trigger_tag_workflows"]["status"] == "yes":
        needed = caps["run_release_automation"]["status"] in ("yes", "unknown")
        plan.append({
            "id": "tag_ruleset",
            "text": "criar um ruleset de tag ativo que restrinja a criação de tags de versão, sem bypass para write/maintain"
                    + ("" if needed else " (opcional aqui: nenhum workflow de tag usa credencial)"),
            "evidence": caps["create_tags"]["evidence"][:2],
        })
    if caps["push_default_branch"]["status"] in ("yes", "unknown"):
        plan.append({
            "id": "default_branch_ruleset",
            "text": "criar um ruleset na branch padrão exigindo pull request com revisão, sem bypass para write/maintain "
                    "(ruleset, porque maintain passa por cima da proteção clássica)",
            "evidence": caps["push_default_branch"]["evidence"][:2]
                        + [doc_ev(DOC_ROLES, "Push to protected branches: maintain ou maior; não vale para rulesets")],
        })
    return plan


def _has_credential(workflow, job):
    in_job = any(r.get("job") in (None, job["id"]) for r in workflow.get("secret_refs", []))
    return bool(in_job or job.get("oidc_line") or job.get("secrets_inherit_line")
                or any(r.get("job") in (None, job["id"]) for r in workflow.get("all_secrets_refs", [])))


def apply_hardening(snapshot, plan):
    """Return a copy of the snapshot as if the plan had been applied. Nothing is sent to GitHub."""
    result = copy.deepcopy(snapshot)
    ids = {item["id"] for item in plan}
    if "move_secrets_to_environment" in ids:
        moved = set()
        for workflow in result.get("workflows") or []:
            for job in workflow.get("jobs", []):
                if _has_credential(workflow, job):
                    job.update(environment=SIMULATED_ENV, environment_line=job["line"], environment_dynamic=False)
                    moved |= {r["name"] for r in workflow.get("secret_refs", []) if r.get("job") in (None, job["id"])}
        environments = result["environments"] if result.get("environments") is not None else []
        environments = [e for e in environments if e["name"] != SIMULATED_ENV]
        environments.append({"name": SIMULATED_ENV, "endpoint": "simulado", "reviewers": ["<required reviewer>"],
                             "prevent_self_review": True, "wait_timer": 0, "can_admins_bypass": False,
                             "branch_policy": None, "branch_patterns": None, "secrets": sorted(moved)})
        result["environments"] = environments
        if result.get("repo_secrets") is not None:  # an unread list stays unread: unknown is not safe
            result["repo_secrets"] = [n for n in result["repo_secrets"] if n not in moved]
    rulesets = result["rulesets"] if result.get("rulesets") is not None else None
    if rulesets is not None:
        if "tag_ruleset" in ids:
            rulesets.append({"id": -1, "name": "simulado: tags", "target": "tag", "enforcement": "active",
                             "endpoint": "simulado", "include": ["~ALL"], "exclude": [],
                             "rules": ["creation", "update", "deletion"], "bypass_actors": []})
        if "default_branch_ruleset" in ids:
            rulesets.append({"id": -2, "name": "simulado: branch padrão", "target": "branch", "enforcement": "active",
                             "endpoint": "simulado", "include": ["~DEFAULT_BRANCH"], "exclude": [],
                             "rules": ["pull_request"], "bypass_actors": []})
            active = result["default_branch"].get("active_rules")
            if active is not None:
                active.append({"type": "pull_request", "ruleset_id": -2})
    return result


def recommend(snapshot):
    """Pick the role for the fixed request from computed capabilities only."""
    analysis = analyze(snapshot)
    if not analysis["readable"]:
        return {"request": REQUEST, "decision": "unreadable", "unread": analysis["unread"]}
    availability = analysis["role_availability"]
    covering = _smallest_covering(analysis)
    risks = _high_risk(analysis, covering) if covering else []
    confirmed = [c for c in risks if c["status"] == "yes"]

    if covering is None:
        decision = "no_role_confirmed"
    elif confirmed:
        decision = "harden_first"
    elif risks:
        decision = "confirm_first"
    else:
        decision = "grant_now"

    fallback = "triage" if availability["triage"]["grantable"] is True else None
    role_now = covering if decision == "grant_now" else fallback
    if role_now:
        caps_now = _caps(analysis, role_now)
    else:  # no role at all: only what any account can do on a public repository
        caps_now = {"propose_via_fork": _caps(analysis, "triage")["propose_via_fork"]}
    tasks_covered = [t for t in REQUEST_TASKS if t in caps_now and caps_now[t]["status"] == "yes"]
    tasks_left = [REQUEST_TASKS[t] for t in REQUEST_TASKS if t not in tasks_covered]

    plan, simulation = [], None
    if covering:
        plan = _hardening_plan(snapshot, analysis, covering)
        after = analyze(apply_hardening(snapshot, plan))
        remaining = _high_risk(after, covering)
        simulation = {
            "role": covering,
            "high_risk_after": [{"id": c["id"], "status": c["status"]} for c in remaining],
            "confirmed_cleared": not any(c["status"] == "yes" for c in remaining),
            "fully_verified": not remaining,
            "still_open": [{"id": c["id"], "status": c["status"], "summary": c["summary"]} for c in remaining],
            "status_before": {c: _caps(analysis, covering)[c]["status"] for c in HIGH_RISK},
            "status_after": {c: _caps(after, covering)[c]["status"] for c in HIGH_RISK},
        }

    open_reads = [u["what"] for u in analysis["unread"]]
    if decision == "harden_first":
        condition = "aplicar as mudanças de configuração listadas"
        if simulation and not simulation["fully_verified"]:
            condition += " e confirmar o que não foi lido"
    elif decision == "confirm_first":
        condition = "confirmar o que não foi lido; nenhuma mudança de configuração é pré-requisito"
    else:
        condition = None

    # Any repo-specific unlock of the chosen role, so the maintainer sees the real extent.
    unlocks = []
    if role_now:
        unlocks = [{"id": c["id"], "status": c["status"], "summary": c["summary"], "evidence": c["evidence"]}
                   for c in analysis["capabilities"][role_now] if c["status"] in ("yes", "unknown", "gated")]
    else:
        cap = caps_now["propose_via_fork"]
        unlocks = [{"id": cap["id"], "status": cap["status"], "summary": cap["summary"], "evidence": cap["evidence"]}]

    availability_note = None
    if availability["triage"]["grantable"] is not True:
        availability_note = {
            "text": "este repositório é de conta pessoal: não existem triage nem maintain, só colaborador (equivale a write). "
                    "Para usar triage, seria preciso transferir o repositório para uma organização.",
            "evidence": availability["triage"]["evidence"],
        }

    return {
        "request": REQUEST,
        "decision": decision,
        "smallest_role_covering_request": covering,
        "recommended_now": role_now or "nenhum papel (só pull request via fork)",
        "recommended_after_condition": covering if decision != "grant_now" else None,
        "upgrade_condition": condition,
        "open_reads": open_reads,
        "unlocks_now": unlocks,
        "tasks_left_with_maintainer": tasks_left,
        "what_blocks_larger_role": [{"id": c["id"], "status": c["status"], "summary": c["summary"],
                                     "details": c["details"], "evidence": c["evidence"]} for c in risks],
        "larger_role_unlocks": [] if covering is None else [
            {"id": c["id"], "status": c["status"], "summary": c["summary"], "evidence": c["evidence"]}
            for c in analysis["capabilities"][covering]
            if c["status"] in ("yes", "unknown", "gated") and c["id"] not in REQUEST_TASKS],
        "config_changes": plan,
        "simulation_after_changes": simulation,
        "availability_note": availability_note,
        "not_visible": ["processos fora do GitHub (por exemplo, publicação feita da máquina do mantenedor) não aparecem nesta leitura"],
    }
