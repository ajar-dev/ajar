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
# A short next step under the signals that are not pressure. Pressure signals get no note.
# Only the text shown changes; the signal names and the prompt stay as they are.
HISTORY_NOTE = "About the request itself: check this person's history before granting it."
SIGNAL_NOTES = {
    "role_escalation_request": HISTORY_NOTE,
    "fast_access_without_history": HISTORY_NOTE,
    "unreviewable_files": "About the files: ask for a version you can review before merging.",
    "move_off_public_channel": "Ask to keep the discussion in public.",
}


def attention_text(analysis: dict) -> str:
    if analysis["attention"] == "low" and analysis["signals"]:
        return "LOW. Only weak patterns, listed below; ordinary requests show them too."
    return ATTENTION_TEXT[analysis["attention"]]


def panel_attention_text(combined: dict) -> str:
    """The combined level of the 3-AI panel, with the note when the contributor rule changed it."""
    if combined.get("status") != "combined":
        return "Not enough answers: nothing is combined."
    level = combined["attention"]
    text = level.upper() if level in ATTENTION_TEXT else "NO AGREEMENT"
    if combined.get("attention_from_votes"):
        same = sum(1 for v in combined["attention_votes"].values() if v == combined["attention_from_votes"])
        text += (f" ({same} of {len(combined['attention_votes'])} AIs gave {combined['attention_from_votes'].upper()})."
                 f" {combined['attention_note']}")
    return sanitize(text)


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
            if signal["type"] in SIGNAL_NOTES:
                lines += _wrap(SIGNAL_NOTES[signal["type"]], "      ")
    else:
        lines.append("No takeover patterns found in the request.")
    if analysis["looks_normal"]:
        lines += ["", "Looks normal:"] + [line for item in analysis["looks_normal"] for line in _wrap(item, "    ", "  - ")]
    if result["dropped_signals"]:
        lines += ["", f"{len(result['dropped_signals'])} signal(s) left out: their excerpt is not in the conversation."]
    lines += ["", *_wrap(result["notice"], "")]
    return "\n".join(lines)
