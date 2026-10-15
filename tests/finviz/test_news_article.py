"""Finviz-hosted article pages through the gateway (D46): the visible text, caching, and the block rule that stops
article pages for the New York day without opening the circuit breaker."""
from __future__ import annotations

import pytest

from company.services.finviz.errors import ArticleBlockedError, FetchError, ValidationError
from tests.support.finviz_site import FIX
from tests.support.news import finviz_article_html

LINK = "/news/402901/qumulusai-puts-719-million-blackwell-agreement-into-production"
FIXTURE = (FIX / "news.article" / "sample__2026-10-05.html").read_text(encoding="utf-8")


def responder(status=200, body=None):
    calls = []

    def answer(url):
        calls.append(url)
        if url.endswith("/stock?t=MSFT&p=d") or "/screener" in url:
            return 200, "<html></html>", None
        return status, body if body is not None else FIXTURE, None
    answer.calls = calls
    return answer


def test_an_article_page_gives_its_visible_text_and_is_cached(make_gateway):
    r = responder(body=finviz_article_html("QumulusAI Puts $71.9 Million Blackwell Agreement into Production",
                                           ["QumulusAI said the $71.9 million agreement is now in production."]))
    gw = make_gateway(responder=r)
    first = gw.news_article(LINK)
    assert first["title"].startswith("QumulusAI Puts $71.9 Million") and first["requests_used"] == 1
    assert first["blocks"] == ["QumulusAI said the $71.9 million agreement is now in production."]
    assert first["url"].endswith(LINK) and gw.is_news_link(LINK) and gw.is_news_link(first["url"])
    again = gw.news_article(LINK)
    assert again["from_cache"] and again["requests_used"] == 0 and len(r.calls) == 1


def test_the_fixture_article_parses(make_gateway):
    gw = make_gateway(responder=responder())
    out = gw.news_article("/news/398358/our-favorite-mag-7-stocks")
    assert out["title"] == "Our Favorite Mag 7 Stocks to Buy Right Now" and len(out["blocks"]) >= 10


def test_a_block_stops_article_pages_for_the_day_but_not_the_gateway(make_gateway):
    r = responder(status=403, body="forbidden")
    gw = make_gateway(responder=r)
    with pytest.raises(ArticleBlockedError, match="HTTP 403"):
        gw.news_article(LINK)
    st = gw.fetcher.status()
    assert st["articles_blocked"] and not st["breaker_open"]                  # the circuit breaker stays closed
    with pytest.raises(ArticleBlockedError):                                  # no second request today
        gw.news_article("/news/402902/another-story")
    assert len(r.calls) == 1
    gw.test_clock.t += 24 * 3600                                              # the next New York day
    assert not gw.fetcher.status()["articles_blocked"]


def test_article_pages_are_not_retried_and_other_links_are_refused(make_gateway):
    r = responder(status=503, body="down")
    gw = make_gateway(responder=r)
    with pytest.raises(FetchError):
        gw.news_article(LINK)
    assert len(r.calls) == 1                                                  # no retry for an article page
    with pytest.raises(ValidationError):
        gw.news_article("https://finance.yahoo.com/news/x.html")
    with pytest.raises(ValidationError):
        gw.news_article("/stock?t=MSFT")
