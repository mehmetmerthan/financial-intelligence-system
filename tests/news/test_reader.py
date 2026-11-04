"""The news reader (D46) with fakes for every source: outcomes for every headline, the reading order, the limits, the
fallback order, the Finviz article budget and its day stop, the same text from two sites, and the time limit."""
from __future__ import annotations

import datetime as dt

from company.core.clock import NY
from company.services.finviz.errors import ArticleBlockedError, FetchError, ParseError
from company.services.news import InputLimits, NewsReader, NewsSettings, coverage_line
from company.services.news.edgar import Exhibit, Lookup, unwrap
from company.services.news.browser import BrowserSession
from tests.support.finviz_site import ROOT
from tests.support.news import (FakeDriver, FakePage, SyntheticWeb, article_html, chrome_error_html, edgar_exhibit,
                                offline_browser, release_paragraphs)

SETTINGS = NewsSettings.load(ROOT / "config" / "news.yaml")
RUN = dt.datetime(2026, 10, 15, 8, 25, tzinfo=NY)
STOP = dt.datetime(2026, 10, 15, 8, 45, tzinfo=NY)
LIMITS = InputLimits()


def iso(day, hour=7, minute=30):
    return dt.datetime(2026, 10, day, hour, minute, tzinfo=NY).isoformat()


def row(title, source, link, day=15, hour=7, minute=30):
    return {"news_datetime": iso(day, hour, minute), "news_headline": title, "news_source": source, "news_link": link}


class FakeGateway:
    """Finviz-hosted article pages: link -> paragraphs, or an exception to raise."""

    def __init__(self, pages=None):
        self.pages, self.calls = dict(pages or {}), []

    def is_news_link(self, link):
        return link.startswith("/news/")

    def news_article(self, link):
        self.calls.append(link)
        value = self.pages.get(link)
        if isinstance(value, Exception):
            raise value
        if value is None:
            raise FetchError("HTTP 404", link, 404)
        title, paragraphs = value
        return {"url": "https://finviz.com" + link, "fetched_at": RUN.isoformat(), "from_cache": False,
                "requests_used": 1, "title": title, "byline": "By Staff | October 15, 2026", "blocks": paragraphs}


class FakeEdgar:
    enabled = True

    def __init__(self, html=None, filed=None, company=""):
        self.html, self.filed, self.company, self.calls = html, filed, company, []

    def press_releases(self, ticker, since, until):
        self.calls.append((ticker, since, until))
        if self.html is None:
            return Lookup(requests=2, note="no 8-K/6-K filed")
        return Lookup(exhibits=[Exhibit(url="https://www.sec.gov/Archives/edgar/data/1/x/ex99.htm",
                                        html=unwrap(self.html), filed=self.filed or since, form="8-K", requests=4)],
                      requests=4, company=self.company)


def reader(gateway=None, web=None, edgar=None, now=RUN, settings=SETTINGS):
    clock = {"now": now}
    r = NewsReader(settings, gateway or FakeGateway(), offline_browser(web or SyntheticWeb(), settings), edgar,
                   now=lambda: clock["now"])
    r.clock = clock
    return r


def read(r, news, limits=LIMITS, left=100, stop=STOP):
    loads = []

    def call(fn, *a):
        loads.append(a)
        return fn(*a)
    return r.read("run1", "OPK", news, RUN, stop, limits, call, lambda: left)


RELEASE = "Labcorp Enters into Agreement with OPKO Health to Acquire Select Assets of BioReference Health"
AP = "OPKO Health shares jump after Labcorp agrees to buy BioReference assets"
YAHOO = "https://finance.yahoo.com/news/opko-shares-jump.html"
TOPICS = ["Receives FDA Clearance for Rapid Prostate Test", "Prices 125 Million Convertible Notes Offering",
          "Opens Diagnostics Laboratory in Texas", "Names New Chief Financial Officer",
          "Expands Royalty Agreement with Nicoya in China", "Starts Phase 2 Trial of Oral Peptide",
          "Wins Federal Testing Contract Renewal", "Completes Sale of Pharmacy Unit"]


def ap_web():
    """The synthetic web plus the AP story of the deal on Yahoo."""
    return SyntheticWeb({YAHOO: FakePage(article_html(AP, release_paragraphs(AP)), AP)})


def distinct(n, day=15):
    """n unrelated OPKO releases of the run's morning (Finviz-hosted links), newest first."""
    rows, pages = [], {}
    for i in range(n):
        title = f"OPKO Health {TOPICS[i]}"
        link = f"/news/41{i}000/opko-{i}"
        rows.append(row(title, "GlobeNewswire", link, day=day, hour=7, minute=59 - i))
        pages[link] = (title, release_paragraphs(title))
    return {"news": rows}, pages


def deal_news():
    return {"news": [row(RELEASE, "PR Newswire", "/news/402897/labcorp"),
                     row(AP, "Associated Press Finance", YAHOO, hour=8, minute=5),
                     row("OPKO Health to Present at the Stifel Healthcare Conference", "GlobeNewswire",
                         "/news/402500/stifel", day=14, hour=16),
                     row("OPKO Health Reports Second Quarter Results", "GlobeNewswire", "/news/390000/q2", day=1)],
            "why_moving": {"why_moving_datetime": iso(15, 8, 45),       # worded like the release: it is the catalyst
                           "why_moving_headline": "OPKO Health surges after Labcorp enters into an agreement to "
                                                  "acquire select assets of BioReference Health"}}


