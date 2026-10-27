"""The browser session (D45) with a fake driver: opening links, closing a consent pop-up, a bot check that does not
clear, Chrome's own error page (a connection error), no robots.txt, a browser that cannot start, the spacing between
pages, and the web log."""
from __future__ import annotations

from company.services.news import NewsSettings
from company.services.news.browser import (DRIVER_VERSION, START_ATTEMPTS, START_WAITS, BrowserSession,
                                           BrowserUnavailable, WebDriverException, installed_chrome, start_failure)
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


def test_a_broken_browser_connection_is_an_error_page_and_chrome_restarts(tmp_path):
    """Rehearsal 20261026-1d377b: ChromeDriver's connection was reset during a page load (a urllib3 ProtocolError, not
    a selenium error) and failed the whole step. Now the page is an error, Chrome restarts at the next page, and after
    MAX_RESTARTS restarts the browser is unavailable for the run."""
    from company.services.news.browser import MAX_RESTARTS

    class Reset(Exception):
        pass

    drivers = []

    def factory(settings):
        d = FakeDriver(lambda url: FakePage(ARTICLE, "Deal signed"))
        if len(drivers) <= MAX_RESTARTS:                   # every Chrome but the last one breaks
            def broken(url, d=d):
                d.visited.append(url)
                raise Reset("('Connection aborted.', ConnectionResetError(10054, 'An existing connection was "
                            "forcibly closed by the remote host'))")
            d.get = broken
        drivers.append(d)
        return d
    s = BrowserSession(SETTINGS, WebLog(tmp_path / "web.log"), factory=factory, clock=lambda: 0.0,
                       sleep=lambda x: None)
    first = s.open("https://a.example.com/1")
    assert first.status == "error" and first.note.startswith("the browser connection broke: Reset: ")
    assert s._driver is None and s.restarts == 1 and not s.unavailable and drivers[0].quit_called
    for n in range(MAX_RESTARTS):
        s.open(f"https://b.example.com/{n}")
    assert s.unavailable.startswith(f"the browser connection broke {MAX_RESTARTS + 1} times this run")
    assert s.open("https://c.example.com/3").status == "unavailable" and len(drivers) == MAX_RESTARTS + 1


def test_a_browser_that_cannot_start_is_tried_three_times_then_reported_once(tmp_path):
    calls = {"n": 0}

    def broken(settings):
        calls["n"] += 1
        raise BrowserUnavailable("Chrome could not be started: no Chrome")
    sleeps = []
    s = BrowserSession(SETTINGS, WebLog(tmp_path / "web.log"), factory=broken, clock=lambda: 0.0, sleep=sleeps.append)
    assert s.open("https://a.example.com/1").status == "unavailable"
    assert s.open("https://b.example.com/2").status == "unavailable" and calls["n"] == START_ATTEMPTS == 3
    assert sleeps == list(START_WAITS) and s.unavailable.startswith("3 starts failed; the last: ") and "no Chrome" in s.unavailable
    log = (tmp_path / "web.log").read_text(encoding="utf-8")
    assert [f"attempt {n}/3: Chrome could not be started: no Chrome" in log for n in (1, 2, 3)] == [True] * 3


def test_a_failed_start_is_retried_and_the_next_try_is_used(tmp_path):
    tries = []

    def flaky(settings):
        tries.append(1)
        if len(tries) < 2:
            raise WebDriverException(msg="session not created: cannot connect to chrome at 127.0.0.1:52952\n"
                                     "from chrome not reachable", stacktrace=["0x7ff6 GetHandleVerifier"])
        return FakeDriver(lambda url: FakePage(ARTICLE, "Deal signed"))
    s = BrowserSession(SETTINGS, WebLog(tmp_path / "web.log"), factory=flaky, clock=lambda: 0.0, sleep=lambda x: None)
    assert s.open("https://a.example.com/1").status == "ok" and s.starts == 2 and not s.unavailable
    log = (tmp_path / "web.log").read_text(encoding="utf-8")
    assert "attempt 1/3: WebDriverException: Message: session not created: cannot connect to chrome at " \
           "127.0.0.1:52952 | from chrome not reachable" in log and "GetHandleVerifier" not in log
    assert "start 2 of 3" in log


def test_a_start_failure_names_the_exception_the_versions_and_the_port():
    e = WebDriverException(msg="session not created: cannot connect to chrome at 127.0.0.1:52952",
                           stacktrace=["0x7ff6 GetHandleVerifier [0x7ff6+1]"])
    note = start_failure(e, "155.0.8059.85", "156.0.8078.47")
    assert note.startswith("Chrome could not be started: WebDriverException: Message: session not created: "
                           "cannot connect to chrome at 127.0.0.1:52952")
    assert note.endswith("; Chrome 155.0.8059.85, ChromeDriver 156.0.8078.47, port 52952") and "0x7ff6" not in note


def test_the_installed_chrome_is_read_from_its_version_folder(tmp_path):
    for name in ("154.0.7999.1", "155.0.8059.85", "SetupMetrics"):
        (tmp_path / name).mkdir()
    assert installed_chrome(str(tmp_path / "chrome.exe")) == "155.0.8059.85"
    assert DRIVER_VERSION.search("ChromeDriver 156.0.8078.47 (1d17a2e2ee14-refs/branch-heads/8078@{#1313})")[1] == \
        "156.0.8078.47"


