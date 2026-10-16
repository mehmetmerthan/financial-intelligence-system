"""The real browser for news pages (decision D45): undetected-chromedriver driving the installed Chrome.

Code reads article pages; agents never browse (D16, D33). The owner lifted the "no evasion" rule for news reading only
(D45): a real browser that does not announce itself as automation is allowed. Still never: solving a CAPTCHA, logging
in, paywall tricks (removing a wall, a reader view of a locked article, cookie resets) or archive copies. A bot check
that does not clear by itself within `challenge_wait_s`, or a subscription wall, is recorded and the reader falls back
to another free source. Pop-ups (cookie, consent, newsletter or subscription prompts) are closed only by clicking their
own displayed accept or close button, to reach an article that is on the page.

A network module (allowlist in tests/finviz/test_architecture.py, D32): the only file that imports selenium or
undetected_chromedriver. Chrome starts lazily, once per run, with a fresh temporary profile (no login, no stored
cookies), in the mode `browser.mode` sets: `headless` or `visible` (a window on the desktop). robots.txt is not read
(owner decision 2026-10-16). Pages are spaced by `min_gap_s` and, per site, `same_site_delay_s`. Chrome's own error
page ("This site can't be reached" with an ERR_... code, e.g. a connection the site reset) is a connection error, never
a loaded page. Every page opened is appended to the web log (no page body).

Headless mode (owner decision 2026-10-16, after the site survey): before any page is opened, the browser removes what
gave it away to the sites' bot protection - "HeadlessChrome" in its User-Agent and in its client hints (Sec-CH-UA
headers, navigator.userAgentData) and an 800x600 screen inside a larger window - and checks that this took; if it did
not, the browser is not used (reported as unavailable). A page is a bot check only when it is a challenge page (a
challenge title), answers 401 / 403 / 429, or is a short page carrying a protection vendor's script or tag; never on
such a script or tag alone, since ordinary pages carry them too.
"""
from __future__ import annotations

import re
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urlparse

from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.common.by import By

from company.services.web_log import WebLog

from .extract import BOT_HTML, SHORT_PAGE_CHARS, visible_text
from .settings import BrowserSettings

# Challenge and block pages: their titles (Cloudflare, Akamai, HUMAN/PerimeterX, Imperva and others)
CHALLENGE_TITLE = re.compile(r"^(just a moment|attention required|access denied|access to this page has been denied|"
                             r"security check|verify(ing)? (that )?you are (a )?human|please wait|pardon our "
                             r"interruption|one more step|request unsuccessful)|\bare you a robot\b")
BLOCK_STATUS = (401, 403, 429)
NAV_STATUS_JS = ("const n = performance.getEntriesByType('navigation')[0]; "
                 "return n && n.responseStatus ? n.responseStatus : null;")
UA_DATA_JS = """
const d = navigator.userAgentData;
if (!d) { return null; }
return d.getHighEntropyValues(['architecture', 'bitness', 'formFactors', 'fullVersionList', 'model', 'platformVersion',
                               'wow64'])
  .then(v => ({brands: d.brands, mobile: d.mobile, platform: d.platform, architecture: v.architecture,
               bitness: v.bitness, formFactors: v.formFactors, fullVersionList: v.fullVersionList, model: v.model,
               platformVersion: v.platformVersion, wow64: v.wow64, navigatorPlatform: navigator.platform,
               userAgent: navigator.userAgent}));
"""
WINDOW_JS = "return [outerWidth, outerHeight];"
LOCAL_PAGE = "<!doctype html><html><head><title>local</title></head><body></body></html>"
CHECK_JS = ("return [navigator.userAgent, screen.width, screen.height, outerWidth, outerHeight, "
            "navigator.userAgentData ? navigator.userAgentData.brands.map(b => b.brand) : null];")
