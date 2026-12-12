"""Effective capabilities per role. Pure function of the snapshot: no network, no repo names.

Status values:
  yes      the role can do it
  no       the role cannot do it
  gated    possible only after a required reviewer approves
  unknown  could not be determined; never counts as safe
"""
from __future__ import annotations

import fnmatch
import re
from urllib.parse import quote

DOC_ROLES = ("https://docs.github.com/en/organizations/managing-user-access-to-your-organizations-repositories/"
             "managing-repository-roles/repository-roles-for-an-organization")
DOC_PERSONAL = "https://docs.github.com/en/account-and-profile/reference/permission-levels-for-a-personal-account-repository"
DOC_SECURE = "https://docs.github.com/en/actions/reference/security/secure-use"
DOC_ENVS = "https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments"
DOC_MANAGE_ENVS = "https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments"
DOC_SYNTAX = "https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax"
DOC_RELEASES = "https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository"
DOC_REVIEWS = "https://docs.github.com/en/pull-requests/how-tos/review-pull-requests/approving-a-pull-request-with-required-reviews"
DOC_IMMUTABLE = "https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases"
DOC_USE_SECRETS = "https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets"
DOC_REST_SECRETS = "https://docs.github.com/en/rest/actions/secrets"
DOC_FORKS = ("https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/working-with-forks/"
             "about-permissions-and-visibility-of-forks")
DOC_IMMUTABLE_ENABLE = ("https://docs.github.com/en/code-security/how-tos/secure-your-supply-chain/"
                        "establish-provenance-and-integrity/prevent-release-changes")
DOC_RULESETS = ("https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/"
                "managing-rulesets/about-rulesets")
DOC_PROTECTED = ("https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/"
                 "managing-protected-branches/about-protected-branches")
# What the plan allows in a repository that is not public, quoted from the docs (checked 14/11/2026).
RULESETS_PLAN = ("Rulesets are available in public repositories with GitHub Free and GitHub Free for organizations, "
                 "and in public and private repositories with GitHub Pro, GitHub Team, and GitHub Enterprise Cloud.")
PROTECTED_PLAN = ("Protected branches are available in public repositories with GitHub Free and GitHub Free for "
                  "organizations, and in public and private repositories with GitHub Pro, GitHub Team, GitHub "
                  "Enterprise Cloud, and GitHub Enterprise Server.")
ENVIRONMENTS_PLAN = ("Users with GitHub Free plans can only configure environments for public repositories. If you "
                     "convert a repository from public to private, any configured protection rules or environment "
                     "secrets will be ignored")
REVIEWERS_PLAN = ("If you are on a GitHub Free, GitHub Pro, or GitHub Team plan, required reviewers are only available "
                  "for public repositories.")

ROLES = ("triage", "write", "maintain")
PUSH_ROLES = ("write", "maintain")
# Not in the official docs: numeric ids of base roles as bypass actors, as commonly observed.
# An id outside this map becomes "unknown".
BYPASS_ROLE_IDS = {"write": {4}, "maintain": {2, 4}}
KNOWN_ROLE_IDS = {2, 4, 5}
SEVERITY = {"yes": 3, "unknown": 2, "gated": 1, "no": 0}
DIRECT_PUSH_RULES = {"pull_request", "update", "merge_queue"}
STATUS_CHECKS_ONLY = ("commits that already passed the required checks can be pushed directly: pushed to another "
                      "branch first, or statuses set by the role itself")
PROBE_BRANCH = "example-new-branch"
DEFAULT_TAG_PROBE = "v1.0.0"
DEFAULT_TAG_PATTERN = "v*"
UNIVERSAL_TAG_PATTERNS = {"*", "**"}
# Time-based, called by another workflow, or fired only by admin actions: triage/write/maintain do not fire these.
NOT_ROLE_FIRED = ("schedule", "workflow_call", "branch_protection_rule", "public", "member")
# Any account, or triage, can cause these on a public repository, and the run gets the secrets.
OPEN_EVENTS = {"issues", "issue_comment", "discussion", "discussion_comment", "pull_request_target",
               "label", "milestone", "watch", "fork"}
PROBE_TAG = "example-other-tag"  # a tag name no version pattern is expected to cover


def file_ev(path, line, detail=""):
    return {"kind": "file", "path": path, "line": line, "detail": detail}


def api_ev(endpoint, detail=""):
    return {"kind": "api", "endpoint": endpoint, "detail": detail}


def doc_ev(url, quote):
    return {"kind": "docs", "url": url, "detail": quote}


# Internal marks on evidence, dropped from the output (keys starting with "_"). They tell why an
# item is unknown: `_unread` lists the reads that failed (endpoints as in `unread`); `_vague` marks
# an uncertainty that reading more would not remove (an expression, a pattern, a rule not modeled).
def gap(evidence, *endpoints):
    evidence["_unread"] = list(endpoints) or [evidence["endpoint"]]
    return evidence


def vague(evidence):
    evidence["_vague"] = True
    return evidence


def plan_limited_features(snapshot):
    """Features GitHub said this plan lacks here (its 403 "Upgrade to GitHub Pro or make this repository
    public"), read as absent: "rulesets", "branch_rules", "classic_protection". Empty on a public repository."""
    if (snapshot.get("repo") or {}).get("visibility") == "public":
        return set()
    return {item.get("feature") for item in snapshot.get("plan_limited") or []}


def on_free_private(snapshot):
    """GitHub answered with its plan 403 on rulesets or branch protection: a repository that is not public, on
    GitHub Free (every paid plan has both in private repositories). Environments are not available either."""
    return bool(plan_limited_features(snapshot))


def reviewers_enforced(snapshot):
    """Are an environment's required reviewers enforced here? True on a public repository; None otherwise
    (private, internal or not read): the plan decides, and the plan is not read."""
    return True if (snapshot.get("repo") or {}).get("visibility") == "public" else None


def _plan_absent_ev(endpoint, what, url, quote):
    return [api_ev(endpoint, f"{what} not available on this GitHub plan here (HTTP 403), so none applies"),
            doc_ev(url, quote)]


def _worst(statuses, default="no"):
    statuses = list(statuses)
    return max(statuses, key=SEVERITY.__getitem__) if statuses else default


def _repo_ep(snapshot):
    repo = snapshot.get("repo") or {}
    return repo.get("endpoint", "GET /repos/?")


def _ref_regex(pattern):
    """A ruleset ref pattern (fnmatch with FNM_PATHNAME) as a regex: `*` and `?` stay inside one path segment,
    `**/` is any number of directories, a bare `**` behaves like `*`. None when it cannot be compiled."""
    out, i, n = [], 0, len(pattern)
    while i < n:
        char = pattern[i]
        if pattern.startswith("**/", i) and (i == 0 or pattern[i - 1] == "/"):
            out.append("(?:[^/]+/)*")
            i += 3
        elif char == "*":
            while i < n and pattern[i] == "*":
                i += 1
            out.append("[^/]*")
        elif char == "?":
            out.append("[^/]")
            i += 1
        elif char == "[" and pattern.find("]", i + 2) > 0:
            end = pattern.find("]", i + 2)
            body = pattern[i + 1:end]
            negate = body[0] in "!^"
            body = (body[1:] if negate else body).replace("\\", "\\\\").replace("[", "\\[").replace("^", "\\^")
            out.append("(?!/)[" + ("^" if negate else "") + body + "]")
            i = end + 1
        else:
            out.append(re.escape(char))
            i += 1
    try:
        return re.compile("".join(out))
    except re.error:
        return None


def _match_ref(patterns, ref, default_branch):
    for pattern in patterns or []:
        if pattern == "~ALL":
            return True
        if pattern == "~DEFAULT_BRANCH" and ref == f"refs/heads/{default_branch}":
            return True
        regex = _ref_regex(pattern)
        if regex is not None and regex.fullmatch(ref):
            return True
    return False


def _bypass_state(ruleset, role):
    """'bypass', 'none' or 'unknown' for a role against a ruleset."""
    actors = ruleset.get("bypass_actors")
    if actors is None:
        return "unknown"
    state = "none"
    for actor in actors:
        if actor.get("actor_type") == "OrganizationAdmin":
            continue  # only organization owners
        if actor.get("actor_type") != "RepositoryRole":
            # Allowlist: a team, an app, a deploy key or any type not modeled may include the grantee.
            state = "unknown"
            continue
        actor_id = actor.get("actor_id")
        if actor_id in BYPASS_ROLE_IDS.get(role, set()):
            return "bypass"
        if actor_id not in KNOWN_ROLE_IDS:
            state = "unknown"
    return state


def ruleset_state(snapshot, target, ref, blocking, role, uncertain=frozenset(), deployments=False):
    """Does an active ruleset stop `role` on this ref? -> (blocked|open|unknown, evidence).
    With `deployments`, a "require deployments to succeed" rule counts too (see deployment_lock)."""
    rulesets = snapshot.get("rulesets")
    full_name = (snapshot.get("repo") or {}).get("full_name", "?")
    list_ep = f"GET /repos/{full_name}/rulesets"
    if rulesets is None:
        return "unknown", [gap(api_ev(list_ep, "rulesets not read; cannot claim that nothing blocks"))]
    default_branch = (snapshot.get("repo") or {}).get("default_branch")
    state, evidence = "open", []
    for ruleset in rulesets:
        if ruleset.get("enforcement") != "active" or ruleset.get("target") != target:
            continue
        name = ruleset.get("name")
        if ruleset.get("rules") is None:
            state = "unknown"
            evidence.append(gap(api_ev(ruleset["endpoint"], f"ruleset '{name}' is active, but its details were not read")))
            continue
        if not _match_ref(ruleset.get("include"), ref, default_branch) or \
                _match_ref(ruleset.get("exclude"), ref, default_branch):
            continue
        rules = set(ruleset["rules"])
        if rules & blocking:
            bypass = _bypass_state(ruleset, role)
            if bypass == "none":
                evidence.append(api_ev(ruleset["endpoint"],
                                       f"active ruleset '{name}' applies {sorted(rules & blocking)} to {ref}"))
                return "blocked", evidence
            if bypass == "bypass":
                evidence.append(api_ev(ruleset["endpoint"], f"ruleset '{name}' has bypass for role {role}"))
            else:
                state = "unknown"
                evidence.append(vague(api_ev(ruleset["endpoint"],
                                             f"ruleset '{name}' applies {sorted(rules & blocking)} to {ref}, "
                                             "but its bypass list was not read")))
        elif rules & uncertain:
            state = "unknown"
            evidence.append(vague(api_ev(ruleset["endpoint"],
                                         f"ruleset '{name}' has {sorted(rules & uncertain)} on {ref}; effect not calculated")))
        if deployments and "required_deployments" in rules:
            bypass = _bypass_state(ruleset, role)
            if bypass == "bypass":
                evidence.append(api_ev(ruleset["endpoint"], f"ruleset '{name}' has bypass for role {role}"))
            else:
                state = "unknown"
                evidence += deployment_lock(snapshot, ruleset, ref, role, bypass)
    if not evidence and "rulesets" in plan_limited_features(snapshot):
        evidence += _plan_absent_ev(list_ep, "rulesets", DOC_RULESETS, RULESETS_PLAN)
    elif not evidence:
        evidence.append(api_ev(list_ep, f"{len(rulesets)} ruleset(s) read; no active one blocks {ref}"))
    return state, evidence


