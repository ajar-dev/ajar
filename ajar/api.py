"""Thin read-only wrapper around `gh api`. This code never touches the token."""
from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from typing import Any

GH_INSTALL_URL = "https://cli.github.com"
PAGINATED_TIMEOUT = 180

# Failure kinds that stop a read: continuing would only produce a report made of gaps.
KIND_MISSING = "gh_missing"
KIND_AUTH = "gh_not_logged_in"
KIND_OUTDATED = "gh_outdated"
KIND_RATE = "rate_limited"
KIND_NETWORK = "network"
KIND_GH_ERROR = "gh_error"
FATAL_KINDS = {KIND_MISSING, KIND_AUTH, KIND_OUTDATED, KIND_RATE, KIND_NETWORK, KIND_GH_ERROR}

_TOKEN_LIKE = re.compile(r"\b(gh[a-z]_[A-Za-z0-9]{6,}|github_pat_[A-Za-z0-9_]{6,})")
_RATE_TEXT = re.compile(r"rate limit|abuse detection", re.I)
_NETWORK_TEXT = re.compile(
    r"dial tcp|no such host|proxyconnect|connection (refused|reset)|network is unreachable|"
    r"i/o timeout|tls handshake|timeout exceeded|server misbehaving|temporary failure|unexpected eof",
    re.I)
_AUTH_TEXT = re.compile(r"gh auth login|bad credentials|authentication", re.I)
# GitHub's 403 for a feature the account's plan lacks on a repository that is not public. Read on
# 14/11/2026 (rulesets, rules/branches and branches/.../protection of a private repository):
# "Upgrade to GitHub Pro or make this repository public to enable this feature."
_PLAN_TEXT = re.compile(r"upgrade to github (pro|team|enterprise)|make this repository public to enable this feature", re.I)


def plan_limited(result: "ApiResult") -> bool:
    """A 403 that says the plan lacks the feature here, not that this account lacks permission."""
    return result.status == 403 and bool(_PLAN_TEXT.search(result.error or ""))


@dataclass
class ApiResult:
    endpoint: str
    ok: bool
    data: Any = None
    status: int | None = None
    error: str | None = None
    kind: str | None = None


class ReadStopped(Exception):
    """A failure that makes the whole read pointless (no login, rate limit, no network)."""

    def __init__(self, result: ApiResult):
        super().__init__(result.error or result.kind)
        self.result = result


def _merge_pages(pages: list) -> Any:
    """`--paginate --slurp` returns a list of pages; flatten them."""
    if not pages:
        return []
    if all(isinstance(p, list) for p in pages):
        return [item for page in pages for item in page]
    if isinstance(pages[0], dict):
        merged: dict = {}
        for page in pages:
            for key, value in page.items():
                if isinstance(value, list) and isinstance(merged.get(key), list):
                    merged[key].extend(value)
                else:
                    merged[key] = value
        return merged
    return pages


def _clean(text: str) -> str:
    """Error text may end up in the output: keep it short and token-free."""
    return _TOKEN_LIKE.sub("[redacted]", text)[:200]


def classify_failure(returncode: int, stderr: str) -> tuple[int | None, str | None, str]:
    """(http status, failure kind, short message) from a failed `gh api` call."""
    text = stderr.strip()
    lines = text.splitlines()
    match = re.search(r"HTTP (\d{3})", text)
    status = int(match.group(1)) if match else None
    message = _clean(lines[-1] if lines and status is None else
                     next((line for line in lines if "HTTP" in line), lines[-1] if lines else "unknown error"))
    if status == 429 or (status == 403 and _RATE_TEXT.search(text)):
        return status, KIND_RATE, "GitHub API rate limit reached"
    if status == 401 or returncode == 4 or (status is None and _AUTH_TEXT.search(text)):
        return status, KIND_AUTH, "gh is not logged in"
    if status is not None:
        return status, None, message
    if "unknown flag" in text or "unknown command" in text:
        return None, KIND_OUTDATED, "this version of gh lacks a required flag"
    if _NETWORK_TEXT.search(text):
        return None, KIND_NETWORK, "could not reach the GitHub API"
    return None, KIND_GH_ERROR, message


def gh_get(path: str, paginate: bool = False, timeout: int | None = None) -> ApiResult:
    """GET a GitHub API path. Failures come back as data, never as exceptions."""
    endpoint = "GET /" + path.split("?")[0]
    cmd = ["gh", "api", "-X", "GET", path]
    if paginate:
        cmd += ["--paginate", "--slurp"]
    timeout = timeout or (PAGINATED_TIMEOUT if paginate else 60)
    try:
        proc = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=timeout,
                              stdin=subprocess.DEVNULL, env={**os.environ, "GH_PROMPT_DISABLED": "1"})
    except subprocess.TimeoutExpired:
        return ApiResult(endpoint, False, error=f"timed out after {timeout}s")
    except OSError as exc:
        return ApiResult(endpoint, False, error=f"could not run gh: {exc.strerror}", kind=KIND_MISSING)
    if proc.returncode != 0:
        status, kind, message = classify_failure(proc.returncode, proc.stderr or "")
        return ApiResult(endpoint, False, status=status, error=message, kind=kind)
    try:
        data = json.loads(proc.stdout) if proc.stdout.strip() else None
    except json.JSONDecodeError:
        return ApiResult(endpoint, False, status=200, error="response is not valid JSON")
    if paginate and isinstance(data, list):
        data = _merge_pages(data)
    return ApiResult(endpoint, True, data=data, status=200)


def preflight(get=gh_get) -> ApiResult:
    """Check that gh runs, is logged in and has requests left. `rate_limit` costs no quota."""
    result = get("rate_limit")
    if result.ok:
        core = ((result.data or {}).get("resources") or {}).get("core") or {}
        if core.get("remaining") == 0:
            return ApiResult(result.endpoint, False, status=200, kind=KIND_RATE,
                             error="GitHub API rate limit reached", data={"reset": core.get("reset")})
    return result


def rate_limit_reset(get=gh_get) -> int | None:
    """When the core limit resets (epoch seconds), if GitHub says."""
    result = get("rate_limit")
    if not result.ok:
        return None
    return (((result.data or {}).get("resources") or {}).get("core") or {}).get("reset")