def test_a_catalyst_story_from_another_outlet_is_read_itself():
    """Since 2026-10-26 (ITG, rehearsal 20261023-39ab74): the headline the why_moving line matched is read itself,
    before the company's release of the same event."""
    news = deal_news()
    news["why_moving"]["why_moving_headline"] = "OPKO Health surges after Labcorp agrees to buy BioReference assets"
    gw = FakeGateway({"/news/402897/labcorp": (RELEASE, release_paragraphs(RELEASE))})
    pack = read(reader(gw, web=ap_web()), news)
    by = {i.position: i for i in pack.items}
    assert (pack.articles[0].position, pack.articles[0].role, pack.articles[0].kind) == (1, "catalyst", "free")
    assert (by[1].status, by[0].status, by[0].article) == ("read", "same_event", "A1")
    assert "/news/402897/labcorp" not in gw.calls                       # the release of the same event: not fetched


def test_every_headline_gets_an_outcome_and_the_catalyst_release_is_read_first():
    gw = FakeGateway({"/news/402897/labcorp": (RELEASE, release_paragraphs(RELEASE)),
                      "/news/402500/stifel": ("OPKO Health to Present at the Stifel Healthcare Conference",
                                              release_paragraphs("OPKO Health to Present at the Stifel Healthcare "
                                                                 "Conference"))})
    pack = read(reader(gw), deal_news())
    by = {i.position: i for i in pack.items}
    assert [a.ref for a in pack.articles] == ["A1", "A2"]
    a1 = pack.articles[0]
    assert (a1.position, a1.kind, a1.method, a1.role) == (0, "finviz", "gateway", "catalyst")
    assert "About Example Holdings" not in a1.text and "about_company" in a1.removed
    assert (by[0].status, by[0].article) == ("read", "A1")
    assert (by[1].status, by[1].article) == ("same_event", "A1")             # the AP story of the same deal
    assert (by[2].status, by[2].article, by[2].role) == ("read", "A2", "press_release")
    assert (by[3].status, by[3].fresh) == ("older", False)                  # older than 7 days: headline only
    assert pack.catalyst_position in (0, 1) and gw.calls == ["/news/402897/labcorp", "/news/402500/stifel"]
    assert by[0].label() == "read in full: A1" and by[1].label() == "same event as A1"
    assert pack.coverage()["sources"] == {"finviz": 2} and pack.finviz_loads == 2


def test_at_most_six_texts_and_the_rest_over_the_limit():
    news, pages = distinct(8)
    gw = FakeGateway(pages)
    pack = read(reader(gw), news)
    assert pack.events == 8 and len(pack.articles) == 6
    over = [i for i in pack.items if i.status == "over_limit"]
    assert len(over) == 2 and all(i.reason == "6 texts reached" for i in over)
    assert len(gw.calls) == 6                                               # no page is opened past the limit


def test_texts_are_cut_and_the_lowest_priority_trimmed_to_the_total():
    news, pages = distinct(6)
    for link, (title, paragraphs) in pages.items():                         # long texts: each is cut at 1,000
        pages[link] = (title, paragraphs[:2] + [f"{title}: further detail on the schedule and the terms. " * 8] * 6)
    pack = read(reader(FakeGateway(pages)), news, limits=InputLimits(texts=6, text_chars=1000, total_chars=2700))
    assert [len(a.text) <= 1000 and a.truncated for a in pack.articles] == [True, True, True]
    assert len(pack.articles[2].text) <= 700 and sum(len(a.text) for a in pack.articles) <= 2700
    dropped = [i for i in pack.items if i.status == "over_limit"]
    assert len(dropped) == 3 and all(i.reason == "2700 characters per candidate" for i in dropped)


def test_fallback_order_and_the_finviz_day_stop():
    blocked = ArticleBlockedError("HTTP 403", "/news/402897/labcorp")
    gw = FakeGateway({"/news/402897/labcorp": blocked})
    pack = read(reader(gw, web=ap_web()), deal_news())
    by = {i.position: i for i in pack.items}
    # the release's Finviz copy is blocked -> the AP copy of the same event is read with the browser
    assert [a["outcome"] for a in by[0].attempts] == ["finviz_blocked"]
    assert pack.articles[0].position == 1 and pack.articles[0].kind == "free" and pack.articles[0].method == "browser"
    assert (by[0].status, by[0].article) == ("same_event", "A1")
    # article pages are off for the run after the block: the next Finviz link is not tried at all
    assert by[2].status == "no_text" and by[2].reason == "finviz_blocked" and gw.calls == ["/news/402897/labcorp"]
    assert "finviz_blocked" in " ".join(pack.notes)


def test_the_finviz_budget_and_parse_failures_stop_article_pages():
    gw = FakeGateway({"/news/402897/labcorp": (RELEASE, release_paragraphs(RELEASE))})
    pack = read(reader(gw, web=ap_web()), deal_news(), left=0)              # the run's reserve for quote pages
    assert gw.calls == [] and pack.items[0].attempts[0]["outcome"] == "finviz_budget"
    assert pack.articles[0].kind == "free"                                  # the AP copy instead
    gw2 = FakeGateway({"/news/402897/labcorp": ParseError("no article body"),
                       "/news/402500/stifel": ParseError("no article body")})
    news = deal_news()
    news["news"].append(row("OPKO Health Prices Notes Offering", "GlobeNewswire", "/news/400000/notes", day=13))
    pack2 = read(reader(gw2, web=ap_web()), news)
    assert len(gw2.calls) == 2                                              # stopped after two parse failures
    assert {i.reason for i in pack2.items if i.status == "no_text"} == {"parse_error", "finviz_layout"}


