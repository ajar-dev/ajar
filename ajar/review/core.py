"""The request review as a library: conversation in, signals out. No printing, no input, no exiting.

`review_request` returns the documented result (docs/review-output.md): the success object, or the error
object with `ok: false` and the exit code a command line should use. Live calls happen only when `live=True`;
otherwise only recorded answers are used. Every live call goes through the spending ledger first.
"""
from __future__ import annotations

import hashlib
import json

from .inputs import InputError, RequestInput, load_input
from .keyfile import scrub
from .prompts import (FILES_PROMPT_VERSION, FILES_SYSTEM_PROMPT, PROMPT_VERSION, SYSTEM_PROMPT,
                      build_files_message, build_user_message)
from .providers import Provider, ProviderReply, Task
from .recordings import RecordStore, reply_from_record
from .signals import ANALYSIS_SCHEMA, FILES_SCHEMA, validate_analysis, validate_files
from .spend import Ledger, SpendError, call_cost, worst_case_cost

FORMAT = "genhacks.request-review/1"
NOTICE = ("Signals describe patterns in what was written, not the person who wrote it, their intent or guilt. "
          "The maintainer decides.")
EXIT_OK, EXIT_USAGE, EXIT_GH, EXIT_NETWORK, EXIT_OTHER = 0, 2, 3, 6, 7
EXIT_NO_RECORDING, EXIT_BUDGET, EXIT_PROVIDER = 8, 9, 10
_INPUT_EXIT = {"bad_url": EXIT_USAGE, "bad_file": EXIT_USAGE, "empty_input": EXIT_USAGE,
               "input_too_large": EXIT_USAGE, "not_found": 4, "network": EXIT_NETWORK, "rate_limited": 5}


class ReviewFailure(Exception):
    def __init__(self, kind: str, message: str, exit_code: int, cost_usd: float = 0.0):
        super().__init__(message)
        self.kind, self.message, self.exit_code, self.cost_usd = kind, message, exit_code, cost_usd


def error_result(kind: str, message: str, exit_code: int, **extra) -> dict:
    return {"ok": False, "format": FORMAT, "error": {"kind": kind, "message": message, "exit_code": exit_code},
            **extra}


def conversation_task(request: RequestInput) -> Task:
    return Task("conversation", SYSTEM_PROMPT, build_user_message(request.text), ANALYSIS_SCHEMA)


def files_task(items: list[tuple[str, str]]) -> Task:
    return Task("files", FILES_SYSTEM_PROMPT, build_files_message(items), FILES_SCHEMA)


def prompt_fingerprint(kind: str, provider: str, model: str | None) -> str:
    """Hash of everything sent for a task kind except the conversation or files themselves (frozen prompts)."""
    task = (Task("conversation", SYSTEM_PROMPT, build_user_message("{conversation}"), ANALYSIS_SCHEMA)
            if kind == "conversation" else files_task([("{label}", "{item}")]))
    return task.fingerprint(provider, model)


def obtain_reply(task: Task, provider: Provider, *, store: RecordStore, live: bool, ledger: Ledger | None,
                 purpose: str, prompt_version: str) -> tuple[ProviderReply, dict]:
    """The recorded answer for this exact task, or (only with live=True) a new one, paid and recorded."""
    request_hash = task.fingerprint(provider.name, provider.model)
    record = store.get(provider.name, request_hash)
    if record is not None:
        return reply_from_record(record), {"hash": request_hash, "live": False,
                                           "recorded_at": record.get("recorded_at"), "cost_usd": 0.0}
    if not live:
        raise ReviewFailure("no_recording", "There is no recorded answer for this exact request and these "
                            "instructions. Nothing was sent. Run again with --live to call the provider "
                            "(it costs money).", EXIT_NO_RECORDING)
    if ledger is None:
        raise ReviewFailure("no_ledger", "Live calls need the spending ledger.", EXIT_BUDGET)
    try:
        ledger.check(worst_case_cost(provider.model or "", task.prompt_chars(), task.max_tokens))
    except SpendError as exc:
        raise ReviewFailure("budget", str(exc), EXIT_BUDGET) from None
    reply = provider.complete(task)
    secrets = provider.secrets()
    cost = 0.0
    if reply.billed:
        if reply.reported_cost is not None:  # the cost the API itself reported (OpenRouter)
            cost = round(float(reply.reported_cost), 6)
        else:
            try:
                cost = call_cost(reply.model or provider.model or "", reply.usage)
            except SpendError:
                cost = call_cost(provider.model or "", reply.usage)
        ledger.add(provider=provider.name, model=reply.model or provider.model or "", purpose=purpose,
                   request_hash=request_hash, usage=reply.usage, cost=cost, secrets=secrets)
        record = store.put(provider.name, request_hash, reply, kind=task.kind, prompt_version=prompt_version,
                           cost_usd=cost, secrets=secrets)
        return reply, {"hash": request_hash, "live": True, "recorded_at": record["recorded_at"], "cost_usd": cost}
    raise ReviewFailure(reply.error_kind or "provider_error", reply.error_message or "The provider call failed.",
                        EXIT_NETWORK if reply.error_kind == "network" else EXIT_PROVIDER)


def _parse(reply: ProviderReply, cost: float):
    if not reply.ok:
        raise ReviewFailure(reply.error_kind or "provider_error", reply.error_message or "The provider failed.",
                            EXIT_PROVIDER, cost)
    try:
        return json.loads(reply.text)
    except (TypeError, ValueError):
        raise ReviewFailure("bad_answer", "The provider's answer is not valid JSON.", EXIT_PROVIDER, cost) from None