def _environment_deploy_text(snapshot, environment, extra):
    """What an environment asks of a deployment, as read; an unread rule adds its gap to `extra`."""
    name, repo = environment["name"], snapshot["repo"]
    parts = ["needs approval from a required reviewer"] if environment.get("reviewers") else []
    policy = environment.get("branch_policy")
    if not policy:
        parts.append("has no branch/tag limit")
    elif not policy.get("custom_branch_policies"):
        parts.append("deploys only from protected branches")
    elif environment.get("branch_patterns") is None:
        endpoint = (f"GET /repos/{repo['full_name']}/environments/{quote(name, safe='')}"
                    "/deployment-branch-policies")
        parts.append("limits branches/tags, but those rules were not read")
        extra.append(gap(api_ev(endpoint, f"branch/tag rules of environment '{name}' not read")))
    else:
        patterns = environment["branch_patterns"]
        if patterns and all(p.get("type") == "branch" and p.get("name") == repo["default_branch"] for p in patterns):
            parts.append(f"deploys only from {repo['default_branch']}")
        else:
            parts.append("deploys only from " + (", ".join(f"{p.get('type')} {p.get('name')}" for p in patterns)
                                                 or "nothing listed"))
    return f"'{name}' " + " and ".join(parts)


def deployment_lock(snapshot, ruleset, ref, role, bypass):
    """A "require deployments to succeed" rule on `ref` that binds `role` (no bypass, or bypass not read).
    Evidence for an UNKNOWN: the ref needs a successful deployment to the named environments first, and whether
    the role can get one there (through a workflow it runs or merges, or otherwise) is not calculated."""
    name, endpoint = ruleset.get("name"), ruleset["endpoint"]
    envs = ruleset.get("required_deployments")
    unread_bypass = "; its bypass list was not read" if bypass == "unknown" else ""
    if not envs:
        return [vague(api_ev(endpoint, f"active ruleset '{name}' requires a successful deployment before {ref} "
                                       f"is created, but the environments were not read; effect not "
                                       f"calculated{unread_bypass}"))]
    environments = snapshot.get("environments")
    extra, policies = [], []
    full_name = snapshot["repo"]["full_name"]
    if environments is None:
        extra.append(gap(api_ev(f"GET /repos/{full_name}/environments", "environments not read")))
    for env_name in envs:
        environment = next((e for e in environments or [] if e["name"] == env_name), None)
        if environments is None:
            policies.append(f"'{env_name}' was not read")
        elif environment is None:
            policies.append(f"'{env_name}' is not configured")
        else:
            policies.append(_environment_deploy_text(snapshot, environment, extra))
    listed = ", ".join(f"'{e}'" for e in envs)
    return [vague(api_ev(endpoint, f"active ruleset '{name}' requires a successful deployment to environment "
                                   f"{listed} before {ref} is created; {'; '.join(policies)}; whether {role} can "
                                   f"get that deployment is not calculated{unread_bypass}"))] + extra


def tag_create_state(snapshot, tag, role):
    return ruleset_state(snapshot, "tag", f"refs/tags/{tag}", {"creation"}, role,
                         uncertain=frozenset({"tag_name_pattern"}), deployments=True)


def probe_for_pattern(pattern):
    """A concrete ref name matching a workflow filter pattern, or None if not derivable."""
    probe = pattern.replace("[0-9]+", "1").replace("[0-9]", "1").replace("**", "1.0.0").replace("*", "1.0.0")
    probe = probe.replace("?", "1")
    return None if re.search(r"[\[\]+!]", probe) else probe


def ruleset_patterns(patterns):
    """Workflow filters allow `+`; ruleset patterns are fnmatch, so `[0-9]+` becomes `[0-9]*`."""
    return [re.sub(r"(?<=\])\+|\+", "*", p) for p in patterns]


def _tag_probes(trigger, version_probe=DEFAULT_TAG_PROBE):
    """Tags that fire this trigger -> list of probes; None inside means 'not derivable'. `version_probe`: a
    version tag named the way tags are named here."""
    if trigger["event"] == "create":
        return [version_probe, PROBE_TAG]
    if trigger["event"] != "push":
        return []
    if "tags" in trigger:
        return [probe_for_pattern(p) for p in trigger["tags"] if not p.startswith("!")]
    if "tags_ignore" in trigger:
        return [version_probe, PROBE_TAG]
    if "branches" in trigger or "branches_ignore" in trigger:
        return []  # docs: filtering only branches means tag pushes do not run the workflow
    return [version_probe, PROBE_TAG]  # no filter: any tag fires it, not only version tags


# A clear version: digits with at least one dot (or after `v`, digits alone), with an optional semver suffix.
_SEMVER_SUFFIX = r"(?:-[0-9A-Za-z]+(?:[.-][0-9A-Za-z]+)*)?(?:\+[0-9A-Za-z]+(?:[.-][0-9A-Za-z]+)*)?"
_V_VERSION = re.compile(r"v[0-9]+(?:\.[0-9]+)*" + _SEMVER_SUFFIX)
_VERSION = re.compile(r"[0-9]+(?:\.[0-9]+)+" + _SEMVER_SUFFIX)
_PREFIXED_VERSION = re.compile(r"([A-Za-z][A-Za-z._/-]*)(?:[0-9]+(?:\.[0-9]+)+)" + _SEMVER_SUFFIX)


def default_tag_pattern(snapshot):
    """How version tags are named here, from the tag read, only when it clearly is a version (r1 test, 29/11/2026:
    a tag the test made, 'gt-r1-pw-r6', was taken as "gt-r*"). v* for v1, v1.2.3 or v1.2.3-rc.1 (or no tag read);
    `*` (every tag) for 1.2.3; its letters before the version plus `*` for a name followed by one ("release-2.0"
    -> "release-*"). None for anything else: how version tags are named here is not clear."""
    name = (snapshot.get("tags") or {}).get("name")
    if not name or _V_VERSION.fullmatch(name):
        return DEFAULT_TAG_PATTERN
    if _VERSION.fullmatch(name):
        return "*"
    prefixed = _PREFIXED_VERSION.fullmatch(name)
    return prefixed.group(1) + "*" if prefixed else None


def default_tag_probe(snapshot):
    return probe_for_pattern(default_tag_pattern(snapshot) or DEFAULT_TAG_PATTERN) or DEFAULT_TAG_PROBE


def tag_pattern_evidence(snapshot):
    """The tag read, when it is what moved the pattern away from v*, or when it is not a clear version (then
    marked vague: reading more would not tell how version tags are named here)."""
    tags = snapshot.get("tags") or {}
    pattern = default_tag_pattern(snapshot)
    if pattern is None:
        return [vague(api_ev(tags["endpoint"], f"existing tag '{tags['name']}' does not look like a version tag "
                                               "(v1, v1.2.3, 1.2.3 or a name followed by 1.2.3); how version tags "
                                               f"are named here is not clear, so only {DEFAULT_TAG_PATTERN} was tested"))]
    if pattern == DEFAULT_TAG_PATTERN:
        return []
    return [api_ev(tags["endpoint"], f"existing tag '{tags['name']}' does not match {DEFAULT_TAG_PATTERN}; "
                                     f"version tags here are taken as {pattern}")]


def version_tags_unclear(snapshot):
    return default_tag_pattern(snapshot) is None


def version_tag_patterns(snapshot):
    """Version tag patterns: the ones workflows filter on, plus how tags are named here (v* by default)."""
    explicit = {p for w in snapshot.get("workflows") or [] for t in w.get("triggers", [])
                for p in t.get("tags", []) if not p.startswith("!")}
    patterns = explicit | {default_tag_pattern(snapshot) or DEFAULT_TAG_PATTERN}
    return sorted(patterns & UNIVERSAL_TAG_PATTERNS or patterns)


def _version_tag_probes(snapshot):
    probes = {probe_for_pattern(p) for p in version_tag_patterns(snapshot)}
    return sorted(p for p in probes if p)


def _branch_probes(trigger):
    if trigger["event"] != "push" or (("tags" in trigger or "tags_ignore" in trigger)
                                      and "branches" not in trigger and "branches_ignore" not in trigger):
        return []
    if "branches" in trigger:
        return [probe_for_pattern(p) for p in trigger["branches"] if not p.startswith("!")]
    return [PROBE_BRANCH]


_WILD = re.compile(r"[*?\[\]+]")
BRANCH_PROBES = (PROBE_BRANCH, "feature/x", "release/x")


def probes_for_pattern(pattern):
    """Several concrete names matching a workflow filter pattern; [None] when not derivable. The first one is
    the name probe_for_pattern gives; a literal pattern gives only itself."""
    first = probe_for_pattern(pattern)
    if first is None:
        return [None]
    names = [first]
    fills = [pattern.replace("**", fill).replace("*", fill) for fill in ("2.0.0", "x")]
    if "**" in pattern:
        fills.append(pattern.replace("**", "x/y"))
    for filled in fills:
        other = probe_for_pattern(filled)
        if other and other not in names:
            names.append(other)
    return names


def _covers_all(snapshot, kind, pattern, rule, role):
    """Proof that one active ruleset with `rule`, no exclusion and no bypass for `role` covers every name
    matching the workflow filter `pattern` (None: every name of that kind)."""
    folder = "heads" if kind == "branch" else "tags"
    wide = {"~ALL", f"refs/{folder}/**/*"}
    if pattern is not None and "**" not in pattern and not re.search(r"[?\[\]+!]", pattern):
        wide.add(f"refs/{folder}/{pattern}")
        if "/" not in pattern:
            wide.add(f"refs/{folder}/*")
    return any(r.get("enforcement") == "active" and r.get("target") == kind and rule in (r.get("rules") or [])
               and not r.get("exclude") and wide & set(r.get("include") or []) and _bypass_state(r, role) == "none"
               for r in snapshot.get("rulesets") or [])


def _names_state(snapshot, kind, pattern, names, role, check, rules=("creation",), prove=None):
    """The most open state among several names (open > unknown > blocked), with the evidence of the first
    name in that state. For a wildcard pattern, blocked also needs proof that a ruleset covers every name."""
    results = [check(name) for name in names]
    states = [state for state, _ in results]
    state = "open" if "open" in states else "unknown" if "unknown" in states else "blocked"
    evidence = results[states.index(state)][1]
    if prove is None:
        prove = bool(pattern and _WILD.search(pattern))
    if state == "blocked" and prove and not all(_covers_all(snapshot, kind, pattern, r, role) for r in rules):
        list_ep = f"GET /repos/{(snapshot.get('repo') or {}).get('full_name', '?')}/rulesets"
        what = pattern or f"a new {kind}"
        return "unknown", [vague(api_ev(list_ep, f"every {kind} name tested for {what} is blocked, but no ruleset "
                                                 "read is shown to cover every matching name; effect not "
                                                 "calculated"))] + evidence
    return state, evidence


