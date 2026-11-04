"""Outcome measurement (docs/versions/v0.md §6; decisions D30, D37 and D47).

Close to close, the primary measure (unchanged by D47):
- Entry session = the first regular session that opens strictly after the subject's stored timestamp (decision time
  for predictions, assessment time for candidates, draw time for the baseline); entry = its close.
- Exit for horizon N = the close N sessions after the entry session. Return = exit / entry - 1; excess = return - SPY's
  return over the same sessions. The same rule for every group.
- Without Alpaca (no keys) a session's close comes only from the next morning's Prev Close: once the next session has
  opened without a capture, that close is lost (`missing_data`, never interpolated). With Alpaca (D47, D51) a close
  Finviz did not capture is filled from Alpaca's daily bar, and it is lost only when neither source has it: Alpaca
  answered without that bar and Finviz's next morning has passed. Time alone never loses a value: while Alpaca has not
  answered (no keys yet, an outage), the outcome stays pending. Alpaca is asked only for sessions that closed at least
  `SETTLE` ago, so a pass in the afternoon never stores a bar of a session still trading or settling. `ticker_missing`
  when a Finviz capture that worked did not return the ticker (and Alpaca has no bar for it either).
- Flags: a move beyond ±60% between consecutive stored closes (`move_over_60pct`; also catches reverse splits), a
  missing stored close inside the window (`closes_incomplete`) and, with Alpaca, a split whose ex-date falls inside the
  window (`split_in_window`; the close-to-close return is not adjusted, as before).

Open based, next to it (D47): entry = the open of the same entry session (Alpaca); horizon 0 is the day-1 move (open to
that session's close); horizon N runs from that open to the close-based exit. A split inside the window is adjusted
(`split_adjusted`). Measured only when Alpaca is configured.

A final outcome (measured, missing_data, ticker_missing) is never changed again (the memory brief relies on it).
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any, Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from company.services.database.tables import (AssessmentRow, BaselineRow, CorporateActionRow, DecisionRow,
                                              OpenOutcomeRow, OutcomeRow, PredictionRow, PriceBarRow,
                                              PriceCaptureRow, RunRow, TradeOutcomeRow)

BENCHMARK = "SPY"
FINAL = frozenset({"measured", "missing_data", "ticker_missing"})
TRADE_FINAL = frozenset({"measured", "no_entry", "missing_data"})          # trade outcomes (trades.py, D51)
MOVE_LIMIT = 0.60
ALPACA_PREFIX = "alpaca"                 # price_captures.source of Alpaca's capture records


@dataclass(frozen=True)
class Subject:
    type: str                 # prediction | candidate | baseline
    id: int                   # predictions.id | assessments.id | baselines.id
    ticker: str
    at: dt.datetime
    run_id: str


# Owner decision 2026-10-26 (D49): cohort c1's subjects get no open-based outcomes; they start with the next cohort.
NO_OPEN_MEASURES = frozenset({"55154a9d7325192f"})
SETTLE = dt.timedelta(hours=4)           # D51: Alpaca's daily bar of a session is read from 20:00 New York on


@dataclass(frozen=True)
class Backfill:
    """Alpaca takes part in a measurement pass (D47); None = Finviz closes only, the v0 rule."""


def settled_session(calendar: Any, now: dt.datetime, settle: dt.timedelta = SETTLE) -> dt.date:
    """The latest session whose close is at least `settle` ago: the last one Alpaca is asked for."""
    return calendar.last_completed_session(now - settle)


def no_open_runs(s: Session) -> set[str]:
    """Runs of a cohort in NO_OPEN_MEASURES (c1): no open-based measures."""
    return set(s.scalars(select(RunRow.id).where(RunRow.cohort_key.in_(NO_OPEN_MEASURES))))


def subjects(s: Session) -> list[Subject]:
    out: list[Subject] = []
    daily = select(RunRow.id).where(RunRow.kind.in_(("daily", "dryrun", "ask")))     # an ask is measured too (D54)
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


def final_open_keys(s: Session) -> set[tuple[str, int, str, int]]:
    return {(o.subject_type, o.subject_id, o.ticker, o.horizon)
            for o in s.scalars(select(OpenOutcomeRow).where(OpenOutcomeRow.status.in_(FINAL)))}


def open_subjects(s: Session, horizons: list[int], with_opens: bool = False) -> list[Subject]:
    """Subjects with a close-based outcome still open (and, `with_opens`, an open-based or trade outcome still open or
    not yet created; never for c1)."""
    done = final_keys(s)
    done_open = final_open_keys(s) if with_opens else set()
    excluded = no_open_runs(s) if with_opens else set()
    trades_seen: set[tuple[str, int, str]] = set()
    trades_open: set[tuple[str, int, str]] = set()
    if with_opens:
        for o in s.scalars(select(TradeOutcomeRow)):
            key = (o.subject_type, o.subject_id, o.ticker)
            trades_seen.add(key)
            if o.status not in TRADE_FINAL:
                trades_open.add(key)
    out = []
    for x in subjects(s):
        key = (x.type, x.id, x.ticker)
        if any((x.type, x.id, x.ticker, h) not in done for h in horizons) or \
                (with_opens and x.run_id not in excluded and
                 (any((x.type, x.id, x.ticker, h) not in done_open for h in [0, *horizons])
                  or key not in trades_seen or key in trades_open)):
            out.append(x)
    return out


def capture_targets(s: Session, calendar: Any, session: dt.date, horizons: list[int]) -> list[str]:
    """Tickers of open subjects whose window (entry to the last exit) contains `session`, plus SPY (always)."""
    out = {BENCHMARK}
    for x in open_subjects(s, horizons):
        entry, exits = windows(calendar, x.at, horizons)
        if entry <= session <= max(exits.values()):
            out.add(x.ticker)
    return sorted(out)


def sessions_between(calendar: Any, first: dt.date, last: dt.date) -> list[dt.date]:
    out, d = [first], first
    while d < last:
        d = calendar.next_trading_day(d)
        out.append(d)
    return out


def bar_needs(s: Session, calendar: Any, now: dt.datetime, horizons: list[int],
              settle: dt.timedelta = SETTLE) -> dict[str, set[dt.date]]:
    """Alpaca (D47): every settled session whose bar an open subject needs (its whole window, for the flags and the exit
    rules, and the session before it, for the cost's dollar volume, D51), plus the last settled session for every
    tracked ticker and SPY."""
    last = settled_session(calendar, now, settle)
    out: dict[str, set[dt.date]] = {BENCHMARK: {last}}
    for x in open_subjects(s, horizons, with_opens=True):
        entry, exits = windows(calendar, x.at, horizons)
        if entry > last:
            continue
        days = set(sessions_between(calendar, entry, min(max(exits.values()), last)))
        days.add(calendar.previous_trading_day(entry))
        out.setdefault(x.ticker, set()).update(days)
        out[BENCHMARK].update(days)
    for t in capture_targets(s, calendar, last, horizons):
        out.setdefault(t, set()).add(last)
    return out


def splits_by_ticker(s: Session) -> dict[str, list[CorporateActionRow]]:
    out: dict[str, list[CorporateActionRow]] = {}
    for a in s.scalars(select(CorporateActionRow).order_by(CorporateActionRow.ex_date)):
        out.setdefault(a.ticker, []).append(a)
    return out


class Closes:
    """Stored opens, closes and capture records, to decide per needed value: present, pending, lost or
    ticker_missing."""

    def __init__(self, s: Session, calendar: Any, now: dt.datetime, backfill: Backfill | None = None) -> None:
        self.calendar, self.now, self.backfill = calendar, now, backfill
        bars = list(s.scalars(select(PriceBarRow)))
        self.close = {(b.ticker, b.session): b.close for b in bars if b.close is not None}
        self.open = {(b.ticker, b.session): b.open for b in bars if b.open is not None}
        self.absent: set[tuple[str, dt.date]] = set()          # a Finviz capture that worked did not return it
        self.alpaca_absent: set[tuple[str, dt.date]] = set()   # Alpaca answered without that bar
        for c in s.scalars(select(PriceCaptureRow)):
            missing = {(t, c.session) for t in set(c.requested) - set(c.returned) - set(c.failed_chunks)}
            (self.alpaca_absent if c.source.startswith(ALPACA_PREFIX) else self.absent).update(missing)

    def state(self, ticker: str, session: dt.date) -> str:
        if (ticker, session) in self.close:
            return "present"
        finviz_absent = (ticker, session) in self.absent
        deadline = self.calendar.session_open(self.calendar.next_trading_day(session))   # Finviz's next morning
        if self.backfill is not None and (ticker, session) not in self.alpaca_absent:
            return "pending"                                        # Alpaca has not answered for it yet (D51)
        if finviz_absent:                                           # neither source has it
            return "ticker_missing"
        return "lost" if self.now >= deadline else "pending"

    def open_state(self, ticker: str, session: dt.date) -> str:
        if (ticker, session) in self.open:
            return "present"
        if self.backfill is not None and (ticker, session) in self.alpaca_absent:
            return "lost"
        return "pending"

    def sessions_between(self, first: dt.date, last: dt.date) -> list[dt.date]:
        return sessions_between(self.calendar, first, last)


def measure(s: Session, calendar: Any, now: dt.datetime, horizons: list[int],
            backfill: Backfill | None = None) -> dict[str, int]:
    """Create or update close-to-close outcome rows; returns counts of this pass (new finals by status, still
    pending)."""
    closes = Closes(s, calendar, now, backfill)
    splits = splits_by_ticker(s) if backfill else {}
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
            if status == "measured" and _splits_in(splits, x.ticker, entry, exit_):
                flags = [*flags, "split_in_window"]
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


def measure_open(s: Session, calendar: Any, now: dt.datetime, horizons: list[int],
                 backfill: Backfill) -> dict[str, int]:
    """Create or update the open-based rows (D47): horizon 0 (day-1 move) and every close-based horizon. Not for the
    runs of a cohort in NO_OPEN_MEASURES (c1: open-based measures start with the next cohort, owner 2026-10-26)."""
    closes = Closes(s, calendar, now, backfill)
    splits = splits_by_ticker(s)
    rows = {(o.subject_type, o.subject_id, o.ticker, o.horizon): o for o in s.scalars(select(OpenOutcomeRow))}
    counts = {"measured": 0, "pending": 0, "missing_data": 0, "ticker_missing": 0}
    excluded = no_open_runs(s)
    for x in subjects(s):
        if x.run_id in excluded:
            continue
        entry, exits = windows(calendar, x.at, horizons)
        for h, exit_ in {0: entry, **exits}.items():
            key = (x.type, x.id, x.ticker, h)
            row = rows.get(key)
            if row is not None and row.status in FINAL:
                continue
            status, values, flags = _open_outcome(closes, splits, x.ticker, entry, exit_)
            if row is None:
                row = OpenOutcomeRow(run_id=x.run_id, subject_type=x.type, subject_id=x.id, ticker=x.ticker,
                                     horizon=h, subject_at=x.at, entry_session=entry, exit_session=exit_,
                                     status=status, flags=[])
                s.add(row)
            row.status, row.flags = status, flags
            row.entry_open, row.exit_close, row.ret, row.spy_return, row.excess = values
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


def _open_outcome(closes: Closes, splits: dict[str, list[CorporateActionRow]], ticker: str, entry: dt.date,
                  exit_: dt.date) -> tuple[str, tuple, list[str]]:
    opens = {t: closes.open_state(t, entry) for t in (ticker, BENCHMARK)}
    exits = {t: closes.state(t, exit_) for t in (ticker, BENCHMARK)}
    if exits[ticker] == "ticker_missing":
        return "ticker_missing", (None,) * 5, []
    if "lost" in opens.values() or any(v in ("lost", "ticker_missing") for v in exits.values()):
        return "missing_data", (None,) * 5, []
    if "pending" in opens.values() or "pending" in exits.values():
        return "pending", (None,) * 5, []
    e, x = closes.open[(ticker, entry)], closes.close[(ticker, exit_)]
    se, sx = closes.open[(BENCHMARK, entry)], closes.close[(BENCHMARK, exit_)]
    flags: list[str] = []
    factor = 1.0
    for a in _splits_in(splits, ticker, entry, exit_):
        factor *= a.new_rate / a.old_rate
        flags.append("split_adjusted")
    spy_factor = 1.0
    for a in _splits_in(splits, BENCHMARK, entry, exit_):
        spy_factor *= a.new_rate / a.old_rate
    ret, spy = x * factor / e - 1, sx * spy_factor / se - 1
    if exit_ > entry:
        flags += [f for f in _flags(closes, ticker, entry, exit_) if f not in flags]
    return "measured", (e, x, ret, spy, ret - spy), sorted(set(flags))


def _splits_in(splits: dict[str, list[CorporateActionRow]], ticker: str, entry: dt.date,
               exit_: dt.date) -> list[CorporateActionRow]:
    """Splits that change the price basis between the entry session and the exit: entry < ex-date <= exit."""
    return [a for a in splits.get(ticker, []) if entry < a.ex_date <= exit_]


def _flags(closes: Closes, ticker: str, entry: dt.date, exit_: dt.date) -> list[str]:
    days = closes.sessions_between(entry, exit_)
    stored = [closes.close[(ticker, d)] for d in days if (ticker, d) in closes.close]
    flags = []
    if any(abs(b / a - 1) > MOVE_LIMIT for a, b in zip(stored, stored[1:]) if a):
        flags.append("move_over_60pct")
    if len(stored) < len(days):
        flags.append("closes_incomplete")
    return flags
