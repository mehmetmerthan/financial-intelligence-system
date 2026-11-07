"""SEC EDGAR (D46), offline: off without a contact email, the contact from .env, a declared User-Agent, the ticker map
cached for the day, the 8-K filter, the EX-99 exhibit, the request budget, the stop after a refusal, EDGAR's filing
wrapper and the match guard (owner 2026-10-27).

The DEA and KALU exhibits are the Q3 releases (Exhibit 99.1) saved from EDGAR on 2026-10-27, trimmed: EDGAR's wrapper
and the first part of the document kept byte for byte (the title, the dateline, the first paragraphs), the rest cut
and the closing tags added. JetBlue's Q3 exhibit was not saved: its stand-in has the release's title as Business Wire
published it (Finviz headline of 2026-10-26 16:15) and a filler body."""
from __future__ import annotations

import datetime as dt

import pytest

from company.services.news import NewsSettings
from company.services.news.edgar import (Edgar, EdgarError, Exhibit, add_business_days, business_days_apart,
                                         mock_transport, release_match, unwrap)
from company.services.news.extract import extract_html
from company.services.news.select import tokens
from company.services.web_log import WebLog
from tests.support.finviz_site import ROOT
from tests.support.news import edgar_exhibit, release_paragraphs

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
    assert on.enabled and on._client.headers["User-Agent"] == "catalyst-capital news reader owner@example.com"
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


EXHIBITS = ROOT / "tests" / "data" / "sec_exhibits"
DEA_PAGE = (EXHIBITS / "dea-ex99_1__2026-10-26.htm").read_text(encoding="utf-8")
KALU_PAGE = (EXHIBITS / "kalu-ex99_1__2026-10-21.htm").read_text(encoding="utf-8")
SEC_EXTRACTION = NewsSettings.load(ROOT / "config" / "news.yaml").extraction
DEA_RELEASE = "Easterly Government Properties Reports Third Quarter 2026 Results"
KALU_RELEASE = "Kaiser Aluminum Corporation Reports Third Quarter 2026 Financial Results"
JBLU_RELEASE = "JetBlue Announces Third Quarter 2026 Results"
TRUEBLUE = "JetBlue Expands TrueBlue Benefits for 2027, Bringing Space-Available Upgrades to All Mosaic Members"
JBLU_PAGE = edgar_exhibit("ex991-earningsreleaseq32026.htm", [JBLU_RELEASE], release_paragraphs(JBLU_RELEASE))
# the names in EDGAR's ticker list (company_tickers.json)
NAMES = {"DEA": "Easterly Government Properties, Inc.", "KALU": "KAISER ALUMINUM CORP", "JBLU": "JETBLUE AIRWAYS CORP"}


def exhibit(page, filed, name="ex99_1.htm"):
    return Exhibit(url=f"https://www.sec.gov/Archives/edgar/data/1/1/{name}", html=unwrap(page), filed=D(filed),
                   form="8-K", requests=4)


def names(ticker):
    return frozenset(tokens(NAMES[ticker])) | {ticker.lower()}


def test_edgars_filing_wrapper_is_stripped_and_the_exhibit_gives_its_text(tmp_path):
    """Live check 2026-10-27: EDGAR serves the exhibit inside <DOCUMENT>..<TEXT>; wrapped, the extractor found no
    text in DEA's or KALU's release. Only the document inside <TEXT> is kept."""
    tickers = {"0": {"cik_str": 1622194, "ticker": "DEA", "title": NAMES["DEA"]}}
    subs = {"filings": {"recent": {"form": ["8-K"], "filingDate": ["2026-10-26"],
                                   "accessionNumber": ["0001622194-26-000032"]}}}
    index = {"directory": {"item": [{"name": "dea-20261026.htm"}, {"name": "dea-ex99_1.htm"}]}}
    e, _ = edgar(tmp_path, responses={"company_tickers.json": tickers, "CIK0001622194.json": subs,
                                      "000162219426000032/index.json": index, "dea-ex99_1.htm": DEA_PAGE})
    look = e.press_releases("DEA", D("2026-10-23"), D("2026-10-27"))
    assert DEA_PAGE.startswith("<DOCUMENT>\n<TYPE>EX-99.1\n") and look.company == NAMES["DEA"]
    html = look.exhibits[0].html
    assert html.startswith("<!-- DFIN ActiveDisclosure") and html.endswith("</html>") and "<TEXT>" not in html
    ex = extract_html(html, look.exhibits[0].url, DEA_RELEASE, SEC_EXTRACTION)
    assert ex.status == "ok" and ex.chars_trimmed > 5000
    assert "Easterly Government Properties, Inc. (NYSE: DEA)" in ex.text and "October 26, 2026" in ex.text
    assert extract_html(DEA_PAGE, look.exhibits[0].url, DEA_RELEASE, SEC_EXTRACTION).status == "no_text"   # wrapped
    assert unwrap(html) == html                                                    # a page without the wrapper


