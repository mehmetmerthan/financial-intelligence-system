"""FinvizGateway end to end on fixtures (fake transport): shared quote page, screens, rules, screen log, debug pages."""
from __future__ import annotations

import json

import pytest

from company.services.finviz.errors import ParseError, ValidationError

from .conftest import ALL_COLUMNS, ALL_COLUMNS_ORDER, QUOTE_FIXTURES, ROOT, captured, html


def test_quote_and_news_share_one_page_load(make_gateway, site):
    gw = make_gateway(at=captured(QUOTE_FIXTURES["MSFT"][0]))
    q = gw.get_quote("msft")
    n = gw.get_news("MSFT", limit=100)
    assert len(site.calls) == 1
    assert (q.meta.requests_used, q.meta.from_cache, n.meta.requests_used, n.meta.from_cache) == (1, False, 0, True)
    assert q.meta.source_urls == n.meta.source_urls == ["https://finviz.com/stock?t=MSFT&p=d"]
    d = q.to_dict()
    assert d["header"]["price"] == 517.53 and d["header"]["price_datetime"] == "2026-10-02T15:59:00-04:00"
    # fetched Sun 2026-10-04 17:53 ET: no session; the label stays as printed ("Last Close" in every session)
    assert d["header"]["price_label"] == "Last Close" and d["header"]["price_session"] == "closed"
    assert d["snapshot"]["earnings_date"] == "2026-07-29" and d["snapshot"]["earnings_is_upcoming"] is False
    assert d["snapshot"]["market_cap"] == 3842940000000.0 and d["profile"]["officer_name"] == "Mr. Satya Nadella"
    nd = n.to_dict()
    assert len(nd["news"]) == 100 and nd["news"][0]["news_datetime"] == "2026-10-04T07:30:00-04:00"
    assert nd["why_moving"]["why_moving_datetime"] == "2026-10-02T13:30:00-04:00"


@pytest.mark.parametrize("ticker,session", [("TDUP", "premarket"), ("KOSS", "premarket"), ("SPY", "intraday")])
def test_other_samples(make_gateway, ticker, session):
    gw = make_gateway(at=captured(QUOTE_FIXTURES[ticker][0]))
    q = gw.get_quote(ticker).to_dict()
    n = gw.get_news(ticker, limit=100).to_dict()
    assert q["header"]["ticker"] == ticker and n["why_moving"] is None and len(n["news"]) == 100
    assert q["header"]["price_session"] == session  # TDUP 03:41 ET, KOSS 01:40 ET, SPY 10:16 ET on Mon 2026-10-05
    if ticker == "SPY":
        assert q["meta"]["sections"] == ["quote.overview.header", "quote.etf.snapshot"] and q["profile"] is None
        assert q["snapshot"]["etf_aum"] > 1e11 and "pe" not in q["snapshot"]
    else:
        assert q["snapshot"]["earnings_timing"] == "after_close"


def test_unknown_ticker_404_is_a_validation_error(make_gateway):
    with pytest.raises(ValidationError, match="not found"):
        make_gateway().get_quote("ZZZZQ")


def test_track_prices_reports_missing_tickers(make_gateway, site):
    gw = make_gateway(at=captured(ALL_COLUMNS))
    r = gw.track_prices(["MSFT", "tdup", "ZZZZQ", "MSFT"])
    d = r.to_dict()
    assert [x["ticker"] for x in d["rows"]] == ["MSFT", "TDUP"] and d["missing_tickers"] == ["ZZZZQ"]
    assert set(d["rows"][0]) == {"ticker", "price", "change_pct", "volume"} and r.meta.requests_used == 2
    assert "/screener/stocks?v=151&t=MSFT,TDUP,ZZZZQ&c=1,65,66,67" in site.calls[0]
    assert "/screener/etf?v=151&t=ZZZZQ&c=1,65,66,67" in site.calls[1]          # a ticker the stocks page lacks


def test_track_prices_chunks_of_20(make_gateway, site):
    gw = make_gateway(at=captured(ALL_COLUMNS))
    tickers = ["MSFT", "TDUP", "KOSS", "SPY"] + [f"ZZ{i}" for i in range(21)]
    r = gw.track_prices(tickers)
    # 2 stock pages, then the 21 tickers they lacked on the ETF screener (20 per page): 2 more
    assert r.meta.requests_used == 4 and len(site.calls) == 4 and len(r.missing_tickers) == 21
    assert all("/screener/etf?" in c for c in site.calls[2:])


