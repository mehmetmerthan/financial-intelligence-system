"""Budget guard: reserve the worst case before a call, settle with actual usage after (decision D36).

Owner decision 2026-10-09: no budget-based self-limitation. The only cap is a daily fuse against runaway bugs (per
New York day), sized so it never cuts a normal run: preflight refuses a run whose worst-case full day exceeds it.
Spend is read from `llm_calls`: a settled call counts its cost, an open or unsettled call its reservation.
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import func, select

from company.core.clock import NY
from company.services.database.engine import Database
from company.services.database.tables import LlmCallRow

DAWN = dt.datetime(2000, 1, 1, tzinfo=dt.timezone.utc)


class BudgetExceeded(Exception):
    def __init__(self, needed: float, remaining: float) -> None:
        super().__init__(f"daily fuse: this call may cost up to ${needed:.4f}, ${remaining:.4f} left today")
        self.needed, self.remaining = needed, remaining


def day_window(now: dt.datetime) -> tuple[dt.datetime, dt.datetime]:
    d = now.astimezone(NY).date()
    start = dt.datetime.combine(d, dt.time(0), NY)
    return start, dt.datetime.combine(d + dt.timedelta(days=1), dt.time(0), NY)


def full_day_worst_case(screener_call: float, analyst_call: float, ceo_call: float, max_candidates: int,
                        tool_step_limit: int) -> float:
    """Worst case of a full normal day at reservation values: the screener's tool loop at its step limit plus one
    repair, `max_candidates` analyst calls and the CEO, each with one repair (the most the gateway makes)."""
    return screener_call * (tool_step_limit + 1) + 2 * analyst_call * max_candidates + 2 * ceo_call


class BudgetGuard:
    def __init__(self, db: Database, daily_fuse_usd: float) -> None:
        self.db, self.daily_fuse_usd = db, daily_fuse_usd

    def booked(self, start: dt.datetime, end: dt.datetime, run_id: str | None = None) -> float:
        with self.db.session() as s:
            q = select(func.coalesce(func.sum(func.coalesce(LlmCallRow.cost_usd, LlmCallRow.reserved_usd)), 0.0)) \
                .where(LlmCallRow.started_at >= start, LlmCallRow.started_at < end)
            if run_id is not None:
                q = q.where(LlmCallRow.run_id == run_id)
            return float(s.scalar(q))

    def remaining(self, now: dt.datetime) -> float:
        """Money left under today's fuse."""
        return self.daily_fuse_usd - self.booked(*day_window(now))

    def check(self, reserve_usd: float, now: dt.datetime, hold_back_usd: float = 0.0) -> None:
        """Raise BudgetExceeded unless `reserve_usd` plus `hold_back_usd` fits under today's fuse."""
        left = self.remaining(now)
        need = reserve_usd + hold_back_usd
        if need > left:
            raise BudgetExceeded(need, left)

    def spend(self, now: dt.datetime, run_id: str | None = None) -> dict[str, float]:
        """Visibility instead of limits: spend of a run, today, the last 30 days and since the start."""
        end = now + dt.timedelta(seconds=1)
        out = {"today": self.booked(day_window(now)[0], end), "last_30_days": self.booked(now - dt.timedelta(days=30),
                                                                                            end),
               "since_start": self.booked(DAWN, end)}
        if run_id is not None:
            out["run"] = self.booked(DAWN, end, run_id)
        return out
