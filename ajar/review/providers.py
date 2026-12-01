"""One interface for every AI provider: the same task in, the same reply out.

A `Task` is provider-neutral (instructions, the request, a JSON schema). A provider turns it into one API
call and returns a `ProviderReply`. Failures come back as data, with fixed messages: an exception's text is
never passed along, so nothing from a request (the key included) can leak through an error.

The 3-AI panel: Claude (Anthropic), GPT (directly at OpenAI) and Gemini (through OpenRouter, pinned to Google AI
Studio or Google Vertex). An answer from another model or upstream provider is "model_mismatch": not analyzed.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .keyfile import OPENAI_KEY_NAME, OPENROUTER_KEY_NAME, KeyFileError, load_key, load_value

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
    served_by: str | None = None       # who served the call (OpenRouter: the upstream provider, e.g. Google AI Studio)
    reported_cost: float | None = None  # cost in US$ the API itself reported (OpenRouter), used instead of our table
    attempts: int = 1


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


# --- GPT (OpenAI, Responses API) and Gemini (through OpenRouter, chat completions) ---------------------------------
# Plain HTTPS with httpx (already a dependency of the anthropic SDK; only needed for live calls). Same Task in:
# the system text and the user text are sent unchanged; only the envelope differs (see docs/review-output.md).
# Retries: one more attempt only on a network error, a timeout or HTTP 5xx. A refusal or an answer out of format
# is a result and is never sent again.

OPENAI_API_URL = "https://api.openai.com/v1/responses"
OPENROUTER_API_URL = "https://openrouter.ai/api/v1/chat/completions"
HTTP_TIMEOUT = 600.0
MAX_ATTEMPTS = 2  # the first call plus at most one retry


class HttpFailure(Exception):
    def __init__(self, kind: str):
        super().__init__(kind)
        self.kind = kind


def _httpx_post(url: str, *, headers: dict, body: dict, timeout: float) -> tuple[int, dict | None, dict]:
    import httpx  # only needed for live calls
    try:
        response = httpx.post(url, headers=headers, json=body, timeout=timeout)
    except httpx.TimeoutException:
        raise HttpFailure("timeout") from None
    except httpx.HTTPError:
        raise HttpFailure("network") from None
    try:
        data = response.json()
    except ValueError:
        data = None
    keep = {k: response.headers[k] for k in ("x-request-id",) if k in response.headers}
    return response.status_code, data, keep


_HTTP_ERRORS = {
    400: ("bad_request", "rejected the request as invalid (HTTP 400)."),
    401: ("auth", "rejected the key (HTTP 401)."),
    402: ("payment", "refused the call: not enough prepaid credit (HTTP 402)."),
    403: ("permission", "refused this request (HTTP 403)."),
    404: ("not_found", "did not find the model, or no allowed provider can serve it (HTTP 404)."),
    413: ("too_large", "says the request is too large (HTTP 413)."),
    429: ("rate_limited", "rate limit was reached (HTTP 429). Try again later."),
}


class _HttpJsonProvider(Provider):
    """Shared part of the GPT and Gemini clients: key from the env file, one POST, fixed error messages."""
    key_name = ""
    api_url = ""
    label = ""

    def __init__(self, key_path: Path | None = None, post: Callable | None = None):
        self.key_path = key_path
        self.post = post or _httpx_post

    def configured(self) -> bool:
        try:
            load_value(self.key_name, self.key_path)
        except KeyFileError:
            return False
        return True

    def secrets(self) -> tuple:
        try:
            return (load_value(self.key_name, self.key_path),)
        except KeyFileError:
            return ()

    def body(self, task: Task) -> dict:
        raise NotImplementedError

    def parse(self, data: dict, request_id: str | None, attempts: int) -> ProviderReply:
        raise NotImplementedError

    def complete(self, task: Task) -> ProviderReply:
        try:
            key = load_value(self.key_name, self.key_path)
        except KeyFileError as exc:
            return ProviderReply(False, error_kind="no_key", error_message=str(exc))
        headers = {"Authorization": f"Bearer {key.reveal()}", "Content-Type": "application/json", **self.extra_headers()}
        del key
        body = self.body(task)
        last = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                status, data, meta = self.post(self.api_url, headers=headers, body=body, timeout=HTTP_TIMEOUT)
            except HttpFailure as exc:
                message = "did not answer in time." if exc.kind == "timeout" else "could not be reached. Check the connection."
                last = ProviderReply(False, error_kind="network", error_message=f"The {self.label} {message}",
                                     attempts=attempt)
                continue
            except Exception as exc:  # never pass an exception's text along
                return ProviderReply(False, error_kind="provider_error", attempts=attempt,
                                     error_message=f"The {self.label} call failed ({type(exc).__name__}).")
            request_id = meta.get("x-request-id") if isinstance(meta, dict) else None
            if status >= 500:
                last = ProviderReply(False, error_kind="server", attempts=attempt, request_id=request_id,
                                     error_message=f"The {self.label} had a server error (HTTP {status}).")
                continue
            if status != 200 or not isinstance(data, dict):
                kind, text = _HTTP_ERRORS.get(status, ("provider_error", f"call failed (HTTP {status})."))
                return ProviderReply(False, error_kind=kind, error_message=f"The {self.label} {text}",
                                     request_id=request_id, attempts=attempt)
            try:
                return self.parse(data, request_id, attempt)
            except (KeyError, TypeError, ValueError, AttributeError, IndexError):
                return ProviderReply(False, error_kind="bad_answer", attempts=attempt, request_id=request_id,
                                     billed=True, error_message=f"The {self.label} answer had an unexpected shape.")
        return last

    def extra_headers(self) -> dict:
        return {}

    def _mismatch(self, base: dict, got: str | None) -> ProviderReply:
        return ProviderReply(False, error_kind="model_mismatch", error_message=(
            f"The answer came from {got or 'an unknown model or provider'}, not from what was requested; counted as "
            "not analyzed by this model."), **base)


def _int(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


class OpenAIProvider(_HttpJsonProvider):
    """GPT-5.6 Sol, directly at OpenAI (Responses API, structured output with the same JSON schema)."""
    name = "gpt"
    model = "gpt-5.6-sol"
    key_name = OPENAI_KEY_NAME
    api_url = OPENAI_API_URL
    label = "OpenAI API"

    def body(self, task: Task) -> dict:
        return {"model": self.model, "instructions": task.system,
                "input": [{"role": "user", "content": task.user}],
                "max_output_tokens": task.max_tokens, "reasoning": {"effort": task.effort},
                "text": {"format": {"type": "json_schema", "name": f"ajar_{task.kind}", "schema": task.schema,
                                    "strict": True}},
                "store": False}

    def model_matches(self, got) -> bool:
        return isinstance(got, str) and bool(re.fullmatch(re.escape(self.model) + r"(-\d{4}-\d{2}-\d{2})?", got))

    def parse(self, data: dict, request_id, attempts) -> ProviderReply:
        raw = data.get("usage") or {}
        cached = _int((raw.get("input_tokens_details") or {}).get("cached_tokens"))
        usage = {"input_tokens": max(_int(raw.get("input_tokens")) - cached, 0),
                 "output_tokens": _int(raw.get("output_tokens")), "cache_creation_input_tokens": 0,
                 "cache_read_input_tokens": cached,
                 "reasoning_tokens": _int((raw.get("output_tokens_details") or {}).get("reasoning_tokens"))}
        got = data.get("model")
        status = data.get("status")
        base = dict(usage=usage, stop_reason=status, model=got, request_id=request_id, billed=True,
                    served_by="openai", attempts=attempts)
        if not self.model_matches(got):
            return self._mismatch(base, got)
        texts, refusals = [], []
        for item in data.get("output") or []:
            if item.get("type") != "message":
                continue
            for part in item.get("content") or []:
                if part.get("type") == "output_text":
                    texts.append(part.get("text") or "")
                elif part.get("type") == "refusal":
                    refusals.append(part.get("refusal") or "")
        reason = (data.get("incomplete_details") or {}).get("reason")
        if refusals or reason == "content_filter":
            return ProviderReply(False, error_kind="refusal",
                                 error_message="GPT declined this request" + (" (content filter)." if reason else "."),
                                 **{**base, "stop_reason": "refusal" if refusals else reason})
        if status == "incomplete" and reason == "max_output_tokens":
            return ProviderReply(False, error_kind="truncated", error_message="The answer was cut at max_output_tokens.",
                                 **{**base, "stop_reason": reason})
        return ProviderReply(True, text="".join(texts), **base)


GEMINI_UPSTREAMS = ("google-ai-studio", "google-vertex")  # OpenRouter provider slugs allowed for Gemini
GEMINI_SERVED_BY = ("Google AI Studio", "Google Vertex", "Google")  # names OpenRouter reports for them
# US$ per million tokens. OpenRouter endpoints page of google/gemini-4-argon, checked 2026-12-01 (Google doubled the
# price that day): google-ai-studio and google-vertex/global 4 / 20; their priority routes 7.2 / 36. The cap is the
# standard rate plus 10%: the standard endpoints can serve, priority stays out. The old cap (2.2 / 11, from the
# 2 / 10 and 2.20 / 11 rates of 2026-11-11) left no endpoint that could serve, and OpenRouter answered HTTP 404.
GEMINI_MAX_PRICE = {"prompt": 4.4, "completion": 22}


class OpenRouterGeminiProvider(_HttpJsonProvider):
    """Gemini 4 Argon through OpenRouter, pinned to Google AI Studio or Google Vertex, with fallbacks off."""
    name = "gemini"
    model = "google/gemini-4-argon"
    key_name = OPENROUTER_KEY_NAME
    api_url = OPENROUTER_API_URL
    label = "OpenRouter API"

    def extra_headers(self) -> dict:
        return {"X-Title": "Ajar"}

    def body(self, task: Task) -> dict:
        return {"model": self.model,
                "messages": [{"role": "system", "content": task.system}, {"role": "user", "content": task.user}],
                "max_tokens": task.max_tokens, "reasoning": {"effort": task.effort},
                "response_format": {"type": "json_schema", "json_schema": {
                    "name": f"ajar_{task.kind}", "strict": True, "schema": task.schema}},
                "provider": {"only": list(GEMINI_UPSTREAMS), "allow_fallbacks": False, "require_parameters": True,
                             "max_price": dict(GEMINI_MAX_PRICE)},
                "usage": {"include": True}}

    def model_matches(self, got) -> bool:
        return isinstance(got, str) and bool(re.fullmatch(re.escape(self.model) + r"(-\d[\w.]*)?", got))

    def parse(self, data: dict, request_id, attempts) -> ProviderReply:
        if data.get("error"):
            code = _int((data.get("error") or {}).get("code"))
            kind, text = _HTTP_ERRORS.get(code, ("server" if code >= 500 else "provider_error",
                                                 f"returned an error (code {code})."))
            return ProviderReply(False, error_kind=kind, error_message=f"The {self.label} {text}",
                                 request_id=data.get("id"), attempts=attempts)
        raw = data.get("usage") or {}
        cached = _int((raw.get("prompt_tokens_details") or {}).get("cached_tokens"))
        usage = {"input_tokens": max(_int(raw.get("prompt_tokens")) - cached, 0),
                 "output_tokens": _int(raw.get("completion_tokens")), "cache_creation_input_tokens": 0,
                 "cache_read_input_tokens": cached,
                 "reasoning_tokens": _int((raw.get("completion_tokens_details") or {}).get("reasoning_tokens"))}
        cost = raw.get("cost")
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        finish, native = choice.get("finish_reason"), choice.get("native_finish_reason")
        got, served = data.get("model"), data.get("provider")
        base = dict(usage=usage, stop_reason=native or finish, model=got, request_id=data.get("id"), billed=True,
                    served_by=served, reported_cost=float(cost) if isinstance(cost, (int, float)) else None,
                    attempts=attempts)
        if not self.model_matches(got) or served not in GEMINI_SERVED_BY:
            return self._mismatch(base, f"{got} via {served}")
        if message.get("refusal") or finish == "content_filter" or \
                str(native or "").upper() in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION"):
            return ProviderReply(False, error_kind="refusal",
                                 error_message=f"Gemini declined this request ({native or finish or 'refusal'}).", **base)
        if finish == "length" or str(native or "").upper() == "MAX_TOKENS":
            return ProviderReply(False, error_kind="truncated", error_message="The answer was cut at max_tokens.", **base)
        content = message.get("content")
        if isinstance(content, list):
            content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
        return ProviderReply(True, text=content or "", **base)


PROVIDERS = {"claude": ClaudeProvider, "gpt": OpenAIProvider, "gemini": OpenRouterGeminiProvider}
