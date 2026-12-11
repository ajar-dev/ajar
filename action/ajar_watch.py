"""Ajar watch: compare two `check --json` results and keep one issue up to date.

Used by the composite action (`action.yml`), which runs `action/ajar_watch.py` after `ajar check --json`.
Nothing here reads secrets or code: it works on the result of the check and writes only issues of the
repository it runs in, through `gh api`, with whatever token is in GH_TOKEN (the Action's GITHUB_TOKEN).

The previous result lives in the body of the issue the Action opened, as one HTML comment with the status of
each capability (ids and statuses only, no evidence, no names). Rules:
- no issue yet: open it with the starting point and close it again ("baseline"; it reopens on a change);
- no difference: change nothing (the log says so);
- some capability of triage, write or maintain changed status (a read that failed counts: NOT READ is never
  safe): comment with the difference, refresh the body and reopen the issue if it was closed;
- the check itself failed: change nothing and fail the run.
The text speaks only about configuration, never about who changed it.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field

TITLE = "Ajar watch: what a role can do changed"
BOT_LOGIN = "github-actions[bot]"
ROLES = ("triage", "write", "maintain")
STATE_VERSION = 1
STATUS_WORDS = {"yes": "YES", "no": "NO", "gated": "NEEDS APPROVAL", "unknown": "NOT READ"}
_RANK = {"no": 0, "gated": 1, "yes": 2}
_ID = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_STATE = re.compile(r"<!-- ajar-watch-state: (\{[^<>]*\}) -->")
_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class WatchError(Exception):
    """Something the run cannot go on with; the message is for the log."""


@dataclass
class Change:
    role: str
    capability: str
    before: str
    after: str
    summary: str

    @property
    def kind(self) -> str:
        if self.after == "unknown":
            return "not_read"
        if self.before == "unknown":
            return "read_again"
        return "more" if _RANK[self.after] > _RANK[self.before] else "less"


@dataclass
class Diff:
    changes: list = field(default_factory=list)
    refresh: bool = False  # ids appeared or went away (a newer Ajar): not a change, the baseline is refreshed

    @property
    def changed(self) -> bool:
        return bool(self.changes)


# ---- reading a result -------------------------------------------------------------------------

def extract(result) -> tuple[dict, dict]:
    """(state, summaries) from a `check --json` object. The state holds only ids and statuses."""
    if not isinstance(result, dict) or result.get("ok") is not True:
        err = result.get("error") if isinstance(result, dict) else None
        kind = err.get("kind") if isinstance(err, dict) else None
        raise WatchError(f"the check did not finish ({kind or 'no result'}); nothing was compared or changed")
    roles, summaries = {}, {}
    for role in ROLES:
        data = (result.get("roles") or {}).get(role)
        if not isinstance(data, dict):
            raise WatchError(f"the result has no '{role}' role")
        caps = {}
        for cap in data.get("capabilities") or []:
            cid, status = cap.get("id"), cap.get("status")
            if not isinstance(cid, str) or not _ID.match(cid) or status not in STATUS_WORDS:
                raise WatchError(f"unexpected capability in the result for {role}")
            caps[cid] = status
            summaries[(role, cid)] = cap.get("summary") if isinstance(cap.get("summary"), str) else cid
        roles[role] = caps
    return {"v": STATE_VERSION, "roles": roles}, summaries


def compare(old: dict, new: dict, summaries: dict) -> Diff:
    diff = Diff()
    for role in ROLES:
        before, after = old["roles"].get(role, {}), new["roles"][role]
        for cid, status in after.items():
            if cid not in before:
                diff.refresh = True
            elif before[cid] != status:
                diff.changes.append(Change(role, cid, before[cid], status, summaries.get((role, cid), cid)))
        if set(before) - set(after):
            diff.refresh = True
    return diff


# ---- the state in the issue body --------------------------------------------------------------

def parse_state(body: str | None) -> dict | None:
    """The state in an issue body (the last marker wins), or None when there is none. Anything that is not
    exactly ids and statuses is an error: a baseline nobody can trust must not decide that nothing changed."""
    found = _STATE.findall(body or "")
    if not found:
        return None
    try:
        state = json.loads(found[-1])
        ok = state.get("v") == STATE_VERSION and isinstance(state.get("roles"), dict)
        for role, caps in (state.get("roles") or {}).items():
            ok = ok and role in ROLES and isinstance(caps, dict) and all(
                _ID.match(k) and v in STATUS_WORDS for k, v in caps.items())
    except (ValueError, AttributeError, TypeError):
        ok = False
    if not ok:
        raise WatchError("the saved state in the issue is not readable; edit or delete that issue and run again")
    return state


def _state_comment(state: dict) -> str:
    return f"<!-- ajar-watch-state: {json.dumps(state, separators=(',', ':'), sort_keys=True)} -->"


# ---- text -------------------------------------------------------------------------------------

def _clean(text: str) -> str:
    """Text that comes from the repository's configuration, made harmless in Markdown: no control characters,
    no HTML, no mentions, no issue links."""
    text = "".join(ch for ch in str(text) if ch.isprintable())[:200]
    for raw, safe in (("&", "&amp;"), ("<", "&lt;"), (">", "&gt;"), ("@", "&#64;"), ("#", "&#35;"), ("`", "&#96;")):
        text = text.replace(raw, safe)
    return text


def _line(change: Change) -> str:
    before, after = STATUS_WORDS[change.before], STATUS_WORDS[change.after]
    return f"- {change.role.capitalize()}: {_clean(change.summary)} — was {before}, now {after}"


SECTIONS = (
    ("more", "More access than before"),
    ("less", "Less access than before"),
    ("not_read", "Could not be read this time (never counted as safe)"),
    ("read_again", "Could be read this time"),
)

FOOTER = (
    "This is what the Action's own token can see (`contents: read`). Settings only an admin can read show as "
    "NOT READ, and NOT READ is never counted as safe. For the full picture, an admin can run "
    "`ajar check OWNER/REPO` on their own machine.\n\n"
    "Ajar describes settings, not people: it does not say who changed something. The repository's audit "
    "log and history do."
)


def _counts(state: dict) -> str:
    parts = []
    for role in ROLES:
        values = list(state["roles"].get(role, {}).values())
        parts.append(f"{role.capitalize()}: " + ", ".join(
            f"{values.count(s)} {STATUS_WORDS[s].lower()}" for s in ("yes", "gated", "no", "unknown")
            if values.count(s)))
    return "\n".join(f"- {p}" for p in parts)


def render_changes(diff: Diff, run_url: str | None = None) -> str:
    out = ["What a role can do on this repository changed since the last check.", ""]
    for kind, heading in SECTIONS:
        items = [c for c in diff.changes if c.kind == kind]
        if items:
            out += [f"**{heading}**", *map(_line, items), ""]
    out.append(FOOTER.replace("OWNER/REPO", "this repository's name"))
    if run_url:
        out += ["", f"Run: {run_url}"]
    return "\n".join(out)


def render_body(state: dict, latest: str | None, run_url: str | None = None) -> str:
    """Issue body: the latest change (or the starting point), what a role can do now, and the saved state."""
    head = latest or ("Ajar watch recorded the starting point. This issue stays closed until what a role can do "
                      "changes; then it reopens with the difference.")
    return "\n".join([
        head, "", "**What each role can do now (count of capabilities):**", _counts(state), "",
        _state_comment(state)])


# ---- GitHub (issues of this repository only) --------------------------------------------------

class Gh:
    """`gh api` with the token in GH_TOKEN. Writes only to issues (and their comments) of `repo`."""

    def __init__(self, repo: str, run=subprocess.run):
        if not _REPO.match(repo or ""):
            raise WatchError("the repository must be OWNER/REPO")
        self.repo, self._run = repo, run
        self._writable = re.compile(rf"^repos/{re.escape(repo)}/issues(/\d+(/comments)?)?$")

    def _call(self, args: list, payload=None):
        done = self._run(["gh", "api", *args], input=None if payload is None else json.dumps(payload),
                         capture_output=True, text=True)
        if done.returncode != 0:
            raise WatchError(f"gh api failed: {(done.stderr or '').strip()[:300]}")
        return json.loads(done.stdout) if (done.stdout or "").strip() else None

    def issues(self) -> list:
        return self._call([f"repos/{self.repo}/issues?state=all&creator=github-actions%5Bbot%5D"
                           "&sort=created&direction=desc&per_page=100"]) or []

    def send(self, method: str, path: str, payload: dict):
        if not self._writable.match(path):
            raise WatchError("refused: this tool writes only to issues of the repository it runs in")
        return self._call(["-X", method, path, "--input", "-"], payload)


def find_issue(issues: list) -> dict | None:
    """Newest issue this Action opened (by the bot, not a pull request, exact title)."""
    for item in issues:
        if (isinstance(item, dict) and "pull_request" not in item and item.get("title") == TITLE
                and (item.get("user") or {}).get("login") == BOT_LOGIN):
            return item
    return None


def run_watch(result: dict, gh, run_url: str | None = None) -> tuple[str, Diff | None]:
    """The whole flow. Returns (outcome, diff): outcome is 'baseline', 'unchanged', 'refreshed' or 'changed'."""
    state, summaries = extract(result)
    issue = find_issue(gh.issues())
    base = f"repos/{gh.repo}/issues"
    if issue is None:
        made = gh.send("POST", base, {"title": TITLE, "body": render_body(state, None)})
        gh.send("PATCH", f"{base}/{made['number']}", {"state": "closed", "state_reason": "completed"})
        return "baseline", None
    old = parse_state(issue.get("body"))
    if old is None:
        raise WatchError("the Ajar watch issue has no saved state; edit or delete that issue and run again")
    diff = compare(old, state, summaries)
    path = f"{base}/{issue['number']}"
    if not diff.changed:
        if diff.refresh:  # a newer Ajar knows other capabilities: refresh quietly, say nothing
            gh.send("PATCH", path, {"body": render_body(state, _latest_text(issue))})
            return "refreshed", diff
        return "unchanged", diff
    text = render_changes(diff, run_url)
    gh.send("POST", f"{path}/comments", {"body": text})  # first: a failure here must not lose the difference
    gh.send("PATCH", path, {"body": render_body(state, text), "state": "open"})
    return "changed", diff


def _latest_text(issue: dict) -> str | None:
    body = issue.get("body") or ""
    head = body.split("\n\n**What each role can do now", 1)[0].strip()
    return head or None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="ajar_watch.py", description=__doc__.split("\n")[0])
    parser.add_argument("--result", required=True, help="file with the output of `ajar check --json`")
    parser.add_argument("--repo", required=True, help="OWNER/REPO the Action runs in")
    parser.add_argument("--run-url", default=None)
    args = parser.parse_args(argv)
    try:
        with open(args.result, encoding="utf-8") as handle:
            result = json.load(handle)
    except (OSError, ValueError):
        print("Ajar watch: the check printed no result; nothing was changed.", file=sys.stderr)
        return 1
    try:
        outcome, diff = run_watch(result, Gh(args.repo), args.run_url)
    except WatchError as err:
        print(f"Ajar watch: {err}", file=sys.stderr)
        return 1
    messages = {"baseline": "starting point recorded in a closed issue",
                "unchanged": "nothing changed; no issue touched",
                "refreshed": "nothing changed (Ajar knows other capabilities now); saved state refreshed",
                "changed": f"{len(diff.changes) if diff else 0} capability change(s); the issue was updated"}
    print(f"Ajar watch: {messages[outcome]}.")
    if outcome == "changed":
        for change in diff.changes:
            print(_line(change))
    return 0


if __name__ == "__main__":
    sys.exit(main())
