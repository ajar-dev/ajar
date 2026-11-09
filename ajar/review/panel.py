"""The 3-AI panel rule: a signal type is shown only if at least `min_agree` providers report it.

Works on the success results of `review_request` from different providers. With fewer answers than
`min_agree`, nothing is combined: the panel says so instead of showing one provider as if it were a consensus.
"""
from __future__ import annotations

from .signals import ATTENTION_LEVELS, SIGNAL_TYPES

MIN_AGREE = 2


def combine(results: list[dict], min_agree: int = MIN_AGREE) -> dict:
    answered = [r for r in results if r.get("ok")]
    providers = [r["provider"]["name"] for r in answered]
    if len(answered) < min_agree:
        return {"status": "not_enough_answers", "providers": providers, "min_agree": min_agree,
                "signals": [], "attention": None}
    signals = []
    for signal_type in SIGNAL_TYPES:
        reports = [{"provider": r["provider"]["name"], **s} for r in answered
                   for s in r["analysis"]["signals"] if s["type"] == signal_type]
        agreeing = sorted({rep["provider"] for rep in reports})
        if len(agreeing) >= min_agree:
            signals.append({"type": signal_type, "providers": agreeing,
                            "evidence": [{k: rep[k] for k in ("provider", "excerpt", "reason")} for rep in reports]})
    # The highest level that at least `min_agree` providers reach.
    levels = sorted((ATTENTION_LEVELS.index(r["analysis"]["attention"]) for r in answered), reverse=True)
    attention = ATTENTION_LEVELS[levels[min_agree - 1]]
    return {"status": "combined", "providers": providers, "min_agree": min_agree, "signals": signals,
            "attention": attention}