WALLED = "QumulusAI Signs Contracts Worth 240.9 Million With AI Customers"


def test_no_site_is_skipped_in_advance_a_walled_page_is_recorded_and_the_sec_exhibit_used():
    """Owner decision 2026-10-16: the Barron's link is opened once; its page shows a subscription wall above a
    teaser, so it is recorded as a paywall for barrons.com and not used, and the SEC exhibit is read instead."""
    link = "https://www.barrons.com/articles/qumulusai"
    teaser = release_paragraphs(WALLED)[:2] + ["Subscribe to continue reading. Already a subscriber? Sign in."]
    web = SyntheticWeb({link: FakePage(article_html(WALLED, teaser), title=WALLED)})
    edgar = FakeEdgar(article_html(WALLED, release_paragraphs(WALLED)))
    pack = read(reader(web=web, edgar=edgar), {"news": [row(WALLED, "Business Wire", link)]})
    attempts = pack.items[0].attempts
    assert [(a["site"], a["method"], a["outcome"]) for a in attempts] == [
        ("barrons.com", "browser", "paywall"), ("finance.yahoo.com", "browser", "no_match"), ("sec.gov", "edgar", "read")]
    assert "teaser, not used" in attempts[0]["note"] and pack.page_opens == 2           # the link, the Yahoo news page
    assert pack.articles[0].kind == "sec" and pack.articles[0].url.startswith("https://www.sec.gov/")
    assert edgar.calls and edgar.calls[0][0] == "OPK"
    assert pack.coverage()["sites"] == {"barrons.com": {"paywall": 1}, "finance.yahoo.com": {"no_match": 1},
                                        "sec.gov": {"read": 1}}


def test_the_sec_exhibit_is_a_headlines_text_only_when_it_is_that_release():
    """Owner 2026-10-27: filed within one business day of the headline and its own title matching the headline;
    otherwise no_match with the reason and no text. Filings are looked up only in that window."""
    link = "https://www.businesswire.com/news/home/2/en/"
    web = SyntheticWeb({link: DENIED})
    q3 = "OPKO Health Reports Third Quarter 2026 Results"
    exhibit = edgar_exhibit("opk-ex99_1.htm", ["OPKO HEALTH, INC.", "REPORTS THIRD QUARTER 2026 RESULTS"],
                            release_paragraphs(q3))
    other = FakeEdgar(exhibit, filed=dt.date(2026, 10, 15), company="OPKO HEALTH, INC.")
    pack = read(reader(web=web, edgar=other), {"news": [row(REPURCHASE, "Business Wire", link)]})
    sec = pack.items[0].attempts[-1]
    assert (sec["site"], sec["outcome"]) == ("sec.gov", "no_match") and pack.articles == []
    assert sec["note"] == ("8-K ex99.htm: its title 'OPKO HEALTH, INC. / REPORTS THIRD QUARTER 2026 RESULTS' matches "
                           "the headline 0.00 (at least 0.6)")
    assert other.calls == [("OPK", dt.date(2026, 10, 14), dt.date(2026, 10, 15))]     # Thursday: Wednesday..run day
    late = FakeEdgar(exhibit, filed=dt.date(2026, 10, 19), company="OPKO HEALTH, INC.")
    pack = read(reader(web=SyntheticWeb({link: DENIED}), edgar=late), {"news": [row(q3, "Business Wire", link,
                                                                                    day=14)]})
    assert pack.items[0].attempts[-1]["note"].startswith("8-K ex99.htm: filed 2026-10-19, 3 business days from")
    right = FakeEdgar(exhibit, company="OPKO HEALTH, INC.")
    pack = read(reader(web=SyntheticWeb({link: DENIED}), edgar=right), {"news": [row(q3, "Business Wire", link)]})
    art, sec = pack.articles[0], pack.items[0].attempts[-1]
    assert (sec["outcome"], art.kind) == ("read", "sec")
    assert art.title == "OPKO HEALTH, INC. REPORTS THIRD QUARTER 2026 RESULTS"           # the release's own title
    assert sec["note"] == "8-K ex99.htm filed 2026-10-14: its title matches the headline 1.00"
    assert not art.text.startswith("<") and "Example Holdings" not in art.text


class RefusingEdgar(FakeEdgar):
    """EDGAR answering 403: the real client stops itself for the run (test_edgar.py)."""
    refused = ""

    def press_releases(self, ticker, since, until):
        self.calls.append((ticker, since, until))
        self.refused = "HTTP 403 for https://www.sec.gov/files/company_tickers.json"
        return Lookup(requests=1, note=f"SEC refused the request ({self.refused}); no more EDGAR requests this run")


def test_a_sec_refusal_is_the_attempts_outcome_and_noted_once_per_run():
    link = "https://www.barrons.com/articles/qumulusai"
    teaser = release_paragraphs(WALLED)[:2] + ["Subscribe to continue reading. Already a subscriber? Sign in."]
    r = reader(web=SyntheticWeb({link: FakePage(article_html(WALLED, teaser), title=WALLED)}), edgar=RefusingEdgar())
    news = {"news": [row(WALLED, "Business Wire", link)]}
    pack, again = read(r, news), read(r, news)
    assert [(a["site"], a["outcome"]) for a in pack.items[0].attempts][-1] == ("sec.gov", "refused")
    assert pack.items[0].attempts[-1]["note"].startswith("SEC refused the request (HTTP 403 for ")
    assert pack.notes == ["SEC EDGAR stopped for this run after a refusal "
                          "(HTTP 403 for https://www.sec.gov/files/company_tickers.json)"]
    assert not any("SEC" in n for n in again.notes)                              # the same run: noted once


