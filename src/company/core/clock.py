"""Time for the whole company: an injectable clock and the exchange calendar (docs/01-architecture.md §6.7).

All market logic runs on America/New_York and `MarketCalendar` (config/finviz_market_calendar.yaml), the single
calendar implementation shared with the Finviz gateway. Stored timestamps are always timezone-aware.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Protocol
from zoneinfo import ZoneInfo

from company.services.finviz.normalize import MarketCalendar

NY = ZoneInfo("America/New_York")
UTC = dt.timezone.utc
CALENDAR_FILE = Path("config") / "finviz_market_calendar.yaml"


class Clock(Protocol):
    def now(self) -> dt.datetime: ...


class SystemClock:
    def now(self) -> dt.datetime:
        return dt.datetime.now(UTC)


class FakeClock:
    """Test clock. `time()` / `sleep()` let the Finviz gateway share it (its clock= and sleep= arguments)."""

    def __init__(self, start: dt.datetime) -> None:
        if start.tzinfo is None:
            raise ValueError("FakeClock needs an aware start time")
        self._t = start.astimezone(UTC)
        self.sleeps: list[float] = []

    def now(self) -> dt.datetime:
        return self._t

    def set(self, at: dt.datetime) -> None:
        if at.tzinfo is None:
            raise ValueError("FakeClock.set needs an aware datetime")
        self._t = at.astimezone(UTC)

    def advance(self, seconds: float) -> None:
        self._t += dt.timedelta(seconds=seconds)

    def time(self) -> float:
        return self._t.timestamp()

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.advance(seconds)


def load_calendar(root: Path) -> MarketCalendar:
    return MarketCalendar.load(Path(root) / CALENDAR_FILE)


def ny_date(at: dt.datetime) -> dt.date:
    return at.astimezone(NY).date()


def require_aware(at: dt.datetime, what: str = "timestamp") -> dt.datetime:
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError(f"{what} must be timezone-aware: {at!r}")
    return at