def new_branch_state(snapshot, role, uncertain=frozenset()):
    """Can `role` create some new branch? blocked only when a ruleset covers every branch for creation."""
    return _names_state(snapshot, "branch", None, BRANCH_PROBES, role,
                        lambda name: ruleset_state(snapshot, "branch", f"refs/heads/{name}", {"creation"}, role,
                                                   uncertain=uncertain), prove=True)


def _tag_fire_state(snapshot, tag, role, moves):
    """Can `role` push this tag? With `moves` (a push event), moving an existing tag counts too: blocked only
    when creation is blocked and no tag exists, or an update rule with no bypass blocks the move as well."""
    state, evidence = tag_create_state(snapshot, tag, role)
    if state != "blocked" or not moves:
        return state, evidence
    tags = snapshot.get("tags")
    if tags is None:
        full_name = (snapshot.get("repo") or {}).get("full_name", "?")
        return "unknown", evidence + [gap(api_ev(f"GET /repos/{full_name}/tags",
                                                 "existing tags not read; moving an existing tag also fires a tag push"))]
    if not tags.get("any"):
        return state, evidence
    move, move_evidence = ruleset_state(snapshot, "tag", f"refs/tags/{tag}", {"update"}, role)
    if move == "blocked":
        return "blocked", evidence
    return move, move_evidence + [api_ev(tags["endpoint"], "tags exist; moving an existing tag fires a tag push, "
                                                           "and no update rule is shown to stop it")]


def _tag_probe_groups(trigger, version_probe):
    """(filter pattern or None, names to test) for the tags that fire this trigger."""
    if trigger["event"] == "push" and "tags" in trigger:
        return [(p, probes_for_pattern(p)) for p in trigger["tags"] if not p.startswith("!")]
    return [(None, [p]) for p in _tag_probes(trigger, version_probe)]


def _branch_probe_groups(trigger):
    if trigger["event"] == "push" and "branches" in trigger:
        return [(p, probes_for_pattern(p)) for p in trigger["branches"] if not p.startswith("!")]
    return [(None, [p]) for p in _branch_probes(trigger)]


def _version_tag_results(snapshot, role):
    """(example, state, evidence) per version tag pattern; blocked only when a ruleset covers the pattern."""
    by_probe = {}
    for pattern in version_tag_patterns(snapshot):
        probe = probe_for_pattern(pattern)
        if probe and probe not in by_probe:
            by_probe[probe] = _names_state(snapshot, "tag", pattern, probes_for_pattern(pattern), role,
                                           lambda name: tag_create_state(snapshot, name, role))
    return [(p, *by_probe[p]) for p in sorted(by_probe)]


def _plain_glob(pattern, any_char):
    """A regex for a pattern made only of literal characters and `*` (where `*` stays inside one path segment
    and a run of `**` is `any_char`), or None when it has anything else: a pattern not modeled."""
    if re.search(r"[?\[\]{}\\!+]", pattern or "") or not pattern:
        return None
    parts = re.split(r"(\*+)", pattern)
    return re.compile("".join((any_char if p.startswith("**") else "[^/]*") if p.startswith("*") else re.escape(p)
                              for p in parts))


def environment_allows_branch(environment, branch):
    """Do an environment's read branch rules let `branch` deploy? True, False, or None (a rule not modeled).
    Docs: name patterns use fnmatch, and "Wildcard characters will not match /", so `*` never crosses a
    slash here, even in a run (the narrower reading: a wrong "allows" would be a wrong YES)."""
    unmodeled = False
    for rule in environment.get("branch_patterns") or []:
        if rule.get("type") == "tag":
            continue
        regex = _plain_glob(rule.get("name"), "[^/]*")
        if rule.get("type") != "branch" or regex is None:
            unmodeled = True
        elif regex.fullmatch(branch):
            return True
    return None if unmodeled else False


def fires_on_default_push(trigger, branch):
    """Does this trigger fire on a push to the default branch? Only the plain cases are modeled (no filter, or
    a branch filter that names it with literals and `*`); anything else counts as "not shown", never as yes."""
    if trigger.get("event") != "push" or "branches_ignore" in trigger:
        return False
    if "branches" not in trigger:
        return "tags" not in trigger and "tags_ignore" not in trigger  # a tag filter alone: tag pushes only
    patterns = trigger["branches"] or []
    if any(p.startswith("!") for p in patterns):
        return False
    return any((regex := _plain_glob(p, ".*")) is not None and regex.fullmatch(branch) for p in patterns)


DEPLOY_WITHOUT_APPROVAL = "{role} can start this deploy without approval"


def branch_only_gate(snapshot, environment, role, trigger):
    """A job whose environment only limits branches/tags, reached by `role` through a push trigger.
    open only when every condition was read and holds: no required reviewer, no custom protection rule,
    branch rules that include the default branch, the trigger fires on a push to it, and `role` can push
    to it directly (rulesets and classic protection read, nothing stops it). Otherwise unknown, with the
    condition that failed named (a read: `_unread`; anything else: `_vague`)."""
    name, endpoint = environment["name"], environment["endpoint"]
    repo = snapshot["repo"]
    branch = repo["default_branch"]
    env_ep = f"GET /repos/{repo['full_name']}/environments/{quote(name, safe='')}"
    limited = f"'{name}' only limits branches/tags, with no required reviewer"
    policy = environment.get("branch_policy") or {}
    if role not in PUSH_ROLES or not fires_on_default_push(trigger, branch):
        return "unknown", [vague(api_ev(endpoint, f"{limited}; effect not guaranteed"))]
    if not policy.get("custom_branch_policies"):
        return "unknown", [vague(api_ev(endpoint, f"{limited} (protected branches only); effect not calculated"))]
    if environment.get("branch_patterns") is None:
        return "unknown", [gap(api_ev(f"{env_ep}/deployment-branch-policies",
                                      f"{limited}; its branch/tag rules were not read"))]
    allows = environment_allows_branch(environment, branch)
    if allows is None:
        return "unknown", [vague(api_ev(f"{env_ep}/deployment-branch-policies",
                                        f"{limited}; a branch rule could not be resolved; effect not calculated"))]
    if not allows:
        return "unknown", [vague(api_ev(endpoint, f"{limited}; effect not guaranteed"))]
    # The reason (what failed, or the conclusion) comes first: it is the line the report shows.
    evidence = [api_ev(endpoint, f"'{name}' has no required reviewer"),
                api_ev(f"{env_ep}/deployment-branch-policies", f"'{name}' branch rules allow {branch}")]
    custom = environment.get("custom_rules")
    if custom is None:
        return "unknown", [gap(api_ev(f"{env_ep}/deployment_protection_rules",
                                      f"{limited}, allowing {branch}; its custom deployment protection rules "
                                      "were not read"))] + evidence
    if custom:
        return "unknown", [vague(api_ev(f"{env_ep}/deployment_protection_rules",
                                        f"{limited}, allowing {branch}, but it has {len(custom)} custom deployment "
                                        "protection rule(s), decided by an app; effect not calculated"))] + evidence
    evidence.append(api_ev(f"{env_ep}/deployment_protection_rules", f"'{name}' has no custom deployment protection rule"))
    if snapshot.get("rulesets") is None:
        return "unknown", [gap(api_ev(f"GET /repos/{repo['full_name']}/rulesets",
                                      f"{limited}, allowing {branch}; rulesets not read, so a push to {branch} "
                                      "is not confirmed"))] + evidence
    push, push_evidence, _ = default_push_state(snapshot, role)
    if push == "unknown":
        failed = [e for e in push_evidence if e.get("_unread") or e.get("_vague")]
        return "unknown", failed + evidence + [e for e in push_evidence if e not in failed]
    if push != "yes":
        return "unknown", [vague(api_ev(endpoint, f"{limited}; {role} cannot push to {branch} directly; "
                                                  "effect not guaranteed"))] + evidence + push_evidence
    return "open", [api_ev(endpoint, f"'{name}' only limits branches/tags, allowing {branch}, with no required "
                                     f"reviewer; {role} can push to {branch} directly, and the push fires this job: "
                                     + DEPLOY_WITHOUT_APPROVAL.format(role=role))] + evidence + push_evidence


def job_gate(snapshot, workflow, job, role=None, trigger=None):
    """open|gated|unknown for the secrets of a job, based on its environment. With `role` and `trigger` (a
    branch push the role makes), an environment that only limits branches is measured against that push."""
    path = workflow["path"]
    name = job.get("environment")
    if job.get("environment_line") is None:
        return "open", [file_ev(path, job["line"], f"job '{job['id']}' has no environment")]
    evidence = [file_ev(path, job["environment_line"], f"job '{job['id']}' uses environment '{name}'")]
    if job.get("environment_dynamic"):
        evidence[0]["detail"] = f"job '{job['id']}' sets its environment by expression; it cannot be resolved"
        vague(evidence[0])
        return "unknown", evidence
    environments = snapshot.get("environments")
    if environments is None:
        evidence.append(gap(api_ev(f"GET /repos/{snapshot['repo']['full_name']}/environments", "environments not read")))
        return "unknown", evidence
    environment = next((e for e in environments if e["name"] == name), None)
    if environment is None:
        evidence.append(api_ev(f"GET /repos/{snapshot['repo']['full_name']}/environments",
                               f"environment '{name}' is not configured, so it has no rules"))
        return "open", evidence
    if (environment["reviewers"] or environment.get("branch_policy")) and on_free_private(snapshot):
        evidence += [api_ev(environment["endpoint"], f"'{name}' has rules, but this GitHub plan ignores environment "
                                                     "rules in a repository that is not public"),
                     doc_ev(DOC_MANAGE_ENVS, ENVIRONMENTS_PLAN)]
        return "open", evidence
    if environment["reviewers"] and reviewers_enforced(snapshot) is not True:
        evidence += [vague(api_ev(environment["endpoint"],
                                  f"'{name}' lists a required reviewer, but the repository is not public "
                                  f"(visibility={snapshot['repo'].get('visibility')}); whether this GitHub plan "
                                  "enforces it is not known")),
                     doc_ev(DOC_MANAGE_ENVS, REVIEWERS_PLAN)]
        return "unknown", evidence
    if environment["reviewers"]:
        evidence.append(api_ev(environment["endpoint"], f"'{name}' needs approval from a required reviewer"))
        return "gated", evidence
    if environment.get("branch_policy"):
        if role is None:
            evidence.append(vague(api_ev(environment["endpoint"],
                                         f"'{name}' only limits branches/tags, with no required reviewer; effect not guaranteed")))
            return "unknown", evidence
        gate, gate_evidence = branch_only_gate(snapshot, environment, role, trigger)
        return gate, evidence + gate_evidence
    evidence.append(api_ev(environment["endpoint"], f"'{name}' has no required reviewer and no branch/tag limit"))
    return "open", evidence


