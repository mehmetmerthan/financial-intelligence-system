"""Trade outcomes (decision D51), the primary measure: every subject scored as the long trade a reader could have made.

- Entry: the open of the entry session (the first regular session after the subject's timestamp, the same session as
  every other measure), from Alpaca.
- Exit, per rule of config/measurement.yaml (`exits.py`): a stop or a target from that open, else the close of the
  time-exit session (the close-based exit of the rule's horizon). A session without a bar (Alpaca answered without
  it: a halt) is skipped. When the time-exit session has no bar, the trade leaves at the last close it has
  (`exit_at_last_close`, e.g. a delisting): the name stays in the averages instead of dropping out (no survivorship
  bias). A trade can end before its time exit, at its stop or target, and is final from then on.
- Cost: an assumed round trip (`config/measurement.yaml`: half the spread by entry price plus slippage by the dollar
  volume of the session before entry, both per side; rules of thumb, not measured) is subtracted from the gross return.
- SPY: from its open on the entry session to its close on the session the trade left on.

Statuses: pending; measured; no_entry (Alpaca answered without the entry session's bar: no trade was possible; final,
outside the averages and counted); missing_data (SPY has no bar). A final row is never changed again. Splits inside the
window are adjusted to the entry session's price basis (`split_adjusted`). Not for c1 (D49).
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from company.services.database.tables import CorporateActionRow, PriceBarRow, TradeOutcomeRow

from .exits import DayBar, Exit, Rule, first_exit
from .measure import TRADE_FINAL as FINAL
from .measure import BENCHMARK, Backfill, Closes, no_open_runs, sessions_between, splits_by_ticker, subjects

REASONS = ("stop", "target", "time", "last_close")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Bucket(_Strict):
    below: float | None = None            # the bucket holds values below this; None = every value (the last bucket)
    pct: float = Field(ge=0)              # per side, in percent of the price


class CostSettings(_Strict):
    spread_by_price: list[Bucket]
    slippage_by_dollar_volume: list[Bucket]

    @model_validator(mode="after")
    def _ordered(self) -> "CostSettings":
        for name in ("spread_by_price", "slippage_by_dollar_volume"):
            buckets = getattr(self, name)
            bounds = [b.below for b in buckets[:-1]]
            if not buckets or buckets[-1].below is not None or None in bounds or bounds != sorted(bounds):
                raise ValueError(f"{name}: ascending `below` bounds, and a last bucket without one")
        return self


class RuleSettings(_Strict):
    name: str = Field(min_length=1, max_length=32)
    horizon: int = Field(ge=1)
    stop_pct: float | None = Field(default=None, gt=0, lt=100)
    target_pct: float | None = Field(default=None, gt=0)

    def rule(self) -> Rule:
        return Rule(self.name, self.horizon, self.stop_pct, self.target_pct)


class TradeSettings(_Strict):
    primary_rule: str
    rules: list[RuleSettings] = Field(min_length=1)
    costs: CostSettings

    @model_validator(mode="after")
    def _names(self) -> "TradeSettings":
        names = [r.name for r in self.rules]
        if len(set(names)) != len(names):
            raise ValueError("rule names must be unique")
        if self.primary_rule not in names:
            raise ValueError(f"primary_rule {self.primary_rule!r} is not one of the rules {names}")
        return self

    @classmethod
    def load(cls, path: Path) -> "TradeSettings":
        return cls.model_validate((yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {})["trades"])


def bucket_pct(buckets: list[Bucket], value: float | None) -> float:
    """The bucket's percentage for `value`; an unknown value takes the dearest bucket."""
    if value is None:
        return max(b.pct for b in buckets)
    for b in buckets:
        if b.below is None or value < b.below:
            return b.pct
    return buckets[-1].pct


def round_trip_cost(entry_price: float, dollar_volume: float | None, costs: CostSettings) -> float:
    """Both sides: (half spread by price + slippage by dollar volume) x 2, as a fraction of the entry."""
    per_side = bucket_pct(costs.spread_by_price, entry_price) + bucket_pct(costs.slippage_by_dollar_volume,
                                                                           dollar_volume)
    return 2 * per_side / 100


class _Bars:
    """Stored bars with Alpaca's answers: per (ticker, session) present (as a DayBar on the entry basis), absent
    (Alpaca answered without it) or pending."""

    def __init__(self, s: Session, closes: Closes) -> None:
        self.rows = {(b.ticker, b.session): b for b in s.scalars(select(PriceBarRow))}
        self.closes = closes

    def day(self, ticker: str, d: dt.date, factor: float) -> tuple[str, DayBar | None, list[str]]:
        b = self.rows.get((ticker, d))
        answered = (ticker, d) in self.closes.alpaca_absent
        if b is None or b.close is None:
            return ("absent" if answered else "pending"), None, []
        if None in (b.open, b.high, b.low):
            if not answered:
                return "pending", None, []
            c = b.close * factor                                  # only a close (Finviz): no range to test
            return "present", DayBar(d, c, c, c, c), ["range_missing"]
        return "present", DayBar(d, b.open * factor, b.high * factor, b.low * factor, b.close * factor), []

    def dollar_volume(self, ticker: str, d: dt.date) -> float | None:
        b = self.rows.get((ticker, d))
        return b.close * b.volume if b is not None and b.close is not None and b.volume is not None else None


