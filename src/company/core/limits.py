"""Nominal length limits for agent outputs (owner decision 2026-10-08).

Prompts state the nominal word and item limits; validators reject only above ceil(1.5 x nominal), because models
count words imprecisely and every rejection costs a repair call or a lost candidate. Error texts name the nominal
limit, so a repair aims at it.
"""
from __future__ import annotations

import math

TOLERANCE = 1.5


def words(text: str) -> int:
    return len(text.split())


def over(n: int, nominal: int) -> bool:
    return n > math.ceil(TOLERANCE * nominal)


def check_words(errors: list[str], what: str, text: str, nominal: int) -> None:
    if over(words(text), nominal):
        errors.append(f"{what} has {words(text)} words; keep it to about {nominal}")


def check_items(errors: list[str], what: str, items: list, nominal: int) -> None:
    if over(len(items), nominal):
        errors.append(f"{what}: {len(items)} items; keep it to about {nominal}")
