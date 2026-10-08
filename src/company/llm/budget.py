"""Budget guard: reserve the worst case before a call, settle with actual usage after (decision D36).

Spend is read from `llm_calls`: a settled call counts its cost, an open or unsettled call its reservation. Two
windows: the New York day (daily cap) and the subscription billing cycle starting on `billing_cycle_day` at UTC
midnight (days 29–31 are clamped to the month end). Without a billing day the cycle window is the last 31 days,
the conservative choice; a real run refuses to start in that state (runtime preflight).
"""
from __future__ import annotations

import calendar
import datetime as dt
from dataclasses import dataclass

from sqlalchemy import func, select

from company.core.clock import NY, UTC
from company.services.database.engine import Database
from company.services.database.tables import LlmCallRow


class BudgetExceeded(Exception):
    def __init__(self, cap: str, needed: float, remaining: float) -> None:
        super().__init__(f"{cap} cap: this call may cost up to ${needed:.4f}, ${remaining:.4f} left")
        self.cap, self.needed, self.remaining = cap, needed, remaining


@dataclass(frozen=True)
class Caps:
    daily_usd: float
    cycle_usd: float
    billing_cycle_day: int | None


def _clamped(year: int, month: int, day: int) -> dt.datetime:
    return dt.datetime(year, month, min(day, calendar.monthrange(year, month)[1]), tzinfo=UTC)


def cycle_window(now: dt.datetime, billing_cycle_day: int | None) -> tuple[dt.datetime, dt.datetime]:
    n = now.astimezone(UTC)
    if billing_cycle_day is None:
        return n - dt.timedelta(days=31), n + dt.timedelta(days=1)
    start = _clamped(n.year, n.month, billing_cycle_day)
    if n < start:
        y, m = (n.year - 1, 12) if n.month == 1 else (n.year, n.month - 1)
        return _clamped(y, m, billing_cycle_day), start
    y, m = (n.year + 1, 1) if n.month == 12 else (n.year, n.month + 1)
    return start, _clamped(y, m, billing_cycle_day)


def day_window(now: dt.datetime) -> tuple[dt.datetime, dt.datetime]:
    d = now.astimezone(NY).date()
    start = dt.datetime.combine(d, dt.time(0), NY)
    return start, dt.datetime.combine(d + dt.timedelta(days=1), dt.time(0), NY)


class BudgetGuard:
    def __init__(self, db: Database, caps: Caps) -> None:
        self.db, self.caps = db, caps

    def booked(self, start: dt.datetime, end: dt.datetime) -> float:
        with self.db.session() as s:
            q = select(func.coalesce(func.sum(func.coalesce(LlmCallRow.cost_usd, LlmCallRow.reserved_usd)), 0.0)) \
                .where(LlmCallRow.started_at >= start, LlmCallRow.started_at < end)
            return float(s.scalar(q))

    def remaining(self, now: dt.datetime) -> tuple[float, float]:
        """(left today, left in this billing cycle)."""
        return (self.caps.daily_usd - self.booked(*day_window(now)),
                self.caps.cycle_usd - self.booked(*cycle_window(now, self.caps.billing_cycle_day)))

    def check(self, reserve_usd: float, now: dt.datetime, hold_back_usd: float = 0.0) -> None:
        """Raise BudgetExceeded unless `reserve_usd` plus `hold_back_usd` fits under both caps."""
        daily, cycle = self.remaining(now)
        need = reserve_usd + hold_back_usd
        if need > daily:
            raise BudgetExceeded("daily", need, daily)
        if need > cycle:
            raise BudgetExceeded("billing-cycle", need, cycle)
