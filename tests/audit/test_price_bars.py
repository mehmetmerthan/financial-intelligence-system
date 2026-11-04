"""price_bars() (library-only gateway method) and the verify-prices check, offline on the fixture site."""
from __future__ import annotations

import datetime as dt

import pytest

from company.core.clock import NY, load_calendar
from company.services.finviz import FinvizGateway
from company.services.finviz.errors import BlockedError
from company.services.finviz.fetcher import mock_transport
from company.services.prices.verify import in_window, report, verify
from tests.support.finviz_site import QUOTE_FIXTURES, ROOT, Clock, FixtureSite, captured

CAL = load_calendar(ROOT)


def gateway(tmp_path, responder, rules=None):
    clock = Clock(captured(QUOTE_FIXTURES["MSFT"][0]))
    rules_path = None
    if rules is not None:
        rules_path = tmp_path / "rules.yaml"
        rules_path.write_text(f"required_filters: {rules}\n", encoding="utf-8")
    return FinvizGateway(ROOT, data_dir=tmp_path / "data", rules_path=rules_path, transport=mock_transport(responder),
                         clock=clock, sleep=clock.sleep)


def test_bars_have_ohlc_prev_close_and_volume_without_rules_or_screen_log(tmp_path):
    site = FixtureSite()
    gw = gateway(tmp_path, site, rules='["sh_price_o1"]')        # a mandatory filter must not drop tracked tickers
    r = gw.price_bars(["koss", "MSFT", "TDUP", "SPY", "ZZZZ"])
    bars = {b.ticker: b.model_dump() for b in r.rows}
    assert set(bars) == {"KOSS", "MSFT", "TDUP", "SPY"}
    assert set(bars["MSFT"]) == {"ticker", "open_price", "high_price", "low_price", "price", "prev_close", "change_pct",
                                 "volume"}
    assert r.missing_tickers == ["ZZZZ"] and r.failed_tickers == [] and r.meta.requests_used == 2
    assert "f=" not in site.calls[0] and r.meta.capability == "price_bars"
    assert "/screener/etf?v=151&t=ZZZZ&" in site.calls[1]          # a ticker the stocks page lacks: the ETF screener
    assert not (tmp_path / "data" / "screen_log.jsonl").exists()


def test_tickers_are_loaded_twenty_per_page(tmp_path):
    site = FixtureSite()
    r = gateway(tmp_path, site).price_bars([f"T{i:02d}" for i in range(21)] + ["MSFT"])
    # 2 stock pages (20 + 2 tickers); the 21 it lacks on the ETF screener (since 2026-10-21): 2 more
    assert len(site.calls) == 4 and r.meta.requests_used == 4
    assert [c.split("?")[0].rsplit("/", 1)[1] for c in site.calls] == ["stocks", "stocks", "etf", "etf"]


def test_a_failed_chunk_is_reported_and_the_rest_still_loads(tmp_path):
    site = FixtureSite()

    def flaky(url):
        return (503, "unavailable", None) if "T00" in url else site(url)

    r = gateway(tmp_path, flaky).price_bars([f"T{i:02d}" for i in range(20)] + ["MSFT"])
    assert r.failed_tickers == [f"T{i:02d}" for i in range(20)] and "FetchError" in r.errors[0]
    assert [b.ticker for b in r.rows] == ["MSFT"] and r.missing_tickers == []


def test_a_block_still_stops_everything(tmp_path):
    with pytest.raises(BlockedError):
        gateway(tmp_path, lambda url: (403, "forbidden", None)).price_bars(["MSFT"])


def test_verify_prices_uses_three_page_loads_and_reports_raw_values(tmp_path):
    site = FixtureSite()
    d = verify(gateway(tmp_path, site), dt.datetime(2026, 10, 5, 8, 0, tzinfo=NY))
    assert len(site.calls) == 3 and d["page_loads"] == 3
    assert "t=SPY,MSFT,KOSS" in site.calls[0] and site.calls[1].endswith("t=MSFT&p=d") and "t=KOSS" in site.calls[2]
    assert d["captured_at_ny"] == "2026-10-05T08:00:00-04:00"
    assert set(d["screener"]["rows"]) == {"SPY", "MSFT", "KOSS"}
    assert set(d["screener"]["rows"]["KOSS"]) == {"open_price", "high_price", "low_price", "price", "prev_close",
                                                  "change_pct", "volume"}
    msft = d["quotes"]["MSFT"]
    assert msft["header"]["price_datetime"] and "ext_price_datetime" in msft["header"] and msft["fetched_at"]
    assert "findings" not in str(d)                                   # raw and uninterpreted
    text = report(d)
    assert "KOSS" in text and "no interpretation" in text and "PROBLEMS" not in text


@pytest.mark.parametrize("when,ok", [("2026-10-08T07:00", True), ("2026-10-08T09:14", True),
                                     ("2026-10-08T09:15", False), ("2026-10-08T06:59", False),
                                     ("2026-10-10T08:00", False), ("2026-11-26T08:00", False)])
def test_verify_prices_window(when, ok):
    assert in_window(dt.datetime.fromisoformat(when).replace(tzinfo=NY), CAL) is ok
