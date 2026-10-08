"""Price table and cost formulas (config/llm.yaml `prices`; docs/versions/v0.md §9).

Thinking tokens are part of `output_tokens` and billed at the output price; they are never added a second time.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .providers.base import Usage

MTOK = 1_000_000


class PricingError(Exception):
    pass


@dataclass(frozen=True)
class Price:
    input: float
    output: float
    cache_write_5m: float
    cache_read: float
    max_input_tokens: int | None = None        # tiered models: these prices hold only up to this prompt size


FREE = Price(0.0, 0.0, 0.0, 0.0)


class PriceTable:
    def __init__(self, prices: dict[str, Price]) -> None:
        self.prices = {"fake": FREE, **prices}

    def get(self, model: str) -> Price:
        try:
            return self.prices[model]
        except KeyError:
            raise PricingError(f"no price for model {model!r}; add it to config/llm.yaml prices") from None


def _check_tier(price: Price, prompt_tokens: int, model: str) -> None:
    if price.max_input_tokens is not None and prompt_tokens > price.max_input_tokens:
        raise PricingError(f"{model}: {prompt_tokens} prompt tokens exceed the priced tier "
                           f"({price.max_input_tokens}); this tier is not configured")


def cost_usd(price: Price, usage: Usage, model: str = "") -> float:
    _check_tier(price, usage.prompt_tokens, model)
    return (usage.input_tokens * price.input + usage.cache_write_tokens * price.cache_write_5m
            + usage.cache_read_tokens * price.cache_read + usage.output_tokens * price.output) / MTOK


def estimate_tokens(chars: int, chars_per_token: float) -> int:
    return math.ceil(chars / chars_per_token)


def worst_case_usd(price: Price, est_input_tokens: int, max_tokens: int, model: str = "") -> float:
    """Reservation before a call: every input token at the dearer of input / cache write, plus max_tokens output."""
    _check_tier(price, est_input_tokens, model)
    return (est_input_tokens * max(price.input, price.cache_write_5m) + max_tokens * price.output) / MTOK
