"""price_session from the fetch time (America/New_York) and the US exchange calendar - fixed-time tests."""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from company.services.finviz.normalize import MarketCalendar

from .conftest import ROOT

NY = ZoneInfo("America/New_York")
CAL = MarketCalendar.load(ROOT / "config" / "finviz_market_calendar.yaml")


def at(s: str, tz=NY) -> dt.datetime:
    return dt.datetime.fromisoformat(s).replace(tzinfo=tz)


@pytest.mark.parametrize("when,want", [
    ("2026-10-07T07:20", "premarket"),     # Wed, owner's live check (08:50 too)
    ("2026-10-07T09:29:59", "premarket"),
    ("2026-10-07T09:30", "intraday"),
    ("2026-10-07T13:27", "intraday"),      # owner's live check: price 528.89 vs prev_close 529.3 -> live price
    ("2026-10-07T15:59:59", "intraday"),
    ("2026-10-07T16:00", "after_close"),
    ("2026-10-07T23:59", "after_close"),
    ("2026-10-07T00:05", "premarket"),
    ("2026-10-03T12:00", "closed"),        # Saturday
    ("2026-10-04T17:53", "closed"),        # Sunday (MSFT fixture)
    ("2026-11-26T11:00", "closed"),        # Thanksgiving
    ("2026-04-03T11:00", "closed"),        # Good Friday
    ("2026-07-03T11:00", "closed"),        # Independence Day observed (Jul 4 is a Saturday)
    ("2026-11-27T12:59", "intraday"),      # day after Thanksgiving: early close 13:00
    ("2026-11-27T13:00", "after_close"),
    ("2026-12-24T13:30", "after_close"),   # Christmas Eve early close
    ("2027-06-18T11:00", "closed"),        # Juneteenth observed (Jun 19 is a Saturday)
    ("2027-12-24T11:00", "closed"),        # Christmas observed (Dec 25 is a Saturday)
])
def test_sessions_at_fixed_new_york_times(when, want):
    assert CAL.session(at(when)) == (want, None)


@pytest.mark.parametrize("utc,want", [
    ("2026-12-01T14:25", "premarket"),     # 09:25 EST (UTC-5)
    ("2026-12-01T14:35", "intraday"),      # 09:35 EST
    ("2026-07-01T13:35", "intraday"),      # 09:35 EDT (UTC-4)
    ("2026-07-01T20:05", "after_close"),   # 16:05 EDT
])
def test_daylight_saving_time_is_handled(utc, want):
    assert CAL.session(at(utc, dt.timezone.utc))[0] == want


def test_year_without_holiday_list_gives_a_note():
    session, note = CAL.session(at("2031-03-04T10:00"))
    assert session == "intraday" and "2031" in note


def test_calendar_covers_the_current_year():
    """Maintenance guard: add next year's holidays to config/finviz_market_calendar.yaml before it starts."""
    assert dt.date.today().year in CAL.years


def test_calendar_dates_are_weekdays_of_their_year():
    assert all(d.weekday() < 5 for d in CAL.holidays | CAL.early_closes)
    assert len([d for d in CAL.holidays if d.year == 2026]) == 10


def test_bad_calendar_is_rejected(tmp_path):
    p = tmp_path / "cal.yaml"
    p.write_text('timezone: America/New_York\nregular_open: "09:30"\nregular_close: "16:00"\nearly_close: "13:00"\n'
                 "years:\n  2026:\n    holidays: [2026-10-04]\n", encoding="utf-8")
    with pytest.raises(ValueError, match="weekday"):
        MarketCalendar.load(p)
