"""Live tests against finviz.com - opt-in: .venv/Scripts/python -m pytest -m live tests/finviz/test_live.py

At most 10 page loads in total (asserted from logs/requests.log, source=gateway). Uses the real gateway
configuration, so loads are logged, delayed, capped and cached like any other gateway call.
"""
from __future__ import annotations

import pytest

from company.services.finviz import FinvizGateway

from .conftest import ROOT

pytestmark = pytest.mark.live
MAX_LOADS = 10


def gateway_rows() -> int:
    log = ROOT / "logs" / "requests.log"
    return sum(1 for ln in log.read_text(encoding="utf-8").splitlines() if ln.split("\t")[3:4] == ["gateway"])


@pytest.fixture(scope="module")
def gw():
    before = gateway_rows()
    g = FinvizGateway(ROOT)
    yield g
    used = gateway_rows() - before
    assert used <= MAX_LOADS, f"live tests used {used} page loads (limit {MAX_LOADS})"


def test_live_quote_news_ratings_insider_share_one_load(gw):
    q = gw.get_quote("MSFT")
    n = gw.get_news("MSFT", limit=5)
    r = gw.get_analyst_ratings("MSFT", limit=5)
    i = gw.get_insider("MSFT", limit=5)
    assert q.header.ticker == "MSFT" and q.header.price > 0 and q.snapshot.market_cap > 1e11
    assert q.header.price_session == gw.calendar.session(q.meta.fetched_at)[0]
    assert q.header.price_session in ("premarket", "intraday", "after_close", "closed")
    assert n.meta.requests_used == 0 and n.meta.from_cache and 0 < len(n.news) <= 5
    assert r.meta.requests_used == i.meta.requests_used == 0
    assert 0 < len(r.analyst_ratings) <= 5 and r.analyst_ratings[0].rating_change_to
    assert 0 < len(i.insider_trading) <= 5 and i.insider_trading[0].insider_sec_form4 is not None
    assert q.meta.requests_used <= 1


def test_live_track_prices_missing(gw):
    r = gw.track_prices(["MSFT", "AAPL", "ZZZZQ"])
    assert {x.ticker for x in r.rows} == {"MSFT", "AAPL"} and r.missing_tickers == ["ZZZZQ"]
    assert r.meta.requests_used <= 1


def test_live_preset(gw):
    r = gw.run_preset_screen("most_active", caller="pytest-live")
    assert r.meta.total_results and r.rows and r.rows[0].ticker


def test_live_run_screen(gw):
    r = gw.run_screen(gw.build_screen(filters=["geo_usa"], columns=[1, 2, 6, 65]).url,   # + the universe rules
                      caller="pytest-live")
    assert r.total > 0 and all(row["ticker"] for row in r.rows) and r.meta.requests_used <= 1
