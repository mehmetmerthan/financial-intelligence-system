"""Session arithmetic of MarketCalendar (entry sessions, horizons, last completed session) at fixed New York times."""
from __future__ import annotations

import datetime as dt

import pytest

from company.core.clock import NY, UTC, load_calendar
from company.services.finviz.catalog import find_root

CAL = load_calendar(find_root())
D = dt.date.fromisoformat


def ny(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s).replace(tzinfo=NY)


@pytest.mark.parametrize("when,want", [
    ("2026-10-05T08:00", "2026-10-05"),        # Monday pre-market -> today's open
    ("2026-10-05T09:29:59", "2026-10-05"),
    ("2026-10-05T09:30", "2026-10-06"),        # strictly after: the open itself is too late
    ("2026-10-05T11:00", "2026-10-06"),
    ("2026-10-02T17:00", "2026-10-05"),        # Friday evening -> Monday
    ("2026-10-03T12:00", "2026-10-05"),        # Saturday
    ("2026-11-25T10:00", "2026-11-27"),        # Thanksgiving (11-26) is skipped
    ("2026-07-02T16:30", "2026-07-06"),        # Independence Day observed (07-03)
])
def test_first_open_after(when, want):
    assert CAL.first_open_after(ny(when)) == D(want)


@pytest.mark.parametrize("when,want", [
    ("2026-10-05T08:00", "2026-10-02"),        # Monday pre-market -> Friday
    ("2026-10-05T15:59", "2026-10-02"),
    ("2026-10-05T16:00", "2026-10-05"),
    ("2026-11-27T12:59", "2026-11-25"),        # early-close day before 13:00; Thanksgiving skipped
    ("2026-11-27T13:00", "2026-11-27"),        # early close counts
    ("2026-07-06T08:00", "2026-07-02"),        # after a holiday: the session before it
    ("2026-10-04T12:00", "2026-10-02"),        # Sunday
])
def test_last_completed_session(when, want):
    assert CAL.last_completed_session(ny(when)) == D(want)


@pytest.mark.parametrize("first,n,want", [
    ("2026-10-05", 1, "2026-10-05"),
    ("2026-10-05", 5, "2026-10-09"),
    ("2026-10-05", 10, "2026-10-16"),
    ("2026-11-23", 5, "2026-11-30"),           # Thanksgiving inside the horizon
    ("2026-12-28", 5, "2027-01-04"),           # across the year end (2027-01-01 holiday)
])
def test_nth_session(first, n, want):
    assert CAL.nth_session(D(first), n) == D(want)


def test_session_times_follow_daylight_saving_time():
    assert CAL.session_open(D("2026-10-30")).astimezone(UTC).hour == 13      # 09:30 EDT
    assert CAL.session_open(D("2026-11-02")).astimezone(UTC).hour == 14      # 09:30 EST (DST ends 2026-11-01)
    assert CAL.session_close(D("2026-11-27")).time() == dt.time(13, 0)
    assert CAL.session_close(D("2026-10-05")).time() == dt.time(16, 0)


def test_non_trading_days_and_naive_times_are_rejected():
    assert not CAL.is_trading_day(D("2026-10-03")) and not CAL.is_trading_day(D("2026-11-26"))
    with pytest.raises(ValueError, match="not a trading day"):
        CAL.session_open(D("2026-11-26"))
    with pytest.raises(ValueError, match="aware"):
        CAL.first_open_after(dt.datetime(2026, 10, 5, 8, 0))
    with pytest.raises(ValueError, match="not a trading day"):
        CAL.nth_session(D("2026-10-03"), 1)


def test_missing_year_raises_instead_of_guessing():
    with pytest.raises(ValueError, match="no holiday list for 2028"):
        CAL.is_trading_day(D("2028-01-03"))
    with pytest.raises(ValueError, match="2028"):
        CAL.next_trading_day(D("2027-12-31"))