def _job_credentials(workflow, job):
    """Credentials a job can use: secrets, OIDC, inherited secrets, all secrets."""
    credentials = []
    for ref in workflow.get("secret_refs", []):
        if ref.get("job") in (None, job["id"]):
            credentials.append({"label": f"secret {ref['name']}", "name": ref["name"], "line": ref["line"]})
    for ref in workflow.get("all_secrets_refs", []):
        if ref.get("job") in (None, job["id"]):
            credentials.append({"label": "secret chosen by an expression (secrets[...])" if ref.get("dynamic")
                                else "all secrets (toJSON)", "name": None, "line": ref["line"]})
    if job.get("secrets_inherit_line"):
        credentials.append({"label": "inherited secrets (secrets: inherit)", "name": None,
                            "line": job["secrets_inherit_line"]})
    if job.get("oidc_line"):
        credentials.append({"label": "OIDC token (id-token: write)", "name": None, "line": job["oidc_line"]})
    if not credentials and job.get("token_write_line"):
        # Only when the job has no other credential, so jobs that already have one keep their exact output.
        credentials.append({"label": f"workflow token with write permission (permissions: {job.get('token_write')})",
                            "name": None, "line": job["token_write_line"]})
    return credentials


def _actions_off(snapshot):
    actions = snapshot.get("actions")
    return bool(actions) and actions.get("enabled") is False


ACTIONS_UNREAD_NOTE = "could not read whether Actions is enabled; assumed enabled (unknown never counts as safe)"
ACTIONS_ASSUMPTION = "actions_enabled"  # stable id in a capability's `assumptions`


def _actions_note(snapshot):
    return [ACTIONS_UNREAD_NOTE] if snapshot.get("actions") is None else []


def _actions_assumptions(snapshot):
    return [ACTIONS_ASSUMPTION] if snapshot.get("actions") is None else []


def _trigger_state(snapshot, workflow_path, trigger, role):
    """Can `role` fire this trigger? -> (kind, status, evidence), kinds: tag|release|dispatch|branch|event|create
    (create: the `create` event fired by a new branch; its tag results keep kind tag and the tag state)."""
    results = []
    default_branch = snapshot["repo"]["default_branch"]
    event = trigger["event"]
    if event not in NOT_ROLE_FIRED and event not in ("push", "create", "release", "workflow_dispatch"):
        # For example, a pull request from a branch in this repository runs with its secrets.
        results.append(("event", "yes", []))
    elif event == "release":
        results.append(("release", "yes", [doc_ev(DOC_ROLES, "Create and edit releases: write or higher")]))
    elif event == "workflow_dispatch":
        results.append(("dispatch", "yes", [doc_ev(DOC_ROLES, "Create, edit, run, re-run, and cancel workflows: write or higher")]))
    for pattern, probes in _tag_probe_groups(trigger, default_tag_probe(snapshot)):
        if None in probes:
            results.append(("tag", "unknown", [vague(file_ev(workflow_path, trigger["line"], "tag pattern could not be resolved to a concrete example"))]))
            continue
        moves = event == "push"  # moving an existing tag fires push, not create
        rules = ("creation", "update") if moves and (snapshot.get("tags") or {}).get("any") else ("creation",)
        state, evidence = _names_state(snapshot, "tag", pattern, probes, role,
                                       lambda name: _tag_fire_state(snapshot, name, role, moves), rules)
        results.append(("tag", {"open": "yes", "blocked": "no", "unknown": "unknown"}[state], evidence))
    if event == "create":  # a new branch fires `create` too
        state, evidence = new_branch_state(snapshot, role, frozenset({"update"}))
        results.append(("create", {"open": "yes", "blocked": "no", "unknown": "unknown"}[state], evidence))
    for pattern, probes in _branch_probe_groups(trigger):
        if None in probes:
            results.append(("branch", "unknown", [vague(file_ev(workflow_path, trigger["line"], "branch pattern could not be resolved to a concrete example"))]))
        elif probes == [default_branch]:
            status, evidence, _ = default_push_state(snapshot, role)
            results.append(("branch", status, evidence))
        else:
            if pattern is None:
                state, evidence = new_branch_state(snapshot, role, frozenset({"update"}))
            else:
                state, evidence = _names_state(
                    snapshot, "branch", pattern, probes, role,
                    lambda name: ruleset_state(snapshot, "branch", f"refs/heads/{name}", {"creation"}, role,
                                               uncertain=frozenset({"update"})))
            results.append(("branch", {"open": "yes", "blocked": "no", "unknown": "unknown"}[state], evidence))
    return results


def automation_paths(snapshot, role):
    """Every (workflow, job, trigger) a role can fire, with the credentials it reaches."""
    paths = []
    for workflow in snapshot.get("workflows") or []:
        for trigger in workflow.get("triggers", []):
            fired = _trigger_state(snapshot, workflow["path"], trigger, role)
            for kind, trigger_status, trigger_evidence in fired:
                for job in workflow.get("jobs", []):
                    credentials = _job_credentials(workflow, job)
                    # Only a branch push is measured against an environment's branch rules: a tag, a manual
                    # run or another event runs on a ref this model does not tie to the default branch.
                    gate, gate_evidence = job_gate(snapshot, workflow, job,
                                                   *((role, trigger) if kind == "branch" else ()))
                    if trigger_status == "no" or not credentials:
                        status = trigger_status
                    elif gate == "gated":
                        status = "gated"
                    elif gate == "unknown":
                        status = "unknown"
                    else:
                        status = trigger_status
                    evidence = [file_ev(workflow["path"], trigger["line"], f"trigger {trigger['event']}")]
                    if trigger.get("tags_line"):
                        evidence.append(file_ev(workflow["path"], trigger["tags_line"],
                                                f"tag filter {trigger.get('tags')}"))
                    evidence += [file_ev(workflow["path"], c["line"], c["label"]) for c in credentials]
                    if credentials:
                        evidence += gate_evidence
                    evidence += trigger_evidence
                    paths.append({"workflow": workflow["path"], "job": job["id"], "kind": kind,
                                  "event": trigger["event"], "status": status, "gate": gate,
                                  "credentials": [c["label"] for c in credentials], "evidence": evidence})
    return paths


def _simulated_branch_rule(snapshot, role):
    """Evidence of a simulated default branch pull request rule that binds `role`, or None.

    Used when the real rules could not be read: a new rule with no bypass only adds a restriction,
    so whatever the unread rules say, the role still has to go through it."""
    info = snapshot.get("default_branch") or {}
    for rule in info.get("simulated_rules") or []:
        params = rule.get("parameters") or {}
        if (rule.get("type") == "pull_request" and _bypass_state(rule, role) == "none"
                and (params.get("required_approving_review_count") or 0) >= 1
                and params.get("require_last_push_approval")):
            return api_ev("simulated", f"new default branch ruleset (simulated): pull request with "
                          f"{params['required_approving_review_count']} approval(s), revalidated on each push, "
                          f"no bypass for {role}; it applies on top of the rules that could not be read")
    return None


def _classic_push_list(snapshot):
    """The classic protection of the default branch, when it restricts who may push (a list of users, teams, apps)."""
    info = snapshot.get("default_branch") or {}
    details = info.get("protection")
    if info.get("protected") and details and details.get("classic") and details.get("restricts_pushers"):
        return info
    return None


def _push_list_evidence(info, role):
    return api_ev(info["endpoint"] + "/protection",
                  f"{info.get('name', '?')}: classic protection restricts who can push to a list of users, teams and apps; "
                  f"a person who is given the role {role} is not on that list")


# A person who is newly given a role is not on the list of a classic push restriction. Observed in the second
# predicted-vs-real test (docs/evidence/predicted-vs-real-2.md): write and maintain were both refused a direct push,
# write was also refused the merge of a pull request, and maintain could still merge. GitHub's roles table says maintain
# may push to protected branches; that line does not hold under a push restriction.
MERGE_UNDER_PUSH_LIST = {"write": "no", "maintain": "yes"}


def merge_state(snapshot, role):
    """Can the role merge a pull request into the default branch? Required reviews are handled by land_without_approval."""
    info = snapshot.get("default_branch") or {}
    evidence = [doc_ev(DOC_ROLES, "Merge a pull request: write or higher"),
                api_ev(info.get("rules_endpoint", snapshot["repo"]["endpoint"]),
                       "required reviews on the branch, if any, still apply")]
    restricted = _classic_push_list(snapshot)
    if not restricted:
        return "yes", evidence, []
    evidence.append(_push_list_evidence(restricted, role))
    if MERGE_UNDER_PUSH_LIST[role] == "no":
        return "no", evidence, ["observed: GitHub refuses the merge of a person who is not on the push list "
                                "('not authorized to push to this branch'), even with 0 approvals required"]
    return "yes", evidence, ["a push restriction is listed on this branch: whether it also stops a merge by maintain is not "
                             "in GitHub's docs; the test that observed it allowed the merge"]


