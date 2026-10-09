"""Outcome measurement, close to close (docs/versions/v0.md §6; decisions D30 and D37).

- Entry session = the first regular session that opens strictly after the subject's stored timestamp (decision time
  for predictions, assessment time for candidates, draw time for the baseline); entry = its close.
- Exit for horizon N = the close N sessions after the entry session. Return = exit / entry - 1; excess = return - SPY's
  return over the same sessions. The same rule for every group.
- A session's close comes only from the next morning's Prev Close: once the next session has opened without a
  capture, that close is lost (`missing_data`, never interpolated). `ticker_missing` when a capture that worked did not
  return the ticker.
- Flags: a move beyond ±60% between consecutive stored closes (`move_over_60pct`; also catches reverse splits) and a
  missing stored close inside the window (`closes_incomplete`).
- A final outcome (measured, missing_data, ticker_missing) is never changed again (the memory brief relies on it).
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any, Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from company.services.database.tables import (AssessmentRow, BaselineRow, DecisionRow, OutcomeRow, PredictionRow,
                                              PriceBarRow, PriceCaptureRow, RunRow)

BENCHMARK = "SPY"
FINAL = frozenset({"measured", "missing_data", "ticker_missing"})
MOVE_LIMIT = 0.60


@dataclass(frozen=True)
class Subject:
    type: str                 # prediction | candidate | baseline
    id: int                   # predictions.id | assessments.id | baselines.id
    ticker: str
    at: dt.datetime
    run_id: str


def subjects(s: Session) -> list[Subject]:
    out: list[Subject] = []
    daily = select(RunRow.id).where(RunRow.kind.in_(("daily", "dryrun")))
    for p, at in s.execute(select(PredictionRow, DecisionRow.decided_at)
                           .join(DecisionRow, DecisionRow.id == PredictionRow.decision_id)
                           .where(PredictionRow.run_id.in_(daily))):
        out.append(Subject("prediction", p.id, p.ticker, at, p.run_id))
    for a in s.scalars(select(AssessmentRow).where(AssessmentRow.run_id.in_(daily))):
        out.append(Subject("candidate", a.id, a.ticker, a.assessed_at, a.run_id))
    for b in s.scalars(select(BaselineRow).where(BaselineRow.run_id.in_(daily))):
        out += [Subject("baseline", b.id, t, b.drawn_at, b.run_id) for t in b.tickers]
    return out


def windows(calendar: Any, subject_at: dt.datetime, horizons: Iterable[int]) -> tuple[dt.date, dict[int, dt.date]]:
    entry = calendar.first_open_after(subject_at)
    return entry, {h: calendar.nth_session(entry, h + 1) for h in horizons}


def final_keys(s: Session) -> set[tuple[str, int, str, int]]:
    return {(o.subject_type, o.subject_id, o.ticker, o.horizon)
            for o in s.scalars(select(OutcomeRow).where(OutcomeRow.status.in_(FINAL)))}


def open_subjects(s: Session, horizons: list[int]) -> list[Subject]:
    done = final_keys(s)
    return [x for x in subjects(s) if any((x.type, x.id, x.ticker, h) not in done for h in horizons)]


def capture_targets(s: Session, calendar: Any, session: dt.date, horizons: list[int]) -> list[str]:
    """Tickers of open subjects whose window (entry to the last exit) contains `session`, plus SPY (always)."""
    out = {BENCHMARK}
    for x in open_subjects(s, horizons):
        entry, exits = windows(calendar, x.at, horizons)
        if entry <= session <= max(exits.values()):
            out.add(x.ticker)
    return sorted(out)


class Closes:
    """Stored closes and capture records, to decide per needed close: present, pending, lost or ticker_missing."""

    def __init__(self, s: Session, calendar: Any, now: dt.datetime) -> None:
        self.calendar, self.now = calendar, now
        self.close = {(b.ticker, b.session): b.close for b in s.scalars(select(PriceBarRow))
                      if b.close is not None}
        self.absent: set[tuple[str, dt.date]] = set()
        for c in s.scalars(select(PriceCaptureRow)):
            for t in set(c.requested) - set(c.returned) - set(c.failed_chunks):
                self.absent.add((t, c.session))

    def state(self, ticker: str, session: dt.date) -> str:
        if (ticker, session) in self.close:
            return "present"
        if (ticker, session) in self.absent:
            return "ticker_missing"
        deadline = self.calendar.session_open(self.calendar.next_trading_day(session))
        return "lost" if self.now >= deadline else "pending"

    def sessions_between(self, first: dt.date, last: dt.date) -> list[dt.date]:
        out, d = [first], first
        while d < last:
            d = self.calendar.next_trading_day(d)
            out.append(d)
        return out


def measure(s: Session, calendar: Any, now: dt.datetime, horizons: list[int]) -> dict[str, int]:
    """Create or update outcome rows; returns counts of this pass (new finals by status, still pending)."""
    closes = Closes(s, calendar, now)
    rows = {(o.subject_type, o.subject_id, o.ticker, o.horizon): o for o in s.scalars(select(OutcomeRow))}
    counts = {"measured": 0, "pending": 0, "missing_data": 0, "ticker_missing": 0}
    for x in subjects(s):
        entry, exits = windows(calendar, x.at, horizons)
        for h, exit_ in exits.items():
            key = (x.type, x.id, x.ticker, h)
            row = rows.get(key)
            if row is not None and row.status in FINAL:
                continue
            status, values, flags = _outcome(closes, x.ticker, entry, exit_)
            if row is None:
                row = OutcomeRow(run_id=x.run_id, subject_type=x.type, subject_id=x.id, ticker=x.ticker, horizon=h,
                                 subject_at=x.at, entry_session=entry, exit_session=exit_, status=status, flags=[])
                s.add(row)
            row.status, row.flags = status, flags
            row.entry_price, row.exit_price, row.ret, row.spy_return, row.excess = values
            row.measured_at = now if status in FINAL else None
            counts[status] += 1
    s.flush()
    return counts


def _outcome(closes: Closes, ticker: str, entry: dt.date, exit_: dt.date) -> tuple[str, tuple, list[str]]:
    states = {(t, d): closes.state(t, d) for t in (ticker, BENCHMARK) for d in (entry, exit_)}
    if any(v == "ticker_missing" for (t, _d), v in states.items() if t == ticker):
        return "ticker_missing", (None,) * 5, []
    if any(v in ("lost", "ticker_missing") for v in states.values()):
        return "missing_data", (None,) * 5, []
    if any(v == "pending" for v in states.values()):
        return "pending", (None,) * 5, []
    e, x = closes.close[(ticker, entry)], closes.close[(ticker, exit_)]
    se, sx = closes.close[(BENCHMARK, entry)], closes.close[(BENCHMARK, exit_)]
    ret, spy = x / e - 1, sx / se - 1
    return "measured", (e, x, ret, spy, ret - spy), _flags(closes, ticker, entry, exit_)


def _flags(closes: Closes, ticker: str, entry: dt.date, exit_: dt.date) -> list[str]:
    days = closes.sessions_between(entry, exit_)
    stored = [closes.close[(ticker, d)] for d in days if (ticker, d) in closes.close]
    flags = []
    if any(abs(b / a - 1) > MOVE_LIMIT for a, b in zip(stored, stored[1:]) if a):
        flags.append("move_over_60pct")
    if len(stored) < len(days):
        flags.append("closes_incomplete")
    return flags
