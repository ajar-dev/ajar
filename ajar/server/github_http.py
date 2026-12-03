"""Read-only GitHub REST client, with a token from the environment or with no token at all.

Used by the web server (always with its token) and by the command line when gh is missing or not logged
in (`GITHUB_TOKEN` / `GH_TOKEN` if set, otherwise anonymous: GitHub allows 60 requests per hour per IP).
It returns the same `ApiResult` as `ajar.api.gh_get`, so the core runs unchanged. The token is
sent only to https://api.github.com and never appears in a result, an error or a log line.
"""
from __future__ import annotations

import json
import re
import socket
import time
import urllib.error
import urllib.request
from urllib.parse import urljoin, urlsplit

from ..api import KIND_AUTH, KIND_NETWORK, KIND_RATE, ApiResult, _merge_pages

API_ROOT = "https://api.github.com/"
API_HOST = "api.github.com"
MAX_PAGES = 10
MAX_REDIRECTS = 3
MAX_BYTES = 5 * 1024 * 1024
REQUEST_TIMEOUT = 15
_NEXT_LINK = re.compile(r'<([^>]+)>;\s*rel="next"')
_RATE_TEXT = re.compile(r"rate limit|abuse detection", re.I)
_TOKEN_LIKE = re.compile(r"\b(gh[a-z]_[A-Za-z0-9]{6,}|github_pat_[A-Za-z0-9_]{6,})")


class QueryTimeout(Exception):
    """The whole check ran past its deadline; stops the core on its next request."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # follow by hand, only to api.github.com
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _clean(text: str, token: str) -> str:
    if token:
        text = text.replace(token, "[redacted]")
    return _TOKEN_LIKE.sub("[redacted]", text)[:200]


class TokenGet:
    """`get(path, paginate=False, timeout=None) -> ApiResult`, the interface the core expects."""

    def __init__(self, token: str | None, deadline: float | None = None, opener=_OPENER, clock=time.monotonic,
                 user_agent: str = "ajar-server", rejected: str = "the server's GitHub token was rejected"):
        self._token = token or ""  # empty: anonymous requests
        self._deadline = deadline
        self._opener = opener
        self._clock = clock
        self._user_agent = user_agent
        self._rejected = rejected
        self.requests = 0  # HTTP requests sent (each page counts)

    def _remaining(self) -> float:
        if self._deadline is None:
            return REQUEST_TIMEOUT
        left = self._deadline - self._clock()
        if left <= 0:
            raise QueryTimeout()
        return min(REQUEST_TIMEOUT, left)

    def _open(self, url: str):
        """(status, headers, body bytes) for one GET, following redirects inside api.github.com."""
        for _ in range(MAX_REDIRECTS + 1):
            parts = urlsplit(url)
            if parts.scheme != "https" or parts.hostname != API_HOST:
                raise ValueError("refusing to send the token outside api.github.com")
            headers = {"Accept": "application/vnd.github+json", "User-Agent": self._user_agent,
                       "X-GitHub-Api-Version": "2022-11-28"}
            if self._token:
                headers["Authorization"] = f"Bearer {self._token}"
            request = urllib.request.Request(url, method="GET", headers=headers)
            self.requests += 1
            try:
                with self._opener.open(request, timeout=self._remaining()) as response:
                    return response.status, response.headers, response.read(MAX_BYTES + 1)
            except urllib.error.HTTPError as error:
                body = error.read(MAX_BYTES + 1) if error.fp else b""
                if error.code in (301, 302, 307, 308) and error.headers.get("Location"):
                    url = urljoin(url, error.headers["Location"])
                    continue
                return error.code, error.headers, body
        return 310, {}, b""

    def _failure(self, endpoint: str, status: int, headers, body: bytes) -> ApiResult:
        try:
            message = str((json.loads(body or b"{}") or {}).get("message") or "")
        except (ValueError, AttributeError):
            message = ""
        remaining = headers.get("X-RateLimit-Remaining") if headers else None
        # GitHub's secondary limit is a 403 or 429 with Retry-After; its message text is not promised, so the
        # header counts too. Any limit is a stop, never an item that "could not be read".
        retry_after = headers.get("Retry-After") if headers else None
        if status == 429 or (status == 403 and (_RATE_TEXT.search(message) or remaining == "0" or retry_after)):
            reset = headers.get("X-RateLimit-Reset") if headers else None
            return ApiResult(endpoint, False, status=status, kind=KIND_RATE, error="GitHub API rate limit reached",
                             data={"reset": int(reset)} if reset and str(reset).isdigit() else None)
        if status == 401 and self._token:
            return ApiResult(endpoint, False, status=status, kind=KIND_AUTH, error=self._rejected)
        text = f"{message} (HTTP {status})" if message else f"HTTP {status}"
        return ApiResult(endpoint, False, status=status, error=_clean(text, self._token))

    def __call__(self, path: str, paginate: bool = False, timeout: int | None = None) -> ApiResult:
        endpoint = "GET /" + path.split("?")[0]
        url = urljoin(API_ROOT, path)
        pages = []
        try:
            for _ in range(MAX_PAGES if paginate else 1):
                status, headers, body = self._open(url)
                if status != 200:
                    return self._failure(endpoint, status, headers, body)
                if len(body) > MAX_BYTES:
                    return ApiResult(endpoint, False, status=200, error="response too large")
                try:
                    pages.append(json.loads(body) if body.strip() else None)
                except ValueError:
                    return ApiResult(endpoint, False, status=200, error="response is not valid JSON")
                link = _NEXT_LINK.search(headers.get("Link") or "")
                if not paginate or not link:
                    break
                url = link.group(1)
        except QueryTimeout:
            raise
        except (socket.timeout, TimeoutError):
            return ApiResult(endpoint, False, error=f"timed out after {REQUEST_TIMEOUT}s")
        except (urllib.error.URLError, OSError, ValueError) as error:
            if isinstance(getattr(error, "reason", None), TimeoutError):
                return ApiResult(endpoint, False, error=f"timed out after {REQUEST_TIMEOUT}s")
            return ApiResult(endpoint, False, kind=KIND_NETWORK, error="could not reach the GitHub API")
        if not paginate:
            return ApiResult(endpoint, True, data=pages[0], status=200)
        return ApiResult(endpoint, True, data=_merge_pages(pages), status=200)


def public_only(get, repo: str):
    """Wrap `get` so a repository that is not public reads as not found and nothing more is read."""
    meta_path = f"repos/{repo}"

    def guarded(path: str, paginate: bool = False, timeout: int | None = None) -> ApiResult:
        result = get(path, paginate=paginate, timeout=timeout)
        if path == meta_path and result.ok:
            data = result.data if isinstance(result.data, dict) else {}
            if data.get("private") is True or data.get("visibility") != "public":
                return ApiResult(result.endpoint, False, status=404, error="Not Found (HTTP 404)")
        return result

    return guarded
