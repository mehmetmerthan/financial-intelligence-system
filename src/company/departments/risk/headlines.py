"""The kind of a gap's fresh news, from fixed headline patterns (D62), and the Risk department's headline flags (D64).

The patterns were fixed before the Lab's catalyst study read any data (lab/catalysts.py uses this module). A gap's
kind is the first match, in this order, over its fresh headlines; no match is `other`. On the firm's trade, gaps whose
fresh news is of the kind `contract` (contracts, awards, orders, partnerships, collaborations, agreements, licences)
lost more than the other gaps with fresh news on 2024-2026 (-2.25 % per trade) and, out of sample, on 2020-2023
(-1.80 %), both intervals below zero (D62).
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any, Iterable

from company.core.contracts import RiskFlag

KINDS: tuple[tuple[str, re.Pattern], ...] = tuple((k, re.compile(p, re.I)) for k, p in (
    ("offering", r"\b(offering|private placement|registered direct|at-the-market|prices? .{0,40}(shares|units|notes)|"
                 r"warrants?)\b"),
    ("deal", r"\b(acquires?|acquisition|acquired|merger|merge|buyout|take[- ]private|tender offer|"
             r"definitive agreement)\b"),
    ("fda_clinical", r"\b(fda|approval|approved|approves|clearance|clinical|trial|phase (1|2|3|i|ii|iii)|topline|"
                     r"pivotal|endpoint)\b"),
    ("earnings", r"\b(earnings|results|quarter|q[1-4]|fiscal|revenue|eps|guidance|outlook)\b"),
    ("analyst", r"\b(upgrades?|upgraded|initiates?|initiated|price target|raises? (its )?(price )?target|"
                r"outperform|overweight|buy rating)\b"),
    ("contract", r"\b(contract|awarded|award|orders?|partnership|partners|collaboration|agreement|licens\w*)\b"),
))
KIND_NAMES = tuple(k for k, _ in KINDS) + ("other",)


def kind_of(headlines: Iterable[str]) -> str:
    headlines = list(headlines)
    for name, pattern in KINDS:
        if any(pattern.search(h) for h in headlines):
            return name
    return "other"


def headline_flags(items: Iterable[Any], ticker: str, start: dt.datetime, end: dt.datetime,
                   veto_kinds: Iterable[str]) -> list[RiskFlag]:
    """A veto when the ticker's news created in [start, end) is of a vetoed kind (D64); `items` are Alpaca's."""
    fresh = sorted((i for i in items if ticker in i.symbols and start <= i.created_at < end), key=lambda i: i.created_at)
    if not fresh:
        return []
    kind = kind_of(i.headline for i in fresh)
    if kind not in set(veto_kinds):
        return []
    match = dict(KINDS)[kind]
    first = next(i for i in fresh if match.search(i.headline))
    return [RiskFlag(code=f"{kind}_news", severity="veto", source="alpaca",
                     detail=f"fresh news of the kind {kind}: {first.headline[:160]!r} "
                            f"({first.created_at.astimezone(end.tzinfo).strftime('%Y-%m-%d %H:%M')})")]
