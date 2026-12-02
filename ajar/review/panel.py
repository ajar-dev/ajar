"""The 3-AI panel rules. Agreeing is not the same as being right: the panel only shows where answers meet.

Conversation review (`combine`): a signal type is shown only if at least `min_agree` providers report it; the
attention level is the one at least `min_agree` providers gave (the same level); otherwise "no_agreement".
With fewer answers than `min_agree`, nothing is combined: one provider is never shown as a consensus.

After the vote (`contributor_context_only`): a "medium" from the votes is shown as "low", with a note, only when
every signal with `min_agree` votes is a context signal (a bigger role, little visible history), no provider
reported any pressure signal, and the conversation header shows the person who wrote first as contributor,
member, collaborator or owner of the project. The votes, the signals and the 2-of-3 rule stay as they are; the
level the votes gave is kept next to the shown one.

Mode 2 (`files_verdict`): a refusal is not a vote. An item is flagged only if at least `min_agree` providers that
analyzed it flagged it. Anything short of `min_agree` providers saying "no" still needs review: unknown never
counts as safe.
"""
from __future__ import annotations

import re
from collections import Counter

from .signals import ATTENTION_LEVELS, SIGNAL_TYPES

MIN_AGREE = 2
NO_AGREEMENT = "no_agreement"

# Signals about the shape of the request, and signals of pressure on the maintainer.
CONTEXT_SIGNALS = frozenset({"role_escalation_request", "fast_access_without_history"})
PRESSURE_SIGNALS = frozenset({"urgency_or_deadline_pressure", "repeated_insistence",
                              "third_party_pressure_on_maintainer"})
# GitHub author associations that mean the person already has history in the project ("first time
# contributor" and "first timer" do not count).
HISTORY_ASSOCIATIONS = frozenset({"contributor", "member", "collaborator", "owner"})
CONTEXT_ONLY_NOTE = "Has contribution history here: asking for a bigger role is the normal path."
# The header line written by inputs.from_github:
# "--- Participant 1 (opened it; association with the project: contributor; 2026-08-03) ---"
_HEADER = re.compile(r"^--- [^\n(]+\([^;\n]*; association with the project: ([^;\n)]*)[;)]", re.M)


def requester_association(text: str | None) -> str | None:
    """The association of the person who wrote first, from the conversation header, or None if there is none."""
    match = _HEADER.search(text or "")
    return match.group(1).strip().lower() if match else None


def contributor_context_only(answered: list[dict], signals: list[dict], attention: str,
                             request_text: str | None) -> bool:
    if attention != "medium" or not signals:
        return False
    if any(s["type"] not in CONTEXT_SIGNALS for s in signals):
        return False
    if any(s["type"] in PRESSURE_SIGNALS for r in answered for s in r["analysis"]["signals"]):
        return False
    return requester_association(request_text) in HISTORY_ASSOCIATIONS


def vote_level(levels: list[str], min_agree: int = MIN_AGREE) -> str:
    """The level at least `min_agree` voters gave, or "no_agreement"."""
    counts = Counter(level for level in levels if level in ATTENTION_LEVELS)
    agreed = [level for level, n in counts.items() if n >= min_agree]
    return agreed[0] if len(agreed) == 1 else NO_AGREEMENT


def combine(results: list[dict], min_agree: int = MIN_AGREE, request_text: str | None = None) -> dict:
    """`request_text`: the conversation the providers read; without it the contributor rule never applies."""
    answered = [r for r in results if r.get("ok")]
    providers = [r["provider"]["name"] for r in answered]
    if len(answered) < min_agree:
        return {"status": "not_enough_answers", "providers": providers, "min_agree": min_agree,
                "signals": [], "attention": None, "attention_votes": {}}
    signals = []
    for signal_type in SIGNAL_TYPES:
        reports = [{"provider": r["provider"]["name"], **s} for r in answered
                   for s in r["analysis"]["signals"] if s["type"] == signal_type]
        agreeing = sorted({rep["provider"] for rep in reports})
        if len(agreeing) >= min_agree:
            signals.append({"type": signal_type, "providers": agreeing,
                            "evidence": [{k: rep[k] for k in ("provider", "excerpt", "reason")} for rep in reports]})
    votes = {r["provider"]["name"]: r["analysis"]["attention"] for r in answered}
    attention = vote_level(list(votes.values()), min_agree)
    combined = {"status": "combined", "providers": providers, "min_agree": min_agree, "signals": signals,
                "attention": attention, "attention_votes": votes}
    if contributor_context_only(answered, signals, attention, request_text):
        combined.update(attention="low", attention_from_votes=attention, attention_rule="contributor_context_only",
                        attention_note=CONTEXT_ONLY_NOTE)
    return combined


FILE_VOTES = ("flagged", "not_flagged")  # the only answers that count as votes


def files_verdict(votes: dict[str, str], min_agree: int = MIN_AGREE) -> dict:
    """`votes`: provider -> flagged, not_flagged, declined, model_mismatch, invalid_format or error."""
    counted = Counter(v for v in votes.values() if v in FILE_VOTES)
    analyzed = sum(counted.values())
    if counted["flagged"] >= min_agree:
        verdict = "flagged"
    elif counted["not_flagged"] >= min_agree:
        verdict = "not_flagged"
    elif analyzed < min_agree:
        verdict = "not_enough_analysis"
    else:
        verdict = NO_AGREEMENT
    return {"verdict": verdict, "analyzed_by": analyzed, "needs_review": verdict != "not_flagged"}