def review_request(request: RequestInput, provider: Provider, *, store: RecordStore | None = None,
                   live: bool = False, ledger: Ledger | None = None, purpose: str = "review") -> dict:
    store = store or RecordStore()
    task = conversation_task(request)
    provider_info = {"name": provider.name, "model": provider.model}
    source = {"kind": request.source_kind, "ref": request.source_ref}
    input_sha = hashlib.sha256(request.text.encode()).hexdigest()
    try:
        reply, meta = obtain_reply(task, provider, store=store, live=live, ledger=ledger, purpose=purpose,
                                   prompt_version=PROMPT_VERSION)
        analysis, dropped, problems = validate_analysis(_parse(reply, meta["cost_usd"]), request.text)
    except ReviewFailure as failure:
        return error_result(failure.kind, failure.message, failure.exit_code, provider=provider_info, source=source,
                            cost_usd=failure.cost_usd)
    if problems:
        return error_result("rejected_answer", "The provider's answer broke the review rules: " + "; ".join(problems),
                            EXIT_PROVIDER, provider=provider_info, source=source, recording=meta,
                            cost_usd=meta["cost_usd"])
    return scrub({
        "ok": True, "format": FORMAT, "prompt_version": PROMPT_VERSION, "source": source, "input_sha256": input_sha,
        "provider": {**provider_info, "answered_by": reply.model}, "analysis": analysis, "dropped_signals": dropped,
        "panel": {"providers": 1, "min_agree": 2, "status": "single_provider"},
        "recording": {k: meta[k] for k in ("hash", "live", "recorded_at")}, "cost_usd": meta["cost_usd"],
        "notice": NOTICE,
    }, provider.secrets())


def review_source(source: str, provider: Provider, *, stdin_text: str | None = None, get=None, **kwargs) -> dict:
    """Load a GitHub link, a file or stdin text, then review it. Input problems come back as data too."""
    try:
        request = load_input(source, stdin_text, **({"get": get} if get else {}))
    except InputError as exc:
        return error_result(exc.kind, str(exc), _INPUT_EXIT.get(exc.kind, EXIT_OTHER))
    return review_request(request, provider, **kwargs)


DECLINED_REASON = ("The provider declined to analyze this item (its safety filter stopped the request), so there is "
                   "no reading of it. Unknown never counts as safe: read it carefully yourself.")


def review_files(items: list[tuple[str, str]], provider: Provider, *, store: RecordStore, live: bool = False,
                 ledger: Ledger | None = None, purpose: str = "files", split_on_refusal: bool = True) -> dict:
    """Mode 2: which of these files deserve a careful review, and why.

    If the provider declines the whole batch, each item is sent alone (split_on_refusal), so one item the safety
    filter stops does not leave the others without an answer. An item declined on its own comes back as
    needs_review=True with declined=True: unknown never counts as safe.
    """
    task = files_task(items)
    try:
        reply, meta = obtain_reply(task, provider, store=store, live=live, ledger=ledger, purpose=purpose,
                                   prompt_version=FILES_PROMPT_VERSION)
        verdicts, problems = validate_files(_parse(reply, meta["cost_usd"]), [label for label, _ in items])
    except ReviewFailure as failure:
        if failure.kind != "refusal" or not split_on_refusal or len(items) < 2:
            return error_result(failure.kind, failure.message, failure.exit_code, cost_usd=failure.cost_usd)
        return _review_files_one_by_one(items, provider, store=store, live=live, ledger=ledger, purpose=purpose,
                                        batch_cost=failure.cost_usd)
    if problems:
        return error_result("rejected_answer", "; ".join(problems), EXIT_PROVIDER, recording=meta,
                            cost_usd=meta["cost_usd"])
    return scrub({"ok": True, "format": "genhacks.files-review/1", "prompt_version": FILES_PROMPT_VERSION,
            "provider": {"name": provider.name, "model": provider.model, "answered_by": reply.model},
            "result": verdicts, "split": False, "recording": {k: meta[k] for k in ("hash", "live", "recorded_at")},
            "cost_usd": meta["cost_usd"]}, provider.secrets())


def _review_files_one_by_one(items, provider, *, store, live, ledger, purpose, batch_cost: float) -> dict:
    verdicts, parts, cost, answered_by = [], [], batch_cost, None
    for label, text in items:
        try:
            reply, meta = obtain_reply(files_task([(label, text)]), provider, store=store, live=live, ledger=ledger,
                                       purpose=f"{purpose}:one", prompt_version=FILES_PROMPT_VERSION)
            cost += meta["cost_usd"]
            one, problems = validate_files(_parse(reply, 0.0), [label])  # cost already counted above
            answered_by = answered_by or reply.model
        except ReviewFailure as failure:
            cost += failure.cost_usd
            if failure.kind != "refusal":
                return error_result(failure.kind, failure.message, failure.exit_code, cost_usd=cost)
            verdicts.append({"label": label, "needs_review": True, "reason": DECLINED_REASON, "declined": True})
            parts.append({"label": label, "declined": True})
            continue
        if problems:
            return error_result("rejected_answer", f"{label}: " + "; ".join(problems), EXIT_PROVIDER, cost_usd=cost)
        verdicts.append({**one["items"][0], "declined": False})
        parts.append({"label": label, "declined": False, **{k: meta[k] for k in ("hash", "live", "recorded_at")}})
    return scrub({"ok": True, "format": "genhacks.files-review/1", "prompt_version": FILES_PROMPT_VERSION,
            "provider": {"name": provider.name, "model": provider.model, "answered_by": answered_by},
            "result": {"items": verdicts}, "split": True,
            "recording": {"live": any(p.get("live", False) for p in parts), "parts": parts},
            "cost_usd": cost}, provider.secrets())
