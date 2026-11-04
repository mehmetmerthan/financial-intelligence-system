"""Headless mode (owner decision 2026-10-16, after the site survey): before any page, the browser removes what gave a
headless Chrome away - "HeadlessChrome" in the User-Agent and in the client hints, an 800x600 screen inside a larger
window - and checks that it took; the setting `browser.mode` (headless | visible) decides how Chrome starts. Fakes
only: no Chrome starts in a test (a stand-in module replaces undetected-chromedriver)."""
from __future__ import annotations

import sys
import types

import pytest

from company.services.news import NewsSettings
from company.services.news.browser import BrowserUnavailable, mask_headless
from tests.support.finviz_site import ROOT
from tests.support.news import REAL_CHROME_DRIVER

# What the survey's headless Chrome reported (the full version is filler)
HEADLESS_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
               "HeadlessChrome/155.0.0.0 Safari/537.36")
BRANDS = [{"brand": "Google Chrome", "version": "155"}, {"brand": "Chromium", "version": "155"},
          {"brand": "Not(A:Brand", "version": "24"}]
FULL = [{"brand": "HeadlessChrome", "version": "155.0.7000.1"}, {"brand": "Chromium", "version": "155.0.7000.1"},
        {"brand": "Not(A:Brand", "version": "24.0.0.0"}]


class MaskDriver:
    """A headless Chrome as the mask sees it: the page's scripts on about:blank and the DevTools commands."""

    def __init__(self, takes: bool = True, hints: bool = True, hints_after: bool = True) -> None:
        self.takes, self.hints, self.hints_after = takes, hints, hints_after
        self.ua, self.brands, self.screen, self.window = HEADLESS_UA, list(BRANDS), (800, 600), (1920, 1080)
        self.visited: list[str] = []
        self.cdp: list[tuple[str, dict]] = []
        self.quit_called = False

    def get(self, url: str) -> None:
        self.visited.append(url)

    def set_page_load_timeout(self, seconds: float) -> None:
        pass

    def quit(self) -> None:
        self.quit_called = True

    def execute_cdp_cmd(self, cmd: str, params: dict) -> dict:
        self.cdp.append((cmd, params))
        if self.takes and cmd == "Network.setUserAgentOverride":
            self.ua, self.brands = params["userAgent"], params["userAgentMetadata"]["brands"]
        if self.takes and cmd == "Emulation.setDeviceMetricsOverride":
            self.screen = (params["screenWidth"], params["screenHeight"])
        return {}

    def execute_script(self, script: str, *args) -> object:
        if "getHighEntropyValues" in script:
            return None if not self.hints else {
                "brands": self.brands, "mobile": False, "platform": "Windows", "architecture": "x86", "bitness": "64",
                "formFactors": ["Desktop"], "fullVersionList": FULL, "model": "", "platformVersion": "19.0.0",
                "wow64": False, "navigatorPlatform": "Win32", "userAgent": self.ua}
        if script.startswith("return [outerWidth"):
            return list(self.window)
        if script.startswith("return [navigator.userAgent"):
            return [self.ua, *self.screen, *self.window, [b["brand"] for b in self.brands] if self.hints_after else None]
        raise AssertionError(f"unexpected script: {script[:60]}")