REPURCHASE, RESULTS = "OPKO Health Announces Share Repurchase Program", "OPKO Health Reports Third Quarter Results"
GNW_1 = "https://www.globenewswire.com/news-release/2026/10/14/1/0/en/repurchase.html"
GNW_2 = "https://www.globenewswire.com/news-release/2026/10/15/2/0/en/results.html"
YAHOO_2 = "https://finance.yahoo.com/news/opko-third-quarter-results.html"
DENIED = FakePage("<html><head><title>Access Denied</title></head><body><h1>Access Denied</h1>You don't have "
                  "permission to access this server. Reference #18.1a2b</body></html>", "Access Denied")


def site_stop_news():
    """Two releases on one wire site, the newer one also carried by a Yahoo copy (same event)."""
    return {"news": [row(RESULTS, "GlobeNewswire", GNW_2, hour=7),
                     row(RESULTS, "Yahoo Finance", YAHOO_2, hour=8, minute=0),
                     row(REPURCHASE, "GlobeNewswire", GNW_1, day=14)]}


def test_a_site_with_a_bot_check_is_skipped_for_the_rest_of_the_run_and_tried_again_next_run():
    """Owner decision 2026-10-16: after a bot check, the site's other links in the run are skipped (recorded with the
    reason) and their headlines go straight to the fallbacks; the next run opens the site again."""
    web = SyntheticWeb({GNW_1: DENIED, GNW_2: DENIED,
                        YAHOO_2: FakePage(article_html(RESULTS, release_paragraphs(RESULTS)), title=RESULTS)})
    r = reader(web=web)
    pack = read(r, site_stop_news())
    by_link = {i.link: i for i in pack.items}
    assert [(a["site"], a["outcome"]) for a in by_link[GNW_2].attempts] == [("globenewswire.com", "bot_check")]
    assert by_link[YAHOO_2].status == "read" and pack.articles[0].site == "finance.yahoo.com"    # the event's copy
    skipped = by_link[GNW_1]
    assert skipped.status == "no_text" and skipped.reason == "site_stopped"
    assert [(a["method"], a["outcome"]) for a in skipped.attempts] == [("none", "site_stopped"),
                                                                        ("browser", "no_match")]   # Yahoo: no copy
    assert skipped.attempts[0]["note"].startswith("globenewswire.com showed a bot check earlier in this run (OPK, ")
    assert skipped.attempts[0]["note"].endswith("tried again next run")
    assert r.browser._driver.visited == [GNW_2, YAHOO_2, "https://finance.yahoo.com/quote/OPK/news/"]       # never opened, no robots.txt
    assert pack.page_opens == 3
    assert pack.notes == [f"site stopped for this run: {skipped.attempts[0]['note']}"]
    assert pack.coverage()["sites"] == {"finance.yahoo.com": {"read": 1, "no_match": 1},
                                        "globenewswire.com": {"bot_check": 1, "site_stopped": 1}}
    again = r.read("run2", "OPK", site_stop_news(), RUN, STOP, LIMITS, lambda fn, *a: fn(*a), lambda: 100)
    assert {i.link: i.attempts[0]["outcome"] for i in again.items if i.link != YAHOO_2} == {
        GNW_2: "bot_check", GNW_1: "site_stopped"}                                 # the next run tries it again first


def test_a_refused_connection_stops_the_site_too_and_the_sec_exhibit_is_used():
    host = "www.businesswire.com"
    first, second = f"https://{host}/news/home/1/en/", f"https://{host}/news/home/2/en/"
    web = SyntheticWeb({first: FakePage(chrome_error_html(host, "ERR_HTTP2_PROTOCOL_ERROR"), host),
                        second: FakePage(chrome_error_html(host, "ERR_HTTP2_PROTOCOL_ERROR"), host)})
    edgar = FakeEdgar(article_html(REPURCHASE, release_paragraphs(REPURCHASE)))
    pack = read(reader(web=web, edgar=edgar), {"news": [row(RESULTS, "Business Wire", first),
                                                        row(REPURCHASE, "Business Wire", second, day=14)]})
    outcomes = {i.link: [(a["site"], a["outcome"]) for a in i.attempts] for i in pack.items}
    assert outcomes[first][0] == ("businesswire.com", "connection_error")
    assert outcomes[second] == [("businesswire.com", "site_stopped"), ("finance.yahoo.com", "no_match"),
                                ("sec.gov", "read")]
    assert "refused the connection" in pack.items[1].attempts[0]["note"] and pack.page_opens == 2   # + the Yahoo page


def test_a_login_wall_is_named_and_a_free_page_of_the_same_site_is_read():
    login = "https://www.example-news.com/a/login-only"
    free = "https://www.example-news.com/a/free"
    other = "QumulusAI Puts Blackwell Cluster Into Production in Oklahoma"
    web = SyntheticWeb({login: FakePage(article_html(WALLED, ["Create a free account to continue reading."])),
                        free: FakePage(article_html(other, release_paragraphs(other)))})
    pack = read(reader(web=web), {"news": [row(WALLED, "Example News", login),
                                           row(other, "Example News", free, hour=6)]})
    assert pack.items[0].status == "no_text" and pack.items[0].reason == "login_wall"
    assert pack.items[1].status == "read"
    assert pack.coverage()["sites"] == {"example-news.com": {"login_wall": 1, "read": 1},
                                        "finance.yahoo.com": {"no_match": 1}}           # the Yahoo fallback tried


