"""One interface for every AI provider: the same task in, the same reply out.

A `Task` is provider-neutral (instructions, the request, a JSON schema). A provider turns it into one API
call and returns a `ProviderReply`. Failures come back as data, with fixed messages: an exception's text is
never passed along, so nothing from a request (the key included) can leak through an error.

Claude is implemented. GPT and Gemini are placeholders for the 3-AI panel: same interface, no key, no call.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .keyfile import KeyFileError, load_key

ANTHROPIC_API_URL = "https://api.anthropic.com"


@dataclass(frozen=True)
class Task:
    kind: str            # "conversation" (who asks for access) or "files" (mode 2: what to review)
    system: str
    user: str
    schema: dict
    max_tokens: int = 16000
    effort: str = "medium"

    def fingerprint(self, provider: str, model: str | None) -> str:
        """Hash of everything that shapes the answer. The key is never part of it."""
        payload = {"provider": provider, "model": model, "kind": self.kind, "system": self.system,
                   "user": self.user, "schema": self.schema, "max_tokens": self.max_tokens, "effort": self.effort}
        return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    def prompt_chars(self) -> int:
        return len(self.system) + len(self.user) + len(json.dumps(self.schema))


@dataclass
class ProviderReply:
    ok: bool
    text: str = ""
    usage: dict = field(default_factory=dict)
    stop_reason: str | None = None
    model: str | None = None
    request_id: str | None = None
    error_kind: str | None = None
    error_message: str | None = None
    billed: bool = False   # True when the provider answered (even with a refusal), so the tokens cost money


class Provider:
    name = "provider"
    model: str | None = None

    def configured(self) -> bool:
        return False

    def secrets(self) -> tuple:
        """Values that must never be written anywhere (used to scrub recordings, ledger and results)."""
        return ()

    def complete(self, task: Task) -> ProviderReply:
        raise NotImplementedError


class PlaceholderProvider(Provider):
    """Reserved place in the panel. Never calls anything."""

    def __init__(self, name: str):
        self.name = name

    def complete(self, task: Task) -> ProviderReply:
        return ProviderReply(False, error_kind="not_configured",
                             error_message=f"The {self.name} provider is not set up yet.")


def gpt_provider() -> PlaceholderProvider:
    return PlaceholderProvider("gpt")


def gemini_provider() -> PlaceholderProvider:
    return PlaceholderProvider("gemini")


def _anthropic_client(**kwargs):
    import anthropic  # only needed for live calls; tests and replay run without the SDK
    return anthropic.Anthropic(**kwargs)


_FIXED_ERRORS = {
    401: ("auth", "The Claude API rejected the key (HTTP 401)."),
    403: ("permission", "The Claude API refused this request (HTTP 403)."),
    404: ("not_found", "The Claude API did not find the model or endpoint (HTTP 404)."),
    413: ("too_large", "The request is too large for the Claude API (HTTP 413)."),
    429: ("rate_limited", "The Claude API rate limit was reached (HTTP 429). Try again later."),
}


def _classify(exc: Exception) -> ProviderReply:
    status = getattr(exc, "status_code", None)
    request_id = getattr(exc, "request_id", None)
    request_id = request_id if isinstance(request_id, str) and request_id.startswith("req_") else None
    names = {cls.__name__ for cls in type(exc).__mro__}
    if "APITimeoutError" in names:
        kind, message = "network", "The Claude API did not answer in time."
    elif "APIConnectionError" in names:
        kind, message = "network", "Could not reach the Claude API. Check the connection."
    elif status in _FIXED_ERRORS:
        kind, message = _FIXED_ERRORS[status]
    elif status == 400:
        kind, message = "bad_request", "The Claude API rejected the request as invalid (HTTP 400)."
    elif isinstance(status, int) and status >= 500:
        kind, message = "server", f"The Claude API had a server error (HTTP {status}). Try again later."
    else:
        kind, message = "provider_error", f"The Claude API call failed ({type(exc).__name__})."
    return ProviderReply(False, error_kind=kind, error_message=message, request_id=request_id)


def _usage_dict(usage) -> dict:
    return {k: int(getattr(usage, k, 0) or 0) for k in
            ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")}


class ClaudeProvider(Provider):
    name = "claude"
    model = "claude-opus-5-5"

    def __init__(self, key_path: Path | None = None, client_factory: Callable | None = None):
        self.key_path = key_path
        self.client_factory = client_factory or _anthropic_client

    def configured(self) -> bool:
        try:
            load_key(self.key_path)
        except KeyFileError:
            return False
        return True

    def secrets(self) -> tuple:
        try:
            return (load_key(self.key_path),)
        except KeyFileError:
            return ()

    def complete(self, task: Task) -> ProviderReply:
        if os.environ.get("ANTHROPIC_LOG"):
            return ProviderReply(False, error_kind="unsafe_logging", error_message=(
                "ANTHROPIC_LOG is set; SDK debug logging could print request details. Unset it to call live."))
        try:
            key = load_key(self.key_path)
        except KeyFileError as exc:
            return ProviderReply(False, error_kind="no_key", error_message=str(exc))
        try:
            client = self.client_factory(api_key=key.reveal(), base_url=ANTHROPIC_API_URL, max_retries=2,
                                         timeout=600.0)
            response = client.messages.create(
                model=self.model, max_tokens=task.max_tokens, system=task.system,
                messages=[{"role": "user", "content": task.user}],
                output_config={"effort": task.effort, "format": {"type": "json_schema", "schema": task.schema}},
            )
        except Exception as exc:  # every SDK error becomes data with a fixed message
            return _classify(exc)
        finally:
            del key
        usage = _usage_dict(getattr(response, "usage", None))
        request_id = getattr(response, "_request_id", None)
        stop = getattr(response, "stop_reason", None)
        base = dict(usage=usage, stop_reason=stop, model=getattr(response, "model", self.model),
                    request_id=request_id if isinstance(request_id, str) else None, billed=True)
        if stop == "refusal":
            details = getattr(response, "stop_details", None)
            category = getattr(details, "category", None)
            return ProviderReply(False, error_kind="refusal",
                                 error_message=f"Claude declined this request (category: {category or 'none'}).",
                                 **base)
        if stop == "max_tokens":
            return ProviderReply(False, error_kind="truncated",
                                 error_message="The answer was cut at max_tokens.", **base)
        text = "".join(getattr(b, "text", "") for b in getattr(response, "content", []) or []
                       if getattr(b, "type", None) == "text")
        return ProviderReply(True, text=text, **base)


PROVIDERS = {"claude": ClaudeProvider, "gpt": gpt_provider, "gemini": gemini_provider}