def test_the_mask_removes_headless_from_the_user_agent_and_its_client_hints_and_fixes_the_screen():
    d = MaskDriver()
    seen = mask_headless(d)
    local = d.visited[0]                                                      # a local page: nothing leaves the machine
    assert d.visited == [local, local] and local.startswith("file:///") and local.endswith("company-news-mask.html")
    [(ua_cmd, ua), (screen_cmd, screen)] = d.cdp
    assert ua_cmd == "Network.setUserAgentOverride" and screen_cmd == "Emulation.setDeviceMetricsOverride"
    assert ua["userAgent"] == HEADLESS_UA.replace("HeadlessChrome/", "Chrome/") and ua["platform"] == "Win32"
    meta = ua["userAgentMetadata"]                                            # the Sec-CH-UA headers and userAgentData
    assert [b["brand"] for b in meta["brands"]] == ["Google Chrome", "Chromium", "Not(A:Brand"]
    assert [b["brand"] for b in meta["fullVersionList"]] == ["Google Chrome", "Chromium", "Not(A:Brand"]
    assert meta["fullVersion"] == "155.0.7000.1" and meta["platform"] == "Windows" and meta["mobile"] is False
    assert meta["formFactors"] == ["Desktop"] and meta["bitness"] == "64"
    assert screen["width"] == screen["height"] == 0                           # the window keeps its own size
    assert (screen["screenWidth"], screen["screenHeight"]) == (1920, 1080)    # at least the window: 1920x1080
    assert seen == {"user_agent": HEADLESS_UA.replace("HeadlessChrome/", "Chrome/"),
                    "brands": ["Google Chrome", "Chromium", "Not(A:Brand"], "screen": [1920, 1080],
                    "window": [1920, 1080]}


def test_a_mask_that_cannot_be_built_or_does_not_take_stops_the_browser():
    with pytest.raises(BrowserUnavailable, match="userAgentData is not available"):
        mask_headless(MaskDriver(hints=False))
    with pytest.raises(BrowserUnavailable, match="did not take"):
        mask_headless(MaskDriver(takes=False))
    with pytest.raises(BrowserUnavailable, match="did not take"):                 # no client hints after the override
        mask_headless(MaskDriver(hints_after=False))


def fake_uc(make, started):
    module = types.ModuleType("undetected_chromedriver")

    class ChromeOptions:
        def __init__(self):
            self.arguments = []

        def add_argument(self, arg):
            self.arguments.append(arg)

    def Chrome(**kwargs):
        driver = make()
        started.append((kwargs, driver))
        return driver
    module.ChromeOptions, module.Chrome = ChromeOptions, Chrome
    return module


def test_the_mode_setting_starts_chrome_headless_and_masked_or_in_a_visible_window(monkeypatch):
    from company.services.news import browser
    settings = NewsSettings.load(ROOT / "config" / "news.yaml").browser
    assert settings.mode == "headless"                                        # the default until the owner chooses
    monkeypatch.setattr(browser, "installed_chrome", lambda exe=None: "155.0.8059.85")
    monkeypatch.setattr(browser, "matching_driver", lambda major, note: (ROOT / f"chromedriver-{major}.exe",
                                                                        "155.0.8059.85"))
    started = []
    monkeypatch.setitem(sys.modules, "undetected_chromedriver", fake_uc(MaskDriver, started))
    headless = REAL_CHROME_DRIVER(settings)
    assert started[-1][0]["headless"] is True and "Headless" not in headless.headless_mask["user_agent"]
    assert started[-1][0]["version_main"] == 155 and started[-1][0]["driver_executable_path"].endswith("-155.exe")
    assert settings.page_load_strategy == "eager" == started[-1][0]["options"].page_load_strategy   # owner 2026-10-26
    assert headless.versions == {"chrome": "155.0.8059.85", "driver": "155.0.8059.85"}
    visible = REAL_CHROME_DRIVER(settings.model_copy(update={"mode": "visible"}))
    assert started[-1][0]["headless"] is False and visible.cdp == [] and not hasattr(visible, "headless_mask")
    monkeypatch.setitem(sys.modules, "undetected_chromedriver", fake_uc(lambda: MaskDriver(takes=False), started))
    with pytest.raises(BrowserUnavailable, match="did not take"):
        REAL_CHROME_DRIVER(settings)
    assert started[-1][1].quit_called                                         # closed, never used unmasked


def test_the_mode_is_part_of_the_cohort_key():
    s = NewsSettings.load(ROOT / "config" / "news.yaml")
    visible = s.model_copy(update={"browser": s.browser.model_copy(update={"mode": "visible"})})
    assert s.cohort_part()["settings_sha256"] != visible.cohort_part()["settings_sha256"]
