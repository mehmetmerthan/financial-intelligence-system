"""Step 1, Alpaca part (decision D47): opens and closes with their source, Finviz gaps filled, closes cross-checked.

Runs after the Finviz Prev Close capture, also outside the pre-market window (Alpaca's history does not depend on the
time of day), so `company measure --go` at any later time can still fill a close the morning run missed; it asks only
for settled sessions (`measure.SETTLE`, D51). Writes only values that are missing: a stored Finviz close is never
replaced; Alpaca's close next to it goes into `alpaca_close` with the difference, flagged above the threshold. The
session's high, low and volume (D51: exit rules and cost buckets) come from Alpaca only.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from company.core.contracts import AlpacaCapture
from company.services.database.tables import CorporateActionRow, PriceBarRow, PriceCaptureRow

from .measure import SETTLE, bar_needs


def capture_alpaca(s: Session, calendar: Any, now: dt.datetime, horizons: list[int], client: Any,
                   threshold_pct: float, run_id: str | None = None, settle: dt.timedelta = SETTLE) -> AlpacaCapture:
    needs = bar_needs(s, calendar, now, horizons, settle)
    pairs = {(t, d) for t, days in needs.items() for d in days}
    if not pairs:
        return AlpacaCapture(status="nothing_needed")
    start, end = min(d for _, d in pairs), max(d for _, d in pairs)
    result = client.daily_bars(sorted(needs), start, end)
    splits, split_requests, split_errors = client.splits(sorted(needs), start, end)
    out = AlpacaCapture(status="done", requests=result.requests + split_requests, sessions=sorted({d for _, d in pairs}),
                        errors=list(result.errors) + split_errors)
    state = calendar.session(now)[0]
    capture_ids: dict[dt.date, int] = {}
    for d in out.sessions:
        requested = sorted(t for t, days in needs.items() if d in days)
        row = PriceCaptureRow(run_id=run_id, session=d, source=client.name, requested=requested,
                              returned=sorted(t for t in requested if (t, d) in result.bars),
                              failed_chunks=sorted(t for t in requested if t in result.failed), session_state=state,
                              captured_at=now)
        s.add(row)
        s.flush()
        capture_ids[d] = row.id
    stored = {(b.ticker, b.session): b for b in s.scalars(select(PriceBarRow).where(PriceBarRow.ticker.in_(sorted(needs)),
                                                                                   PriceBarRow.session >= start))}
    for t, d in sorted(pairs):
        bar = result.bars.get((t, d))
        if bar is None:
            if t not in result.failed:
                out.missing.append(f"{t} {d}")
            continue
        row = stored.get((t, d))
        if row is None:
            if bar.close is None:
                continue
            row = PriceBarRow(ticker=t, session=d, close=bar.close, close_source=client.name, open=bar.open,
                              open_source=client.name if bar.open is not None else "", high=bar.high, low=bar.low,
                              volume=bar.volume, capture_id=capture_ids[d])
            s.add(row)
            out.closes_filled.append(f"{t} {d}")
            if bar.open is not None:
                out.opens_stored += 1
            continue
        if row.open is None and bar.open is not None:
            row.open, row.open_source = bar.open, client.name
            out.opens_stored += 1
        for name in ("high", "low", "volume"):                     # Alpaca's only (D51)
            if getattr(row, name) is None and getattr(bar, name) is not None:
                setattr(row, name, getattr(bar, name))
        if row.close is None and bar.close is not None:
            row.close, row.close_source = bar.close, client.name
            out.closes_filled.append(f"{t} {d}")
        elif row.close is not None and bar.close is not None and row.close_source != client.name:
            diff = (bar.close - row.close) / row.close * 100 if row.close else None
            row.alpaca_close, row.close_diff_pct = bar.close, diff
            row.close_check = "differs" if diff is None or abs(diff) > threshold_pct else "ok"
            out.closes_checked += 1
            if row.close_check == "differs":
                out.closes_differ.append(f"{t} {d} finviz {row.close:g} alpaca {bar.close:g} "
                                         f"({diff:+.2f} %)" if diff is not None else f"{t} {d} finviz 0")
    known = {(a.ticker, a.kind, a.ex_date) for a in s.scalars(select(CorporateActionRow))}
    for sp in splits:
        if (sp.ticker, sp.kind, sp.ex_date) in known:
            continue
        s.add(CorporateActionRow(ticker=sp.ticker, kind=sp.kind, ex_date=sp.ex_date, new_rate=sp.new_rate,
                                 old_rate=sp.old_rate, source="alpaca.corporate_actions", fetched_at=now))
        known.add((sp.ticker, sp.kind, sp.ex_date))
        out.splits.append(f"{sp.ticker} ex {sp.ex_date} {sp.new_rate:g}:{sp.old_rate:g}")
    if result.failed or (result.errors and not result.bars):
        out.status = "failed"
    s.flush()
    return out
