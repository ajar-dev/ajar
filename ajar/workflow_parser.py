"""Parse a GitHub Actions workflow, keeping line numbers for every finding.

Uses yaml.compose (nodes, not objects): it keeps line numbers, does not turn the
`on` key into a boolean, and never builds arbitrary objects.
"""
from __future__ import annotations

import re

import yaml

SECRET_DOT = re.compile(r"\bsecrets\.([A-Za-z_][A-Za-z0-9_-]*)")
SECRET_INDEX = re.compile(r"\bsecrets\[\s*['\"]([^'\"]+)['\"]\s*\]")
ALL_SECRETS = re.compile(r"(?i)\btojson\(\s*secrets\s*\)")
AUTO_SECRET = "GITHUB_TOKEN"
# `secrets[` followed by anything but one quoted literal: the name is chosen when the run happens.
DYNAMIC_SECRET = re.compile(r"\bsecrets\[(?!\s*['\"][^'\"]*['\"]\s*\])")
UNTRUSTED_HEAD = ("github.event.pull_request.head", "github.head_ref", "refs/pull/",
                  "github.event.workflow_run.head", "workflow_run.pull_requests")
FORK_REPOSITORY = "github.event.pull_request.head"  # in `with.repository`: a fork checkout, even with no ref
FILTER_KEYS = {
    "tags": "tags",
    "tags-ignore": "tags_ignore",
    "branches": "branches",
    "branches-ignore": "branches_ignore",
    "types": "types",
}


def _get(node, key):
    """Return (key_node, value_node) for a mapping key, or (None, None)."""
    if isinstance(node, yaml.MappingNode):
        for key_node, value_node in node.value:
            if isinstance(key_node, yaml.ScalarNode) and key_node.value == key:
                return key_node, value_node
    return None, None


def _strings(node) -> list[str]:
    if isinstance(node, yaml.ScalarNode):
        return [node.value] if node.value else []
    if isinstance(node, yaml.SequenceNode):
        return [item.value for item in node.value if isinstance(item, yaml.ScalarNode)]
    return []


def _line(node) -> int:
    return node.start_mark.line + 1


def _triggers(on_key, on_node) -> list[dict]:
    if isinstance(on_node, yaml.ScalarNode):
        return [{"event": on_node.value, "line": _line(on_node)}]
    if isinstance(on_node, yaml.SequenceNode):
        return [{"event": item.value, "line": _line(item)} for item in on_node.value
                if isinstance(item, yaml.ScalarNode)]
    triggers = []
    if isinstance(on_node, yaml.MappingNode):
        for key_node, value_node in on_node.value:
            trigger = {"event": key_node.value, "line": _line(key_node)}
            for yaml_key, field in FILTER_KEYS.items():
                _, filter_node = _get(value_node, yaml_key)
                if filter_node is not None:
                    trigger[field] = _strings(filter_node)
                    trigger[field + "_line"] = _line(filter_node)
            triggers.append(trigger)
    return triggers


def _oidc_line(node) -> int | None:
    """Line granting an OIDC token (`id-token: write` or `write-all`), if any."""
    if isinstance(node, yaml.ScalarNode):
        return _line(node) if node.value == "write-all" else None
    key_node, value_node = _get(node, "id-token")
    if isinstance(value_node, yaml.ScalarNode) and value_node.value == "write":
        return _line(key_node)
    return None


def _token_write(node):
    """(line, text) of a `permissions` value that gives the workflow token a write scope, or None.
    `id-token` is left out (that is OIDC). No permissions block: nothing (the repository default is not read)."""
    if isinstance(node, yaml.ScalarNode):
        return (_line(node), "write-all") if node.value == "write-all" else None
    if isinstance(node, yaml.MappingNode):
        for key_node, value_node in node.value:
            if (isinstance(key_node, yaml.ScalarNode) and key_node.value != "id-token"
                    and isinstance(value_node, yaml.ScalarNode) and value_node.value == "write"):
                return _line(key_node), f"{key_node.value}: write"
    return None


def _untrusted_checkout_line(job_node) -> int | None:
    """Line of an actions/checkout step whose `with.ref` names the pull request head, if any."""
    _, steps_node = _get(job_node, "steps")
    if not isinstance(steps_node, yaml.SequenceNode):
        return None
    for step in steps_node.value:
        _, uses_node = _get(step, "uses")
        _, with_node = _get(step, "with")
        _, ref_node = _get(with_node, "ref")
        _, repo_node = _get(with_node, "repository")
        head_ref = isinstance(ref_node, yaml.ScalarNode) and any(mark in ref_node.value for mark in UNTRUSTED_HEAD)
        head_repo = isinstance(repo_node, yaml.ScalarNode) and FORK_REPOSITORY in repo_node.value
        if (isinstance(uses_node, yaml.ScalarNode) and uses_node.value.startswith("actions/checkout")
                and (head_ref or head_repo)):
            return _line(uses_node)
    return None


