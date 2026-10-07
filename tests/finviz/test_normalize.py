"""Value conversion per value_type and the two-value splits (computed keys, owner decision 2026-10-07)."""
from __future__ import annotations

import datetime as dt
import re
from zoneinfo import ZoneInfo

import pytest

from company.services.finviz.errors import ParseError
from company.services.finviz.normalize import (SPLIT_FORMATS, Context, convert, convert_part, ext_price_datetime,
                                               news_datetimes, normalize_record, price_datetime, sec_form4_datetime,
                                               split_cell)

TZ = ZoneInfo("America/New_York")


def ctx(at: str = "2026-10-05T10:00", today: str | None = None) -> Context:
    f = dt.datetime.fromisoformat(at).replace(tzinfo=TZ)
    return Context(fetched_at=f, today=dt.date.fromisoformat(today) if today else f.date(), base_url="https://finviz.com", tz=TZ)


@pytest.mark.parametrize("vt,raw,want", [
    ("decimal", "517.53", 517.53), ("decimal", "+4.73", 4.73), ("decimal", "-0.33", -0.33),
    ("percent", "0.92%", 0.92), ("percent", "-2.03%", -2.03), ("percent", "+1.36%", 1.36), ("percent", "646779.37%", 646779.37),
    ("number_with_suffix", "3842.94B", 3842940000000.0), ("number_with_suffix", "-0.39M", -390000.0),
    ("number_with_suffix", "31.42K", 31420.0), ("currency", "$753.68M", 753680000.0),
    ("integer", "17,822,339", 17822339), ("integer", "223000", 223000),
    ("boolean", "Yes", True), ("boolean", "No", False),
    ("date", "Nov 19, 2026", dt.date(2026, 11, 19)), ("date", "11/19/2026", dt.date(2026, 11, 19)),
    ("date", "Sep-30-26", dt.date(2026, 9, 30)),
    ("text_list", "DJIA, NDX, S&P 500", ["DJIA", "NDX", "S&P 500"]),
    ("url", "/news/396255/x", "https://finviz.com/news/396255/x"), ("url", "https://a.b/c", "https://a.b/c"),
    ("text", "Microsoft Corp", "Microsoft Corp"), ("enum", "Technology", "Technology"),
])
def test_convert(vt, raw, want):
    assert convert(vt, raw, "k", ctx()) == want


@pytest.mark.parametrize("raw", ["-", "—", "- -", "", None])
def test_null_tokens(raw):
    assert convert("decimal", raw, "k", ctx()) is None


@pytest.mark.parametrize("vt,raw", [("decimal", "abc"), ("percent", "1.2x"), ("boolean", "Maybe"), ("date", "32/13/2026")])
def test_bad_values_raise(vt, raw):
    with pytest.raises(ParseError):
        convert(vt, raw, "k", ctx())


def test_price_datetime_year_and_rollover():
    assert price_datetime("Oct 02 • 3:59 PM ET", ctx("2026-10-04T17:53")) == dt.datetime(2026, 10, 2, 15, 59, tzinfo=TZ)
    assert price_datetime("Dec 31 • 4:00 PM ET", ctx("2027-01-02T09:00")).year == 2026


def test_ext_price_datetime():
    main = dt.datetime(2026, 10, 2, 15, 59, tzinfo=TZ)
    assert ext_price_datetime("Aftermarket • 7:59 PM ET", ctx("2026-10-04T17:53"), main) == dt.datetime(2026, 10, 2, 19, 59, tzinfo=TZ)
    assert ext_price_datetime("Premarket • 8:30 AM ET", ctx("2026-10-05T08:31"), main) == dt.datetime(2026, 10, 5, 8, 30, tzinfo=TZ)
    with pytest.raises(ParseError):
        ext_price_datetime("Overnight • 1:00 AM ET", ctx(), main)


def test_news_date_propagation_and_today():
    got = news_datetimes(["Today 07:30AM", "06:00AM", "Oct-03-26 07:23PM", "05:00PM", "Sep-29-26 06:00AM"], ctx("2026-10-04T17:53"))
    assert [d.isoformat() for d in got] == ["2026-10-04T07:30:00-04:00", "2026-10-04T06:00:00-04:00",
                                            "2026-10-03T19:23:00-04:00", "2026-10-03T17:00:00-04:00",
                                            "2026-09-29T06:00:00-04:00"]
    with pytest.raises(ParseError):
        news_datetimes(["07:30AM"], ctx())


