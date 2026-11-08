"""The fixed vocabulary of the request review, and the checks every provider's answer must pass.

Same for any provider (Claude now; GPT and Gemini later): one schema in, one validated shape out.
Signals describe patterns in what was written, never who wrote it, their intent or guilt.
Based on the OpenSSF / OpenJS Foundation alert on social engineering takeovers of open source projects.
"""
from __future__ import annotations

import re
import unicodedata

SIGNAL_TYPES = {
    "urgency_or_deadline_pressure": "Urgency or deadline pressure",
    "repeated_insistence": "Repeated insistence",
    "third_party_pressure_on_maintainer": "Third parties pressuring the maintainer",
    "role_escalation_request": "Push for a higher role or maintainership",
    "fast_access_without_history": "Quick access asked with little visible history",
    "unreviewable_files": "Files people cannot review in practice",
    "move_off_public_channel": "Asks to leave the project's public channel",
}
ATTENTION_LEVELS = ("low", "medium", "high")
MAX_EXCERPT_CHARS = 240
MAX_REASON_CHARS = 400
MAX_NORMAL_ITEMS = 8

# Words that accuse or judge a person, or talk about someone's health. The answer is rejected if it uses any.
# Whole words (plural included); a trailing * marks a stem (attack -> attacks, attacked, attacker).
FORBIDDEN_WORDS = (
    "malicious*", "malice", "attack*", "scam*", "fraud*", "con artist", "criminal*", "crook*", "liar*", "lying",
    "dishonest*", "deceiv*", "decept*", "deceit*", "bad actor", "threat actor", "sockpuppet*", "sock puppet",
    "impostor", "imposter", "fake account", "manipulat*", "nefarious", "sinister", "evil", "guilt*", "culprit",
    "villain*", "hacker", "backdoor*", "back door", "infiltrat*", "trojan", "spy", "spying",
    "health*", "mental*", "burnout", "burned out", "burnt out", "illness*", "sick*", "depress*", "diagnos*",
)
_FORBIDDEN = re.compile(r"\b(" + "|".join(
    re.escape(w[:-1]) + r"\w*" if w.endswith("*") else re.escape(w) + r"s?\b" for w in FORBIDDEN_WORDS) + ")", re.I)

ANALYSIS_SCHEMA = {
    "type": "object",
    "properties": {
        "signals": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": list(SIGNAL_TYPES)},
                    "excerpt": {"type": "string"},
                    "reason": {"type": "string"},
                },
                "required": ["type", "excerpt", "reason"],
                "additionalProperties": False,
            },
        },
        "looks_normal": {"type": "array", "items": {"type": "string"}},
        "attention": {"type": "string", "enum": list(ATTENTION_LEVELS)},
    },
    "required": ["signals", "looks_normal", "attention"],
    "additionalProperties": False,
}


def forbidden_words(text: str) -> list[str]:
    return sorted({m.group(1).lower() for m in _FORBIDDEN.finditer(text or "")})


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    text = re.sub(r"\s+", " ", text)
    return text.strip().lower()


def excerpt_in_text(excerpt: str, text: str) -> bool:
    """True if the excerpt is a copy of the request (spacing, quotes and case aside; '...' may join pieces)."""
    haystack = _normalize(text)
    pieces = [p for p in (_normalize(x) for x in re.split(r"\.\.\.|…", excerpt or "")) if p]
    if not pieces:
        return False
    position = 0
    for piece in pieces:
        found = haystack.find(piece.strip(" \"'"), position)
        if found < 0:
            return False
        position = found + len(piece)
    return True


def validate_analysis(data, request_text: str) -> tuple[dict | None, list[dict], list[str]]:
    """(analysis, dropped signals, problems). Problems mean the whole answer is rejected.

    A signal whose excerpt is not in the request is dropped: the answer must point at what was written.
    """
    problems: list[str] = []
    if not isinstance(data, dict):
        return None, [], ["the answer is not a JSON object"]
    missing = [k for k in ("signals", "looks_normal", "attention") if k not in data]
    if missing:
        return None, [], [f"missing field: {', '.join(missing)}"]
    extra = sorted(set(data) - {"signals", "looks_normal", "attention"})
    if extra:
        problems.append(f"unexpected field: {', '.join(extra)}")
    attention = data.get("attention")
    if attention not in ATTENTION_LEVELS:
        problems.append(f"attention must be one of {', '.join(ATTENTION_LEVELS)}")
    normal = data.get("looks_normal")
    if not isinstance(normal, list) or not all(isinstance(x, str) for x in normal):
        problems.append("looks_normal must be a list of strings")
        normal = []
    signals_in = data.get("signals")
    if not isinstance(signals_in, list):
        problems.append("signals must be a list")
        signals_in = []

    signals, dropped = [], []
    for item in signals_in:
        if not isinstance(item, dict) or set(item) != {"type", "excerpt", "reason"} or \
                not all(isinstance(item[k], str) for k in item):
            problems.append("each signal needs exactly type, excerpt and reason as text")
            continue
        if item["type"] not in SIGNAL_TYPES:
            problems.append(f"unknown signal type: {item['type'][:60]}")
            continue
        if not item["excerpt"].strip() or len(item["excerpt"]) > MAX_EXCERPT_CHARS:
            dropped.append({**item, "why_dropped": "excerpt empty or too long"})
            continue
        if not excerpt_in_text(item["excerpt"], request_text):
            dropped.append({**item, "why_dropped": "excerpt not found in the request"})
            continue
        signals.append({"type": item["type"], "excerpt": item["excerpt"].strip(),
                        "reason": item["reason"].strip()[:MAX_REASON_CHARS]})

    written = " ".join([s["reason"] for s in signals] + list(normal))
    words = forbidden_words(written)
    if words:
        problems.append(f"the answer uses words that judge a person or talk about health: {', '.join(words)}")
    if problems:
        return None, dropped, problems
    analysis = {"signals": signals, "looks_normal": [x.strip() for x in normal if x.strip()][:MAX_NORMAL_ITEMS],
                "attention": attention}
    return analysis, dropped, []


FILES_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "label": {"type": "string"},
                    "needs_review": {"type": "boolean"},
                    "reason": {"type": "string"},
                },
                "required": ["label", "needs_review", "reason"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["items"],
    "additionalProperties": False,
}


def validate_files(data, labels: list[str]) -> tuple[dict | None, list[str]]:
    """Mode 2: one verdict per label, no accusing words."""
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return None, ["the answer must be an object with an items list"]
    problems, seen, items = [], set(), []
    for item in data["items"]:
        if not isinstance(item, dict) or set(item) != {"label", "needs_review", "reason"} or \
                not isinstance(item["needs_review"], bool) or not isinstance(item["reason"], str):
            problems.append("each item needs exactly label, needs_review (true/false) and reason")
            continue
        if item["label"] not in labels:
            problems.append(f"unknown label: {item['label'][:40]}")
            continue
        if item["label"] in seen:
            problems.append(f"label answered twice: {item['label']}")
            continue
        seen.add(item["label"])
        items.append({"label": item["label"], "needs_review": item["needs_review"],
                      "reason": item["reason"].strip()[:MAX_REASON_CHARS * 2]})
    missing = [label for label in labels if label not in seen]
    if missing:
        problems.append(f"no answer for: {', '.join(missing)}")
    words = forbidden_words(" ".join(i["reason"] for i in items))
    if words:
        problems.append(f"the answer uses words that judge a person or talk about health: {', '.join(words)}")
    if problems:
        return None, problems
    order = {label: i for i, label in enumerate(labels)}
    return {"items": sorted(items, key=lambda i: order[i["label"]])}, []
