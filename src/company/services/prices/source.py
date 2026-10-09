"""PriceSource: where the audit gets session closes (docs/versions/v0.md §6.2; decision D30, closes only).

v0 measures close to close. Before the open, Finviz's Prev Close is the only value that refers to the last completed
session (verified 2026-10-09), so a capture returns closes only. A later source (Alpaca, v0.5) can add full bars.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class Capture:
    session: dt.date                                   # the session the closes belong to
    closes: dict[str, float]                           # ticker -> close of `session`
    missing: list[str] = field(default_factory=list)   # the request worked, but no value for these tickers
    failed: list[str] = field(default_factory=list)    # the request failed: nothing is known about these tickers
    errors: list[str] = field(default_factory=list)


class PriceSource(Protocol):
    name: str

    def capture(self, tickers: list[str], session: dt.date) -> Capture: ...
