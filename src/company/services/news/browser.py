"""The real browser for news pages (decision D45): undetected-chromedriver driving the installed Chrome.

Code reads article pages; agents never browse (D16, D33). The owner lifted the "no evasion" rule for news reading only
(D45): a real browser that does not announce itself as automation is allowed. Still never: solving a CAPTCHA, logging
in, paywall tricks (removing a wall, a reader view of a locked article, cookie resets) or archive copies. A bot check
that does not clear by itself within `challenge_wait_s`, or a subscription wall, is recorded and the reader falls back
to another free source. Pop-ups (cookie, consent, newsletter or subscription prompts) are closed only by clicking their
own displayed accept or close button, to reach an article that is on the page.

A network module (allowlist in tests/finviz/test_architecture.py, D32): the only file that imports selenium or
undetected_chromedriver. Chrome starts lazily, once per run (up to START_ATTEMPTS tries, each failure logged in full),
with a fresh temporary profile (no login, no stored cookies), in the mode `browser.mode` sets: `headless` or `visible`
(a window on the desktop), and a ChromeDriver of the installed Chrome's major version (matching_driver). robots.txt is not read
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

import logging
import os
import re
from contextlib import contextmanager
import shutil
import subprocess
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
START_ATTEMPTS = 3                          # Chrome starts tried per run before the browser counts as unavailable
START_WAITS = (2.0, 5.0)                    # seconds before the second and the third try
MAX_RESTARTS = 2                            # a broken browser connection restarts Chrome at most this often per run
DRIVER_LOG_CAP = 5_000_000                  # bytes of ChromeDriver's log kept per run (the newest part)
DRIVER_LOG_ARGS = ("--log-level=INFO", "--append-log", "--readable-timestamp")
# a session that no longer answers (besides a broken connection): Chrome is restarted for the next page
DEAD_SESSION = ("invalid session id", "chrome not reachable", "disconnected", "session deleted", "no such window",
                "target window already closed")
VERSION = re.compile(r"^\d+\.\d+\.\d+\.\d+$")
DRIVER_VERSION = re.compile(r"ChromeDriver (\d+\.\d+\.\d+\.\d+)")
PORT = re.compile(r"127\.0\.0\.1:(\d+)")
# ChromeDrivers kept per Chrome major version (patched by undetected-chromedriver), so a start needs no network
DRIVER_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "company-news" / "chromedriver"
logger = logging.getLogger("company.news")


class BrowserUnavailable(Exception):
    """Chrome or its driver could not be started (recorded for every headline that needed it; after START_ATTEMPTS
    failed starts the browser stays unavailable for the rest of the run)."""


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
    broken: bool = False                  # the browser connection broke on this page (Chrome is restarted)
    retried: bool = False                 # the page was opened again after such a restart


def _file_version(exe: str) -> str:
    """The version resource of a Windows executable ("155.0.8059.85"); "" elsewhere or when it has none."""
    if os.name != "nt" or not Path(exe).is_file():
        return ""
    import ctypes
    from ctypes import wintypes

    class FixedFileInfo(ctypes.Structure):                     # VS_FIXEDFILEINFO
        _fields_ = [(name, wintypes.DWORD) for name in (
            "signature", "struc_version", "file_version_ms", "file_version_ls", "product_version_ms",
            "product_version_ls", "file_flags_mask", "file_flags", "file_os", "file_type", "file_subtype",
            "file_date_ms", "file_date_ls")]
    api = ctypes.WinDLL("version")
    api.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    api.GetFileVersionInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
    api.VerQueryValueW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p),
                                   ctypes.POINTER(wintypes.UINT)]
    size = api.GetFileVersionInfoSizeW(exe, None)
    if not size:
        return ""
    buf = ctypes.create_string_buffer(size)
    ptr, length = ctypes.c_void_p(), wintypes.UINT()
    if not api.GetFileVersionInfoW(exe, 0, size, buf) or not api.VerQueryValueW(buf, "\\", ctypes.byref(ptr),
                                                                                  ctypes.byref(length)):
        return ""
    info = ctypes.cast(ptr, ctypes.POINTER(FixedFileInfo)).contents
    ms, ls = info.file_version_ms, info.file_version_ls
    return f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}.{ls & 0xFFFF}"


def installed_chrome(exe: str | None = None) -> str:
    """The installed Chrome's version ("155.0.8059.85"), "" when unknown: the version of chrome.exe itself (the binary
    that starts, also right after an update), else Chrome's registry entry (BLBeacon), else the newest version folder
    next to chrome.exe."""
    given = exe is not None
    if exe is None:
        try:
            import undetected_chromedriver as uc
            exe = uc.find_chrome_executable()
        except ImportError:
            exe = None
    version = _file_version(exe) if exe else ""
    if VERSION.match(version):
        return version
    try:
        import winreg
    except ImportError:                                         # not Windows
        winreg = None
    if winreg is not None and not given:
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, r"Software\Google\Chrome\BLBeacon") as key:
                    value = str(winreg.QueryValueEx(key, "version")[0])
            except OSError:
                continue
            if VERSION.match(value):
                return value
    folder = Path(exe).parent if exe else None
    names = [p.name for p in folder.iterdir() if p.is_dir() and VERSION.match(p.name)] if folder and folder.is_dir() \
        else []
    return max(names, key=lambda v: tuple(int(x) for x in v.split(".")), default="")


def driver_version(path: Path) -> str:
    """A ChromeDriver binary's version (it prints "ChromeDriver 155.0.8059.85 (...)"), "" when it cannot tell."""
    try:
        out = subprocess.run([str(path), "--version"], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return ""
    m = DRIVER_VERSION.search(out.stdout or "")
    return m.group(1) if m else ""


def matching_driver(major: int, note: Callable[[str], None]) -> tuple[Path, str]:
    """A patched ChromeDriver of Chrome's major version, kept in DRIVER_DIR, so a start needs no network; -> (path,
    version). Left to itself, undetected-chromedriver deletes its driver and fetches the newest stable one at every
    start (version_main unset): on 2026-10-23 that was 156 while Chrome was 155, and the start failed with "session not
    created: cannot connect to chrome". A missing or other driver is fetched once, for this major (Chrome for
    Testing), and the fetch is noted."""
    path = DRIVER_DIR / f"chromedriver-{major}{'.exe' if os.name == 'nt' else ''}"
    have = driver_version(path) if path.exists() else ""
    if have.split(".")[0] == str(major):
        return path, have
    try:
        fetched = _fetch_driver(major)
        DRIVER_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(fetched, path)
    except Exception as e:
        raise BrowserUnavailable(f"no ChromeDriver for Chrome {major}: {_message(e)}") from None
    got = driver_version(path)
    note(f"ChromeDriver {got or '(version unknown)'} fetched for Chrome {major}" + (f", replacing {have}" if have else ""))
    if got.split(".")[0] != str(major):
        raise BrowserUnavailable(f"the fetched ChromeDriver {got or '(version unknown)'} does not match Chrome {major}")
    return path, got


@contextmanager
def _driver_log_args(path: Path | None):
    """ChromeDriver's own log: undetected-chromedriver 3.5.5 builds the driver's service without arguments (its
    service_args are commented out), so the service class it looks up is wrapped for the one call that starts it."""
    if path is None:
        yield
        return
    import selenium.webdriver.chromium.service as service
    path.parent.mkdir(parents=True, exist_ok=True)
    original = service.ChromiumService

    def with_log(executable_path: Any = None, *args: Any, **kwargs: Any) -> Any:
        kwargs["service_args"] = [*(kwargs.get("service_args") or []), f"--log-path={path}", *DRIVER_LOG_ARGS]
        return original(executable_path, *args, **kwargs)
    service.ChromiumService = with_log
    try:
        yield
    finally:
        service.ChromiumService = original


def cap_log(path: Path | None, cap: int = DRIVER_LOG_CAP) -> None:
    """Keep the newest `cap` bytes of a log (a crash is at its end)."""
    if path is None or not path.exists() or path.stat().st_size <= cap:
        return
    with path.open("rb") as fh:
        fh.seek(-cap, os.SEEK_END)
        tail = fh.read()
    path.write_bytes(b"[older lines cut: the log keeps its newest %d bytes]\n" % cap + tail)


def _fetch_driver(major: int) -> str:
    """undetected-chromedriver fetches (Chrome for Testing) and patches the driver of this major; -> its path."""
    import undetected_chromedriver as uc
    patcher = uc.Patcher(version_main=major)
    patcher.auto()
    return patcher.executable_path


def _message(e: BaseException) -> str:
    """An exception in one line: its type and message, without the driver's stack trace."""
    text = str(e).split("Stacktrace:")[0]
    return f"{type(e).__name__}: " + " | ".join(line.strip() for line in text.splitlines() if line.strip())[:600]


def start_failure(e: BaseException, chrome: str, driver: str) -> str:
    """Why a start failed, in full: the exception, Chrome's and the driver's versions, the DevTools port."""
    port = PORT.search(str(e))
    return (f"Chrome could not be started: {_message(e)}; Chrome {chrome or '(unknown)'}, ChromeDriver "
            f"{driver or '(unknown)'}, port {port.group(1) if port else '(none in the message)'}")


def prepare_driver(settings: BrowserSettings, note: Callable[[str], None]) -> str:
    """Before the news reading (the run's preflight): the installed Chrome's version and a ChromeDriver of its major,
    fetched when missing (a Chrome that updated itself, say to 156, gets its driver here); -> a line for the run notes.
    Raises BrowserUnavailable with the reason."""
    chrome = installed_chrome()
    major = settings.chrome_major or (int(chrome.split(".")[0]) if chrome else None)
    if not major:
        raise BrowserUnavailable("Chrome's version could not be read (chrome.exe, registry BLBeacon, version folder); "
                                 "set browser.chrome_major")
    _path, version = matching_driver(major, note)
    return f"Chrome {chrome or major}, ChromeDriver {version}"


def chrome_driver(settings: BrowserSettings, note: Callable[[str], None] = lambda text: None,
                  driver_log: Path | None = None) -> Any:
    """The real browser: undetected-chromedriver with the installed Chrome and a ChromeDriver of its major version;
    `driver_log`: ChromeDriver's own log (appended across restarts). Tests replace this function (offline)."""
    try:
        import undetected_chromedriver as uc
    except ImportError as e:
        raise BrowserUnavailable(f"undetected-chromedriver is not installed: {e}") from None
    chrome = installed_chrome()
    major = settings.chrome_major or (int(chrome.split(".")[0]) if chrome else None)
    if not major:
        raise BrowserUnavailable("Chrome's version could not be read (registry BLBeacon, version folder); set "
                                 "browser.chrome_major")
    driver_path, version = matching_driver(major, note)
    opts = uc.ChromeOptions()
    for arg in ("--lang=en-US", "--window-size=1365,1000", "--disable-notifications", "--no-first-run",
                "--no-default-browser-check"):
        opts.add_argument(arg)
    opts.page_load_strategy = settings.page_load_strategy     # eager: the parsed document, then settle_s
    headless = settings.mode == "headless"
    try:
        with _driver_log_args(driver_log):
            driver = uc.Chrome(options=opts, headless=headless, version_main=major,
                               driver_executable_path=str(driver_path), use_subprocess=True)
    except Exception as e:                                      # reported as unavailable, never swallowed
        raise BrowserUnavailable(start_failure(e, chrome, version)) from None
    driver.versions = {"chrome": chrome, "driver": version}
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
                 sleep: Callable[[float], None] | None = None, driver_log_dir: Path | None = None) -> None:
        self.s = settings
        self.driver_log_dir = Path(driver_log_dir) if driver_log_dir else None
        self.driver_log: Path | None = None                 # this run's ChromeDriver log (begin_run)
        self.log = web_log or WebLog(None)
        self._factory = factory
        self.clock = clock or (lambda: _clock())          # module functions, looked up at call time (tests replace them)
        self.sleep = sleep or (lambda s: _sleep(s))
        self._driver: Any = None
        self._last_any = -1e9
        self._last_site: dict[str, float] = {}
        self.unavailable = ""
        self.opens = 0
        self.starts = 0                                    # the try that started Chrome (0: not started)
        self.restarts = 0                                  # Chrome restarted after a broken connection
        self.started = 0                                   # Chrome starts: the first one and every one after a restart

    # ------------------------------------------------------------------ public
    def begin_run(self, run_id: str) -> None:
        """The run whose ChromeDriver log the next Chrome start writes (logs/chromedriver/<run id>.log)."""
        if self.driver_log_dir is not None:
            self.driver_log = self.driver_log_dir / f"{run_id}.log"

    def prepare(self) -> str:
        """Before the news reading (the run's preflight): Chrome's version and a driver of its major, fetched when
        missing; Chrome itself starts later, at the first page. A failure makes the browser unavailable for the run
        with its reason, before any page is read. -> a line for the run notes."""
        if self._factory is not None:                       # a test's browser
            return "test browser"
        try:
            return prepare_driver(self.s, self._noted)
        except BrowserUnavailable as e:
            self.unavailable = f"before the news reading: {e}"
        except Exception as e:                              # never swallowed: the reason goes to the run notes
            self.unavailable = f"before the news reading: {_message(e)}"
        logger.warning("Chrome cannot be used this run: %s", self.unavailable)
        self.log.write("about:blank", "unavailable", "news.browser.prepare", 0.0, self.unavailable)
        return self.unavailable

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
                if any(s in str(e).lower() for s in DEAD_SESSION):
                    page.broken = True
                    self._drop_driver(page.note)
        except Exception as e:                                  # the driver's connection broke (rehearsal 2026-10-26:
            page.status = "error"                               # ProtocolError, connection reset): a new Chrome next
            page.note = f"the browser connection broke: {_message(e)}"[:300]
            page.broken = True
            self._drop_driver(page.note)
        finally:
            self._last_any = self._last_site[site] = self.clock()
            page.seconds = self._last_any - t0
            self.opens += 1
            note = page.note or (page.final_url if page.final_url != url else "")
            if page.actions:
                note = f"{note} [{'; '.join(page.actions)}]".strip()
            self.log.write(url, page.status, f"news.browser.{kind}", page.seconds, note)
        return page

    def _drop_driver(self, why: str) -> None:
        """A driver that no longer answers: quit it (best effort, logged) and start a new Chrome at the next page; after
        MAX_RESTARTS the browser is unavailable for the rest of the run."""
        logger.warning("the browser connection broke (%s); %s", why,
                       "Chrome restarts at the next page" if self.restarts < MAX_RESTARTS else "no more restarts")
        try:
            if self._driver is not None:
                self._driver.quit()
        except Exception as q:                                  # recorded, never swallowed silently
            self.log.write("", "error", "news.browser.quit", 0.0, f"{type(q).__name__}: {q}")
        self._driver = None
        self.restarts += 1
        cap_log(self.driver_log)
        if self.restarts > MAX_RESTARTS:
            self.unavailable = f"the browser connection broke {self.restarts} times this run; the last: {why}"

    def close(self) -> None:
        if self._driver is not None:
            try:
                self._driver.quit()
            except Exception as e:                              # recorded in the web log, never swallowed silently
                self.log.write("", "error", "news.browser.quit", 0.0, f"{type(e).__name__}: {e}")
            self._driver = None
        cap_log(self.driver_log)

    # ------------------------------------------------------------------ internals
    def _ensure(self) -> Any:
        if self._driver is None:
            if self.unavailable:
                raise BrowserUnavailable(self.unavailable)
            failures: list[str] = []
            t0 = self.clock()
            for attempt in range(1, START_ATTEMPTS + 1):
                try:
                    self._driver = (self._factory(self.s) if self._factory
                                    else chrome_driver(self.s, self._noted, self.driver_log))
                    break
                except Exception as e:                          # every failed start is logged in full, then retried
                    detail = str(e) if isinstance(e, BrowserUnavailable) else _message(e)
                    failures.append(detail)
                    logger.warning("Chrome start %d of %d failed: %s", attempt, START_ATTEMPTS, detail)
                    self.log.write("about:blank", "start_failed", "news.browser.start", 0.0,
                                   f"attempt {attempt}/{START_ATTEMPTS}: {detail}")
                    if attempt < START_ATTEMPTS:
                        self.sleep(START_WAITS[attempt - 1])
            if self._driver is None:
                self.unavailable = f"{START_ATTEMPTS} starts failed; the last: {failures[-1]}"
                raise BrowserUnavailable(self.unavailable)
            self.starts = len(failures) + 1
            self.started += 1
            mask = getattr(self._driver, "headless_mask", None)
            versions = getattr(self._driver, "versions", None)
            note = (f"mode {self.s.mode}; start {self.starts} of {START_ATTEMPTS}; {self.clock() - t0:.1f} s" +
                    (f"; Chrome {versions.get('chrome')}, ChromeDriver {versions.get('driver')}"
                     if isinstance(versions, dict) else "") +
                    (f"; seen as {str(mask.get('user_agent'))[-45:]}, screen {mask.get('screen')}"
                     if isinstance(mask, dict) else ""))
            logger.info("Chrome started: %s", note)
            self.log.write("about:blank", "started", "news.browser.start", self.clock() - t0, note)
        return self._driver

    def _noted(self, text: str) -> None:
        logger.info("%s", text)
        self.log.write("", "fetched", "news.browser.driver", 0.0, text)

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
