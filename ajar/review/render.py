"""Terminal text for a request review, in English. Built only from the result returned by the core."""
from __future__ import annotations

import textwrap

from ..report import sanitize
from .signals import SIGNAL_TYPES

ATTENTION_TEXT = {
    "low": "LOW. Nothing in the request stands out.",
    "medium": "MEDIUM. Parts of this request deserve your attention.",
    "high": "HIGH. This request deserves your attention.",
}
# Signals about the shape of the request, not pressure: they ask the maintainer to look at the person's history.
# Only the text shown changes; the signal names and the prompt stay as they are.
CONTEXT_SIGNALS = frozenset({"role_escalation_request", "fast_access_without_history"})
CONTEXT_NOTE = "About the request, not pressure: check this person's history before granting it."


def attention_text(analysis: dict) -> str:
    if analysis["attention"] == "low" and analysis["signals"]:
        return "LOW. Only weak patterns, listed below; ordinary requests show them too."
    return ATTENTION_TEXT[analysis["attention"]]


def _wrap(text: str, indent: str, first: str | None = None) -> list[str]:
    first = indent if first is None else first
    return textwrap.wrap(sanitize(text), width=100, initial_indent=first, subsequent_indent=indent) or [first]


def render_review(result: dict) -> str:
    provider = result["provider"]
    how = "live call" if result["recording"]["live"] else "recorded answer"
    ref = result["source"].get("ref") or result["source"]["kind"]
    analysis = result["analysis"]
    lines = [sanitize(f"Request review: {ref} ({provider['name']}, {provider['model']}, {how})"),
             f"Attention: {attention_text(analysis)}", ""]
    if analysis["signals"]:
        lines.append("Patterns to look at (about the request, not the person):")
        for signal in analysis["signals"]:
            lines.append(f"  - {SIGNAL_TYPES[signal['type']]}")
            lines += _wrap(f"\"{signal['excerpt']}\"", "      ")
            lines += _wrap(signal["reason"], "      ")
            if signal["type"] in CONTEXT_SIGNALS:
                lines += _wrap(CONTEXT_NOTE, "      ")
    else:
        lines.append("No takeover patterns found in the request.")
    if analysis["looks_normal"]:
        lines += ["", "Looks normal:"] + [line for item in analysis["looks_normal"] for line in _wrap(item, "    ", "  - ")]
    if result["dropped_signals"]:
        lines += ["", f"{len(result['dropped_signals'])} signal(s) left out: their excerpt is not in the conversation."]
    lines += ["", *_wrap(result["notice"], "")]
    return "\n".join(lines)
