"""Budget guard: reserve the worst case before a call, settle with actual usage after (decision D36).

Two limits, both read from `llm_calls` (a settled call counts its cost, an open or unsettled call its reservation):
- the daily fuse against runaway bugs (per New York day), sized so it never cuts a normal run: preflight refuses a run
  whose worst-case full day exceeds it (owner decision 2026-10-09);
- the monthly cap (owner decision 2026-11-04, D50 and D51; `budget.monthly_cap_usd`, per New York calendar month). It
  is a budget: a call that does not fit is not made, and the analysts keep the CEO's share free, so a day that reaches
  the cap ends with fewer assessments instead of none. Preflight skips the LLM steps when what is left this month
  cannot pay for a minimal day.
Both limits count every call the API key pays: the guard of a daily run also reads the rehearsal database
(data/dryrun.db), a rehearsal's guard the production database (`shared`; dry runs pay nothing and share nothing).
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from pathlib import Path

from sqlalchemy import func, select

from company.core.clock import NY
from company.services.database.engine import Database
from company.services.database.tables import LlmCallRow

DAWN = dt.datetime(2000, 1, 1, tzinfo=dt.timezone.utc)
DAILY_FUSE, MONTHLY_CAP = "daily fuse", "monthly cap"      # the first words of a BudgetExceeded message


class BudgetExceeded(Exception):
    def __init__(self, needed: float, remaining: float, limit: str = DAILY_FUSE) -> None:
        period = "this month" if limit == MONTHLY_CAP else "today"
        super().__init__(f"{limit}: this call may cost up to ${needed:.4f}, ${remaining:.4f} left {period}")
        self.needed, self.remaining, self.limit = needed, remaining, limit


def day_window(now: dt.datetime) -> tuple[dt.datetime, dt.datetime]:
    d = now.astimezone(NY).date()
    start = dt.datetime.combine(d, dt.time(0), NY)
    return start, dt.datetime.combine(d + dt.timedelta(days=1), dt.time(0), NY)


def month_window(now: dt.datetime) -> tuple[dt.datetime, dt.datetime]:
    """The New York calendar month that contains `now`."""
    d = now.astimezone(NY).date()
    first = d.replace(day=1)
    following = (first + dt.timedelta(days=32)).replace(day=1)
    return dt.datetime.combine(first, dt.time(0), NY), dt.datetime.combine(following, dt.time(0), NY)


def full_day_worst_case(screener_call: float, analyst_call: float, ceo_call: float, max_candidates: int,
                        tool_step_limit: int) -> float:
    """Worst case of a full normal day at reservation values: the screener's tool loop at its step limit plus one
    repair, `max_candidates` analyst calls and the CEO, each with one repair (the most the gateway makes)."""
    return screener_call * (tool_step_limit + 1) + 2 * analyst_call * max_candidates + 2 * ceo_call


class BudgetGuard:
    def __init__(self, db: Database, daily_fuse_usd: float, monthly_cap_usd: float | None = None,
                 shared: Sequence[Path] = ()) -> None:
        """`shared`: other SQLite files whose calls the same API key pays; read only, a missing file counts nothing."""
        self.db, self.daily_fuse_usd, self.monthly_cap_usd = db, daily_fuse_usd, monthly_cap_usd
        self.shared = tuple(Path(p) for p in shared)

    @staticmethod
    def _booked(db: Database, start: dt.datetime, end: dt.datetime, run_id: str | None) -> float:
        with db.session() as s:
            q = select(func.coalesce(func.sum(func.coalesce(LlmCallRow.cost_usd, LlmCallRow.reserved_usd)), 0.0)) \
                .where(LlmCallRow.started_at >= start, LlmCallRow.started_at < end)
            if run_id is not None:
                q = q.where(LlmCallRow.run_id == run_id)
            return float(s.scalar(q))

    def booked(self, start: dt.datetime, end: dt.datetime, run_id: str | None = None) -> float:
        total = self._booked(self.db, start, end, run_id)
        for path in self.shared:
            if path.exists():                     # never create or migrate the other database: a plain read
                other = Database(f"sqlite:///{path.resolve().as_posix()}")
                try:
                    total += self._booked(other, start, end, run_id)
                finally:
                    other.dispose()
        return total

    def day_left(self, now: dt.datetime) -> float:
        return self.daily_fuse_usd - self.booked(*day_window(now))

    def month_left(self, now: dt.datetime) -> float | None:
        """Money left under this month's cap; None without a cap."""
        if self.monthly_cap_usd is None:
            return None
        return self.monthly_cap_usd - self.booked(*month_window(now))

    def remaining(self, now: dt.datetime) -> float:
        """Money a call may still use now: the smaller of what is left under today's fuse and this month's cap."""
        month = self.month_left(now)
        day = self.day_left(now)
        return day if month is None else min(day, month)

    def check(self, reserve_usd: float, now: dt.datetime, hold_back_usd: float = 0.0) -> None:
        """Raise BudgetExceeded unless `reserve_usd` plus `hold_back_usd` fits under today's fuse and this month's
        cap."""
        need = reserve_usd + hold_back_usd
        day = self.day_left(now)
        if need > day:
            raise BudgetExceeded(need, day, DAILY_FUSE)
        month = self.month_left(now)
        if month is not None and need > month:
            raise BudgetExceeded(need, month, MONTHLY_CAP)

    def spend(self, now: dt.datetime, run_id: str | None = None) -> dict[str, float]:
        """Spend of a run, today, this month, the last 30 days and since the start."""
        end = now + dt.timedelta(seconds=1)
        out = {"today": self.booked(day_window(now)[0], end), "month": self.booked(month_window(now)[0], end),
               "last_30_days": self.booked(now - dt.timedelta(days=30), end), "since_start": self.booked(DAWN, end)}
        if run_id is not None:
            out["run"] = self.booked(DAWN, end, run_id)
        return out