def test_a_chrome_that_updated_itself_gets_its_driver_before_the_news_reading(tmp_path, monkeypatch):
    """Chrome 156 after an update, the kept driver is 155: the run's preflight fetches the driver of 156; when that
    fails, the browser is unavailable with the reason before any page is read."""
    from company.services.news import browser
    from tests.support.news import REAL_PREPARE_DRIVER
    monkeypatch.setattr(browser, "prepare_driver", REAL_PREPARE_DRIVER)             # the conftest's stand-in out
    monkeypatch.setattr(browser, "DRIVER_DIR", tmp_path / "drivers")
    monkeypatch.setattr(browser, "driver_version", lambda path: path.read_text(encoding="utf-8"))
    monkeypatch.setattr(browser, "installed_chrome", lambda exe=None: "156.0.8078.50")
    (tmp_path / "drivers").mkdir()
    (tmp_path / "drivers" / "chromedriver-155.exe").write_text("155.0.8059.84", encoding="utf-8")

    def fetch(major):
        out = tmp_path / f"uc-{major}.exe"
        out.write_text(f"{major}.0.8078.47", encoding="utf-8")
        return str(out)
    monkeypatch.setattr(browser, "_fetch_driver", fetch)
    s = BrowserSession(SETTINGS, WebLog(tmp_path / "web.log"))
    assert s.prepare() == "Chrome 156.0.8078.50, ChromeDriver 156.0.8078.47" and not s.unavailable
    assert (tmp_path / "drivers" / "chromedriver-156.exe").exists()                 # 155's driver stays for a rollback

    def offline(major):
        raise OSError("no network")
    monkeypatch.setattr(browser, "_fetch_driver", offline)
    monkeypatch.setattr(browser, "installed_chrome", lambda exe=None: "157.0.8100.1")
    failed = BrowserSession(SETTINGS, WebLog(tmp_path / "web.log"))
    note = failed.prepare()
    assert note == failed.unavailable == "before the news reading: no ChromeDriver for Chrome 157: OSError: no network"
    assert failed.open("https://a.example.com/1").status == "unavailable"           # no start is tried
    assert "news.browser.prepare" in (tmp_path / "web.log").read_text(encoding="utf-8")


def test_the_installed_chrome_binary_reports_its_version():
    from company.services.news import browser
    assert browser._file_version(str(ROOT / "no-such-chrome.exe")) == ""
    import sys
    assert browser._file_version(sys.executable) == "" or browser.VERSION.match(browser._file_version(sys.executable))


def test_a_driver_of_chromes_major_is_kept_and_another_one_replaced(tmp_path, monkeypatch):
    """Rehearsal 2026-10-23: undetected-chromedriver fetched ChromeDriver 156 for Chrome 155 and the start failed."""
    from company.services.news import browser
    monkeypatch.setattr(browser, "DRIVER_DIR", tmp_path / "drivers")
    monkeypatch.setattr(browser, "driver_version", lambda path: path.read_text(encoding="utf-8"))
    fetched = []

    def fetch(major):                                   # the fetch of the driver of one major (no network here)
        fetched.append(major)
        out = tmp_path / f"uc-{major}.exe"
        out.write_text(f"{major}.0.8059.85", encoding="utf-8")
        return str(out)
    monkeypatch.setattr(browser, "_fetch_driver", fetch)
    (tmp_path / "drivers").mkdir()
    (tmp_path / "drivers" / "chromedriver-155.exe").write_text("156.0.8078.47", encoding="utf-8")   # the wrong one
    notes = []
    path, version = browser.matching_driver(155, notes.append)
    assert (version, fetched) == ("155.0.8059.85", [155]) and path.read_text(encoding="utf-8") == "155.0.8059.85"
    assert notes == ["ChromeDriver 155.0.8059.85 fetched for Chrome 155, replacing 156.0.8078.47"]
    assert browser.matching_driver(155, notes.append) == (path, "155.0.8059.85") and fetched == [155]   # kept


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


def test_chromedriver_writes_its_own_log_for_the_run(tmp_path):
    """Owner 2026-10-27: ChromeDriver's own log per run (logs/chromedriver/<run id>.log), appended across restarts and
    cut to its newest part, so a crash shows its cause."""
    import sys
    from company.services.news import browser
    s = BrowserSession(SETTINGS, driver_log_dir=tmp_path / "chromedriver", factory=lambda x: None)
    s.begin_run("20261027-abc123")
    assert s.driver_log == tmp_path / "chromedriver" / "20261027-abc123.log"
    with browser._driver_log_args(s.driver_log):
        service = sys.modules["selenium.webdriver.chromium.service"]
        made = service.ChromiumService("chromedriver.exe")
    assert f"--log-path={s.driver_log}" in made.service_args and "--append-log" in made.service_args
    assert isinstance(sys.modules["selenium.webdriver.chromium.service"].ChromiumService, type)     # restored
    s.driver_log.write_bytes(b"x" * 100 + b"crash at the end")
    browser.cap_log(s.driver_log, cap=40)
    text = s.driver_log.read_bytes()
    assert text.startswith(b"[older lines cut") and text.endswith(b"crash at the end") and len(text) < 100
