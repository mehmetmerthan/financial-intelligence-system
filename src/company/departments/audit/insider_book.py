"""The insider book's measurement (D63), part of step 2: every open paper position as the Lab measured it.

- **Entry:** the open of the entry session (Alpaca's daily bar). No bar for it once that session has settled: the
  position is `no_entry` (the stock did not trade).
- **Exit:** the close of the session `horizon` sessions after the entry session; until then the position is marked to
  its latest close. A stock with no bar for 5 settled sessions in a row (delisted, halted) leaves at its last close
  (`last_close`), as the Lab's trades did, so delisted names stay in the results.
- **Splits:** a split with an ex-date after the entry session puts later prices on the entry's basis.
- **Cost:** the Audit's assumed round trip (config/measurement.yaml) at the entry open and the dollar volume of the
  session before the entry, the same function the Lab used.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from company.services.database.tables import InsiderSignalRow

from .measure import settled_session
from .trades import CostSettings, round_trip_cost

GONE_AFTER = 5            # settled sessions without a bar: the position leaves at its last close


def measure_book(s: Session, calendar: Any, now: dt.datetime, bars_client: Any, costs: CostSettings) -> dict[str, Any]:
    """Update every open position; -> {open, closed, no_entry, requests, errors}."""
    rows = list(s.scalars(select(InsiderSignalRow).where(InsiderSignalRow.status == "open")))
    out: dict[str, Any] = {"open": 0, "closed": 0, "no_entry": 0, "requests": 0, "errors": []}
    if not rows:
        return out
    settled = settled_session(calendar, now)
    due = [r for r in rows if r.entry_session <= settled]
    out["open"] = len(rows) - len(due)
    if not due:
        return out
    first = min(r.entry_session for r in due)
    tickers = sorted({r.ticker for r in due})
    res = bars_client.daily_bars(tickers, first, settled)
    out["requests"] += res.requests
    out["errors"] += res.errors
    failed = set(res.failed)
    splits, used, errors = bars_client.splits(tickers, first, settled)
    out["requests"] += used
    out["errors"] += errors
    by_ticker: dict[str, dict[dt.date, Any]] = defaultdict(dict)
    for (t, d), b in res.bars.items():
        by_ticker[t][d] = b
    split_by: dict[str, list[Any]] = defaultdict(list)
    for sp in splits:
        split_by[sp.ticker].append(sp)
    for r in due:
        if r.ticker in failed:
            out["open"] += 1
            continue
        status = mark(r, by_ticker.get(r.ticker, {}), split_by.get(r.ticker, []), calendar, settled, costs)
        r.measured_at = now
        out[status if status in ("closed", "no_entry") else "open"] += 1
    s.flush()
    return out


def mark(r: InsiderSignalRow, bars: dict[dt.date, Any], splits: list[Any], calendar: Any, settled: dt.date,
         costs: CostSettings) -> str:
    """One position against its bars; sets the row's fields and status."""
    entry = bars.get(r.entry_session)
    if entry is None or not entry.open:
        if _settled_since(calendar, r.entry_session, settled) >= GONE_AFTER:
            r.status, r.exit_reason = "no_entry", ""
        return r.status
    r.entry_open = entry.open
    r.cost = round_trip_cost(entry.open, r.prev_dollar_volume, costs)

    def basis(d: dt.date, price: float) -> float:
        f = 1.0
        for sp in splits:
            if r.entry_session < sp.ex_date <= d:
                f *= sp.price_factor
        return price * f

    seen = sorted(d for d, b in bars.items() if d >= r.entry_session and d <= min(settled, r.exit_session) and b.close)
    last = seen[-1] if seen else r.entry_session
    r.last_session = last
    r.last_close = basis(last, bars[last].close) if seen else None
    if r.last_close is not None:
        r.gross_ret = r.last_close / r.entry_open - 1
        r.ret = r.gross_ret - r.cost
    if r.exit_session <= settled and r.exit_session in bars and bars[r.exit_session].close:
        r.status, r.exit_reason = "closed", "time"
    elif seen and _settled_since(calendar, last, settled) > GONE_AFTER and last < r.exit_session:
        r.status, r.exit_reason = "closed", "last_close"
    elif r.exit_session <= settled and _settled_since(calendar, r.exit_session, settled) >= GONE_AFTER:
        r.status, r.exit_reason = "closed", "last_close"
    return r.status


def _settled_since(calendar: Any, day: dt.date, settled: dt.date) -> int:
    """Trading days after `day` up to `settled` (included)."""
    n, d = 0, day
    while d < settled:
        d = calendar.next_trading_day(d)
        n += 1
    return n
