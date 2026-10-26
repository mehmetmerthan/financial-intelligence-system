"""The candidate rule (owner 2026-10-26): the screener proposed 2 of 6 usable rows on 2026-10-15 and 6 of 40+ in
rehearsal 20261023-39ab74 (limit 8). Target = min(max_candidates, usable rows), a usable row being a row of the run's
screens whose newest headline (Finviz's News Time) is from the last 7 days; the code adds the usable rows the
specialist did not propose, in screen order, up to the target, marked as added by code."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

from company.core.clock import NY
from company.departments.research.department import fill_candidates, headline_fresh, usable_rows

NOW = dt.datetime(2026, 10, 23, 9, 2, tzinfo=NY)


def test_finviz_news_times_within_seven_days():
    assert headline_fresh("33 min", NOW, 7) and headline_fresh("2 hours", NOW, 7) and headline_fresh("Oct-16", NOW, 7)
    assert not headline_fresh("Oct-15", NOW, 7) and not headline_fresh("Sep-30", NOW, 7)
    assert headline_fresh("Dec-30", dt.datetime(2027, 1, 4, 8, 0, tzinfo=NY), 7)          # across the new year
    assert not any(headline_fresh(x, NOW, 7) for x in (None, "", "-", "yesterday"))


def screen(sid, n, rows):
    return SimpleNamespace(id=sid, n=n, rows=[{"ticker": t, "news_time": nt} for t, nt in rows])


SCREENS = [screen(12, 2, [("AAA", "Oct-01"), ("BBB", "2 hours"), ("SPY", "5 min"), ("CCC", "Oct-20")]),
           screen(11, 1, [("DDD", "Oct-22"), ("BBB", "2 hours"), ("EEE", None), ("FFF", "40 min")])]


def test_usable_rows_in_screen_order_each_ticker_once():
    usable = usable_rows(SCREENS, NOW, 7)
    assert [(u.ticker, u.n, u.row) for u in usable] == [("DDD", 1, 1), ("BBB", 1, 2), ("FFF", 1, 4), ("CCC", 2, 4)]


def test_the_code_fills_the_list_up_to_the_smaller_of_the_limit_and_the_usable_rows():
    usable = usable_rows(SCREENS, NOW, 7)                                   # 4 usable rows
    target, added = fill_candidates(["BBB"], usable, max_candidates=8)
    assert target == 4 and [u.ticker for u in added] == ["DDD", "FFF", "CCC"]    # screen order, BBB already in
    target, added = fill_candidates(["BBB", "AAA"], usable, max_candidates=3)
    assert target == 3 and [u.ticker for u in added] == ["DDD"]                  # AAA (old news) counts as proposed
    assert fill_candidates(["X", "Y", "Z", "W"], usable, max_candidates=8) == (4, [])   # enough proposed
    assert fill_candidates([], [], max_candidates=8) == (0, [])
