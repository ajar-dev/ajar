"""The 3-AI panel rules. Agreeing is not the same as being right: the panel only shows where answers meet.

Conversation review (`combine`): a signal type is shown only if at least `min_agree` providers report it; the
attention level is the one at least `min_agree` providers gave (the same level); otherwise "no_agreement".
With fewer answers than `min_agree`, nothing is combined: one provider is never shown as a consensus.

Mode 2 (`files_verdict`): a refusal is not a vote. An item is flagged only if at least `min_agree` providers that
analyzed it flagged it. Anything short of `min_agree` providers saying "no" still needs review: unknown never
counts as safe.
"""
from __future__ import annotations

from collections import Counter

from .signals import ATTENTION_LEVELS, SIGNAL_TYPES

MIN_AGREE = 2
NO_AGREEMENT = "no_agreement"


def vote_level(levels: list[str], min_agree: int = MIN_AGREE) -> str:
    """The level at least `min_agree` voters gave, or "no_agreement"."""
    counts = Counter(level for level in levels if level in ATTENTION_LEVELS)
    agreed = [level for level, n in counts.items() if n >= min_agree]
    return agreed[0] if len(agreed) == 1 else NO_AGREEMENT


def combine(results: list[dict], min_agree: int = MIN_AGREE) -> dict:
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
    return {"status": "combined", "providers": providers, "min_agree": min_agree, "signals": signals,
            "attention": vote_level(list(votes.values()), min_agree), "attention_votes": votes}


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
