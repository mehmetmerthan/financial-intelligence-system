"""The browser session (D45) with a fake driver: opening links, closing a consent pop-up, a bot check that does not
clear, Chrome's own error page (a connection error), no robots.txt, a browser that cannot start, the spacing between
pages, and the web log."""
from __future__ import annotations

from company.services.news import NewsSettings
from company.services.news.browser import BrowserSession, BrowserUnavailable, WebDriverException
from company.services.news.extract import extract_html
from company.services.web_log import WebLog
from tests.support.finviz_site import ROOT
from tests.support.news import FakeDriver, FakePage, article_html, chrome_error_html

SETTINGS = NewsSettings.load(ROOT / "config" / "news.yaml").browser
ARTICLE = article_html("Deal signed", ["The company signed a three-year contract worth twelve million dollars. " * 8])
CONSENT = ("<html><head><title>Before you continue</title></head><body><div id='consent'>We use cookies"
           "<button class='accept-all'>Accept all</button></div></body></html>")


def session(pages, tmp_path=None):
    t = {"now": 0.0, "sleeps": []}

    def sleep(s):
        t["sleeps"].append(s)
        t["now"] += s
    driver = FakeDriver(lambda url: pages.get(url, FakePage("<html></html>", "Not found")))
    log = WebLog(tmp_path / "web.log") if tmp_path else None
    return BrowserSession(SETTINGS, log, factory=lambda s: driver, clock=lambda: t["now"], sleep=sleep), driver, t


def test_a_page_is_opened_and_read(tmp_path):
    s, driver, _ = session({"https://news.example.com/a": FakePage(ARTICLE, "Deal signed")}, tmp_path)
    page = s.open("https://news.example.com/a")
    assert page.status == "ok" and "three-year contract" in page.html and driver.visited == ["https://news.example.com/a"]
    log = (tmp_path / "web.log").read_text(encoding="utf-8")
    assert "news.example.com/a\tok\tnews.browser.news" in log and "three-year" not in log   # no page body in the log
    assert "about:blank\tstarted\tnews.browser.start\t0.00\tmode headless" in log          # each start, with its mode
    assert page.http_status == 200


def test_a_consent_pop_up_is_closed_by_its_own_button():
    consent = FakePage(CONSENT, "Before you continue", popups={"button.accept-all": ARTICLE})
    s, _, _ = session({"https://finance.yahoo.com/news/x.html": consent})
    page = s.open("https://finance.yahoo.com/news/x.html")
    assert page.actions == ["clicked button.accept-all"] and "three-year contract" in page.html


def test_a_bot_check_that_does_not_clear_is_recorded_not_solved():
    check = FakePage("<html><head><title>Just a moment...</title></head><body><div class='cf-chl'>verify</div>"
                     "</body></html>", "Just a moment...")
    s, _, t = session({"https://wire.example.com/r": check})
    page = s.open("https://wire.example.com/r")
    assert page.status == "bot_check" and "did not clear" in page.note
    assert sum(1 for x in t["sleeps"] if x == 1.0) == int(SETTINGS.challenge_wait_s)    # waited, never clicked


def test_robots_txt_is_never_requested():
    """Owner decision 2026-10-16: the reader does not read robots.txt; only the article page is opened."""
    s, driver, _ = session({"https://site.example.com/private/2": FakePage(ARTICLE, "Deal signed")})
    assert s.open("https://site.example.com/private/2").status == "ok"
    assert driver.visited == ["https://site.example.com/private/2"] and not hasattr(s, "allowed")


def test_chromes_own_error_page_is_a_connection_error_never_a_loaded_page(tmp_path):
    """The live check of 2026-10-16: Business Wire reset the connection (ERR_HTTP2_PROTOCOL_ERROR) and Chrome showed
    its own "This site can't be reached" page, which was read as a page and came out as too_short."""
    host, url = "www.businesswire.com", "https://www.businesswire.com/news/home/20260929733963/en/"
    error_page = chrome_error_html(host, "ERR_HTTP2_PROTOCOL_ERROR")
    assert extract_html(error_page, url, "QumulusAI Signs Contracts", NewsSettings.load(
        ROOT / "config" / "news.yaml").extraction).status == "too_short"       # what the old code recorded
    s, _, t = session({url: FakePage(error_page, host)}, tmp_path)
    page = s.open(url)
    assert page.status == "connection_error" and page.note == "Chrome could not load the page: ERR_HTTP2_PROTOCOL_ERROR"
    assert 1.0 not in t["sleeps"]                                               # no wait for a bot check to clear
    assert f"{url}\tconnection_error\tnews.browser.news" in (tmp_path / "web.log").read_text(encoding="utf-8")
    raised = WebDriverException("unknown error: net::ERR_CONNECTION_RESET\n  (Session info: chrome=155.0.7000.0)")
    s2, _, _ = session({"https://gone.example.com/a": raised})
    page2 = s2.open("https://gone.example.com/a")
    assert page2.status == "connection_error" and page2.note.endswith("ERR_CONNECTION_RESET")
    other = WebDriverException("disconnected: not connected to DevTools")
    s3, _, _ = session({"https://crash.example.com/a": other})
    assert s3.open("https://crash.example.com/a").status == "error"             # not every driver error is a refusal


def test_an_article_that_mentions_an_error_code_is_still_a_page():
    text = article_html("Outage fixed", ["Users saw ERR_HTTP2_PROTOCOL_ERROR in Chrome while the site was down. " * 8])
    s, _, _ = session({"https://tech.example.com/outage": FakePage(text, "Outage fixed")})
    assert s.open("https://tech.example.com/outage").status == "ok"


def test_a_browser_that_cannot_start_is_reported_once():
    calls = {"n": 0}

    def broken(settings):
        calls["n"] += 1
        raise BrowserUnavailable("Chrome could not be started: no Chrome")
    s = BrowserSession(SETTINGS, factory=broken, clock=lambda: 0.0, sleep=lambda x: None)
    assert s.open("https://a.example.com/1").status == "unavailable"
    assert s.open("https://b.example.com/2").status == "unavailable" and calls["n"] == 1
    assert "no Chrome" in s.unavailable


def test_pages_of_one_site_are_spaced_and_the_browser_quits():
    page = FakePage(ARTICLE, "Deal signed")
    s, driver, t = session({"https://one.example.com/a": page, "https://one.example.com/b": page,
                            "https://two.example.com/c": page})
    s.open("https://one.example.com/a")
    s.open("https://two.example.com/c")              # another site: only the general gap
    s.open("https://one.example.com/b")              # same site again: at least same_site_delay_s after the first
    waits = [x for x in t["sleeps"] if x not in (SETTINGS.settle_s,)]
    assert any(abs(w - SETTINGS.min_gap_s) < 1e-9 for w in waits)
    assert max(waits) >= SETTINGS.same_site_delay_s - SETTINGS.settle_s - SETTINGS.min_gap_s - 1e-9
    s.close()
    assert driver.quit_called
