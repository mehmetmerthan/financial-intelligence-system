"""The browser session (D45) with a fake driver: opening links, closing a consent pop-up, a bot check that does not
clear, robots.txt, a browser that cannot start, the spacing between pages, and the web log."""
from __future__ import annotations

from company.services.news import NewsSettings
from company.services.news.browser import BrowserSession, BrowserUnavailable
from company.services.web_log import WebLog
from tests.support.finviz_site import ROOT
from tests.support.news import FakeDriver, FakePage, article_html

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


def test_robots_txt_is_respected_per_site():
    robots = FakePage("<html><body><pre>User-agent: *\nDisallow: /private/\n</pre></body></html>", "robots.txt")
    s, driver, _ = session({"https://site.example.com/robots.txt": robots})
    assert s.allowed("https://site.example.com/news/1") == (True, "")
    assert s.allowed("https://site.example.com/private/2") == (False, "robots.txt disallows this path")
    assert driver.visited.count("https://site.example.com/robots.txt") == 1          # read once per run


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