def default_push_state(snapshot, role):
    info = snapshot.get("default_branch") or {}
    branch = info.get("name", "?")
    simulated = _simulated_branch_rule(snapshot, role)
    if simulated:
        return "no", [simulated], []
    evidence, notes = [], []
    protected = info.get("protected")
    if protected is None:
        return "unknown", [gap(api_ev(info.get("endpoint", "GET branch"), "could not read branch protection"))], notes
    status = "yes"
    if protected:
        details = info.get("protection")
        if role == "maintain":
            evidence.append(doc_ev(DOC_ROLES, "Push to protected branches: maintain or higher (does not apply to rulesets)"))
            evidence.append(api_ev(info["endpoint"], f"{branch}: protected=true"))
            if _classic_push_list(snapshot):     # the table's line does not hold when pushes are restricted to a list
                status = "no"
                evidence.append(_push_list_evidence(info, role))
        elif details is None:
            status = "unknown"
            evidence.append(gap(api_ev(info["endpoint"], f"{branch}: protected=true, details not read"),
                                info["endpoint"] + "/protection"))
        elif details.get("classic") is False and "classic_protection" in plan_limited_features(snapshot):
            evidence += _plan_absent_ev(info["endpoint"] + "/protection", f"{branch}: classic branch protection",
                                        DOC_PROTECTED, PROTECTED_PLAN)
        elif details.get("classic") is False and details.get("read_from") == "branch":
            evidence.append(api_ev(info["endpoint"], f"{branch}: protected=true, protection.enabled=false: no classic "
                                                     "protection (only rulesets protect it)"))
        elif details.get("classic") is False:
            evidence.append(api_ev(info["endpoint"] + "/protection",
                                   f"{branch}: no classic protection (only rulesets protect it)"))
        elif details["requires_status_checks"] and not (details["requires_pull_request"] or details["restricts_pushers"]):
            status = "unknown"
            evidence.append(vague(api_ev(info["endpoint"] + "/protection",
                                         f"{branch}: classic protection only requires status checks; {STATUS_CHECKS_ONLY}")))
        elif details["requires_pull_request"] or details["restricts_pushers"]:
            status = "no"
            evidence.append(api_ev(info["endpoint"] + "/protection", f"{branch}: classic protection restricts direct push"))
        else:
            evidence.append(api_ev(info["endpoint"] + "/protection", f"{branch}: classic protection does not restrict direct push"))
    else:
        evidence.append(api_ev(info["endpoint"], f"{branch}: protected=false"))
    rules = info.get("active_rules")
    if rules is None:
        status = "unknown" if status == "yes" else status
        evidence.append(gap(api_ev(info.get("rules_endpoint", "GET rules"), "active branch rules not read")))
    else:
        checks = [r for r in rules if r["type"] == "required_status_checks"]
        if checks:
            rs_by_id = {r["id"]: r for r in snapshot.get("rulesets") or []}
            checks_bypass = {_bypass_state(rs_by_id[r["ruleset_id"]], role) if r.get("ruleset_id") in rs_by_id
                             else "unknown" for r in checks}
            if checks_bypass == {"bypass"}:
                evidence.append(api_ev(info["rules_endpoint"],
                                       f"required status checks on {branch}: role {role} has bypass"))
            else:
                checks_evidence = api_ev(info["rules_endpoint"],
                                         f"required status checks on {branch}; {STATUS_CHECKS_ONLY}")
                if status == "yes":
                    status = "unknown"
                    vague(checks_evidence)
                evidence.append(checks_evidence)
        blocking = sorted({r["type"] for r in rules if r["type"] in DIRECT_PUSH_RULES})
        if blocking:
            by_id = {r["id"]: r for r in snapshot.get("rulesets") or []}
            bypass = {_bypass_state(by_id[r["ruleset_id"]], role) if r.get("ruleset_id") in by_id else "unknown"
                      for r in rules if r["type"] in DIRECT_PUSH_RULES}
            evidence.append(api_ev(info["rules_endpoint"], f"active rules on {branch}: {blocking}"))
            if bypass == {"bypass"}:
                notes.append("this role has bypass on these rules")
            elif "bypass" in bypass or "unknown" in bypass:
                status = "unknown"
                vague(evidence[-1])
            else:
                status = "no"
        elif "branch_rules" in plan_limited_features(snapshot):
            evidence += _plan_absent_ev(info["rules_endpoint"], f"branch rules on {branch}", DOC_RULESETS, RULESETS_PLAN)
        elif not checks:
            evidence.append(api_ev(info["rules_endpoint"], f"{len(rules)} active rule(s) on {branch}; none stops a direct push"))
    return status, evidence, notes


ACTIONS_APPROVAL_REASON = ("GitHub's changelog of 2022-05-03 says this setting exists to reduce \"the risk of a user "
                           "using Actions to merge an unreviewed change into a protected branch\"")
PUSH_ONTO_OTHERS_PR = ("old approvals are dismissed on a push, but the role can push onto someone else's pull request "
                       "and approve its own push")


def _actions_approval_doubt(snapshot):
    """Evidence for an UNKNOWN when GitHub Actions may approve pull requests (read as true, or the read failed).
    None when the setting was read as off, or when the snapshot has no such read (old behaviour)."""
    setting = snapshot.get("actions_pr_approval")
    if not isinstance(setting, dict) or setting.get("can_approve") is False:
        return None
    endpoint = setting.get("endpoint") or \
        f"GET /repos/{(snapshot.get('repo') or {}).get('full_name', '?')}/actions/permissions/workflow"
    if setting.get("can_approve") is None:
        return gap(api_ev(endpoint, "could not read whether GitHub Actions can approve pull requests; "
                                    "an approval by a workflow of the role is not ruled out"))
    return vague(api_ev(endpoint, "can_approve_pull_request_reviews=true: GitHub Actions can approve pull requests; "
                                  + ACTIONS_APPROVAL_REASON))


def land_without_approval_state(snapshot, role):
    """Can code reach the default branch with no approval from someone else?"""
    info = snapshot.get("default_branch") or {}
    simulated = _simulated_branch_rule(snapshot, role)
    if simulated:
        doubt = _actions_approval_doubt(snapshot)
        if doubt:
            return "unknown", [doubt, simulated], []
        return "no", [simulated], []
    push_status, evidence, _ = default_push_state(snapshot, role)
    if push_status == "yes":
        return "yes", evidence, ["a direct push already skips pull request and approval"]
    merge_status, merge_evidence, merge_notes = merge_state(snapshot, role)
    if merge_status == "no":    # neither a push nor a merge reaches the branch
        return "no", list(evidence) + merge_evidence[-1:], merge_notes
    rules = info.get("active_rules")
    if rules is None or info.get("protected") is None:
        return "unknown", evidence, []
    evidence, notes = list(evidence), []
    any_unknown = False
    by_id = {r["id"]: r for r in snapshot.get("rulesets") or []}
    for rule in rules:
        if rule["type"] != "pull_request":
            continue
        params = rule.get("parameters") or {}
        approvals = params.get("required_approving_review_count")
        bypass = _bypass_state(by_id[rule["ruleset_id"]], role) if rule.get("ruleset_id") in by_id else "unknown"
        source = by_id.get(rule.get("ruleset_id"), {}).get("name") or f"id {rule.get('ruleset_id')}"
        # With the count read as 0 there is no approval to skip: the bypass list does not change the answer.
        zero = approvals is not None and approvals < 1
        if zero and (params.get("require_code_owner_review") or params.get("required_reviewers")):
            any_unknown = True  # code owners or named reviewers may still have to approve: not modeled
            evidence.append(vague(api_ev(info["rules_endpoint"],
                                         f"pull request rule of ruleset '{source}' requires 0 approvals, but also "
                                         "code owner or required reviewer approval; effect not calculated")))
        elif approvals is None:
            any_unknown = True
            evidence.append(vague(api_ev(info["rules_endpoint"], f"pull request rule of ruleset '{source}': "
                                                                 "required approvals not readable")))
        elif bypass == "unknown" and not zero:
            any_unknown = True
            evidence.append(vague(api_ev(info["rules_endpoint"],
                                         f"pull request rule of ruleset '{source}' requires {approvals} approval(s), "
                                         "but its bypass list was not read")))
        elif bypass == "bypass":
            evidence.append(api_ev(info["rules_endpoint"], f"role {role} has bypass on the pull request rule"))
        elif approvals < 1:
            evidence.append(api_ev(info["rules_endpoint"],
                                   f"pull request rule of ruleset '{source}' has required_approving_review_count="
                                   f"{approvals}: a pull request merges with no approval"))
        elif params.get("require_last_push_approval"):
            evidence.append(api_ev(info["rules_endpoint"], f"rule requires {approvals} approval(s) and revalidates on each push"))
            doubt = _actions_approval_doubt(snapshot)
            if doubt:
                return "unknown", [doubt] + evidence, notes
            return "no", evidence, notes
        else:
            evidence.append(api_ev(info["rules_endpoint"], f"rule requires {approvals} approval(s)"))
            notes.append(PUSH_ONTO_OTHERS_PR if params.get("dismiss_stale_reviews_on_push")
                         else "an old approval stays valid after a new push")
    if info.get("protected"):
        details = info.get("protection")
        if details is None:
            any_unknown = True
            evidence.append(gap(api_ev(info["endpoint"], f"{info.get('name', '?')}: classic protection details not read"),
                                info["endpoint"] + "/protection"))
        elif details.get("required_approvals", 0) >= 1:
            if details.get("requires_last_push_approval"):
                evidence.append(api_ev(info["endpoint"] + "/protection", "classic protection requires approval and revalidates on each push"))
                doubt = _actions_approval_doubt(snapshot)
                if doubt:
                    return "unknown", [doubt] + evidence, notes
                return "no", evidence, notes
            notes.append(PUSH_ONTO_OTHERS_PR if details.get("dismisses_stale")
                         else "an old approval stays valid after a new push")
    if any_unknown:
        return "unknown", evidence, notes
    # A pull request rule read with 0 approvals is the reason for this YES: its line comes first.
    zero_rules = [e for e in evidence if "required_approving_review_count=" in e["detail"]]
    return "yes", zero_rules + [e for e in evidence if e not in zero_rules], notes


def release_create_state(snapshot, role):
    """Can the role publish a new release? A tag rule only stops new tags it covers."""
    repo = snapshot["repo"]
    evidence = [doc_ev(DOC_ROLES, "Create and edit releases: write or higher"),
                doc_ev(DOC_RELEASES, "To use an existing tag, click the tag.")]
    state, rule_evidence = ruleset_state(snapshot, "tag", f"refs/tags/{PROBE_TAG}", {"creation"}, role,
                                         uncertain=frozenset({"tag_name_pattern"}))
    # A new tag may need a successful deployment first; a release on a tag that already exists does not.
    deploy_locked = False
    if state == "open":
        with_lock, lock_evidence = tag_create_state(snapshot, PROBE_TAG, role)
        deploy_locked = with_lock != "open"
        if deploy_locked:
            rule_evidence = lock_evidence
    evidence += rule_evidence
    if state == "open" and not deploy_locked:
        return "yes", evidence, ["assets are uploaded separately; they need not match the repository code"]
    if state == "unknown":
        return "unknown", evidence, []
    tags = snapshot.get("tags")
    if tags is None:
        evidence.append(gap(api_ev(f"GET /repos/{repo['full_name']}/tags", "existing tags not read")))
        return "unknown", evidence, []
    evidence.append(api_ev(tags["endpoint"], "tags exist" if tags["any"] else "no tags exist"))
    if tags["any"]:
        if deploy_locked:
            return "yes", evidence, ["a new tag needs a successful deployment first, but a release can use a tag "
                                     "that already exists"]
        return "yes", evidence, ["tag creation is restricted, but a release can use a tag that already exists"]
    vague(evidence[-1])
    return "unknown", evidence, ["the docs do not confirm whether a release is also blocked when no tag is available"]


def replace_assets_state(snapshot, role):
    """Can the role swap assets or move the tag of a published release?"""
    repo = snapshot["repo"]
    setting, releases = snapshot.get("immutable_releases"), snapshot.get("releases")
    evidence = [doc_ev(DOC_ROLES, "Create and edit releases: write or higher"),
                doc_ev(DOC_IMMUTABLE, "Git tags cannot be moved; Release assets cannot be modified or deleted"),
                doc_ev(DOC_IMMUTABLE_ENABLE, "immutability will only apply to future releases")]
    setting_ep = f"GET /repos/{repo['full_name']}/immutable-releases"
    setting_evidence = (gap(api_ev(setting_ep, "could not read; counts as unknown")) if setting is None
                        else api_ev(setting["endpoint"], f"enabled={setting.get('enabled')}"))
    if releases is None:
        evidence += [setting_evidence, gap(api_ev(f"GET /repos/{repo['full_name']}/releases", "releases not read"))]
        return "unknown", evidence, []
    evidence += [api_ev(releases["endpoint"], f"{releases['count']} release(s), {releases['mutable']} not locked"),
                 setting_evidence]
    if releases["mutable"]:
        return "yes", evidence, ["published releases that are not locked stay editable even with the setting on"]
    if setting is None:
        return "unknown", evidence, []
    return ("no" if setting.get("enabled") else "yes"), evidence, []


