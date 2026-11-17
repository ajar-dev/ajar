"""Web server for the Ajar site: the static site and GET /api/check on the same origin.

No AI is called here and no AI key exists here. The GitHub token comes only from the
AJAR_GITHUB_TOKEN environment variable and never appears in a response or a log line.
"""
from __future__ import annotations

import hashlib
import math
import logging
import os
import re
import secrets
import sys
import threading
import time
import traceback
from collections import OrderedDict, deque
from pathlib import Path
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from ..core import check_repository
from ..recommend import INTENTS
from ..review.keyfile import DEFAULT_ENV_FILE, KeyFileError, load_value
from .github_http import QueryTimeout, TokenGet, public_only

log = logging.getLogger("ajar.server")

SITE_DIR = Path(__file__).resolve().parents[2] / "web" / "site"
SITE_DIRS = ("assets", "css", "js", "data", "mock")
SITE_PAGES = ("index.html", "animations.html")
# Site files are also served under /v/<version>/, where <version> is a hash of their content.
# Why: every deploy swaps the blue/green slot and Cloudflare keeps a copy of any file sent without
# Cache-Control, so one load could mix an old js/scene.js with a new js/motion.js (seen 11/11/2026).
# A new version means new paths, so nothing old is reused. See docs/deploy.md, "Cache do site".
VERSION_PREFIX = "/v/"
VERSION_RE = re.compile(r"^[A-Za-z0-9]{1,64}$")
LONG_CACHE = "public, max-age=31536000, immutable"
REVALIDATE = "no-cache"
# src="css/..." or href="./js/..." in a page -> src="/v/<version>/css/..."
PAGE_LINK_RE = re.compile(r'\b(src|href)="(?:\./)?((?:%s)/)' % "|".join(SITE_DIRS))

OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")

CACHE_SECONDS = 600
CACHE_MAX = 500
# Defaults; each one changes with its variable. Only checks that read GitHub count (cache hits,
# invalid input and replies without a token do not).
PER_IP_LIMIT, PER_IP_WINDOW = 30, 60          # AJAR_PER_IP_LIMIT: per minute, per client address
GLOBAL_LIMIT, GLOBAL_WINDOW = 200, 3600       # AJAR_HOURLY_LIMIT: per hour, whole server
DAILY_LIMIT, DAY_SECONDS = 1000, 86400        # AJAR_DAILY_LIMIT: per UTC day, whole server
PER_IP_LIMIT_ENV = "AJAR_PER_IP_LIMIT"
GLOBAL_LIMIT_ENV = "AJAR_HOURLY_LIMIT"
DAILY_LIMIT_ENV = "AJAR_DAILY_LIMIT"
# A check runs in the background, so no proxy waits for it: GET /api/check answers at once with a job
# id and the site asks GET /api/job/<id> every few seconds. QUERY_TIMEOUT is how long a check may read
# GitHub once it starts (a large repository takes 20 s or more; the proxy in front cuts a reply at ~20 s).
QUERY_TIMEOUT = 120
MAX_PARALLEL = 4          # checks reading GitHub at the same time; the others wait their turn
MAX_ACTIVE_JOBS = 20      # waiting or reading; more than this: "server_busy" (not counted in the limits)
JOB_TTL = 300             # seconds a finished job stays in memory for the site to fetch
JOBS_MAX_STORED = 500     # finished jobs kept at most (the oldest go first)
JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")

