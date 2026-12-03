"""How `check` reaches GitHub, picked once per run. Read-only in every mode; no print, input or sys.*.

1. gh installed and logged in: `gh api`, as always (gh keeps its own login; this code never asks it for the token).
2. Otherwise, with GITHUB_TOKEN or GH_TOKEN set: the HTTP reader with that token (sent only to api.github.com).
3. Otherwise: the HTTP reader with no token. Public data only, and GitHub allows 60 requests per hour per IP;
   what needs admin, and whatever the limit leaves out, is listed as unread (unknown, never safe).

The token's value is never returned, printed or logged: only the name of the variable it came from.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable

from .api import KIND_AUTH, KIND_MISSING, gh_get
from .server.github_http import TokenGet

TOKEN_VARIABLES = ("GITHUB_TOKEN", "GH_TOKEN")
USER_AGENT = "ajar-cli"


@dataclass
class Access:
    mode: str                  # "gh", "token" or "anonymous" (core.ACCESS_MODES)
    get: Callable
    note: str | None = None    # one line for the terminal, None with gh
    variable: str | None = None  # the variable the token came from (its name only)


def pick(environ=None, gh=gh_get, http=None) -> Access:
    environ = os.environ if environ is None else environ
    http = http or TokenGet
    probe = gh("rate_limit")  # costs no quota
    if probe.kind not in (KIND_MISSING, KIND_AUTH):
        return Access("gh", gh)  # logged in, or a failure (network, rate limit) the check itself reports
    why = "gh is not installed (cli.github.com)" if probe.kind == KIND_MISSING else "gh is not logged in"
    for name in TOKEN_VARIABLES:
        if (environ.get(name) or "").strip():
            return Access("token", http(environ[name].strip(), user_agent=USER_AGENT,
                                        rejected=f"GitHub rejected the token in {name}"),
                          f"{why}: reading with the token in {name}.", name)
    return Access("anonymous", http(None, user_agent=USER_AGENT),
                  f"{why} and no GITHUB_TOKEN is set: reading public data with no login (GitHub allows 60 requests "
                  "per hour). Settings only admins can see stay unknown; gh auth login reads more.")