def tag_move_state(snapshot, role):
    """Can the role move (update) an existing tag? -> (open|blocked|unknown, evidence). Measured on the tag read,
    or on the version tag examples when none was read. An update rule with no bypass blocks it; one whose bypass
    list was not read, or deletion/non_fast_forward alone (a move to a later commit is neither), leaves it open
    to doubt: unknown, with the rule in the evidence."""
    name = (snapshot.get("tags") or {}).get("name")
    results = [ruleset_state(snapshot, "tag", f"refs/tags/{probe}", {"update"}, role,
                             uncertain=frozenset({"deletion", "non_fast_forward"}))
               for probe in ([name] if name else _version_tag_probes(snapshot))]
    states = {state for state, _ in results}
    state = "open" if "open" in states else "unknown" if "unknown" in states else "blocked"
    return state, [e for s, evidence in results if s == state for e in evidence]


def _workflow_placement(snapshot, role):
    """Can the role place a new workflow on a new branch? open|blocked|unknown."""
    state, evidence = ruleset_state(snapshot, "branch", f"refs/heads/{PROBE_BRANCH}", {"creation"}, role)
    for ruleset in snapshot.get("rulesets") or []:
        if ruleset.get("enforcement") == "active" and ruleset.get("target") == "push" \
                and "file_path_restriction" in (ruleset.get("rules") or []):
            state = "unknown"
            evidence.append(vague(api_ev(ruleset["endpoint"], "a push rule may restrict file paths")))
    return state, evidence


_GLOB = re.compile(r"[*?\[\]{}]")
PR_REFS = ("pull/1/merge", "refs/pull/1/merge")  # a pull_request run's GITHUB_REF (docs: add refs/pull/*/merge)


def _covering_rule(snapshot, kind, pattern, rule, role):
    """Evidence that an active ruleset with `rule` and no bypass for `role` covers every ref name matching the
    environment pattern `pattern` (kind: branch|tag), or None. Proof only: a literal ref goes through
    ruleset_state; a wildcard needs a ruleset that includes all refs, that same pattern, or `**` (or `*` for a
    pattern with no `/`), with no exclusion. Anything else is "not shown", never "blocked"."""
    folder = "heads" if kind == "branch" else "tags"
    if not _GLOB.search(pattern):
        state, evidence = ruleset_state(snapshot, kind, f"refs/{folder}/{pattern}", {rule}, role)
        return evidence if state == "blocked" else None
    wide = {"~ALL", f"refs/{folder}/{pattern}", f"refs/{folder}/**/*"} | (set() if "/" in pattern else {f"refs/{folder}/*"})
    for ruleset in snapshot.get("rulesets") or []:
        if (ruleset.get("enforcement") == "active" and ruleset.get("target") == kind and rule in (ruleset.get("rules") or [])
                and not ruleset.get("exclude") and wide & set(ruleset.get("include") or [])
                and _bypass_state(ruleset, role) == "none"):
            return [api_ev(ruleset["endpoint"], f"active ruleset '{ruleset.get('name')}' applies ['{rule}'] to every "
                                                f"{kind} matching {pattern}, with no bypass for {role}")]
    return None


def environment_lock(snapshot, environment, role):
    """Evidence that `role` cannot get a job of its own to deploy to `environment`, or None when that is not
    shown. The environment's deployment rules are matched against the run's ref (docs: "matched against the
    GITHUB_REF of the workflow run"); this holds only when every rule was read and every ref it allows is one
    the role cannot create or move, by rules read: the default branch only through a direct push or code landed
    with no approval (both NO), any other branch or tag only when a ruleset with no bypass covers all its names
    for creation and for updates (a tag only for creation when no tag exists). A rule not modeled, a pull request
    ref it might allow, "protected branches only", rules not read, or a plan that ignores them: None."""
    policy = environment.get("branch_policy")
    patterns = environment.get("branch_patterns")
    if (not policy or not policy.get("custom_branch_policies") or patterns is None or on_free_private(snapshot)
            or snapshot.get("rulesets") is None):
        return None
    name, repo = environment["name"], snapshot["repo"]
    branch = repo["default_branch"]
    env_ep = f"GET /repos/{repo['full_name']}/environments/{quote(name, safe='')}/deployment-branch-policies"
    evidence = [api_ev(env_ep, f"'{name}' deploys only from " +
                       (", ".join(f"{p.get('type')} {p.get('name')}" for p in patterns) or "nothing listed"))]
    for rule in patterns:
        kind, pattern = rule.get("type"), rule.get("name")
        regex = _plain_glob(pattern, "[^/]*") if kind in ("branch", "tag") else None
        if regex is None:
            return None
        if kind == "branch" and any(regex.fullmatch(ref) for ref in PR_REFS):
            return None
        if kind == "branch" and regex.fullmatch(branch):
            push, push_evidence, _ = default_push_state(snapshot, role)
            land, land_evidence, _ = land_without_approval_state(snapshot, role)
            if push != "no" or land != "no":
                return None
            evidence += [api_ev((snapshot.get("default_branch") or {}).get("rules_endpoint", repo["endpoint"]),
                                f"{role} cannot push to {branch} or land code there with no approval")] + land_evidence[-1:]
            if pattern == branch:
                continue
        tags = snapshot.get("tags")
        if kind == "tag" and tags is None:
            return None
        create = _covering_rule(snapshot, kind, pattern, "creation", role)
        if create is None:
            return None
        evidence += create
        if kind == "tag" and not tags.get("any"):
            evidence.append(api_ev(tags["endpoint"], "no tag exists, so there is none to move"))
            continue
        update = _covering_rule(snapshot, kind, pattern, "update", role)
        if update is None:
            return None
        evidence += update
    return evidence


def secret_analysis(snapshot, role):
    """Which secrets a push-capable role can read through a workflow it writes itself."""
    full_name = snapshot["repo"]["full_name"]
    secrets_ep = f"GET /repos/{full_name}/actions/secrets"
    org_ep = f"GET /repos/{full_name}/actions/organization-secrets"
    repo_list, org_list = snapshot.get("repo_secrets"), snapshot.get("org_secrets")
    environments = snapshot.get("environments") or []
    entries = {}

    def add(name, status, evidence, note=""):
        entry = entries.setdefault(name, {"name": name, "status": "no", "evidence": [], "notes": []})
        entry["evidence"].extend(evidence)
        if note:
            entry["notes"].append(note)
        entry["status"] = _worst([entry["status"], status])

    for name in repo_list or []:
        add(name, "yes", [api_ev(secrets_ep, f"{name} exists at repository level")])
    for name in org_list or []:
        add(name, "yes", [api_ev(org_ep, f"{name} is an organization secret visible to the repository")])
    # An environment whose deployment rules allow only refs this role cannot create or move: a job of its own
    # never runs there, with or without approval (r1 test, 29/11/2026: the job failed on the environment rules).
    locks = {e["name"]: environment_lock(snapshot, e, role) for e in environments}
    for environment in environments:
        for name in environment.get("secrets") or []:
            # Reviewers listed where the plan may not enforce them (not public): unknown, never gated.
            unenforced = (bool(environment["reviewers"]) and not on_free_private(snapshot)
                          and reviewers_enforced(snapshot) is not True)
            gated = bool(environment["reviewers"]) and not unenforced
            has_policy = bool(environment.get("branch_policy"))
            status = "gated" if gated else ("unknown" if has_policy or unenforced else "yes")
            evidence = api_ev(environment["endpoint"], f"{name} exists in environment '{environment['name']}'")
            if locks[environment["name"]]:
                add(name, "no", [evidence] + locks[environment["name"]])
                continue
            add(name, status, [vague(evidence) if status == "unknown" else evidence]
                + ([doc_ev(DOC_MANAGE_ENVS, REVIEWERS_PLAN)] if unenforced else []))

    all_visible = None if repo_list is None or org_list is None else set(repo_list) | set(org_list)
    for workflow in snapshot.get("workflows") or []:
        for ref in workflow.get("secret_refs", []):
            jobs = [j for j in workflow.get("jobs", []) if ref.get("job") in (None, j["id"])] or [None]
            for job in jobs:
                gate, gate_evidence = job_gate(snapshot, workflow, job) if job else ("open", [])
                evidence = [file_ev(workflow["path"], ref["line"], f"uses {ref['name']}")] + gate_evidence
                lock = (locks.get(job.get("environment")) if job and job.get("environment_line") is not None
                        and not job.get("environment_dynamic") else None)
                if gate in ("gated", "unknown") and lock and all_visible is not None and ref["name"] not in all_visible:
                    # Only in that environment, which the role cannot reach; the lock is said once.
                    seen = entries.get(ref["name"], {}).get("evidence", [])
                    add(ref["name"], "no", evidence + [e for e in lock if e not in seen])
                elif gate == "gated":
                    # Same name may also exist at repository level, which stays readable.
                    status = "unknown" if all_visible is None else ("yes" if ref["name"] in all_visible else "gated")
                    add(ref["name"], status, evidence)
                elif gate == "unknown":
                    add(ref["name"], "unknown", evidence)
                else:
                    environment = next((e for e in environments if e["name"] == (job or {}).get("environment")), None)
                    in_env = environment is not None and environment.get("secrets") is not None \
                        and ref["name"] in environment["secrets"]
                    env_unknown = environment is not None and environment.get("secrets") is None
                    if all_visible is None or env_unknown:
                        add(ref["name"], "yes", evidence, "the secret list was not read; applies if the secret exists")
                    elif ref["name"] in all_visible or in_env:
                        add(ref["name"], "yes", evidence)
                    else:
                        add(ref["name"], "no", evidence, "referenced in the workflow, but absent from the lists read")
    return list(entries.values()), repo_list, org_list


ENV_SECRET_REST = "Authenticated users must have collaborator access to a repository to create, update, or read secrets."
ENV_SECRET_DOCS_DISAGREE = ("the \"Using secrets\" page says creating secrets for an environment in an organization "
                            "repository needs admin access, but GitHub accepted a new secret in a protected environment "
                            "from write and maintain in a test on 29/11/2026")


