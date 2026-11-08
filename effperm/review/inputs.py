"""Where the conversation comes from: a GitHub issue, pull request or discussion (read with `gh api`, GET only),
a text file, or text given directly (for example from stdin).

People are never named in what goes to the provider or into the result: each GitHub account becomes
"Participant N", in order of appearance, with its association to the project (owner, member, contributor,
first-time contributor, none), which is what the history signals need.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from ..api import FATAL_KINDS, gh_get

MAX_CHARS = 60_000
_URL = re.compile(r"^https?://github\.com/([A-Za-z0-9-]{1,39})/([A-Za-z0-9._-]{1,100})/(issues|pull|discussions)/(\d{1,9})/?"
                  r"(?:[#?].*)?$")
_CONTROL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f‎‏‪-‮⁦-⁩]")


class InputError(Exception):
    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


@dataclass(frozen=True)
class RequestInput:
    text: str
    source_kind: str      # github_issue | github_pull | github_discussion | file | text | case
    source_ref: str | None = None


def clean(text: str) -> str:
    text = _CONTROL.sub("", (text or "").replace("\r\n", "\n"))
    return text.strip()


def from_text(text: str, source_kind: str = "text", source_ref: str | None = None) -> RequestInput:
    text = clean(text)
    if not text:
        raise InputError("empty_input", "The conversation is empty.")
    if len(text) > MAX_CHARS:
        raise InputError("input_too_large", f"The conversation has {len(text)} characters; the limit is {MAX_CHARS}. "
                         "Nothing was cut: give a shorter part.")
    return RequestInput(text, source_kind, source_ref)


def from_file(path: str) -> RequestInput:
    try:
        raw = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise InputError("bad_file", f"Could not read {path}: {exc.strerror or type(exc).__name__}.") from None
    return from_text(raw, "file", Path(path).name)


def parse_github_url(url: str) -> tuple[str, str, str, int] | None:
    match = _URL.match(url.strip())
    if not match:
        return None
    owner, repo, kind, number = match.groups()
    return owner, repo, kind, int(number)


def _ok(result, what: str):
    if result.ok:
        return result.data
    if result.kind in FATAL_KINDS:
        raise InputError(result.kind or "gh_error", f"Could not read {what}: {result.error or 'gh failed'}.")
    if result.status == 404:
        raise InputError("not_found", f"{what} was not found, or this gh account cannot see it.")
    raise InputError("gh_error", f"Could not read {what} (HTTP {result.status or '?'}).")


def _flatten(pages):
    if isinstance(pages, list) and pages and all(isinstance(p, list) for p in pages):
        return [item for page in pages for item in page]
    return pages or []


def from_github(url: str, get=gh_get) -> RequestInput:
    parsed = parse_github_url(url)
    if not parsed:
        raise InputError("bad_url", "Give a link like https://github.com/OWNER/REPO/issues/N "
                         "(or /pull/N, /discussions/N).")
    owner, repo, kind, number = parsed
    base = f"repos/{owner}/{repo}/{'discussions' if kind == 'discussions' else 'issues'}/{number}"
    what = f"{owner}/{repo} {'discussion' if kind == 'discussions' else kind.rstrip('s')} #{number}"
    head = _ok(get(base), what)
    comments = _flatten(_ok(get(f"{base}/comments?per_page=100", paginate=True), f"comments of {what}"))

    labels: dict[str, str] = {}

    def who(item) -> str:
        login = ((item or {}).get("user") or {}).get("login") or "unknown"
        if login not in labels:
            labels[login] = f"Participant {len(labels) + 1}"
        return labels[login]

    def entry(item, role: str) -> str:
        association = (item.get("author_association") or "unknown").lower().replace("_", " ")
        date = (item.get("created_at") or "")[:10] or "date unknown"
        return f"--- {who(item)} ({role}; association with the project: {association}; {date}) ---\n" \
               f"{clean(item.get('body') or '(empty)')}"

    parts = [f"Source: GitHub {'discussion' if kind == 'discussions' else kind.rstrip('s')} in {owner}/{repo}",
             f"Title: {clean(head.get('title') or '')}", entry(head, "opened it")]
    parts += [entry(c, "comment") for c in comments if isinstance(c, dict)]
    text = "\n\n".join(parts)
    for login, label in sorted(labels.items(), key=lambda kv: -len(kv[0])):
        if login != "unknown":
            text = re.sub(rf"@{re.escape(login)}\b", f"@{label.replace(' ', '')}", text, flags=re.I)
    source_kind = {"issues": "github_issue", "pull": "github_pull", "discussions": "github_discussion"}[kind]
    return from_text(text, source_kind, f"{owner}/{repo}#{number}")


def load_input(source: str, stdin_text: str | None = None, get=gh_get) -> RequestInput:
    """`source` is a GitHub link, a file path, or '-' (then `stdin_text` is used)."""
    if source == "-":
        return from_text(stdin_text or "", "text", "stdin")
    if source.startswith(("http://", "https://")):
        return from_github(source, get)
    return from_file(source)