def _factor(splits: list[CorporateActionRow], entry: dt.date, d: dt.date) -> float:
    """Multiply a price of session `d` by this to put it on the entry session's basis."""
    f = 1.0
    for a in splits:
        if entry < a.ex_date <= d:
            f *= a.new_rate / a.old_rate
    return f


def trade(bars: _Bars, closes: Closes, splits: dict[str, list[CorporateActionRow]], calendar: Any, ticker: str,
          entry: dt.date, rule: Rule, costs: CostSettings) -> dict[str, Any]:
    """One trade -> the TradeOutcomeRow values (status, prices, returns, flags)."""
    out: dict[str, Any] = {"status": "pending", "entry_open": None, "exit_at": None, "exit_price": None,
                           "exit_reason": "", "gross_ret": None, "cost": None, "ret": None, "spy_return": None,
                           "excess": None, "flags": []}
    time_exit = calendar.nth_session(entry, rule.horizon + 1)
    state = closes.open_state(ticker, entry)
    if state == "lost":
        return {**out, "status": "no_entry"}
    if state != "present":
        return out
    entry_open = closes.open[(ticker, entry)]
    flags: set[str] = set()
    mine = splits.get(ticker, [])
    days: list[DayBar] = []
    complete = True
    for d in sessions_between(calendar, entry, time_exit):
        factor = _factor(mine, entry, d)
        st, bar, extra = bars.day(ticker, d, factor)
        if st == "pending":
            complete = False
            break
        if st == "absent":
            if d == entry:                                       # an open but no bar: the open is the only price
                bar = DayBar(d, entry_open, entry_open, entry_open, entry_open)
                flags.add("range_missing")
            else:
                flags.add("halted_days")
                continue
        if d == entry:
            bar = DayBar(d, entry_open, bar.high, bar.low, bar.close)
        if factor != 1.0:
            flags.add("split_adjusted")
        flags.update(extra)
        days.append(bar)
    exit_: Exit | None = first_exit(entry_open, days, rule)
    if exit_ is None:
        if not complete:
            return out
        last = days[-1]
        if last.session == time_exit:
            exit_ = Exit(time_exit, last.close, "time")
        else:
            exit_ = Exit(last.session, last.close, "last_close")
            flags.add("exit_at_last_close")
    spy_open = closes.open_state(BENCHMARK, entry)
    spy_close = closes.state(BENCHMARK, exit_.session)
    if spy_open == "lost" or spy_close in ("lost", "ticker_missing"):
        return {**out, "status": "missing_data", "entry_open": entry_open}
    if spy_open != "present" or spy_close != "present":
        return out
    spy_factor = _factor(splits.get(BENCHMARK, []), entry, exit_.session)
    spy = closes.close[(BENCHMARK, exit_.session)] * spy_factor / closes.open[(BENCHMARK, entry)] - 1
    volume = bars.dollar_volume(ticker, calendar.previous_trading_day(entry))
    if volume is None:
        flags.add("volume_unknown")
    cost = round_trip_cost(entry_open, volume, costs)
    gross = exit_.price / entry_open - 1
    net = gross - cost
    return {"status": "measured", "entry_open": entry_open, "exit_at": exit_.session, "exit_price": exit_.price,
            "exit_reason": exit_.reason, "gross_ret": gross, "cost": cost, "ret": net, "spy_return": spy,
            "excess": net - spy, "flags": sorted(flags)}


def measure_trades(s: Session, calendar: Any, now: dt.datetime, settings: TradeSettings) -> dict[str, int]:
    """Create or update the trade outcomes of every subject (not c1) under every rule; -> counts of this pass."""
    closes = Closes(s, calendar, now, Backfill())
    bars = _Bars(s, closes)
    splits = splits_by_ticker(s)
    rules = [r.rule() for r in settings.rules]
    rows = {(o.subject_type, o.subject_id, o.ticker, o.rule): o for o in s.scalars(select(TradeOutcomeRow))}
    excluded = no_open_runs(s)
    counts = {"measured": 0, "pending": 0, "no_entry": 0, "missing_data": 0}
    for x in subjects(s):
        if x.run_id in excluded:
            continue
        entry = calendar.first_open_after(x.at)
        for rule in rules:
            row = rows.get((x.type, x.id, x.ticker, rule.name))
            if row is not None and row.status in FINAL:
                continue
            values = trade(bars, closes, splits, calendar, x.ticker, entry, rule, settings.costs)
            if row is None:
                row = TradeOutcomeRow(run_id=x.run_id, subject_type=x.type, subject_id=x.id, ticker=x.ticker,
                                      subject_at=x.at, rule=rule.name, horizon=rule.horizon, entry_session=entry,
                                      exit_session=calendar.nth_session(entry, rule.horizon + 1), status="pending",
                                      flags=[])
                s.add(row)
            for k, v in values.items():
                setattr(row, k, v)
            row.measured_at = now if row.status in FINAL else None
            counts[row.status] += 1
    s.flush()
    return counts