def test_deas_exhibit_is_accepted_for_its_release():
    m = release_match(exhibit(DEA_PAGE, "2026-10-26"), DEA_RELEASE, D("2026-10-26"), names("DEA"), SEC)
    assert m.ok and m.score == 1.0 and m.reason == ""
    assert m.title == "EASTERLY GOVERNMENT PROPERTIES REPORTS THIRD QUARTER 2026 RESULTS"     # over two lines


def test_kalus_exhibit_is_accepted_for_its_release():
    m = release_match(exhibit(KALU_PAGE, "2026-10-21"), KALU_RELEASE, D("2026-10-21"), names("KALU"), SEC)
    assert m.ok and m.score == 1.0
    assert m.title == "Kaiser Aluminum Corporation Reports Third Quarter 2026 Financial Results"


def test_jetblues_q3_exhibit_is_rejected_for_the_trueblue_headline():
    """Live test 2026-10-27: the TrueBlue release (Business Wire, 22 October) was not filed; JetBlue's only 8-K
    that week was the Q3 release of 26 October."""
    q3 = exhibit(JBLU_PAGE, "2026-10-26", "ex991-earningsreleaseq32026.htm")
    m = release_match(q3, TRUEBLUE, D("2026-10-22"), names("JBLU"), SEC)
    assert not m.ok and m.score == 0.0
    assert m.reason == ("filed 2026-10-26, 2 business days from the headline's 2026-10-22 (at most 1); its title "
                        "'JetBlue Announces Third Quarter 2026 Results' matches the headline 0.00 (at least 0.6)")
    inside = release_match(exhibit(JBLU_PAGE, "2026-10-22"), TRUEBLUE, D("2026-10-22"), names("JBLU"), SEC)
    assert not inside.ok and inside.reason.startswith("its title ")      # the title alone rejects it too
    assert release_match(q3, JBLU_RELEASE, D("2026-10-26"), names("JBLU"), SEC).ok    # its own headline


def test_a_filing_outside_the_date_window_is_rejected():
    """Within one business day of the headline's date: DEA's Monday release filed on the Friday before passes, on
    the Thursday before or the Wednesday after it does not, though the title matches."""
    for filed, ok in (("2026-10-23", True), ("2026-10-27", True), ("2026-10-22", False), ("2026-10-28", False)):
        m = release_match(exhibit(DEA_PAGE, filed), DEA_RELEASE, D("2026-10-26"), names("DEA"), SEC)
        assert m.ok is ok and m.score == 1.0, filed
        if not ok:
            assert m.reason == f"filed {filed}, 2 business days from the headline's 2026-10-26 (at most 1)"
    assert SEC.max_business_days_apart == 1 and SEC.min_title_similarity == 0.6
    assert business_days_apart(D("2026-10-24"), D("2026-10-26")) == 1                    # a Saturday headline
    assert add_business_days(D("2026-10-26"), -1) == D("2026-10-23") and add_business_days(D("2026-10-23"), 1) == \
        D("2026-10-26")


def test_the_companys_name_alone_is_no_title_match():
    """DEA's title is split over two lines and the first holds only the name: without leaving the name out, a short
    headline of any other DEA release would match that line."""
    dea = exhibit(DEA_PAGE, "2026-10-26")
    assert dea.lines[:2] == ["EASTERLY GOVERNMENT PROPERTIES", "REPORTS THIRD QUARTER 2026 RESULTS"]
    m = release_match(dea, "Easterly Government Properties Rebrands", D("2026-10-26"), names("DEA"), SEC)
    assert not m.ok and m.score == 0.0
    plain = edgar_exhibit("x.htm", ["Exhibit 99.1 attachment"], ["A table without a title."])
    assert not release_match(exhibit(plain, "2026-10-26"), DEA_RELEASE, D("2026-10-26"), names("DEA"), SEC).ok


def test_the_recent_filings_list_with_8k_items_for_the_risk_department(tmp_path):
    """D55: one submissions request (plus the ticker map once a day) gives every form with its date and 8-K items."""
    subs = {"filings": {"recent": {
        "form": ["8-K", "424B5", "10-Q", "S-3"], "filingDate": ["2026-10-15", "2026-10-12", "2026-10-10", "2026-05-01"],
        "accessionNumber": ["0001-26-000100", "0001-26-000095", "0001-26-000090", "0001-26-000010"],
        "items": ["3.02,9.01", "", "", ""], "primaryDocument": ["opk-8k.htm", "opk-424b5.htm", "opk-10q.htm", "s3.htm"]}}}
    e, calls = edgar(tmp_path, responses={"company_tickers.json": TICKERS, "CIK0000944809.json": subs})
    got = e.filings("OPK", D("2026-07-18"), D("2026-10-16"))
    assert got.found and got.note == "" and got.requests == 2 and got.company == "OPKO HEALTH, INC."
    assert [(f.form, f.filed, f.items) for f in got.filings] == [("8-K", D("2026-10-15"), ("3.02", "9.01")),
                                                                  ("424B5", D("2026-10-12"), ()),
                                                                  ("10-Q", D("2026-10-10"), ())]
    assert got.filings[0].url.endswith("/Archives/edgar/data/944809/000126000100/opk-8k.htm")
    missing = e.filings("ZZZ", D("2026-07-18"), D("2026-10-16"))
    assert not missing.found and missing.note == "ZZZ is not in EDGAR's ticker list" and missing.requests == 0
    off, off_calls = edgar(tmp_path / "off", email=None)
    assert "no contact email" in off.filings("OPK", D("2026-07-18"), D("2026-10-16")).note and off_calls == []