TRUEBLUE = "JetBlue Expands TrueBlue Benefits for 2027, Bringing Space-Available Upgrades to All Mosaic Members"
BW_TRUEBLUE = "https://www.businesswire.com/news/home/20261022480742/en/"
JBLU_NEWS = "https://finance.yahoo.com/quote/JBLU/news/"
YAHOO_TRUEBLUE = "https://finance.yahoo.com/news/jetblue-expands-trueblue-benefits-2027-170400123.html"
CHALLENGE = FakePage("<html><head><title>Just a moment...</title></head><body>Checking your browser</body></html>",
                     "Just a moment...")


def yahoo_news_page(links):
    items = "".join(f'<li><h3><a href="{href}">{title}</a></h3></li>' for title, href in links)
    return FakePage(f"<html><head><title>JetBlue Airways (JBLU) Latest Stock News</title></head><body><ul>{items}"
                    f"</ul></body></html>", "JetBlue Airways (JBLU) Latest Stock News")


def jblu_news():
    """Dry run 20261026-65a080: the catalyst, JetBlue's TrueBlue release on Business Wire, stayed unread after the site
    showed a bot check (HTTP 403) for an earlier candidate."""
    at = lambda d, h, m: dt.datetime(2026, 10, d, h, m, tzinfo=NY).isoformat()       # noqa: E731
    return {"news": [{"news_datetime": at(22, 13, 4), "news_headline": TRUEBLUE, "news_source": "Business Wire",
                      "news_link": BW_TRUEBLUE}],
            "why_moving": {"why_moving_datetime": at(22, 13, 10),
                           "why_moving_headline": "JetBlue to expand TrueBlue in 2027 with complimentary "
                                                  "space-available upgrades for all Mosaic members"}}


def test_an_unread_catalyst_is_read_from_the_tickers_yahoo_news_page():
    """Owner 2026-10-26: the headline's copy on Yahoo Finance's news page for the ticker, found by title, is read."""
    web = SyntheticWeb({BW_TRUEBLUE: CHALLENGE,
                        JBLU_NEWS: yahoo_news_page([("JetBlue Lenders Organize After Stock, Debt Fall to Record Lows",
                                                     "/news/jetblue-lenders-organize-231841700.html"),
                                                    (TRUEBLUE, "/news/jetblue-expands-trueblue-benefits-2027-170400123"
                                                               ".html")]),
                        YAHOO_TRUEBLUE: FakePage(article_html(TRUEBLUE, release_paragraphs(TRUEBLUE)), TRUEBLUE)})
    run_at = dt.datetime(2026, 10, 26, 7, 5, tzinfo=NY)
    r = reader(web=web, now=run_at)
    pack = r.read("run1", "JBLU", jblu_news(), run_at, run_at + dt.timedelta(hours=1), LIMITS, lambda fn, *a: fn(*a),
                  lambda: 100)
    item = pack.items[0]
    assert (item.role, item.status, item.article) == ("catalyst", "read", "A1")
    assert [(a["site"], a["outcome"]) for a in item.attempts] == [("businesswire.com", "bot_check"),
                                                                  ("finance.yahoo.com", "read")]
    assert item.attempts[1]["via"] == "yahoo_news" and item.attempts[1]["url"] == YAHOO_TRUEBLUE
    assert "Yahoo copy from the ticker's Yahoo news page" in item.attempts[1]["note"]
    art = pack.articles[0]
    assert (art.kind, art.method, art.site, art.role) == ("free", "browser", "finance.yahoo.com", "catalyst")
    assert r.browser._driver.visited == [BW_TRUEBLUE, JBLU_NEWS, YAHOO_TRUEBLUE] and pack.page_opens == 3


def test_the_yahoo_news_page_is_opened_once_per_candidate():
    other = "JetBlue Names New Chief Financial Officer Effective November 1"
    news = jblu_news()
    news["news"].append({"news_datetime": dt.datetime(2026, 10, 21, 8, 0, tzinfo=NY).isoformat(),
                         "news_headline": other, "news_source": "Business Wire",
                         "news_link": "https://www.businesswire.com/news/home/20261021000001/en/"})
    web = SyntheticWeb({BW_TRUEBLUE: CHALLENGE, JBLU_NEWS: yahoo_news_page([("Unrelated airline story about fares "
                                                                              "and premium seats", "/news/x.html")])})
    run_at = dt.datetime(2026, 10, 26, 7, 5, tzinfo=NY)
    r = reader(web=web, now=run_at)
    pack = r.read("run1", "JBLU", news, run_at, run_at + dt.timedelta(hours=1), LIMITS, lambda fn, *a: fn(*a),
                  lambda: 100)
    assert r.browser._driver.visited.count(JBLU_NEWS) == 1                       # two unread events, one page
    tries = [a for i in pack.items for a in i.attempts if a.get("via") == "yahoo_news"]
    assert len(tries) == 2 and all(a["outcome"] == "no_match" for a in tries)
    assert "lists no matching headline" in tries[0]["note"]


def test_the_same_text_from_two_sites_counts_once():
    first, second = "QumulusAI Puts Blackwell Agreement into Production", "Inference Capacity Update From Oklahoma Site"
    text = release_paragraphs(f"{first}; {second}")                     # one release, carried under two headlines
    web = SyntheticWeb({"https://a.example.com/1": FakePage(article_html(first, text)),
                        "https://b.example.com/2": FakePage(article_html(second, text))})
    news = {"news": [row(first, "Business Wire", "https://a.example.com/1"),
                     row(second, "InvestorsHub", "https://b.example.com/2", day=14)]}
    pack = read(reader(web=web), news)
    assert pack.events == 2                                              # different headlines: two events
    assert len(pack.articles) == 1
    second = [i for i in pack.items if i.position == 1][0]
    assert (second.status, second.reason, second.article) == ("same_event", "same text as an earlier article", "A1")