@pytest.mark.parametrize("raw,today,want", [
    ("Jul 29 AMC", "2026-10-05", ("2026-07-29", "after_close", False)),
    ("Jan 28 BMO", "2026-10-05", ("2027-01-28", "before_open", True)),
    ("Oct 05 BMO", "2026-10-05", ("2026-10-05", "before_open", True)),
    ("Jul 29/a", "2026-10-05", ("2026-07-29", "after_close", False)),
    ("Aug 05/b", "2026-08-01", ("2026-08-05", "before_open", True)),
    ("-", "2026-10-05", (None, None, None)),
])
def test_earnings_split(catalog, raw, today, want):
    c = ctx(today=today)
    defs = catalog.computed("get_quote")
    parts = split_cell("earnings_date", raw)
    got = tuple(convert_part(n, defs[n], parts, c) for n in ("earnings_date", "earnings_timing", "earnings_is_upcoming"))
    assert (got[0].isoformat() if got[0] else None, got[1], got[2]) == want


def test_snapshot_splits_from_catalog_examples(catalog):
    """MSFT catalog examples -> computed single-value keys; composite keys disappear unless a part reuses them."""
    sid = "quote.overview.snapshot"
    raw = {f["key"]: f["example_large"] for f in catalog.free_fields(sid)}
    vt = {f["key"]: f["value_type"] for f in catalog.sections[sid]["fields"]}
    out = normalize_record(raw, sid, vt, catalog.splits("get_quote"), ctx("2026-10-05T10:00"))
    expect = {"dividend_est": 3.90, "dividend_yield": 0.75, "dividend_ttm": 3.64, "dividend_ttm_yield": 0.70,
              "dividend_growth_3y": 10.20, "dividend_growth_5y": 10.20, "optionable": True, "shortable": True,
              "eps_growth_past_3y": 22.83, "eps_growth_past_5y": 17.38, "sales_growth_past_3y": 16.12,
              "sales_growth_past_5y": 14.57, "eps_surprise_pct": 11.81, "revenue_surprise_pct": 2.72,
              "high_52w_price": 553.72, "high_52w_distance": -6.54, "low_52w_price": 349.20, "low_52w_distance": 48.20,
              "volatility_week": 2.02, "volatility_month": 2.11, "earnings_date": dt.date(2026, 7, 29),
              "earnings_timing": "after_close", "earnings_is_upcoming": False}
    assert {k: out[k] for k in expect} == expect
    for gone in ("option_short", "high_52w", "low_52w", "volatility_week_month", "eps_sales_surprise",
                 "dividend_growth_3y_5y", "eps_growth_past_3y_5y", "sales_growth_past_3y_5y"):
        assert gone not in out
    two_numbers = re.compile(r"\d\S*\s+\S*\d")
    assert not [k for k, v in out.items() if isinstance(v, str) and two_numbers.search(v)]


def test_every_two_value_source_has_a_split_format(catalog):
    for cid in catalog.v0_ids:
        for ref in catalog.splits(cid):
            assert catalog.ref_key(ref) in SPLIT_FORMATS, ref


def test_every_split_format_of_a_v0_section_is_declared_computed(catalog):
    sources = {catalog.ref_key(r) for r in catalog.splits("get_quote")}
    for sid in ("quote.overview.snapshot", "quote.etf.snapshot"):
        for f in catalog.free_fields(sid):
            if f["key"] in SPLIT_FORMATS:
                assert f["key"] in sources, f"{sid}:{f['key']} is a two-value cell without computed keys"


def test_range_split():
    assert split_cell("range_52w", "349.20 - 553.72") == ["349.20", "553.72"]
    assert split_cell("dividend_growth_3y_5y", "- -") == [None, None]
    with pytest.raises(ParseError):
        split_cell("high_52w", "553.72")



@pytest.mark.parametrize("raw,want", [("Hold \u2192 Buy", ["Hold", "Buy"]), ("Overweight", [None, "Overweight"]),
                                      ("$550 \u2192 $610", ["$550", "$610"]), ("$575", [None, "$575"]), ("", [None, None])])
def test_arrow_split(raw, want):
    assert split_cell("rating_change", raw) == want


def test_insider_dates():
    c = ctx("2026-10-05T10:00")
    assert convert("date", "Sep 14 '26", "insider_trade_date", c) == dt.date(2026, 9, 14)
    assert convert("date", "Today", "rating_date", c) == dt.date(2026, 10, 5)
    assert sec_form4_datetime("Sep 15 06:04 PM", c) == dt.datetime(2026, 9, 15, 18, 4, tzinfo=TZ)
    assert sec_form4_datetime("Dec 04 04:30 PM", c).year == 2025  # not after the fetch date