def _environment_names(names):
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def environment_secret_state(snapshot, role):
    """Can a push role replace a secret stored in an environment (without reading it)? -> (status, summary,
    evidence, notes, details). Docs: the REST endpoint needs collaborator access; the "Using secrets" page says
    admin. Measured on an organization repository (29/11/2026): write and maintain created one in an environment
    with a required reviewer and branch rules. A personal account repository was not tested and its docs disagree
    too: unknown. YES only for a secret read in an environment's list; a list not read is unknown."""
    repo = snapshot["repo"]
    envs_ep = f"GET /repos/{repo['full_name']}/environments"
    environments = snapshot.get("environments")
    generic = "replace a secret stored in an environment, without reading it"
    if environments is None:
        return "unknown", generic, [gap(api_ev(envs_ep, "environments not read"))], [], []
    stored = [(e, sorted(e["secrets"])) for e in environments if e.get("secrets")]
    unread = [e for e in environments if e.get("secrets") is None]
    details = [{"environment": e["name"], "secret": name} for e, names in stored for name in names]
    evidence = [api_ev(e["endpoint"], f"{', '.join(names)} stored in environment '{e['name']}'") for e, names in stored]
    docs = [doc_ev(DOC_REST_SECRETS, ENV_SECRET_REST), api_ev(_repo_ep(snapshot), "role calculated for this repository")]
    if stored and repo.get("owner_type") == "Organization":
        names = [e["name"] for e, _ in stored]
        one = len(details) == 1
        summary = (f"replace {'a secret' if one else 'secrets'} stored in the {_environment_names(names)} "
                   f"environment{'' if len(names) == 1 else 's'}, without reading {'it' if one else 'them'}")
        return "yes", summary, evidence + docs, [ENV_SECRET_DOCS_DISAGREE], details
    if stored:
        evidence.append(vague(api_ev(_repo_ep(snapshot), f"owner.type={repo.get('owner_type')}: for a personal account "
                                                         "repository the docs disagree (REST: collaborator access; "
                                                         "\"Using secrets\": the owner) and it was not tested")))
    evidence += [gap(api_ev(f"{envs_ep}/{e['name']}/secrets", f"secret names of environment '{e['name']}' not read"))
                 for e in unread]
    if evidence:
        return "unknown", generic, evidence + docs, [], details
    if environments and repo.get("owner_type") != "Organization":
        return "unknown", generic, [
            vague(api_ev(envs_ep, "no secret is stored there today, but an environment secret takes precedence over "
                                  "a repository or organization secret of the same name (docs: Using secrets): the "
                                  f"same shadowing risk as in an organization; owner.type={repo.get('owner_type')}: "
                                  "for a personal account repository the docs disagree (REST: collaborator access; "
                                  "\"Using secrets\": the owner) and it was not tested")),
            doc_ev(DOC_USE_SECRETS, "an environment secret takes precedence over a repository or organization "
                                    "secret of the same name")] + docs, [], []
    if environments and repo.get("owner_type") == "Organization":
        return "unknown", generic, [
            vague(api_ev(envs_ep, "no secret is stored there today, but an environment secret takes precedence over "
                                  "a repository or organization secret of the same name (docs: Using secrets), and "
                                  "whether this role can add one is not documented; it was observed for write and "
                                  "maintain in an organization on 29/11/2026")),
            doc_ev(DOC_USE_SECRETS, "an environment secret takes precedence over a repository or organization "
                                    "secret of the same name")] + docs, [], []
    what = "no environment holds a secret" if environments else "no environment is configured"
    return "no", generic, [api_ev(envs_ep, what)], [], []


def _open_event_state(snapshot):
    """Credentialed workflows that a role with no push can still set off. -> (status, evidence, notes)"""
    workflows = snapshot.get("workflows")
    if workflows is None:
        full_name = snapshot["repo"]["full_name"]
        return "unknown", [gap(api_ev(f"GET /repos/{full_name}/contents/.github/workflows", "workflows not read"))], []
    statuses, evidence, head = [], [], False
    for workflow in workflows:
        if workflow.get("unreadable") or workflow.get("parse_error"):
            statuses.append("unknown")
            evidence.append(_unparsed_ev(snapshot, workflow))
        for trigger in workflow.get("triggers", []):
            chained = trigger["event"] == "workflow_run"
            if trigger["event"] not in OPEN_EVENTS and not chained:
                continue
            for job in workflow.get("jobs", []):
                credentials = _job_credentials(workflow, job)
                if not credentials:
                    continue
                gate, gate_evidence = job_gate(snapshot, workflow, job)
                head = head or bool(job.get("checks_out_untrusted_head"))
                if chained:
                    # Never "no" and never "yes": the fork pull request approval setting is not read.
                    statuses.append("gated" if gate == "gated" else "unknown")
                    evidence.append(vague(file_ev(
                        workflow["path"], trigger["line"],
                        "workflow_run: the run happens on the default branch with secrets, and the chain starts "
                        "from a pull request; whether a fork pull request's run is allowed depends on the fork "
                        "pull request approval setting, which is not read")))
                else:
                    statuses.append({"open": "yes", "gated": "gated", "unknown": "unknown"}[gate])
                evidence += [file_ev(workflow["path"], trigger["line"], f"trigger {trigger['event']}")]
                evidence += [file_ev(workflow["path"], c["line"], c["label"]) for c in credentials] + gate_evidence
    notes = (["the run uses the code on the default branch, not code chosen by this role"]
             if "yes" in statuses and not head else [])
    return _worst(statuses), evidence, notes


def _unparsed_ev(snapshot, workflow):
    evidence = file_ev(workflow["path"], 1, "could not read this workflow; its triggers are unknown")
    if workflow.get("unreadable"):  # the file read failed (or its content did not decode)
        return gap(evidence, f"GET /repos/{snapshot['repo']['full_name']}/contents/{workflow['path']}")
    return vague(evidence)  # read, but its structure could not be parsed


def _cap(cap_id, role, status, summary, evidence, notes=None, details=None, repo_specific=True, assumptions=None):
    cap = {"id": cap_id, "role": role, "status": status, "summary": summary, "evidence": evidence,
           "notes": notes or [], "details": details or [], "repo_specific": repo_specific}
    if assumptions:  # only when the conclusion rests on something not read
        cap["assumptions"] = assumptions
    return cap


def _no_push_evidence(snapshot):
    return [doc_ev(DOC_ROLES, "Push to (write) the assigned repositories: write or higher"),
            api_ev(_repo_ep(snapshot), "role calculated for this repository")]


def _untrusted_head_secrets(snapshot, write_token=False):
    """Evidence of jobs that check out a pull request head under pull_request_target, workflow_run or
    issue_comment and have a credential (any kind): code chosen by the pull request author may run with it.
    With `write_token`, only jobs whose workflow token has a write permission. Empty when no workflow read does."""
    evidence = []
    for workflow in snapshot.get("workflows") or []:
        triggers = [t for t in workflow.get("triggers", [])
                    if t["event"] in ("pull_request_target", "workflow_run", "issue_comment")]
        if not triggers:
            continue
        for job in workflow.get("jobs", []):
            line = job.get("checks_out_untrusted_head")
            named = _job_credentials(workflow, job)
            if write_token:
                named = [{"label": f"workflow token with write permission (permissions: {job.get('token_write')})",
                          "name": None, "line": job["token_write_line"]}] if job.get("token_write_line") else []
            held = ("a write token" if write_token else
                    "the secret" if all(c["name"] for c in named) else "the credential")
            if not line or not named:
                continue
            trigger = triggers[0]
            evidence.append(vague(file_ev(
                workflow["path"], line,
                f"job '{job['id']}' checks out the pull request head under trigger {trigger['event']} and uses "
                f"{', '.join(sorted({c['name'] or c['label'] for c in named}))}: code chosen by the pull request "
                f"author may run with {held}; whether it does is not calculated")))
            evidence.append(file_ev(workflow["path"], trigger["line"], f"trigger {trigger['event']}"))
            evidence += [file_ev(workflow["path"], c["line"], c["label"]) for c in named]
    if evidence:
        evidence.append(doc_ev(DOC_SECURE, "may have repository write access and access to referenced secrets"))
    return evidence


