"""A scripted PriceSource for offline tests: closes by (ticker, session), plus tickers that are missing or fail."""
from __future__ import annotations

import datetime as dt

from company.services.prices.source import Capture


class ScriptedPrices:
    name = "scripted"

    def __init__(self, closes: dict[tuple[str, dt.date], float] | None = None, fail: set[str] = frozenset()) -> None:
        self.closes = dict(closes or {})
        self.fail = set(fail)
        self.calls: list[tuple[list[str], dt.date]] = []

    def capture(self, tickers: list[str], session: dt.date) -> Capture:
        self.calls.append((list(tickers), session))
        ok = {t: self.closes[(t, session)] for t in tickers if t not in self.fail and (t, session) in self.closes}
        return Capture(session=session, closes=ok,
                       missing=[t for t in tickers if t not in ok and t not in self.fail],
                       failed=[t for t in tickers if t in self.fail],
                       errors=[f"{', '.join(sorted(self.fail & set(tickers)))}: FetchError: scripted"]
                       if self.fail & set(tickers) else [])