# Chrome's own error page: <body class="neterror"> and <div id="main-frame-error">, its code in the page data
NET_ERROR_PAGE = re.compile(r'<body[^>]*class="[^"]*\bneterror\b|id="main-frame-error"')
NET_ERROR = re.compile(r"\b(?:net::)?(ERR_[A-Z0-9_]{3,})\b")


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
    status: str = "ok"                    # ok | bot_check | connection_error | error | unavailable
    note: str = ""
    http_status: Optional[int] = None     # the main document's status, as the page reports it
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
    headless = settings.mode == "headless"
    try:
        driver = uc.Chrome(options=opts, headless=headless, version_main=settings.chrome_major, use_subprocess=True)
    except Exception as e:                                      # reported as unavailable, never swallowed
        raise BrowserUnavailable(f"Chrome could not be started: {type(e).__name__}: {str(e).splitlines()[0][:200]}")
    driver.set_page_load_timeout(settings.page_load_timeout_s)
    if headless:
        try:
            driver.headless_mask = mask_headless(driver)
        except Exception as e:                                  # never used unmasked: reported, never swallowed
            note = str(e) if isinstance(e, BrowserUnavailable) else \
                f"headless mask failed: {type(e).__name__}: {str(e).splitlines()[0][:200] if str(e) else ''}"
            try:
                driver.quit()
            except Exception as q:
                note += f"; quitting Chrome failed too: {type(q).__name__}"
            raise BrowserUnavailable(note) from None
    return driver


def _local_page() -> str:
    """A local page to read and check the client hints on: a file page is a secure context, unlike about:blank (where
    navigator.userAgentData does not exist; found by the re-check's pre-flight of 2026-10-16), and nothing leaves the
    machine. -> its file:// address."""
    path = Path(tempfile.gettempdir()) / "company-news-mask.html"
    path.write_text(LOCAL_PAGE, encoding="utf-8")
    return path.as_uri()


def _no_headless(brands: Any) -> list[dict[str, str]]:
    return [{"brand": "Google Chrome" if "headless" in str(b.get("brand", "")).lower() else str(b.get("brand", "")),
             "version": str(b.get("version", ""))} for b in brands or []]