def _capabilities_for_role(snapshot, role):
    repo = snapshot["repo"]
    pushes = role in PUSH_ROLES
    caps = []
    public_fork = repo.get("visibility") == "public" and repo.get("allow_forking") is not False
    # Docs: a personal account repository collaborator (only write exists there) can fork it and open a
    # pull request from the fork; a private one can be forked when the owner permits forking.
    collaborator_fork = (repo.get("owner_type") == "User" and repo.get("visibility") == "private"
                         and repo.get("allow_forking") is True and role == "write")
    fork_evidence = api_ev(repo["endpoint"], f"visibility={repo.get('visibility')}, allow_forking={repo.get('allow_forking')}"
                           + (f", owner.type={repo.get('owner_type')}" if collaborator_fork else ""))
    if collaborator_fork:
        fork_evidence = [fork_evidence,
                         doc_ev(DOC_PERSONAL, "Collaborators can also perform the following actions: Fork the repository; "
                                              "Create a pull request from a fork of the repository"),
                         doc_ev(DOC_FORKS, "If you have access to a private repository and the owner permits forking, "
                                           "you can fork the repository")]
    else:
        fork_evidence = [fork_evidence if public_fork else vague(fork_evidence)]
    caps.append(_cap("propose_via_fork", role, "yes" if public_fork or collaborator_fork else "unknown",
                     "propose changes by pull request from a fork", fork_evidence))
    caps.append(_cap("triage_issues_prs", role, "yes",
                     "organize issues and pull requests (labels, close, assign, milestones, request reviews)",
                     [doc_ev(DOC_ROLES, "Apply/dismiss labels; Close, reopen, and assign; Apply milestones; Request reviews: triage or higher")],
                     repo_specific=False))
    caps.append(_cap("review_prs", role, "yes", "review and comment on pull requests",
                     [doc_ev(DOC_REVIEWS, "approvals from people with write or admin permissions that count toward merge requirements")],
                     ["a review from a role below write does not count toward required approvals"] if not pushes else [],
                     repo_specific=False))
    if not pushes:
        note = "no push and no workflow runs; these items do not depend on this repository's configuration"
        run_status, run_evidence, run_notes = _open_event_state(snapshot)
        caps_after = _cap("run_credentialed_workflow", role, run_status, "run a workflow with a credential by an issue, "
                          "comment or label event", run_evidence or _no_push_evidence(snapshot), run_notes)
        for cap_id, summary in (("push_branches", "create branches and push"),
                                ("push_default_branch", "push directly to the default branch"),
                                ("merge_prs", "merge pull requests"),
                                ("land_without_approval", "land code on the default branch with no approval from someone else"),
                                ("create_tags", "create tags"),
                                ("create_github_release", "publish a new GitHub Release with assets"),
                                ("replace_release_assets", "replace assets or move the tag of a published release"),
                                ("trigger_tag_workflows", "fire workflows with a tag"),
                                ("run_release_automation", "fire release automation with a credential"),
                                ("read_repo_secrets", "read secrets through a workflow"),
                                ("overwrite_repo_secrets", "create or overwrite repository secrets"),
                                ("overwrite_environment_secrets",
                                 "replace a secret stored in an environment, without reading it")):
            if cap_id in ("push_branches", "push_default_branch", "create_tags", "create_github_release") \
                    and (token_evidence := _untrusted_head_secrets(snapshot, write_token=True)):
                caps.append(_cap(cap_id, role, "unknown", summary, token_evidence))
                continue
            if cap_id == "read_repo_secrets" and (head_evidence := _untrusted_head_secrets(snapshot)):
                caps.append(_cap(cap_id, role, "unknown", summary, head_evidence))
                continue
            caps.append(_cap(cap_id, role, "no", summary, _no_push_evidence(snapshot), [note]))
        caps.append(caps_after)
    else:
        state, evidence = new_branch_state(snapshot, role)
        caps.append(_cap("push_branches", role, {"open": "yes", "blocked": "no", "unknown": "unknown"}[state],
                         "create branches and push (including new workflow files)",
                         evidence + [doc_ev(DOC_ROLES, "Push to the assigned repositories: write or higher")]))
        status, evidence, notes = default_push_state(snapshot, role)
        caps.append(_cap("push_default_branch", role, status,
                         f"push directly to the default branch ({repo['default_branch']})", evidence, notes))
        status, evidence, notes = merge_state(snapshot, role)
        caps.append(_cap("merge_prs", role, status, "merge pull requests", evidence, notes))
        status, evidence, notes = land_without_approval_state(snapshot, role)
        caps.append(_cap("land_without_approval", role, status,
                         "land code on the default branch with no approval from someone else", evidence, notes))

        patterns = _version_tag_probes(snapshot)
        results = _version_tag_results(snapshot, role)
        status = _worst([{"open": "yes", "blocked": "no", "unknown": "unknown"}[r[1]] for r in results]
                        + (["unknown"] if version_tags_unclear(snapshot) else []))
        caps.append(_cap("create_tags", role, status, f"create version tags (examples tested: {', '.join(patterns)})",
                         [e for r in results for e in r[2]] + tag_pattern_evidence(snapshot)))
        status, evidence, notes = release_create_state(snapshot, role)
        caps.append(_cap("create_github_release", role, status, "publish a new GitHub Release with assets", evidence, notes))
        status, evidence, notes = replace_assets_state(snapshot, role)
        summary = "replace assets or move the tag of a published release"
        move, move_evidence = tag_move_state(snapshot, role)
        if move != "open":  # the status stays the one for assets; moving the tag is only claimed when open
            summary = "replace assets of a published release (" + (
                "a tag ruleset blocks moving its tag" if move == "blocked" else "moving its tag not confirmed") + ")"
            # Without the internal marks: they would change why the assets status is unknown.
            evidence = evidence + [{k: v for k, v in e.items() if not k.startswith("_")} for e in move_evidence]
        caps.append(_cap("replace_release_assets", role, status, summary, evidence, notes))

        workflows = snapshot.get("workflows")
        unread_wf = workflows is None
        all_paths = automation_paths(snapshot, role)
        actions_off = _actions_off(snapshot)
        actions_evidence = [api_ev(snapshot["actions"]["endpoint"], "Actions is disabled")] if actions_off else []
        extra_notes = _actions_note(snapshot)
        assumed = _actions_assumptions(snapshot)

        unparsed = [_unparsed_ev(snapshot, w) for w in workflows or [] if w.get("unreadable") or w.get("parse_error")]

        def summarize(paths, cap_id, summary, none_detail):
            if actions_off:
                return _cap(cap_id, role, "no", summary, actions_evidence)
            if unread_wf:
                return _cap(cap_id, role, "unknown", summary,
                            [gap(api_ev(f"GET /repos/{repo['full_name']}/contents/.github/workflows", "workflows not read"))])
            live = [p for p in paths if p["status"] != "no"]
            if not paths:
                return _cap(cap_id, role, "unknown" if unparsed else "no", summary, unparsed or
                            [api_ev(f"GET /repos/{repo['full_name']}/contents/.github/workflows", none_detail)])
            status = _worst([p["status"] for p in paths] + (["unknown"] if unparsed else []))
            chosen = live or paths
            return _cap(cap_id, role, status, summary,
                        [e for p in chosen for e in p["evidence"]] + unparsed, extra_notes,
                        list({(p["workflow"], p["job"], p["event"], p["status"]):
                              {"workflow": p["workflow"], "job": p["job"], "event": p["event"],
                               "status": p["status"], "credentials": p["credentials"]} for p in chosen}.values()),
                        # Assuming Actions on only overstates risk: a NO does not rest on it (off would also be NO).
                        assumptions=assumed if status != "no" else None)

        caps.append(summarize([p for p in all_paths if p["kind"] == "tag"], "trigger_tag_workflows",
                              "fire workflows by creating a tag", "no workflow read fires on a tag"))
        caps.append(summarize([p for p in all_paths if p["kind"] in ("tag", "release", "create") and p["credentials"]],
                              "run_release_automation", "fire release automation with a credential (tag or release)",
                              "no workflow read combines a tag/release trigger with a credential"))
        caps.append(summarize([p for p in all_paths if p["kind"] in ("dispatch", "branch", "event", "create") and p["credentials"]],
                              "run_credentialed_workflow",
                              "run a workflow with a credential (manual run, branch push or other repository event)",
                              "no workflow read combines these triggers with a credential"))

        entries, repo_list, org_list = secret_analysis(snapshot, role)
        placement, placement_evidence = _workflow_placement(snapshot, role)
        evidence = [e for entry in entries for e in entry["evidence"]]
        notes = [n for entry in entries for n in entry["notes"]]
        statuses = [entry["status"] for entry in entries]
        secrets_ep = f"GET /repos/{repo['full_name']}/actions/secrets"
        if repo_list is None:
            statuses.append("unknown")
            evidence.append(gap(api_ev(secrets_ep, "repository secret list not read; there may be secrets no workflow cites")))
        if org_list is None:
            statuses.append("unknown")
            evidence.append(gap(api_ev(f"GET /repos/{repo['full_name']}/actions/organization-secrets", "organization secrets not read")))
        envs_ep = f"GET /repos/{repo['full_name']}/environments"
        if snapshot.get("environments") is None:
            statuses.append("unknown")
            evidence.append(gap(api_ev(envs_ep, "environment secrets not fully read")))
        elif any(e.get("secrets") is None for e in snapshot["environments"]):
            statuses.append("unknown")
            evidence.append(gap(api_ev(envs_ep, "environment secrets not fully read"),
                                *[f"{envs_ep}/{e['name']}/secrets" for e in snapshot["environments"] if e.get("secrets") is None]))
        if unread_wf:
            statuses.append("unknown")
            evidence.append(gap(api_ev(f"GET /repos/{repo['full_name']}/contents/.github/workflows", "workflows not read")))
        status = _worst(statuses)
        if not evidence:
            evidence.append(api_ev(secrets_ep, "lists read and empty; no workflow cites a secret"))
        if status == "yes" and placement != "open":
            status = "unknown"
            evidence += placement_evidence
        if actions_off:
            status, evidence = "no", actions_evidence
        evidence.append(doc_ev(DOC_SECURE, "Any user with write access to your repository has read access to all secrets configured in your repository."))
        caps.append(_cap("read_repo_secrets", role, status, "read secrets with its own workflow on a new branch", evidence,
                         sorted(set(notes)) + extra_notes,
                         [{"secret": e["name"], "status": e["status"]} for e in entries],
                         # A workflow of its own needs Actions on: with it off this is NO (above), so only a
                         # status other than NO rests on the assumption.
                         assumptions=None if status == "no" else assumed))
        referenced = sorted({r["name"] for w in snapshot.get("workflows") or [] for r in w.get("secret_refs", [])})
        caps.append(_cap("overwrite_repo_secrets", role, "yes", "create or overwrite repository-level secrets (via REST API)",
                         [doc_ev(DOC_REST_SECRETS, "Authenticated users must have collaborator access to a repository "
                                                   "to create, update, or read secrets."),
                          doc_ev(DOC_USE_SECRETS, "To create secrets or variables on GitHub for an organization repository, "
                                                  "you must have write access. For a personal account repository, "
                                                  "you must be a repository collaborator."),
                          api_ev(repo["endpoint"], "role calculated for this repository")],
                         [f"workflows use: {', '.join(referenced)}"] if referenced else []))
        status, summary, evidence, notes, details = environment_secret_state(snapshot, role)
        caps.append(_cap("overwrite_environment_secrets", role, status, summary, evidence, notes, details))

    for cap_id, summary, doc in (("change_rulesets", "change rulesets or branch protection",
                                  doc_ev(DOC_ROLES, "Manage branch protection rules and repository rulesets: admin only")),
                                 ("configure_environments", "configure environments and required reviewers",
                                  doc_ev(DOC_MANAGE_ENVS, "To configure an environment in an organization repository, you must have admin access"))):
        caps.append(_cap(cap_id, role, "no", summary, [doc], repo_specific=False))
    return caps


def _alerts(snapshot):
    alerts = []
    for workflow in snapshot.get("workflows") or []:
        for trigger in workflow.get("triggers", []):
            if trigger["event"] in ("pull_request_target", "workflow_run"):
                alerts.append({"message": f"{workflow['path']} uses {trigger['event']}, which can run with write access and secrets",
                               "evidence": [file_ev(workflow["path"], trigger["line"], trigger["event"]),
                                            doc_ev(DOC_SECURE, "may have repository write access and access to referenced secrets")]})
        open_events = sorted({t["event"] for t in workflow.get("triggers", [])
                              if t["event"] in OPEN_EVENTS and t["event"] != "pull_request_target"})
        if open_events and any(_job_credentials(workflow, j) for j in workflow.get("jobs", [])):
            trigger = next(t for t in workflow["triggers"] if t["event"] in open_events)
            alerts.append({"message": f"{workflow['path']} has a credential and fires on {', '.join(open_events)}, "
                                      "which any account or triage can cause",
                           "evidence": [file_ev(workflow["path"], trigger["line"], trigger["event"])]})
        if workflow.get("state") and workflow["state"] != "active":
            alerts.append({"message": f"{workflow['path']} has state {workflow['state']}; a role that can edit workflows can turn it back on",
                           "evidence": [file_ev(workflow["path"], 1, f"state={workflow['state']}")]})
    return alerts


def analyze(snapshot):
    """Return per-role capabilities, alerts, and role availability for a snapshot."""
    if not snapshot.get("repo"):
        return {"repo": None, "readable": False, "capabilities": {}, "alerts": [],
                "unread": snapshot.get("unread", [])}
    repo = snapshot["repo"]
    if not repo.get("default_branch"):
        return {"repo": repo.get("full_name"), "readable": False, "capabilities": {}, "alerts": [],
                "unread": snapshot.get("unread", [])}
    org = repo.get("owner_type") == "Organization"
    known_owner = repo.get("owner_type") in ("Organization", "User")
    availability = {
        role: {
            "grantable": True if org else ("unknown" if not known_owner else role == "write"),
            "note": "" if org else ("a personal repository collaborator is in practice this role" if role == "write"
                                    else "a personal account repository only has owner and collaborator; this role does not exist here"),
            "evidence": [api_ev(repo["endpoint"], f"owner.type={repo.get('owner_type')}")] +
                        ([] if org else [doc_ev(DOC_PERSONAL, "the repository owner and collaborators")]),
        } for role in ROLES
    }
    return {
        "repo": repo["full_name"],
        "readable": True,
        "owner_type": repo.get("owner_type"),
        "role_availability": availability,
        "capabilities": {role: _capabilities_for_role(snapshot, role) for role in ROLES},
        "alerts": _alerts(snapshot),
        "unread": snapshot.get("unread", []),
    }
