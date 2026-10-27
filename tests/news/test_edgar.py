"""SEC EDGAR (D46), offline: off without a contact email, the contact from .env, a declared User-Agent, the ticker map
cached for the day, the 8-K filter, the EX-99 exhibit, the request budget, and the stop after a refusal."""
from __future__ import annotations

import datetime as dt

from company.services.news import NewsSettings
from company.services.news.edgar import Edgar, mock_transport
from company.services.web_log import WebLog
from tests.support.finviz_site import ROOT

D = dt.date.fromisoformat
SEC = NewsSettings.load(ROOT / "config" / "news.yaml").sec
TICKERS = {"0": {"cik_str": 944809, "ticker": "OPK", "title": "OPKO HEALTH, INC."}}
SUBMISSIONS = {"filings": {"recent": {"form": ["8-K", "10-Q", "8-K"],
                                      "filingDate": ["2026-10-15", "2026-10-10", "2026-09-01"],
                                      "accessionNumber": ["0001-26-000100", "0001-26-000090", "0001-26-000050"]}}}
INDEX = {"directory": {"item": [{"name": "opk-20261015.htm"}, {"name": "opk-ex99_1.htm"}, {"name": "R1.htm"}]}}
EXHIBIT = "<html><body><h1>Labcorp to Acquire BioReference Assets</h1><p>OPKO Health announced ...</p></body></html>"


def edgar(tmp_path, email="owner@example.com", responses=None):
    calls = []

    def answer(url, headers):
        calls.append((url, headers.get("user-agent", "")))
        for key, value in (responses or {}).items():
            if url.endswith(key):
                return 200, value, None
        return 404, "not found", None
    e = Edgar(SEC.model_copy(update={"contact_email": email}), tmp_path / "edgar", WebLog(tmp_path / "web.log"),
              transport=mock_transport(answer), sleep=lambda s: None, today=lambda: D("2026-10-16"))
    return e, calls


RESPONSES = {"company_tickers.json": TICKERS, "CIK0000944809.json": SUBMISSIONS,
             "000126000100/index.json": INDEX, "opk-ex99_1.htm": EXHIBIT}


def test_without_a_contact_email_edgar_is_off(tmp_path):
    e, calls = edgar(tmp_path, email=None)
    look = e.press_releases("OPK", D("2026-10-14"), D("2026-10-16"))
    assert not e.enabled and look.exhibits == [] and "no contact email" in look.note and calls == []


def test_the_exhibit_of_the_recent_8k_is_found_with_a_declared_user_agent(tmp_path):
    e, calls = edgar(tmp_path, responses=RESPONSES)
    look = e.press_releases("OPK", D("2026-10-14"), D("2026-10-16"))
    assert [x.url.rsplit("/", 1)[-1] for x in look.exhibits] == ["opk-ex99_1.htm"]
    assert look.exhibits[0].form == "8-K" and look.exhibits[0].filed == D("2026-10-15")
    assert look.requests == 4 and all("owner@example.com" in ua for _, ua in calls)
    assert "/Archives/edgar/data/944809/000126000100/index.json" in calls[2][0]
    # the ticker map is cached for the New York day: a second lookup skips it
    e.press_releases("OPK", D("2026-10-14"), D("2026-10-16"))
    assert sum("company_tickers.json" in u for u, _ in calls) == 1
    assert "edgar" in (tmp_path / "web.log").read_text(encoding="utf-8")


def test_an_unknown_ticker_and_no_filing_in_the_window_are_explained(tmp_path):
    e, _ = edgar(tmp_path, responses=RESPONSES)
    assert "not in EDGAR's ticker list" in e.press_releases("ZZZZ", D("2026-10-14"), D("2026-10-16")).note
    assert "no 8-K/6-K filed" in e.press_releases("OPK", D("2026-10-01"), D("2026-10-05")).note


def test_the_request_budget_bounds_a_lookup(tmp_path):
    e, calls = edgar(tmp_path, responses=RESPONSES)
    e.s = e.s.model_copy(update={"max_requests_per_lookup": 3})
    look = e.press_releases("OPK", D("2026-10-14"), D("2026-10-16"))
    assert look.exhibits == [] and "budget" in look.note and len(calls) == 2


def test_the_contact_comes_from_the_environment_and_the_user_agent_names_it(tmp_path):
    """Owner 2026-10-27: the address lives in .env, in the variable config/news.yaml names, never in git; the
    User-Agent is SEC's "<name> <email>" form."""
    assert SEC.contact_email_env == "SEC_CONTACT_EMAIL" and SEC.contact_email is None
    off = Edgar.from_env(SEC, {}, tmp_path / "edgar")
    on = Edgar.from_env(SEC, {"SEC_CONTACT_EMAIL": " owner@example.com "}, tmp_path / "edgar")
    assert not off.enabled and "(.env SEC_CONTACT_EMAIL)" in off.press_releases("OPK", D("2026-10-14"),
                                                                                  D("2026-10-16")).note
    assert on.enabled and on._client.headers["User-Agent"] == "finvizz-map news reader owner@example.com"
    assert on._client.headers["Accept-Encoding"] == "gzip, deflate" and SEC.min_delay_s >= 0.1    # <= 10 per second


def test_a_refusal_or_rate_limit_reply_stops_edgar_for_the_run(tmp_path):
    for status in (403, 429):
        calls = []

        def answer(url, headers):
            calls.append(url)
            return status, "Request Rate Threshold Exceeded", None
        e = Edgar(SEC.model_copy(update={"contact_email": "owner@example.com"}), tmp_path / f"edgar{status}",
                  WebLog(tmp_path / "web.log"), transport=mock_transport(answer), sleep=lambda s: None,
                  today=lambda: D("2026-10-16"))
        first = e.press_releases("OPK", D("2026-10-14"), D("2026-10-16"))
        second = e.press_releases("DEA", D("2026-10-14"), D("2026-10-16"))
        assert e.refused.startswith(f"HTTP {status} for ") and "no more EDGAR requests this run" in first.note
        assert second.note.startswith("SEC EDGAR stopped for this run after a refusal") and len(calls) == 1