def test_reading_stops_before_the_analyst_cutoff():
    r = reader(FakeGateway({"/news/402897/labcorp": (RELEASE, release_paragraphs(RELEASE))}),
               now=dt.datetime(2026, 10, 15, 8, 50, tzinfo=NY))
    pack = read(r, deal_news())
    fresh = [i for i in pack.items if i.status != "older"]
    assert pack.articles == [] and {i.status for i in fresh} == {"over_limit"}
    assert all(i.reason.startswith("time limit") for i in fresh)


def test_bot_checks_and_wrong_pages_are_reasons_not_texts():
    unrelated = article_html("Markets wrap", ["Stocks rose broadly on Thursday as investors weighed new inflation "
                                              "data and comments from several central bankers. " * 5])
    web = SyntheticWeb({YAHOO: FakePage("<html><head><title>Just a moment...</title></head><body class='cf-chl'>"
                                        "</body></html>", "Just a moment..."),
                        "https://other.example.com/x": FakePage(unrelated, "Markets wrap"),
                        "https://short.example.com/y": FakePage(article_html("Oops", ["Gone."]), "Oops")})
    news = {"news": [row(AP, "Associated Press Finance", YAHOO),
                     row("QumulusAI Signs Contracts", "Business Wire", "https://other.example.com/x", day=14),
                     row("Entera Bio Doses First Patient", "GlobeNewswire", "https://short.example.com/y", day=13)]}
    pack = read(reader(web=web), news)
    reasons = {i.position: i.reason for i in pack.items}
    assert (reasons[0], reasons[1], reasons[2]) == ("bot_check", "wrong_page", "too_short")


