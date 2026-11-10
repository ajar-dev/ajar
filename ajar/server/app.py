"""Web server for the Ajar site: the static site and GET /api/check on the same origin.

No AI is called here and no AI key exists here. The GitHub token comes only from the
AJAR_GITHUB_TOKEN environment variable and never appears in a response or a log line.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import threading
import time
import traceback
from collections import OrderedDict, deque
from pathlib import Path
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from ..core import check_repository
from ..recommend import INTENTS
from ..review.keyfile import DEFAULT_ENV_FILE, KeyFileError, load_value
from .github_http import QueryTimeout, TokenGet, public_only

log = logging.getLogger("ajar.server")

SITE_DIR = Path(__file__).resolve().parents[2] / "web" / "site"
SITE_DIRS = ("assets", "css", "js", "data", "mock")
SITE_PAGES = ("index.html", "animations.html")

OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")

CACHE_SECONDS = 600
CACHE_MAX = 500
PER_IP_LIMIT, PER_IP_WINDOW = 10, 60
GLOBAL_LIMIT, GLOBAL_WINDOW = 200, 3600  # default; AJAR_HOURLY_LIMIT changes the limit
GLOBAL_LIMIT_ENV = "AJAR_HOURLY_LIMIT"
QUERY_TIMEOUT = 20
MAX_PARALLEL = 4

# Short public messages. Internal details stay in the server log.
MESSAGES = {
    "invalid_repository": "Use a public repository as OWNER/REPO.",
    "invalid_intent": "intent must be prepare-release or review-only.",
    "not_found": "Repository not found or not public.",
    "forbidden": "GitHub refused access to this repository. Nothing was concluded.",
    "no_default_branch": "This repository has no default branch to analyze. Nothing was concluded.",
    "too_many_requests": "Too many checks. Wait a minute and try again.",
    "busy": "The server has reached its hourly check limit. Try again later.",
    "rate_limited": "The server reached GitHub's API limit. Try again later. Nothing was concluded.",
    "gh_not_logged_in": "The server's GitHub connection is not configured. Nothing was concluded.",
    "github_unreachable": "The server could not reach GitHub. Try again later. Nothing was concluded.",
    "timeout": "The check took too long. Nothing was concluded. Try again.",
    "internal_error": "The check could not finish. Nothing was concluded.",
}
STATUS = {
    "invalid_repository": 400, "invalid_intent": 400, "not_found": 404, "forbidden": 403,
    "no_default_branch": 422, "too_many_requests": 429, "busy": 429, "rate_limited": 503,
    "gh_not_logged_in": 503, "github_unreachable": 502, "timeout": 504, "internal_error": 500,
}
# Core error kinds -> public kinds. Anything not listed is an internal error.
CORE_KINDS = {
    "not_found": "not_found", "forbidden": "forbidden", "no_default_branch": "no_default_branch",
    "invalid_repository": "invalid_repository", "rate_limited": "rate_limited",
    "gh_not_logged_in": "gh_not_logged_in", "network": "github_unreachable",
}
# Results that do not change in a few minutes; transient failures are never cached.
CACHEABLE = {None, "not_found", "forbidden", "no_default_branch"}

SECURITY_HEADERS = {
    "Content-Security-Policy": ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                                "img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; "
                                "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Opener-Policy": "same-origin",
}


def valid_repo(value: str | None) -> str | None:
    if not isinstance(value, str) or value.count("/") != 1:
        return None
    owner, name = value.split("/")
    if not OWNER_RE.fullmatch(owner) or not NAME_RE.fullmatch(name) or name in (".", ".."):
        return None
    return value


def hourly_limit(value: str | None) -> int:
    """Checks per hour that read GitHub. Unset, empty or not a positive integer: the default."""
    text = (value or "").strip()
    if not text:
        return GLOBAL_LIMIT
    if text.isascii() and text.isdigit() and int(text) > 0:
        return int(text)
    log.warning("%s=%r is not a positive integer: using %d", GLOBAL_LIMIT_ENV, text[:20], GLOBAL_LIMIT)
    return GLOBAL_LIMIT


TOKEN_ENV = "AJAR_GITHUB_TOKEN"


def server_token(environ=os.environ, env_file: Path = DEFAULT_ENV_FILE) -> str | None:
    """The GitHub token: AJAR_GITHUB_TOKEN from the environment (the deploy), or else the same name
    from ~/.config/genhacks/env (local runs; chmod 600). Never exported, printed or logged."""
    value = (environ.get(TOKEN_ENV) or "").strip()
    if value:
        return value
    if not Path(env_file).exists():
        return None
    try:
        return load_value(TOKEN_ENV, env_file).reveal().strip() or None
    except KeyFileError as error:  # the message never holds the value
        log.warning("%s", error)
        return None
    except (OSError, UnicodeDecodeError):
        log.warning("could not read %s", env_file)
        return None


def error_body(kind: str) -> dict:
    return {"schema_version": 1, "ok": False, "error": {"kind": kind, "message": MESSAGES[kind]}}


def redact(text: str, token: str | None) -> str:
    return text.replace(token, "[redacted]") if token else text


class Window:
    """Sliding-window counter: at most `limit` hits per `seconds`."""

    def __init__(self, limit: int, seconds: float):
        self.limit, self.seconds, self.hits = limit, seconds, deque()

    def allow(self, now: float) -> bool:
        while self.hits and self.hits[0] <= now - self.seconds:
            self.hits.popleft()
        if len(self.hits) >= self.limit:
            return False
        self.hits.append(now)
        return True

    def idle(self, now: float) -> bool:
        return not self.hits or self.hits[-1] <= now - self.seconds


class Limits:
    def __init__(self, clock: Callable[[], float], global_limit: int = GLOBAL_LIMIT):
        self.clock = clock
        self.lock = threading.Lock()
        self.per_ip: dict[str, Window] = {}
        self.total = Window(global_limit, GLOBAL_WINDOW)

    def allow_ip(self, ip: str) -> bool:
        now = self.clock()
        with self.lock:
            if len(self.per_ip) > 10000:
                self.per_ip = {k: w for k, w in self.per_ip.items() if not w.idle(now)}
            window = self.per_ip.setdefault(ip, Window(PER_IP_LIMIT, PER_IP_WINDOW))
            return window.allow(now)

    def allow_global(self) -> bool:
        with self.lock:
            return self.total.allow(self.clock())


class Cache:
    def __init__(self, clock: Callable[[], float]):
        self.clock = clock
        self.lock = threading.Lock()
        self.items: OrderedDict = OrderedDict()

    def get(self, key):
        with self.lock:
            item = self.items.get(key)
            if not item:
                return None
            if item[0] <= self.clock():
                del self.items[key]
                return None
            return item[1], item[2]

    def put(self, key, status: int, body: dict) -> None:
        with self.lock:
            self.items[key] = (self.clock() + CACHE_SECONDS, status, body)
            self.items.move_to_end(key)
            while len(self.items) > CACHE_MAX:
                self.items.popitem(last=False)


def create_app_from_env() -> FastAPI:
    """The app as the deploy runs it: token from server_token(), limit from AJAR_HOURLY_LIMIT.
    Used by `python -m ajar.server` and by the root app.py (`uvicorn app:app`)."""
    token = server_token()
    if not token:
        log.warning("AJAR_GITHUB_TOKEN is not set (environment or ~/.config/genhacks/env): "
                    "/api/check will answer 503")
    return create_app(token=token)


def default_check(repo: str, intent: str, token: str, deadline: float) -> dict:
    return check_repository(repo, intent, get=public_only(TokenGet(token, deadline), repo))


def create_app(token: str | None = None, check: Callable[[str, str, str, float], dict] = default_check,
               clock: Callable[[], float] = time.monotonic, site_dir: Path = SITE_DIR,
               query_timeout: float = QUERY_TIMEOUT, global_limit: int | None = None) -> FastAPI:
    if token is None:
        token = os.environ.get(TOKEN_ENV, "").strip() or None
    if global_limit is None:
        global_limit = hourly_limit(os.environ.get(GLOBAL_LIMIT_ENV))
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    limits, cache = Limits(clock, global_limit), Cache(clock)
    parallel = asyncio.Semaphore(MAX_PARALLEL)

    def reply(kind: str | None, body: dict | None = None, headers: dict | None = None) -> JSONResponse:
        if kind is not None:
            return JSONResponse(error_body(kind), status_code=STATUS[kind], headers=headers)
        return JSONResponse(body, status_code=200)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/health")
    async def health():
        return {"status": "ok"}

    @app.get("/api/check")
    async def api_check(request: Request, repo: str | None = None, intent: str | None = None):
        ip = request.client.host if request.client else "unknown"
        if not limits.allow_ip(ip):
            return reply("too_many_requests", headers={"Retry-After": str(PER_IP_WINDOW)})
        if valid_repo(repo) is None:
            return reply("invalid_repository")
        if intent not in INTENTS:
            return reply("invalid_intent")
        key = (repo.lower(), intent)
        cached = cache.get(key)
        if cached:
            return JSONResponse(cached[1], status_code=cached[0])
        if not token:
            return reply("gh_not_logged_in")
        if not limits.allow_global():
            return reply("busy", headers={"Retry-After": "600"})
        deadline = clock() + query_timeout
        try:
            async with parallel:
                result = await asyncio.wait_for(asyncio.to_thread(check, repo, intent, token, deadline),
                                                timeout=max(0.1, deadline - clock()))
        except (asyncio.TimeoutError, QueryTimeout):
            log.warning("check timed out: repo=%s intent=%s", repo, intent)
            return reply("timeout")
        except Exception:  # never let a traceback or a path reach the response
            log.error("check failed: repo=%s intent=%s\n%s", repo, intent, redact(traceback.format_exc(), token))
            return reply("internal_error")
        kind, status, body = None, 200, result
        if not isinstance(result, dict) or result.get("ok") is not True:
            core_kind = (result.get("error") or {}).get("kind") if isinstance(result, dict) else None
            kind = CORE_KINDS.get(core_kind, "internal_error")
            if kind == "internal_error":
                message = (result.get("error") or {}).get("message") if isinstance(result, dict) else None
                log.error("check error: repo=%s intent=%s kind=%s message=%s", repo, intent, core_kind,
                          redact(str(message), token))
            status, body = STATUS[kind], error_body(kind)
        elif (result.get("repository") or {}).get("visibility") != "public":
            kind = "not_found"
            status, body = STATUS[kind], error_body(kind)
        if kind in CACHEABLE:
            cache.put(key, status, body)
        return JSONResponse(body, status_code=status)

    site = Path(site_dir)

    @app.get("/")
    async def index():
        return FileResponse(site / "index.html")

    for page in SITE_PAGES:
        app.add_api_route(f"/{page}", (lambda p: (lambda: FileResponse(site / p)))(page), methods=["GET"])
    for folder in SITE_DIRS:
        if (site / folder).is_dir():
            app.mount(f"/{folder}", StaticFiles(directory=site / folder), name=folder)
    return app
