"""Spending control for live calls: price per call from its tokens, a ledger outside the repository, a hard stop.

The ledger lives in ~/.config/genhacks/gastos.json. A live call is refused before it is made if the total
already spent plus the worst case of that call (estimated input + all of max_tokens as output) would pass
the limit. An unreadable ledger also refuses: unknown spending never counts as safe.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

from .keyfile import CONFIG_DIR, scrub, write_private

DEFAULT_LEDGER = CONFIG_DIR / "gastos.json"
LEDGER_DIR = CONFIG_DIR
LIMIT_USD = 40.0

# US$ per million tokens. Source: Anthropic pricing, cached in the claude-api reference on 2026-10-06.
# Cache writes use the 5-minute rate (1.25x input). Thinking tokens are billed as output.
PRICES = {
    "claude-opus-5-5": {"input": 4.00, "output": 20.00, "cache_write": 5.00, "cache_read": 0.20},
    # Standard price since the promotion (4 / 20, OpenAI model page checked 2026-11-11) ended on 2026-11-30.
    # Checked 2026-12-01 on the OpenRouter endpoints page of openai/gpt-5.6-sol, "openai" endpoint (OpenAI's own
    # price): 5 / 30, cache write 6.25, cache read 0.50. Prompts over 272K input tokens cost more; ours are far below.
    "gpt-5.6-sol": {"input": 5.00, "output": 30.00, "cache_write": 6.25, "cache_read": 0.50},
    # The price cap sent to OpenRouter (providers.GEMINI_MAX_PRICE, 4.4 / 22 since 2026-12-01, when Google doubled
    # the price to 4 / 20): the most an allowed endpoint may charge. Used only for the worst-case check; the cost
    # actually charged is the one OpenRouter reports with each answer.
    "google/gemini-4-argon": {"input": 4.40, "output": 22.00, "cache_write": 4.40, "cache_read": 0.22},
}
# One ledger per account. Claude keeps the original file; GPT and Gemini have prepaid US$ 5 each, and a run stops
# before either passes US$ 4.
LEDGER_FILES = {"claude": "gastos.json", "gpt": "gastos-openai.json", "gemini": "gastos-openrouter.json"}
LEDGER_LIMITS = {"claude": LIMIT_USD, "gpt": 4.0, "gemini": 4.0}
CHARS_PER_TOKEN_LOW = 2.5  # deliberately low, so the input estimate errs high


class SpendError(Exception):
    pass


def ledger_for(provider: str, directory: Path | None = None) -> "Ledger":
    """The ledger of one provider's account, with its own limit."""
    if provider not in LEDGER_FILES:
        raise SpendError(f"No ledger for provider {provider}; live calls to it are refused.")
    if provider == "claude" and directory is None:
        return Ledger(None, LEDGER_LIMITS[provider])  # DEFAULT_LEDGER, read when the ledger is made
    return Ledger(Path(directory or LEDGER_DIR) / LEDGER_FILES[provider], LEDGER_LIMITS[provider])


def price_of(model: str) -> dict:
    if model not in PRICES:
        raise SpendError(f"No price known for model {model}; live calls to it are refused.")
    return PRICES[model]


def call_cost(model: str, usage: dict) -> float:
    price = price_of(model)
    cost = (usage.get("input_tokens", 0) * price["input"] + usage.get("output_tokens", 0) * price["output"]
            + usage.get("cache_creation_input_tokens", 0) * price["cache_write"]
            + usage.get("cache_read_input_tokens", 0) * price["cache_read"]) / 1_000_000
    return round(cost, 6)


def worst_case_cost(model: str, prompt_chars: int, max_tokens: int) -> float:
    price = price_of(model)
    input_tokens = int(prompt_chars / CHARS_PER_TOKEN_LOW) + 1
    return round((input_tokens * price["input"] + max_tokens * price["output"]) / 1_000_000, 6)


@dataclass
class Ledger:
    path: Path | None = None
    limit_usd: float = LIMIT_USD

    def __post_init__(self):
        self.path = Path(self.path or DEFAULT_LEDGER)

    def load(self) -> dict:
        if not self.path.exists():
            return {"limit_usd": self.limit_usd, "total_usd": 0.0, "calls": []}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            total = float(data["total_usd"])
            calls = data["calls"]
            if not isinstance(calls, list) or total < 0:
                raise ValueError
        except (OSError, ValueError, KeyError, TypeError):
            raise SpendError(f"The spending ledger {self.path} could not be read; live calls are refused "
                             "until it is fixed.") from None
        return data

    def total(self) -> float:
        return float(self.load()["total_usd"])

    def check(self, worst_case: float) -> float:
        """Raise SpendError if a call costing up to `worst_case` could pass the limit. Returns the total so far."""
        total = self.total()
        if total >= self.limit_usd:
            raise SpendError(f"Spending limit reached: US$ {total:.2f} of US$ {self.limit_usd:.2f}. No live calls.")
        if total + worst_case > self.limit_usd:
            raise SpendError(f"This call could cost up to US$ {worst_case:.2f} and pass the limit "
                             f"(US$ {total:.2f} of US$ {self.limit_usd:.2f} spent). Not called.")
        return total

    def add(self, *, provider: str, model: str, purpose: str, request_hash: str, usage: dict, cost: float,
            secrets: tuple = ()) -> float:
        data = self.load()
        data["calls"].append(scrub({
            "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "provider": provider, "model": model,
            "purpose": purpose, "request_hash": request_hash,
            "usage": {k: int(usage.get(k, 0)) for k in ("input_tokens", "output_tokens",
                                                         "cache_creation_input_tokens", "cache_read_input_tokens")},
            "cost_usd": cost,
        }, secrets))
        data["total_usd"] = round(float(data["total_usd"]) + cost, 6)
        data["limit_usd"] = self.limit_usd
        write_private(self.path, json.dumps(data, indent=2) + "\n")
        return data["total_usd"]