def mask_headless(driver: Any) -> dict[str, Any]:
    """Headless mode: set the User-Agent and its client hints without "Headless" and a screen at least as large as the
    window, before any page is opened (only a local file page, nothing leaves the machine); -> what pages now see.
    Raises BrowserUnavailable when the hints cannot be read, or the result shows no hints or still a headless browser."""
    local = _local_page()
    driver.get(local)
    data = driver.execute_script(UA_DATA_JS)
    if not data or not data.get("userAgent"):
        raise BrowserUnavailable("headless mask: navigator.userAgentData is not available, the client hints cannot be set")
    full = _no_headless(data.get("fullVersionList"))
    meta: dict[str, Any] = {
        "brands": _no_headless(data.get("brands")), "fullVersionList": full,
        "fullVersion": next((b["version"] for b in full if b["brand"] == "Google Chrome"), ""),
        "platform": data.get("platform") or "", "platformVersion": data.get("platformVersion") or "",
        "architecture": data.get("architecture") or "", "model": data.get("model") or "",
        "mobile": bool(data.get("mobile")), "bitness": data.get("bitness") or "", "wow64": bool(data.get("wow64"))}
    if data.get("formFactors"):
        meta["formFactors"] = list(data["formFactors"])
    override: dict[str, Any] = {"userAgent": str(data["userAgent"]).replace("HeadlessChrome/", "Chrome/"),
                                "userAgentMetadata": meta}
    if data.get("navigatorPlatform"):                           # kept as it is (an empty value would blank it)
        override["platform"] = data["navigatorPlatform"]
    driver.execute_cdp_cmd("Network.setUserAgentOverride", override)
    width, height = (int(x) for x in driver.execute_script(WINDOW_JS))
    driver.execute_cdp_cmd("Emulation.setDeviceMetricsOverride", {
        "width": 0, "height": 0, "deviceScaleFactor": 0, "mobile": False,    # 0: the window's own size and scale
        "screenWidth": max(1920, width), "screenHeight": max(1080, height)})
    driver.get(local)                                           # the overrides apply to the documents loaded after them
    seen, screen_w, screen_h, outer_w, outer_h, brands = driver.execute_script(CHECK_JS)
    if not brands or "headless" in str(seen).lower() or any("headless" in str(b).lower() for b in brands) \
            or screen_w < outer_w or screen_h < outer_h:
        raise BrowserUnavailable(f"headless mask did not take: {seen!r}, brands {brands}, screen {screen_w}x{screen_h}, "
                                 f"window {outer_w}x{outer_h}")
    return {"user_agent": seen, "brands": brands, "screen": [screen_w, screen_h], "window": [outer_w, outer_h]}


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
        self.unavailable = ""
        self.opens = 0

    # ------------------------------------------------------------------ public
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
            code = _net_error(driver)
            if code:
                page.status, page.note = "connection_error", f"Chrome could not load the page: {code}"
            else:
                reason = self._challenged(driver)
                waited = 0.0
                while reason and waited < self.s.challenge_wait_s:     # a challenge may clear by itself; never solved
                    self.sleep(1.0)
                    waited += 1.0
                    reason = self._challenged(driver)
                if reason:
                    page.status = "bot_check"
                    page.note = f"bot check did not clear in {self.s.challenge_wait_s:g} s ({reason})"
                page.http_status = _status(driver)
            if page.status == "ok":
                page.actions = self._dismiss(driver)
            page.html = driver.page_source or ""
            page.final_url = driver.current_url or url
            page.title = driver.title or ""
        except WebDriverException as e:
            code = NET_ERROR.search(str(e) or "")
            if code:                                            # a navigation error raised instead of shown
                page.status, page.note = "connection_error", f"Chrome could not load the page: {code.group(1)}"
            else:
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
            mask = getattr(self._driver, "headless_mask", None)
            self.log.write("about:blank", "started", "news.browser.start", 0.0, f"mode {self.s.mode}" + (
                f"; seen as {str(mask.get('user_agent'))[-45:]}, screen {mask.get('screen')}"
                if isinstance(mask, dict) else ""))
        return self._driver

    def _space(self, site: str) -> None:
        now = self.clock()
        ready = max(self._last_any + self.s.min_gap_s, self._last_site.get(site, -1e9) + self.s.same_site_delay_s)
        if ready > now:
            self.sleep(ready - now)

    @staticmethod
    def _challenged(driver: Any) -> str:
        """Why the page is a challenge or block page: a challenge title, a 401 / 403 / 429 status, or a short page with
        a protection vendor's script or tag; "" for a page of the site (vendors' scripts on ordinary pages do not count)."""
        title = " ".join((driver.title or "").split())
        if CHALLENGE_TITLE.search(title.lower()):
            return f"challenge page: {title[:60]}"
        status = _status(driver)
        if status in BLOCK_STATUS:
            return f"HTTP {status}"
        html = driver.page_source or ""
        low = html[:400_000].lower()                            # vendors' tags sit near the top
        marker = next((m for m in BOT_HTML if m in low), "")
        if marker and len(visible_text(html)) < SHORT_PAGE_CHARS:   # the whole page: big pages start with scripts
            return f"short page with {marker!r}"
        return ""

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


def _status(driver: Any) -> Optional[int]:
    """The main document's HTTP status (Navigation Timing); None when the page does not say."""
    try:
        value = driver.execute_script(NAV_STATUS_JS)
    except WebDriverException:
        return None
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _net_error(driver: Any) -> str:
    """Chrome's own error page ("This site can't be reached"): -> its code (ERR_...); "" for a page of the site."""
    html = (driver.page_source or "")[:400_000]
    if not ((driver.current_url or "").startswith("chrome-error://") or NET_ERROR_PAGE.search(html)):
        return ""
    m = NET_ERROR.search(html)
    return m.group(1) if m else "ERR_UNKNOWN"
