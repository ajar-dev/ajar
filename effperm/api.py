"""Thin read-only wrapper around `gh api`. This code never touches the token."""
from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from typing import Any


@dataclass
class ApiResult:
    endpoint: str
    ok: bool
    data: Any = None
    status: int | None = None
    error: str | None = None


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


def gh_get(path: str, paginate: bool = False, timeout: int = 60) -> ApiResult:
    """GET a GitHub API path. Failures come back as data, never as exceptions."""
    endpoint = "GET /" + path.split("?")[0]
    cmd = ["gh", "api", "-X", "GET", path]
    if paginate:
        cmd += ["--paginate", "--slurp"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return ApiResult(endpoint, False, error=f"tempo esgotado após {timeout}s")
    except OSError as exc:
        return ApiResult(endpoint, False, error=f"não consegui executar gh: {exc.strerror}")
    if proc.returncode != 0:
        message = proc.stderr.strip().splitlines()[-1] if proc.stderr.strip() else "erro desconhecido"
        match = re.search(r"HTTP (\d{3})", message)
        return ApiResult(endpoint, False, status=int(match.group(1)) if match else None, error=message[:200])
    try:
        data = json.loads(proc.stdout) if proc.stdout.strip() else None
    except json.JSONDecodeError:
        return ApiResult(endpoint, False, status=200, error="resposta não é JSON válido")
    if paginate and isinstance(data, list):
        data = _merge_pages(data)
    return ApiResult(endpoint, True, data=data, status=200)