# Short public messages. Internal details stay in the server log.
MESSAGES = {
    "invalid_repository": "Use a public repository as OWNER/REPO.",
    "invalid_intent": "intent must be prepare-release or review-only.",
    "not_found": "Repository not found or not public.",
    "forbidden": "GitHub refused access to this repository. Nothing was concluded.",
    "no_default_branch": "This repository has no default branch to analyze. Nothing was concluded.",
    "too_many_requests": "Too many checks. Wait a minute and try again.",
    "busy": "The server has reached its hourly check limit. Try again later.",
    "daily_limit": "The server has reached its daily check limit. Try again tomorrow (UTC).",
    "rate_limited": "The server reached GitHub's API limit. Try again later. Nothing was concluded.",
    "gh_not_logged_in": "The server's GitHub connection is not configured. Nothing was concluded.",
    "github_unreachable": "The server could not reach GitHub. Try again later. Nothing was concluded.",
    "timeout": "The check took too long. Nothing was concluded. Try again.",
    "server_busy": "The server is busy with other checks. Try again in a minute.",
    "job_lost": "This check is gone (the server restarted or it expired). Start it again.",
    "internal_error": "The check could not finish. Nothing was concluded.",
}
STATUS = {
    "invalid_repository": 400, "invalid_intent": 400, "not_found": 404, "forbidden": 403,
    "no_default_branch": 422, "too_many_requests": 429, "busy": 429, "daily_limit": 429, "rate_limited": 503,
    "gh_not_logged_in": 503, "github_unreachable": 502, "timeout": 504, "internal_error": 500,
    "server_busy": 503, "job_lost": 410,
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


def site_version(site_dir: Path) -> str:
    """12 hex digits of a SHA-256 over the path and content of every file in SITE_DIRS. Computed
    when the server starts: any change to a site file gives a new version (and new /v/ paths)."""
    site = Path(site_dir)
    digest = hashlib.sha256()
    for folder in SITE_DIRS:
        base = site / folder
        if not base.is_dir():
            continue
        for path in sorted(p for p in base.rglob("*") if p.is_file()):
            digest.update(path.relative_to(site).as_posix().encode() + b"\0")
            digest.update(path.read_bytes())
            digest.update(b"\0")
    return digest.hexdigest()[:12]


def versioned_page(html: str, version: str) -> str:
    """The page with its links to site files moved under /v/<version>/. The file on disk keeps
    relative links, so a plain static server (the dev preview) still works without the prefix."""
    return PAGE_LINK_RE.sub(lambda m: f'{m.group(1)}="{VERSION_PREFIX}{version}/{m.group(2)}', html)


def site_file(site_dir: Path, relative: str) -> Path | None:
    """The file for a path under /v/<version>/, or None. Only files inside SITE_DIRS; empty parts,
    ".", "..", backslashes and NUL are refused before anything touches the disk."""
    parts = relative.split("/")
    if not parts or parts[0] not in SITE_DIRS:
        return None
    if any(part in ("", ".", "..") or "\\" in part or "\0" in part for part in parts):
        return None
    base = (Path(site_dir) / parts[0]).resolve()
    path = (Path(site_dir) / relative).resolve()
    if not path.is_relative_to(base) or not path.is_file():
        return None
    return path


def valid_repo(value: str | None) -> str | None:
    if not isinstance(value, str) or value.count("/") != 1:
        return None
    owner, name = value.split("/")
    if not OWNER_RE.fullmatch(owner) or not NAME_RE.fullmatch(name) or name in (".", ".."):
        return None
    return value


def env_limit(name: str, value: str | None, default: int) -> int:
    """A limit from an environment variable. Unset: the default. Empty, zero, negative or not an
    integer: the default and a warning in the log (the server still starts)."""
    if value is None:
        return default
    text = value.strip()
    if text.isascii() and text.isdigit() and int(text) > 0:
        return int(text)
    log.warning("%s=%r is not a positive integer: using %d", name, text[:20], default)
    return default


def hourly_limit(value: str | None) -> int:
    return env_limit(GLOBAL_LIMIT_ENV, value, GLOBAL_LIMIT)


def per_ip_limit(value: str | None) -> int:
    return env_limit(PER_IP_LIMIT_ENV, value, PER_IP_LIMIT)


def daily_limit(value: str | None) -> int:
    return env_limit(DAILY_LIMIT_ENV, value, DAILY_LIMIT)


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

    def full(self, now: float) -> bool:
        while self.hits and self.hits[0] <= now - self.seconds:
            self.hits.popleft()
        return len(self.hits) >= self.limit

    def add(self, now: float) -> None:
        self.hits.append(now)

    def retry_after(self, now: float) -> int:
        """Whole seconds until the oldest hit leaves the window (at least 1)."""
        return max(1, math.ceil(self.hits[0] + self.seconds - now)) if self.hits else 1

    def idle(self, now: float) -> bool:
        return not self.hits or self.hits[-1] <= now - self.seconds


class Day:
    """Counter for one UTC day: at most `limit` hits, back to zero at 00:00 UTC."""

    def __init__(self, limit: int):
        self.limit, self.day, self.count = limit, None, 0

    def full(self, wall: float) -> bool:
        day = int(wall // DAY_SECONDS)
        if day != self.day:
            self.day, self.count = day, 0
        return self.count >= self.limit

    def add(self) -> None:
        self.count += 1

    @staticmethod
    def retry_after(wall: float) -> int:
        """Whole seconds until the next 00:00 UTC (at least 1)."""
        return max(1, math.ceil(DAY_SECONDS - wall % DAY_SECONDS))


class Limits:
    """Per-IP (per minute), whole-server per hour and whole-server per UTC day. In memory, one
    process. A check counts in all three only when all three allow it."""

    def __init__(self, clock: Callable[[], float], global_limit: int = GLOBAL_LIMIT,
                 ip_limit: int = PER_IP_LIMIT, day_limit: int = DAILY_LIMIT,
                 wall_clock: Callable[[], float] = time.time):
        self.clock, self.wall_clock, self.ip_limit = clock, wall_clock, ip_limit
        self.lock = threading.Lock()
        self.per_ip: dict[str, Window] = {}
        self.total = Window(global_limit, GLOBAL_WINDOW)
        self.daily = Day(day_limit)

    def take(self, ip: str) -> tuple[str, int] | None:
        """None when the check may read GitHub (and it is counted); else (kind, Retry-After)."""
        now, wall = self.clock(), self.wall_clock()
        with self.lock:
            if len(self.per_ip) > 10000:
                self.per_ip = {k: w for k, w in self.per_ip.items() if not w.idle(now)}
            window = self.per_ip.setdefault(ip, Window(self.ip_limit, PER_IP_WINDOW))
            if window.full(now):
                return "too_many_requests", window.retry_after(now)
            if self.total.full(now):
                return "busy", self.total.retry_after(now)
            if self.daily.full(wall):
                return "daily_limit", self.daily.retry_after(wall)
            window.add(now)
            self.total.add(now)
            self.daily.add()
            return None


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


class Job:
    """One check in the background. `state` is queued (waiting for a turn), running or done; a done
    job holds the status and body the reply would have had."""

    def __init__(self, job_id: str, key: tuple, now: float):
        self.id, self.key, self.created = job_id, key, now
        self.state, self.deadline, self.finished = "queued", None, None
        self.status, self.body = None, None


class Jobs:
    """The background checks, in memory (one process). A job lives from the request that starts it
    until JOB_TTL after it finishes. A restart loses them all, and the site is told so (job_lost)."""

    def __init__(self, clock: Callable[[], float], max_active: int = MAX_ACTIVE_JOBS, ttl: float = JOB_TTL,
                 max_stored: int = JOBS_MAX_STORED):
        self.clock, self.max_active, self.ttl, self.max_stored = clock, max_active, ttl, max_stored
        self.lock = threading.Lock()
        self.by_id: dict[str, Job] = {}
        self.by_key: dict[tuple, Job] = {}  # the unfinished job of each (repo, intent): asked twice, run once

    def _finish(self, job: Job, status: int, body: dict, now: float) -> bool:
        if job.state == "done":
            return False
        job.state, job.status, job.body, job.finished = "done", status, body, now
        if self.by_key.get(job.key) is job:
            del self.by_key[job.key]
        return True

    def _sweep(self, now: float) -> None:
        """Time out a job past its deadline (its thread may still be reading) and drop old finished ones."""
        for job in list(self.by_id.values()):
            if job.state != "done" and job.deadline is not None and now >= job.deadline:
                self._finish(job, STATUS["timeout"], error_body("timeout"), now)
            elif job.state == "done" and now - job.finished >= self.ttl:
                del self.by_id[job.id]
        extra = len(self.by_id) - self.max_stored
        if extra > 0:
            done = sorted((j for j in self.by_id.values() if j.state == "done"), key=lambda j: j.finished)
            for job in done[:extra]:
                del self.by_id[job.id]

    def unfinished(self, key: tuple) -> Job | None:
        with self.lock:
            self._sweep(self.clock())
            return self.by_key.get(key)

    def full(self) -> bool:
        with self.lock:
            self._sweep(self.clock())
            return len(self.by_key) >= self.max_active

    def add(self, key: tuple) -> Job:
        with self.lock:
            job = Job(secrets.token_urlsafe(16), key, self.clock())
            self.by_id[job.id], self.by_key[key] = job, job
            return job

    def start(self, job: Job, deadline: float) -> None:
        with self.lock:
            if job.state == "queued":
                job.state, job.deadline = "running", deadline

    def finish(self, job: Job, status: int, body: dict) -> bool:
        """False when the job had already ended (timed out): the late answer is dropped."""
        with self.lock:
            return self._finish(job, status, body, self.clock())

    def get(self, job_id: str) -> Job | None:
        with self.lock:
            self._sweep(self.clock())
            return self.by_id.get(job_id)


def pending_body(job: Job) -> dict:
    return {"schema_version": 1, "ok": True, "pending": True, "job": job.id, "state": job.state}


WORKER_ENV = ("WEB_CONCURRENCY", "UVICORN_WORKERS")
WORKER_FLAGS = ("--workers", "-w")


def requested_workers(environ=os.environ, argv=None) -> int:
    """The largest number of processes the way the server was started asks for: WEB_CONCURRENCY or
    UVICORN_WORKERS in the environment, `--workers N` / `-w N` on the command line (uvicorn, gunicorn).
    Values that are not integers are ignored here (the server itself will complain about them)."""
    argv = list(sys.argv[1:] if argv is None else argv)
    values = [environ.get(name) for name in WORKER_ENV]
    for index, arg in enumerate(argv):
        for flag in WORKER_FLAGS:
            if arg == flag and index + 1 < len(argv):
                values.append(argv[index + 1])
            elif arg.startswith(flag + "=") or (flag == "-w" and arg.startswith("-w") and arg[2:].isdigit()):
                values.append(arg.split("=", 1)[1] if "=" in arg else arg[2:])
    counts = [int(v.strip()) for v in values if v and v.strip().lstrip("-").isdigit()]
    return max(counts, default=1)


def refuse_many_processes(environ=os.environ, argv=None) -> None:
    """The jobs, the cache and the limits live in the memory of one process: a second process would have its
    own jobs (a job id asked of the other one is "job_lost") and its own limits. So more than one is refused."""
    count = requested_workers(environ, argv)
    if count > 1:
        raise SystemExit(f"Ajar's server must run as a single process ({count} were requested through "
                         f"WEB_CONCURRENCY, UVICORN_WORKERS or --workers). Its jobs, cache and limits live in "
                         f"memory. Remove the setting and start it again.")


def create_app_from_env() -> FastAPI:
    """The app as the deploy runs it: token from server_token(), limits from AJAR_PER_IP_LIMIT,
    AJAR_HOURLY_LIMIT and AJAR_DAILY_LIMIT. Refuses to start when more than one process is asked for.
    Used by `python -m ajar.server` and by the root app.py (`uvicorn app:app`)."""
    refuse_many_processes()
    token = server_token()
    if not token:
        log.warning("AJAR_GITHUB_TOKEN is not set (environment or ~/.config/genhacks/env): "
                    "/api/check will answer 503")
    return create_app(token=token)


def default_check(repo: str, intent: str, token: str, deadline: float) -> dict:
    return check_repository(repo, intent, get=public_only(TokenGet(token, deadline), repo))


def create_app(token: str | None = None, check: Callable[[str, str, str, float], dict] = default_check,
               clock: Callable[[], float] = time.monotonic, site_dir: Path = SITE_DIR,
               query_timeout: float = QUERY_TIMEOUT, global_limit: int | None = None,
               ip_limit: int | None = None, day_limit: int | None = None,
               wall_clock: Callable[[], float] = time.time, max_jobs: int = MAX_ACTIVE_JOBS,
               job_ttl: float = JOB_TTL) -> FastAPI:
    if token is None:
        token = os.environ.get(TOKEN_ENV, "").strip() or None
    if global_limit is None:
        global_limit = hourly_limit(os.environ.get(GLOBAL_LIMIT_ENV))
    if ip_limit is None:
        ip_limit = per_ip_limit(os.environ.get(PER_IP_LIMIT_ENV))
    if day_limit is None:
        day_limit = daily_limit(os.environ.get(DAILY_LIMIT_ENV))
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    limits = Limits(clock, global_limit, ip_limit, day_limit, wall_clock)
    cache = Cache(clock)
    jobs = Jobs(clock, max_jobs, job_ttl)
    parallel = threading.BoundedSemaphore(MAX_PARALLEL)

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
        elif "cache-control" not in response.headers:
            # Pages, "/", the old paths without /v/ and errors: always revalidate.
            response.headers["Cache-Control"] = REVALIDATE
        return response

    @app.get("/api/health")
    async def health():
        return {"status": "ok"}

    def outcome(repo: str, intent: str, result) -> tuple[str | None, int, dict]:
        """(public error kind or None, HTTP status, body) for what the core returned."""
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
        return kind, status, body

    def work(job: Job, repo: str, intent: str) -> None:
        """The thread of one job: waits its turn, reads GitHub, stores the answer."""
        with parallel:
            deadline = clock() + query_timeout
            jobs.start(job, deadline)
            try:
                kind, status, body = outcome(repo, intent, check(repo, intent, token, deadline))
            except QueryTimeout:
                log.warning("check timed out: repo=%s intent=%s", repo, intent)
                kind, status, body = "timeout", STATUS["timeout"], error_body("timeout")
            except Exception:  # never let a traceback or a path reach the response
                log.error("check failed: repo=%s intent=%s\n%s", repo, intent, redact(traceback.format_exc(), token))
                kind, status, body = "internal_error", STATUS["internal_error"], error_body("internal_error")
            if jobs.finish(job, status, body) and kind in CACHEABLE:
                cache.put(job.key, status, body)

    @app.get("/api/check")
    async def api_check(request: Request, repo: str | None = None, intent: str | None = None):
        # No await below: the steps from the cache to the new job cannot interleave with another request.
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
        running = jobs.unfinished(key)
        if running:  # the same check asked again while it runs: the same job, and nothing is counted
            return JSONResponse(pending_body(running), status_code=202)
        if jobs.full():
            return reply("server_busy", headers={"Retry-After": "20"})
        ip = request.client.host if request.client else "unknown"
        blocked = limits.take(ip)
        if blocked:
            return reply(blocked[0], headers={"Retry-After": str(blocked[1])})
        job = jobs.add(key)
        threading.Thread(target=work, args=(job, repo, intent), daemon=True, name="ajar-check").start()
        return JSONResponse(pending_body(job), status_code=202)

    @app.get("/api/job/{job_id}")
    async def api_job(job_id: str):
        """Still waiting (202), or the answer /api/check would have given. Asking never counts in the limits."""
        job = jobs.get(job_id) if JOB_ID_RE.fullmatch(job_id) else None
        if job is None:
            return reply("job_lost")
        if job.state != "done":
            return JSONResponse(pending_body(job), status_code=202)
        return JSONResponse(job.body, status_code=job.status)

    site = Path(site_dir)
    version = site_version(site)
    app.state.site_version = version
    pages = {}
    for page in SITE_PAGES:
        if (site / page).is_file():
            body = versioned_page((site / page).read_text(encoding="utf-8"), version).encode("utf-8")
            pages[page] = (body, '"%s"' % hashlib.sha256(body).hexdigest()[:16])

    def page_response(page: str, request: Request) -> Response:
        if page not in pages:
            return Response(status_code=404)
        body, etag = pages[page]
        headers = {"ETag": etag, "Cache-Control": REVALIDATE}
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers=headers)
        return Response(body, media_type="text/html; charset=utf-8", headers=headers)

    @app.get("/")
    async def index(request: Request):
        return page_response("index.html", request)

    def page_route(page: str):
        async def route(request: Request):
            return page_response(page, request)
        return route

    for page in SITE_PAGES:
        app.add_api_route(f"/{page}", page_route(page), methods=["GET"])

    @app.get(VERSION_PREFIX + "{asked}/{relative:path}")
    async def versioned(asked: str, relative: str):
        path = site_file(site, relative) if VERSION_RE.fullmatch(asked) else None
        if path is None:
            return Response(status_code=404)
        # Long cache only for this server's own version. Another version (the other slot during a
        # swap, or an old page) still gets the file, but never a copy kept for a year under that path.
        cache = LONG_CACHE if asked == version else REVALIDATE
        return FileResponse(path, headers={"Cache-Control": cache})

    # Old paths without /v/ (pages loaded before this change): still served, always revalidated.
    for folder in SITE_DIRS:
        if (site / folder).is_dir():
            app.mount(f"/{folder}", StaticFiles(directory=site / folder), name=folder)
    return app