def test_the_full_history_follows_older_pages_and_gives_new_york_acceptance_times(tmp_path):
    """The Lab's filings: the recent list, then an older page whose filings reach back past `since` (a page that ends
    before it is not read); EDGAR's acceptance times are UTC (ETON's after-close 8-K of 2026-11-05: 21:13 UTC)."""
    recent = {"form": ["8-K", "10-Q"], "filingDate": ["2026-11-05", "2026-08-10"],
              "accessionNumber": ["0001-26-000300", "0001-26-000200"], "items": ["2.02,9.01", ""],
              "acceptanceDateTime": ["2026-11-05T21:13:25.000Z", "2026-08-10T12:01:00.000Z"],
              "reportDate": ["2026-11-05", "2026-06-30"], "primaryDocument": ["e-8k.htm", "e-10q.htm"]}
    older = {"form": ["8-K", "8-K"], "filingDate": ["2024-03-01", "2023-11-02"],
             "accessionNumber": ["0001-24-000100", "0001-23-000100"], "items": ["2.02", "2.02"],
             "acceptanceDateTime": ["2024-03-01T11:45:00.000Z", "2023-11-02T21:00:00.000Z"],
             "reportDate": ["2024-03-01", "2023-11-02"]}
    subs = {"filings": {"recent": recent, "files": [
        {"name": "CIK0001710340-submissions-001.json", "filingFrom": "2023-01-01", "filingTo": "2024-12-31"},
        {"name": "CIK0001710340-submissions-002.json", "filingFrom": "2015-01-01", "filingTo": "2022-12-31"}]}}
    e, calls = edgar(tmp_path, responses={"CIK0001710340.json": subs, "submissions-001.json": older,
                                          "company_tickers.json": {"0": {"cik_str": 1710340, "ticker": "ETON",
                                                                         "title": "Eton Pharmaceuticals, Inc."}}})
    rows, used = e.history(1710340, D("2024-01-01"))
    assert used == 2 and [c[0].rsplit("/", 1)[1] for c in calls] == ["CIK0001710340.json",
                                                                       "CIK0001710340-submissions-001.json"]
    assert [(f.form, f.filed) for f in rows] == [("8-K", D("2026-11-05")), ("10-Q", D("2026-08-10")),
                                                 ("8-K", D("2024-03-01"))]                 # 2023-11-02: before since
    eton = rows[0]
    assert eton.accepted.isoformat() == "2026-11-05T16:13:25-05:00" and eton.report_date == D("2026-11-05")
    assert rows[2].accepted.isoformat() == "2024-03-01T06:45:00-05:00" and eton.items == ("2.02", "9.01")
    tickers, used = e.ticker_map()
    assert tickers["ETON"] == (1710340, "Eton Pharmaceuticals, Inc.") and used == 1
    assert e.ticker_map()[1] == 0                                                           # cached for the day
    off, _ = edgar(tmp_path / "off", email=None)
    with pytest.raises(EdgarError, match="no contact email"):
        off.history(1710340, D("2024-01-01"))


def test_a_published_file_is_downloaded_and_a_missing_one_carries_its_status(tmp_path):
    """The Lab's insider data sets: one request per file under base_url/files/; a 404 is an EdgarError with its
    status (the fetch reads it as "not published yet"), not a refusal."""
    e, calls = edgar(tmp_path, responses={"2024q1_form345.zip": "zip bytes"})
    path = "/files/structureddata/data/insider-transactions-data-sets/2024q1_form345.zip"
    assert e.download(path) == b"zip bytes"
    assert calls[0][0] == "https://www.sec.gov" + path and "owner@example.com" in calls[0][1]
    with pytest.raises(EdgarError) as missing:
        e.download("/files/structureddata/data/insider-transactions-data-sets/2026q3_form345.zip")
    assert missing.value.status == 404 and not e.refused
    with pytest.raises(ValueError):
        e.download("/Archives/edgar/data/1/x.txt")                              # not a published-files path
    off, off_calls = edgar(tmp_path / "off", email=None)
    with pytest.raises(EdgarError):
        off.download(path)
    assert off_calls == [] and len(calls) == 2