def _job(job_key, job_node, workflow_oidc_line, workflow_token=None) -> dict:
    job = {
        "id": job_key.value,
        "line": _line(job_key),
        "end_line": job_node.end_mark.line + 1,
        "environment": None,
        "environment_line": None,
        "environment_dynamic": False,
        "secrets_inherit_line": None,
        "oidc_line": workflow_oidc_line,
        "uses": None,
    }
    env_key, env_node = _get(job_node, "environment")
    if env_node is not None:
        if isinstance(env_node, yaml.MappingNode):
            _, name_node = _get(env_node, "name")
            name = name_node.value if isinstance(name_node, yaml.ScalarNode) else None
        else:
            name = env_node.value if isinstance(env_node, yaml.ScalarNode) else None
        job["environment_line"] = _line(env_key)
        job["environment"] = name
        job["environment_dynamic"] = name is None or "${{" in name
    perm_key, perm_node = _get(job_node, "permissions")
    if perm_key is not None:  # job-level permissions replace the workflow-level ones
        job["oidc_line"] = _oidc_line(perm_node)
        workflow_token = _token_write(perm_node)
    if workflow_token:  # only when granted, so jobs without it keep their exact shape
        job["token_write_line"], job["token_write"] = workflow_token
    head_line = _untrusted_checkout_line(job_node)
    if head_line:
        job["checks_out_untrusted_head"] = head_line
    _, uses_node = _get(job_node, "uses")
    if isinstance(uses_node, yaml.ScalarNode):
        job["uses"] = uses_node.value
    secrets_key, secrets_node = _get(job_node, "secrets")
    if isinstance(secrets_node, yaml.ScalarNode) and secrets_node.value == "inherit":
        job["secrets_inherit_line"] = _line(secrets_key)
    return job


def _secret_refs(text: str) -> tuple[list[dict], list[int], list[int]]:
    """Text scan: (custom secret refs, GITHUB_TOKEN lines, toJSON(secrets) lines)."""
    refs, auto_lines, all_lines = [], [], []
    for number, line in enumerate(text.splitlines(), start=1):
        if line.lstrip().startswith("#"):
            continue
        if ALL_SECRETS.search(line):
            all_lines.append(number)
        for name in SECRET_DOT.findall(line) + SECRET_INDEX.findall(line):
            if name == AUTO_SECRET:
                auto_lines.append(number)
            else:
                refs.append({"name": name, "line": number})
    return refs, auto_lines, all_lines


def _dynamic_secret_lines(text: str) -> list[int]:
    """Lines with `secrets[<expression>]`: a secret whose name is not a literal."""
    return [number for number, line in enumerate(text.splitlines(), start=1)
            if not line.lstrip().startswith("#") and DYNAMIC_SECRET.search(line)]


def parse_workflow(path: str, text: str, state: str | None = None) -> dict:
    refs, auto_lines, all_lines = _secret_refs(text)
    workflow = {
        "path": path,
        "state": state,
        "name": None,
        "parse_error": None,
        "triggers": [],
        "jobs": [],
        "secret_refs": refs,
        "github_token_lines": auto_lines,
        "all_secrets_lines": all_lines,
    }
    try:
        root = yaml.compose(text, Loader=yaml.SafeLoader)
    except (yaml.YAMLError, RecursionError, ValueError) as exc:
        workflow["parse_error"] = (str(exc).splitlines() or ["invalid YAML"])[0][:160]
        return workflow
    if not isinstance(root, yaml.MappingNode):
        workflow["parse_error"] = "the file is not a YAML mapping"
        return workflow
    _, name_node = _get(root, "name")
    if isinstance(name_node, yaml.ScalarNode):
        workflow["name"] = name_node.value
    on_key, on_node = _get(root, "on")
    if on_node is None:
        workflow["parse_error"] = "no 'on' key"
    else:
        workflow["triggers"] = _triggers(on_key, on_node)
    _, perm_node = _get(root, "permissions")
    workflow_oidc = _oidc_line(perm_node) if perm_node is not None else None
    _, jobs_node = _get(root, "jobs")
    if isinstance(jobs_node, yaml.MappingNode):
        workflow["jobs"] = [_job(k, v, workflow_oidc, _token_write(perm_node)) for k, v in jobs_node.value]
    for ref in refs:
        ref["job"] = next((j["id"] for j in workflow["jobs"]
                           if j["line"] <= ref["line"] <= j["end_line"]), None)
    workflow["all_secrets_refs"] = [
        {"line": line, "job": next((j["id"] for j in workflow["jobs"]
                                    if j["line"] <= line <= j["end_line"]), None)}
        for line in all_lines
    ]
    workflow["all_secrets_refs"] += [
        {"line": line, "dynamic": True,
         "job": next((j["id"] for j in workflow["jobs"] if j["line"] <= line <= j["end_line"]), None)}
        for line in _dynamic_secret_lines(text)
    ]
    return workflow
