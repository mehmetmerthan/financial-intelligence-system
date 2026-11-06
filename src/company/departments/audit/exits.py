"""Exit rules on daily bars (decision D51): where a long trade from a session's open leaves.

A rule has an optional stop and target in percent of the entry open and a time exit (the close of its last session).
Daily bars give each session's open, high, low and close, not their order, so the rules are fixed and cautious:
- a later session that opens beyond the stop or the target fills at that open (a gap: the order could not fill
  better);
- inside a session the stop is checked before the target: when both lie in one bar's range the order is unknown, and
  the stop is the cautious guess; a stop or target touched inside a session fills at its price;
- on the entry session the trade starts at the open, so only the range counts;
- without a stop or target hit, the trade leaves at the close of the last session it is given (the caller decides
  whether that is the time exit or the last close a name had).

A rule may check its stop on closes only (`stop_on_close`, the Lab's exit grid): the trade leaves at the close of the
first session that closes at or below the stop, and a session that only trades below it, or opens below it, does not
end the trade. The target stays a resting order: a session that reaches it fills there first, because the close is the
session's last price.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    name: str
    horizon: int                          # sessions after the entry session; the time exit is the close of the last
    stop_pct: float | None = None         # e.g. 10 = leave at 10 % below the entry open
    target_pct: float | None = None       # e.g. 20 = leave at 20 % above the entry open
    stop_on_close: bool = False           # the stop is checked on session closes only (sold at that close)


@dataclass(frozen=True)
class DayBar:
    session: dt.date
    open: float
    high: float
    low: float
    close: float


@dataclass(frozen=True)
class Exit:
    session: dt.date
    price: float
    reason: str                           # stop | target | time | last_close


def stop_and_target(entry_open: float, rule: Rule) -> tuple[float | None, float | None]:
    stop = entry_open * (1 - rule.stop_pct / 100) if rule.stop_pct else None
    target = entry_open * (1 + rule.target_pct / 100) if rule.target_pct else None
    return stop, target


def first_exit(entry_open: float, days: list[DayBar], rule: Rule) -> Exit | None:
    """The stop or target exit inside `days` (the entry session first, then later sessions in order), or None."""
    stop, target = stop_and_target(entry_open, rule)
    for i, d in enumerate(days):
        if rule.stop_on_close:
            if target is not None and d.high >= target:
                return Exit(d.session, d.open if i > 0 and d.open >= target else target, "target")
            if stop is not None and d.close <= stop:
                return Exit(d.session, d.close, "stop")
            continue
        if i > 0:
            if stop is not None and d.open <= stop:
                return Exit(d.session, d.open, "stop")
            if target is not None and d.open >= target:
                return Exit(d.session, d.open, "target")
        if stop is not None and d.low <= stop:
            return Exit(d.session, stop, "stop")
        if target is not None and d.high >= target:
            return Exit(d.session, target, "target")
    return None
