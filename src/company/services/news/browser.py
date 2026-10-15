"""The real browser for news pages (decision D45): undetected-chromedriver driving the installed Chrome.

Code reads article pages; agents never browse (D16, D33). The owner lifted the "no evasion" rule for news reading only
(D45): a real browser that does not announce itself as automation is allowed. Still never: solving a CAPTCHA, logging
in, paywall tricks (removing a wall, a reader view of a locked article, cookie resets) or archive copies. A bot check
that does not clear by itself within `challenge_wait_s`, or a subscription wall, is recorded and the reader falls back
to another free source. Pop-ups (cookie, consent, newsletter or subscription prompts) are closed only by clicking their
own displayed accept or close button, to reach an article that is on the page.

A network module (allowlist in tests/finviz/test_architecture.py, D32): the only file that imports selenium or
undetected_chromedriver. Chrome starts lazily, once per run, with a fresh temporary profile (no login, no stored
cookies). Each site's robots.txt is read once per run when `respect_robots` is on. Pages are spaced by `min_gap_s`
and, per site, `same_site_delay_s`. Every page opened is appended to the web log (no page body).
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

from bs4 import BeautifulSoup
from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.common.by import By

from company.services.web_log import WebLog

from .settings import BrowserSettings

CHALLENGE_TITLES = ("just a moment", "attention required", "access denied", "are you a robot", "security check",
                    "verify you are human", "verifying you are human", "please wait")
CHALLENGE_HTML = ("cf-chl", "challenge-platform", "px-captcha", "captcha-delivery", "perimeterx-captcha")


class BrowserUnavailable(Exception):
    """Chrome or its driver could not be started (recorded for every headline that needed it; never retried in a run)."""


def _clock() -> float:
    return time.monotonic()


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


@dataclass
class Page:
    url: str
    final_url: str = ""
    html: str = ""
    title: str = ""
    status: str = "ok"                    # ok | bot_check | error | unavailable | robots
    note: str = ""
    seconds: float = 0.0
    actions: list[str] = field(default_factory=list)


def chrome_driver(settings: BrowserSettings) -> Any:
    """The real browser: undetected-chromedriver with the installed Chrome. Tests replace this function (offline)."""
    try:
        import undetected_chromedriver as uc
    except ImportError as e:
        raise BrowserUnavailable(f"undetected-chromedriver is not installed: {e}") from None
    opts = uc.ChromeOptions()
    for arg in ("--lang=en-US", "--window-size=1365,1000", "--disable-notifications", "--no-first-run",
                "--no-default-browser-check"):
        opts.add_argument(arg)
    try:
        driver = uc.Chrome(options=opts, headless=settings.headless, version_main=settings.chrome_major,
                           use_subprocess=True)
    except Exception as e:                                      # reported as unavailable, never swallowed
        raise BrowserUnavailable(f"Chrome could not be started: {type(e).__name__}: {str(e).splitlines()[0][:200]}")
    driver.set_page_load_timeout(settings.page_load_timeout_s)
    return driver


class BrowserSession:
    def __init__(self, settings: BrowserSettings, web_log: WebLog | None = None,
                 factory: Callable[[BrowserSettings], Any] | None = None, clock: Callable[[], float] | None = None,
                 sleep: Callable[[float], None] | None = None) -> None:
        self.s = settings
        self.log = web_log or WebLog(None)
        self._factory = factory
        self.clock = clock or (lambda: _clock())          # module functions, looked up at call time (tests replace them)
        self.sleep = sleep or (lambda s: _sleep(s))
        self._driver: Any = None
        self._last_any = -1e9
        self._last_site: dict[str, float] = {}
        self._robots: dict[str, Optional[RobotFileParser]] = {}
        self.unavailable = ""
        self.opens = 0

    # ------------------------------------------------------------------ public
    def allowed(self, url: str) -> tuple[bool, str]:
        """robots.txt verdict for `url` (the rules for every agent apply: the browser is Chrome)."""
        if not self.s.respect_robots:
            return True, ""
        p = urlparse(url)
        origin = f"{p.scheme}://{p.netloc}"
        if origin not in self._robots:
            self._robots[origin] = self._fetch_robots(origin)
        rp = self._robots[origin]
        if rp is None:
            return True, "robots.txt unavailable (treated as no rules)"
        ok = rp.can_fetch("*", url)
        return ok, "" if ok else "robots.txt disallows this path"

    def open(self, url: str, kind: str = "news") -> Page:
        site = urlparse(url).netloc.lower()
        page = Page(url=url)
        try:
            driver = self._ensure()
        except BrowserUnavailable as e:
            page.status, page.note = "unavailable", str(e)[:300]
            self.log.write(url, "unavailable", f"news.browser.{kind}", 0.0, page.note)
            return page
        self._space(site)
        t0 = self.clock()
        try:
            try:
                driver.get(url)
            except TimeoutException:
                page.note = "page load timeout: read what had loaded"
            if self.s.settle_s:
                self.sleep(self.s.settle_s)
            if self._challenged(driver):
                waited = 0.0
                while waited < self.s.challenge_wait_s and self._challenged(driver):
                    self.sleep(1.0)
                    waited += 1.0
                if self._challenged(driver):
                    page.status, page.note = "bot_check", f"bot check did not clear in {self.s.challenge_wait_s:g} s"
            if page.status == "ok":
                page.actions = self._dismiss(driver)
            page.html = driver.page_source or ""
            page.final_url = driver.current_url or url
            page.title = driver.title or ""
        except WebDriverException as e:
            page.status = "error"
            page.note = f"{type(e).__name__}: {str(e).splitlines()[0][:160] if str(e) else ''}"
        finally:
            self._last_any = self._last_site[site] = self.clock()
            page.seconds = self._last_any - t0
            self.opens += 1
            note = page.note or (page.final_url if page.final_url != url else "")
            if page.actions:
                note = f"{note} [{'; '.join(page.actions)}]".strip()
            self.log.write(url, page.status, f"news.browser.{kind}", page.seconds, note)
        return page

    def close(self) -> None:
        if self._driver is not None:
            try:
                self._driver.quit()
            except Exception as e:                              # recorded in the web log, never swallowed silently
                self.log.write("", "error", "news.browser.quit", 0.0, f"{type(e).__name__}: {e}")
            self._driver = None

    # ------------------------------------------------------------------ internals
    def _ensure(self) -> Any:
        if self._driver is None:
            if self.unavailable:
                raise BrowserUnavailable(self.unavailable)
            try:
                self._driver = self._factory(self.s) if self._factory else chrome_driver(self.s)
            except BrowserUnavailable as e:
                self.unavailable = str(e)
                raise
            except Exception as e:
                self.unavailable = f"{type(e).__name__}: {e}"
                raise BrowserUnavailable(self.unavailable) from None
        return self._driver

    def _space(self, site: str) -> None:
        now = self.clock()
        ready = max(self._last_any + self.s.min_gap_s, self._last_site.get(site, -1e9) + self.s.same_site_delay_s)
        if ready > now:
            self.sleep(ready - now)

    @staticmethod
    def _challenged(driver: Any) -> bool:
        title = (driver.title or "").lower()
        html = (driver.page_source or "")[:200_000].lower()
        return any(t in title for t in CHALLENGE_TITLES) or any(m in html for m in CHALLENGE_HTML)

    def _dismiss(self, driver: Any) -> list[str]:
        """Click displayed accept or close buttons of known pop-ups; -> what was clicked."""
        done: list[str] = []
        for selector in self.s.popup_selectors:
            try:
                elements = driver.find_elements(By.CSS_SELECTOR, selector)
            except WebDriverException:
                continue
            for el in elements[:2]:
                try:
                    if el.is_displayed():
                        el.click()
                        done.append(f"clicked {selector}")
                        if self.s.settle_s:
                            self.sleep(min(self.s.settle_s, 1.0))
                        break
                except WebDriverException:
                    continue
        return done

    def _fetch_robots(self, origin: str) -> Optional[RobotFileParser]:
        page = self.open(origin + "/robots.txt", kind="robots")
        if page.status != "ok":
            return None
        text = BeautifulSoup(page.html, "lxml").get_text("\n")
        if "user-agent" not in text.lower():
            return None
        rp = RobotFileParser()
        rp.parse(text.splitlines())
        return rp