def test_run_preset_screen_with_mandatory_filter(make_gateway, site, tmp_path):
    gw = make_gateway(at=captured(ALL_COLUMNS), rules=["geo_usa"])
    r = gw.run_preset_screen("large_cap_gainers", caller="test")
    assert site.calls[0] == "https://finviz.com/screener/stocks?v=151&s=ta_topgainers&f=cap_largeover,geo_usa&c=1,2,3,4,6,65,66,67,64"
    assert r.meta.mandatory_filters_applied == ["geo_usa"] and r.meta.total_results == 4
    assert set(r.rows[0].model_dump()) == {"ticker", "company", "sector", "industry", "market_cap", "price",
                                           "change_pct", "volume", "rel_volume"}
    log = [json.loads(x) for x in (tmp_path / "data" / "screen_log.jsonl").read_text(encoding="utf-8").splitlines()]
    assert log[-1]["preset"] == "large_cap_gainers" and log[-1]["filters"] == ["cap_largeover"]
    assert log[-1]["mandatory_filters_applied"] == ["geo_usa"] and log[-1]["caller"] == "test"
    assert log[-1]["returned_tickers"] == ["KOSS", "MSFT", "SPY", "TDUP"] and log[-1]["pages"] == 1


def test_run_preset_screen_rejects_unknown_name(make_gateway):
    with pytest.raises(ValidationError) as e:
        make_gateway().run_preset_screen("top_gainer")
    assert "top_gainers" in e.value.suggestions


def test_run_screen_all_130_columns(make_gateway, catalog):
    gw = make_gateway(at=captured(ALL_COLUMNS))
    url = gw.build_screen(columns=ALL_COLUMNS_ORDER).url
    r = gw.run_screen(url)
    assert r.total == 4 and len(r.rows) == 4
    msft = next(x for x in r.to_dict()["rows"] if x["ticker"] == "MSFT")
    assert msft["earnings_date"] == "2026-07-29" and msft["earnings_timing"] == "after_close"
    assert (msft["low_52w_price"], msft["high_52w_price"]) == (349.20, 553.72) and "range_52w" not in msft
    assert msft["optionable"] is True and msft["dividend_ex_date"] == "2026-11-19"


def test_run_screen_logs_and_mandatory_conflict(make_gateway, tmp_path):
    gw = make_gateway(at=captured(ALL_COLUMNS), rules=["geo_usa"])
    url = gw.build_screen(filters=["cap_mega"], columns=[1, 65]).url
    r = gw.run_screen(url, caller="agent-7")
    assert r.meta.mandatory_filters_applied == ["geo_usa"] and "geo_usa" in r.meta.source_urls[0]
    entry = json.loads((tmp_path / "data" / "screen_log.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert entry["filters"] == ["cap_mega"] and entry["caller"] == "agent-7" and entry["total"] == 4
    with pytest.raises(ValidationError, match="mandatory"):
        gw.run_screen("https://finviz.com/screener/stocks?v=151&f=geo_canada&c=1,65")


def test_run_screen_revalidates_tampered_urls(make_gateway, site):
    gw = make_gateway()
    with pytest.raises(ValidationError, match="unknown filter code"):
        gw.run_screen("https://finviz.com/screener/stocks?v=151&f=cap_zzzz&c=1,65")
    with pytest.raises(ValidationError, match="between 1 and 10"):
        gw.run_screen(gw.build_screen().url, pages=11)
    assert site.calls == []


def test_parse_error_saves_masked_debug_page_and_caches_nothing(make_gateway, site, tmp_path):
    broken = html(QUOTE_FIXTURES["MSFT"][0]).replace(">Shs Outstand<", ">Shares Out (new)<", 1)
    site.quote_override["MSFT"] = broken
    gw = make_gateway()
    with pytest.raises(ParseError) as e:
        gw.get_quote("MSFT")
    assert e.value.debug_path and e.value.capability == "get_quote"
    page = tmp_path / "data" / "debug"
    files = sorted(p.name for p in page.iterdir())
    assert len(files) == 2 and sum(f.endswith(".meta.json") for f in files) == 1
    meta = json.loads(next(page.glob("*.meta.json")).read_text(encoding="utf-8"))
    assert meta["section_id"] == "quote.overview" and "snapshot labels" in meta["problem"]
    saved = next(page.glob("*.html")).read_text(encoding="utf-8")
    assert "__ELITE_MASKED__" in saved                       # chart data etc. masked
    assert list((tmp_path / "data" / "cache").glob("*.json")) == []
    from company.services.finviz.rules import _masking_module
    assert _masking_module(ROOT).mask_page(saved, "quote.overview", meta["url"]) == saved


def test_call_checks_contract_inputs(make_gateway):
    gw = make_gateway()
    assert gw.call("list_signals").rows
    with pytest.raises(ValidationError, match="not an input"):
        gw.call("get_quote", {"symbol": "MSFT"})
    with pytest.raises(ValidationError, match="required"):
        gw.call("get_quote", {})
    with pytest.raises(ValidationError, match="not a v0 capability"):
        gw.call("get_options", {"ticker": "MSFT"})
