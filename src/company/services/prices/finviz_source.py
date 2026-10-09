"""Finviz as a PriceSource: before the open, Prev Close is the close of the last completed session (D30).

Pre-market Open/High/Low/Price/Volume are never returned as session values (they describe pre-market trading).
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from .source import Capture


class FinvizPriceSource:
    name = "finviz.prev_close"

    def __init__(self, gateway: Any) -> None:
        self.gateway = gateway

    def capture(self, tickers: list[str], session: dt.date) -> Capture:
        bars = self.gateway.price_bars(tickers)
        closes = {r.ticker: float(r.prev_close) for r in bars.rows if r.prev_close is not None}
        no_value = sorted(r.ticker for r in bars.rows if r.prev_close is None)
        return Capture(session=session, closes=closes, missing=sorted(set(bars.missing_tickers) | set(no_value)),
                       failed=list(bars.failed_tickers), errors=list(bars.errors))