def sized(title, chars):
    """One paragraph of about `chars` characters about `title`: a short page, or a short but complete release."""
    sentence = f"{title} was confirmed by the company in a statement on Thursday morning, with details to follow. "
    return [(sentence * (chars // len(sentence) + 1))[:chars].rsplit(" ", 1)[0] + "."]


def test_a_short_browser_page_is_not_a_full_article_but_a_short_finviz_copy_is():
    """Owner decision 2026-10-17: a page read in the browser is a full article only from min_article_chars (the
    re-check's Barron's Advisor page: 1,153 characters above a registration form, no known wall phrase); the reader goes
    on to the event's other links. A Finviz-hosted copy is a complete text and keeps min_chars, so a short release
    (a dividend notice) is still read from it."""
    title = "OPKO Health Declares Special Dividend of 25 Cents"
    yahoo, copy = "https://finance.yahoo.com/news/opko-special-dividend.html", "/news/403000/opko-special-dividend"
    gw = FakeGateway({copy: (title, sized(title, 600))})
    web = SyntheticWeb({yahoo: FakePage(article_html(title, sized(title, 1153)), title)})
    pack = read(reader(gw, web=web), {"news": [row(title, "Yahoo Finance", yahoo),
                                               row(title, "MT Newswires", copy, minute=40)]})
    tried = [(a["kind"], a["outcome"]) for i in pack.items for a in i.attempts]
    assert tried == [("free", "too_short"), ("finviz", "read")]                  # the Yahoo page first, then the copy
    note = next(a["note"] for i in pack.items for a in i.attempts if a["outcome"] == "too_short")
    assert f"below the {SETTINGS.extraction.min_article_chars}-character minimum" in note
    assert pack.articles[0].kind == "finviz" and 400 <= len(pack.articles[0].text) < 1400


DEA_DIVIDEND = "Easterly Government Properties Announces Quarterly Dividend"
DEA_BRAND = "Easterly Government Properties Introduces New Brand Identity"
DEA_ABOUT = ["About Easterly Government Properties, Inc.",
             "Easterly Government Properties, Inc. (NYSE: DEA) is based in Washington, D.C., and focuses primarily on "
             "the acquisition, development and management of Class A commercial properties that are leased to the U.S. "
             "Government and its adjacent partners. Easterly's experienced management team brings specialized insight "
             "into the strategy and needs of mission-critical U.S. Government agencies for properties leased to such "
             "agencies either directly or through the U.S. General Services Administration (GSA). For further "
             "information on the company and its properties, please visit www.easterlyreit.com .",
             "Easterly Government Properties, Inc. Cole Bardawill Director of Investor Relations 202-987-9395 "
             "IR@easterlyreit.com"]


def test_a_different_release_with_the_same_boilerplate_is_its_own_text():
    """Rehearsal 20261027-8d59b2 (DEA): the brand-identity release was read, then counted as "same event as A2", the
    dividend notice, because A2 is one sentence plus the company's About section and contacts, which the brand release
    carries too; the overlap was measured on the shorter text. Two releases are the same text only when most of both
    match."""
    dividend = ["WASHINGTON--(BUSINESS WIRE)--Easterly Government Properties, Inc. (NYSE: DEA), a fully integrated real "
                "estate investment trust focused primarily on the acquisition, development and management of Class A "
                "commercial properties leased to the U.S. Government and its adjacent partners, announced today that "
                "its Board of Directors has approved a quarterly cash dividend of $0.45 per common share. The dividend "
                "will be payable on November 20, 2026 to shareholders of record on November 5, 2026."] + DEA_ABOUT
    brand = ["WASHINGTON--(BUSINESS WIRE)--Easterly Government Properties, Inc. (NYSE: DEA) today introduced a new "
             "brand identity, including a new logo, website and visual system that reflect the company's focus on "
             "mission-critical facilities for the U.S. Government and its adjacent partners.",
             "The new identity follows the company's growth over the past decade, during which its portfolio expanded "
             "to more than 100 properties across the United States, the company said.",
             "Chief Executive Officer Darrell Crate said the refreshed brand presents the company to tenants, "
             "investors and partners with one clear voice."] + DEA_ABOUT
    gw = FakeGateway({"/news/406968/dividend": (DEA_DIVIDEND, dividend), "/news/406900/brand": (DEA_BRAND, brand)})
    older = [f"Easterly Government Properties {t}" for t in (     # the page's other headlines (the name is common)
        "Announces Third Quarter 2026 Earnings Release Date", "Acquires FBI Field Office in Atlanta",
        "Prices Public Offering of Common Stock", "Reports Second Quarter 2026 Results", "Names New Chief Financial "
        "Officer", "Completes Sale of Two Properties")]
    news = {"news": [row(DEA_DIVIDEND, "Business Wire", "/news/406968/dividend", day=14, hour=16, minute=45),
                     row(DEA_BRAND, "Business Wire", "/news/406900/brand", day=14, hour=16, minute=30)]
            + [row(t, "Business Wire", f"/news/30000{k}/older", day=1 + k) for k, t in enumerate(older)]}
    pack = read(reader(gw), news)
    assert pack.events == 2 and [a.headline for a in pack.articles] == [DEA_DIVIDEND, DEA_BRAND]
    assert [(i.status, i.article) for i in pack.items[:2]] == [("read", "A1"), ("read", "A2")]


def test_no_yahoo_fallback_when_the_failed_link_was_its_yahoo_copy():
    """Rehearsal 20261027-8d59b2: five AP "Earnings Snapshot" items were Yahoo pages rejected as too short; the Yahoo
    fallback then opened the news page only to find the same link (about 7.5 s each). AP snapshots are no longer
    opened at all (next test); any other short Yahoo copy still skips the fallback."""
    short = "Easterly Government Properties Stock Outperforms Competitors on Strong Trading Day"
    link = "https://finance.yahoo.com/markets/stocks/articles/easterly-government-properties-stock-142000123.html"
    web = SyntheticWeb({link: FakePage(article_html(short, ["Easterly shares rose on Monday. " * 6]), short)})
    r = reader(web=web)
    pack = read(r, {"news": [row(short, "MarketWatch", link)]})
    item = pack.items[0]
    assert (item.status, item.reason) == ("no_text", "too_short")
    assert [(a["site"], a["outcome"]) for a in item.attempts] == [("finance.yahoo.com", "too_short")]
    assert r.browser._driver.visited == [link] and pack.page_opens == 1          # no Yahoo news page opened


DEA_SNAPSHOT = "Easterly Government Properties: Q3 Earnings Snapshot"
DEA_SNAPSHOT_LINK = ("https://finance.yahoo.com/real-estate/articles/easterly-government-properties-q3-earnings-"
                     "103944169.html")


def test_an_ap_earnings_snapshot_is_listed_as_skipped_and_never_opened():
    """Owner 2026-10-27: an AP "Earnings Snapshot" (from "Associated Press" or "Associated Press Finance"; all six too
    short in the live test of 27 October) uses no page open, no fallback and no reading time, and stays in the list
    with its outcome, also as the catalyst; another AP story is read as before."""
    kalu = "Kaiser: Q3 Earnings Snapshot"
    kalu_link = "https://finance.yahoo.com/markets/stocks/articles/kaiser-q3-earnings-snapshot-205718681.html"
    news = {"news": [row(DEA_SNAPSHOT, "Associated Press", DEA_SNAPSHOT_LINK, hour=8),
                     row(kalu, "Associated Press Finance", kalu_link, hour=7),
                     row(AP, "Associated Press Finance", YAHOO, hour=6)],
            "why_moving": {"why_moving_datetime": iso(15, 8, 10),
                           "why_moving_headline": "Easterly Government Properties Q3 earnings snapshot"}}
    r = reader(web=ap_web())
    pack = read(r, news)
    skipped = pack.items[:2]
    assert [(i.status, i.reason, i.event, i.attempts) for i in skipped] == [
        ("skipped", "AP earnings snapshot (short automated summary)", None, [])] * 2
    assert [i.label() for i in skipped] == ["skipped: AP earnings snapshot (short automated summary)"] * 2
    assert pack.catalyst_position == 0 and [i.role for i in skipped] == ["catalyst", "other"]
    assert (pack.items[2].status, pack.items[2].article) == ("read", "A1")      # an AP story that is no snapshot
    assert r.browser._driver.visited == [YAHOO] and pack.page_opens == 1 and pack.events == 1
    assert pack.coverage()["skipped"] == 2 and pack.coverage()["no_text"] == {}
    assert "skipped 2" in coverage_line(pack.coverage())


class Reset(Exception):
    pass


ARTICLE_LINK = "https://news.example.com/acme-contract"
ACME = "Acme Signs Three-Year Supply Contract With a Federal Agency"


def breaking_session(breaks, restarts_before=0):
    """A browser whose first `breaks` page loads break the connection to ChromeDriver (each on its own Chrome)."""
    state, drivers = {"n": 0}, []
    web = SyntheticWeb({ARTICLE_LINK: FakePage(article_html(ACME, release_paragraphs(ACME)), ACME)})

    def factory(settings):
        d = FakeDriver(web)
        get = d.get

        def flaky(url, d=d, get=get):
            state["n"] += 1
            if state["n"] <= breaks:
                d.visited.append(url)
                raise Reset("('Connection aborted.', ConnectionResetError(10054, 'An existing connection was forcibly "
                            "closed by the remote host'))")
            return get(url)
        d.get = flaky
        drivers.append(d)
        return d
    t = {"now": 0.0}
    s = BrowserSession(SETTINGS.browser, factory=factory, clock=lambda: t["now"],
                       sleep=lambda x: t.__setitem__("now", t["now"] + x))
    s.restarts = restarts_before
    return s, drivers


def read_with(session):
    r = NewsReader(SETTINGS, FakeGateway(), session, None, now=lambda: RUN)
    return read(r, {"news": [row(ACME, "Example News", ARTICLE_LINK)]})


def test_a_page_whose_browser_connection_broke_is_read_again_on_the_new_chrome():
    """Owner 2026-10-27 (ChromeDriver died on Yahoo pages twice): the same page once more after the restart."""
    session, drivers = breaking_session(breaks=1)
    pack = read_with(session)
    item = pack.items[0]
    assert (item.status, item.article) == ("read", "A1") and len(drivers) == 2 and session.restarts == 1
    assert item.attempts[0]["outcome"] == "read"
    assert item.attempts[0]["note"].startswith("retried after a browser restart (first try: the browser connection "
                                               "broke: Reset: ")
    assert pack.page_opens == 2                                          # the retry counts as a page open
    assert (pack.coverage()["retries"], pack.coverage()["lost_to_crash"]) == (1, [])     # read: nothing lost


def test_a_yahoo_copy_read_after_a_restart_keeps_the_crash_note_next_to_the_success():
    """Live test 2026-10-27 (newstest-20261027-074015): ChromeDriver died on DEA's Yahoo copy, the retry read it, and
    the stored outcome showed only the success. Now the crash note stays with it (owner 2026-10-27)."""
    web = SyntheticWeb({BW_TRUEBLUE: CHALLENGE,
                        JBLU_NEWS: yahoo_news_page([(TRUEBLUE, "/news/jetblue-expands-trueblue-benefits-2027-170400123"
                                                               ".html")]),
                        YAHOO_TRUEBLUE: FakePage(article_html(TRUEBLUE, release_paragraphs(TRUEBLUE)), TRUEBLUE)})
    broke = []

    def flaky(url):
        if url == YAHOO_TRUEBLUE and not broke:
            broke.append(url)
            return Reset("('Connection aborted.', ConnectionResetError(10054, 'An existing connection was forcibly "
                         "closed by the remote host'))")
        return web(url)
    run_at = dt.datetime(2026, 10, 26, 7, 5, tzinfo=NY)
    r = reader(web=flaky, now=run_at)
    pack = r.read("run1", "JBLU", jblu_news(), run_at, run_at + dt.timedelta(hours=1), LIMITS, lambda fn, *a: fn(*a),
                  lambda: 100)
    item = pack.items[0]
    assert (item.status, item.article) == ("read", "A1") and r.browser.restarts == 1
    yahoo = item.attempts[1]
    assert yahoo["outcome"] == "read" and yahoo["note"].startswith(
        "Yahoo copy from the ticker's Yahoo news page (title match 1.00); retried after a browser restart (first try: "
        "the browser connection broke: Reset: ")
    assert (pack.coverage()["retries"], pack.coverage()["lost_to_crash"]) == (1, [])
    assert r.browser_counts() == {"starts": 2, "restarts": 1}


def test_when_the_retry_breaks_too_both_reasons_are_kept():
    session, drivers = breaking_session(breaks=2)
    pack = read_with(session)
    first = pack.items[0].attempts[0]
    assert first["outcome"] == "error" and first["note"].count("the browser connection broke") == 2
    assert "; first try: the browser connection broke" in first["note"]
    assert [d.visited[:1] for d in drivers[:2]] == [[ARTICLE_LINK], [ARTICLE_LINK]]   # the page on both Chromes
    assert pack.items[0].status == "no_text"
    assert pack.coverage()["retries"] == 1 and pack.coverage()["lost_to_crash"] == [f"#0 {ACME}"]


def test_no_retry_once_the_restart_cap_is_reached():
    from company.services.news.browser import MAX_RESTARTS
    session, drivers = breaking_session(breaks=1, restarts_before=MAX_RESTARTS)
    pack = read_with(session)
    first = pack.items[0].attempts[0]
    assert first["outcome"] == "error" and "first try" not in first["note"] and len(drivers) == 1
    assert session.unavailable.startswith(f"the browser connection broke {MAX_RESTARTS + 1} times this run")
    assert pack.items[0].status == "no_text"
    assert pack.coverage()["retries"] == 0 and pack.coverage()["lost_to_crash"] == [f"#0 {ACME}"]


def test_the_runs_coverage_line_names_chrome_starts_restarts_retries_and_texts_lost():
    run = {"fresh": 2, "read": 1, "chrome": {"starts": 2, "restarts": 1, "retries": 1, "lost_to_crash": []}}
    assert coverage_line(run).endswith("; Chrome starts 2, restarts 1, retries 1, texts lost to a crash: none")
    lost = {**run, "chrome": {**run["chrome"], "lost_to_crash": [f"ACME #0 {ACME}"]}}
    assert coverage_line(lost).endswith(f"texts lost to a crash: 1 (ACME #0 {ACME})")
    assert "Chrome" not in coverage_line({"fresh": 2})               # one candidate's pack, or a run stored before
