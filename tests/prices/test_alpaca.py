"""The Alpaca daily-bar client (D47), offline with a fake API: parsing, paging, the SIP 15-minute rule, retries, keys."""
from __future__ import annotations

import datetime as dt

import pytest

from company.core.clock import NY
from company.services.prices.alpaca import AlpacaBars, session_date
from company.services.web_log import WebLog
from tests.support.alpaca import KEY_ID, SECRET, FakeAlpaca, alpaca_client, settings

D = dt.date.fromisoformat
NOW = dt.datetime(2026, 10, 16, 8, 0, tzinfo=NY)            # Friday pre-market: Thursday is the last session
BARS = {("OPK", D("2026-10-14")): (1.30, 1.37), ("OPK", D("2026-10-15")): (1.70, 1.74),
        ("SPY", D("2026-10-14")): (770.0, 771.0), ("SPY", D("2026-10-15")): (772.0, 773.5)}


def test_daily_bars_parse_page_and_use_the_new_york_date(tmp_path):
    fake = FakeAlpaca(BARS, page_size=1)
    out = alpaca_client(fake, NOW, WebLog(tmp_path / "web.log")).daily_bars(["spy", "OPK"], D("2026-10-14"),
                                                                            D("2026-10-15"))
    assert sorted(out.bars) == sorted(BARS) and out.errors == [] and out.failed == []
    b = out.bars[("OPK", D("2026-10-15"))]
    assert (b.open, b.close, b.session) == (1.70, 1.74, D("2026-10-15"))
    assert out.requests == 4 and len(fake.requests) == 4            # four one-bar pages
    path, params = fake.requests[0]
    assert path == "/v2/stocks/bars" and params["timeframe"] == "1Day" and params["feed"] == "sip"
    assert params["adjustment"] == "raw" and params["symbols"] == "OPK,SPY"
    text = (tmp_path / "web.log").read_text(encoding="utf-8")
    assert "alpaca" in text and SECRET not in text and KEY_ID not in text   # keys never reach the log


def test_session_date_handles_summer_and_winter_stamps():
    assert session_date("2026-10-15T04:00:00Z") == D("2026-10-15")
    assert session_date("2026-11-03T05:00:00Z") == D("2026-11-03")


def test_the_request_ends_at_least_15_minutes_ago_on_the_free_plan():
    fake = FakeAlpaca(BARS)
    late_afternoon = dt.datetime(2026, 10, 15, 16, 10, tzinfo=NY)    # today's bar exists only 15 minutes after now
    alpaca_client(fake, late_afternoon).daily_bars(["OPK"], D("2026-10-14"), D("2026-10-15"))
    assert fake.requests[0][1]["end"] == "2026-10-15T19:54:00Z"       # 15:54 New York = now - 16 min


def test_429_is_retried_and_401_is_reported_without_the_keys():
    fake = FakeAlpaca(BARS, statuses=[429])
    out = alpaca_client(fake, NOW).daily_bars(["OPK"], D("2026-10-15"), D("2026-10-15"))
    assert out.bars and out.requests == 2
    res = alpaca_client(FakeAlpaca(BARS), NOW, key_id="wrong", secret="keys").daily_bars(
        ["OPK"], D("2026-10-15"), D("2026-10-15"))
    assert res.failed == ["OPK"] and "HTTP 401" in res.errors[0] and "wrong" not in res.errors[0]


def test_a_failed_chunk_is_reported_and_the_others_kept():
    fake = FakeAlpaca(BARS, fail_symbols={"SPY"})
    out = alpaca_client(fake, NOW, symbols_per_request=1, retries=0).daily_bars(["OPK", "SPY"], D("2026-10-14"),
                                                                                 D("2026-10-15"))
    assert out.failed == ["SPY"] and ("OPK", D("2026-10-15")) in out.bars and "HTTP 500" in out.errors[0]


def test_splits_are_parsed_with_their_price_factor():
    fake = FakeAlpaca(BARS, splits=[("OPK", "reverse_split", D("2026-10-20"), 1.0, 10.0),
                                    ("SPY", "forward_split", D("2026-10-21"), 2.0, 1.0)])
    found, requests, errors = alpaca_client(fake, NOW).splits(["OPK", "SPY"], D("2026-10-13"), D("2026-10-30"))
    assert errors == [] and requests == 1
    by = {s.ticker: s for s in found}
    assert by["OPK"].kind == "reverse_split" and by["OPK"].price_factor == pytest.approx(0.1)
    assert by["SPY"].price_factor == pytest.approx(2.0)
    assert fake.requests[0][1]["types"] == "forward_split,reverse_split"


def test_without_keys_there_is_no_client():
    s = settings()
    assert AlpacaBars.from_env(s, {}) is None
    assert AlpacaBars.from_env(s, {s.key_id_env: "x"}) is None
    assert AlpacaBars.from_env(s, {s.key_id_env: "x", s.secret_env: "y"}) is not None
    assert (s.key_id_env, s.secret_env) == ("APCA_API_KEY_ID", "APCA_API_SECRET_KEY")


def news_item(i, symbols, created, headline="Example Corp announces a contract"):
    return {"id": i, "headline": headline, "author": "Test", "created_at": created, "updated_at": created,
            "summary": "", "content": "", "images": [], "symbols": symbols, "source": "benzinga",
            "url": f"https://example.com/{i}"}


def test_news_pages_dedupe_and_keep_the_creation_time(tmp_path):
    """D62: GET /v1beta1/news on the market-data host; items tagged with several asked symbols come once."""
    fake = FakeAlpaca(news=[news_item(1, ["OPK"], "2026-10-15T12:05:00Z"), news_item(2, ["OPK", "SPY"], "2026-10-15T13:00:00Z"),
                            news_item(3, ["MSFT"], "2026-10-15T13:00:00Z"), news_item(4, ["OPK"], "2026-10-09T13:00:00Z")],
                      page_size=1)
    start, end = dt.datetime(2026, 10, 15, 0, 0, tzinfo=NY), dt.datetime(2026, 10, 15, 9, 30, tzinfo=NY)
    items, requests, errors = alpaca_client(fake, NOW, WebLog(tmp_path / "web.log")).news(["opk", "SPY"], start, end)
    assert [i.id for i in items] == [1, 2] and requests == 2 and errors == []
    assert items[1].symbols == ("OPK", "SPY") and items[0].created_at == dt.datetime(2026, 10, 15, 12, 5,
                                                                                   tzinfo=dt.timezone.utc)
    path, params = fake.requests[0]
    assert path == "/v1beta1/news" and params["symbols"] == "OPK,SPY" and params["include_content"] == "true"
    assert params["start"] == "2026-10-15T04:00:00Z" and params["end"] == "2026-10-15T13:30:00Z"
    failed = alpaca_client(FakeAlpaca(fail_symbols={"OPK"}), NOW).news(["OPK"], start, end)
    assert failed[0] == [] and failed[2][0].startswith("news OPK: AlpacaError")
