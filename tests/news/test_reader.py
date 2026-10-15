"""The news reader (D46) with fakes for every source: outcomes for every headline, the reading order, the limits, the
fallback order, the Finviz article budget and its day stop, the same text from two sites, and the time limit."""
from __future__ import annotations

import datetime as dt

from company.core.clock import NY
from company.services.finviz.errors import ArticleBlockedError, FetchError, ParseError
from company.services.news import InputLimits, NewsReader, NewsSettings
from company.services.news.edgar import Exhibit, Lookup
from tests.support.finviz_site import ROOT
from tests.support.news import FakePage, SyntheticWeb, article_html, offline_browser, release_paragraphs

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

    def __init__(self, html=None):
        self.html, self.calls = html, []

    def press_releases(self, ticker, since, until):
        self.calls.append((ticker, since, until))
        if self.html is None:
            return Lookup(requests=2, note="no 8-K/6-K filed")
        return Lookup(exhibits=[Exhibit(url="https://www.sec.gov/Archives/edgar/data/1/x/ex99.htm", html=self.html,
                                        filed=since, form="8-K", requests=4)], requests=4)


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
            "why_moving": {"why_moving_datetime": iso(15, 8, 45),
                           "why_moving_headline": "OPKO Health surges after Labcorp agrees to buy BioReference assets"}}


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


def test_a_paywalled_link_is_skipped_and_the_sec_exhibit_used():
    news = {"news": [row("QumulusAI Signs Contracts Worth 240.9 Million With AI Customers", "Business Wire",
                         "https://www.barrons.com/articles/qumulusai")]}
    exhibit = article_html("QumulusAI Signs Contracts Worth 240.9 Million With AI Customers",
                           release_paragraphs("QumulusAI Signs Contracts Worth 240.9 Million With AI Customers"))
    edgar = FakeEdgar(exhibit)
    pack = read(reader(edgar=edgar), news)
    attempts = pack.items[0].attempts
    assert [a["outcome"] for a in attempts] == ["paywall_known", "read"] and attempts[1]["method"] == "edgar"
    assert pack.articles[0].kind == "sec" and pack.articles[0].url.startswith("https://www.sec.gov/")
    assert edgar.calls and edgar.calls[0][0] == "OPK"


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
