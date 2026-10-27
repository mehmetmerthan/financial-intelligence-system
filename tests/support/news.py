"""An offline web for the news reader (D45, D46): a fake Chrome driver, pop-up buttons, synthetic article pages.

The synthetic pages are built from the fixture quote pages' own news tables: every headline link gets an article page
whose title is the headline and whose body is a short press-release-like text (with the boilerplate the reader must
remove), so a company run in a test reads real headlines' "texts" without any network. Finviz-hosted links get the
Finviz article layout (served by the fixture Finviz site, tests/support/finviz_site.py)."""
from __future__ import annotations

import datetime as dt
import hashlib
import html as htmllib
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Callable, Optional

from bs4 import BeautifulSoup

from company.services.news import NewsReader, NewsSettings
from company.services.news.browser import BrowserSession
from company.services.news.browser import chrome_driver as REAL_CHROME_DRIVER    # before conftest replaces it
from company.services.news.browser import prepare_driver as REAL_PREPARE_DRIVER  # likewise
from company.services.news.edgar import Edgar

from .finviz_site import FIX, QUOTE_FIXTURES, ROOT


@dataclass
class FakePage:
    html: str
    title: str = ""
    final_url: str = ""
    popups: dict[str, str] = field(default_factory=dict)    # selector -> page source after clicking it
    status: int = 200                                        # the HTTP status the page's navigation reports


class FakeElement:
    def __init__(self, on_click: Callable[[], None], displayed: bool = True) -> None:
        self._on_click, self.displayed, self.clicks = on_click, displayed, 0

    def is_displayed(self) -> bool:
        return self.displayed

    def click(self) -> None:
        self.clicks += 1
        self._on_click()


class FakeDriver:
    """The subset of a Selenium driver the browser session uses; pages come from `web(url)`."""

    def __init__(self, web: Callable[[str], Any]) -> None:
        self.web = web
        self.page_source, self.current_url, self.title = "", "", ""
        self.status: Optional[int] = None
        self.visited: list[str] = []
        self.quit_called = False
        self._popups: dict[str, str] = {}

    def get(self, url: str) -> None:
        self.visited.append(url)
        page = self.web(url)
        if isinstance(page, Exception):
            raise page
        self.page_source, self.title, self.status = page.html, page.title, page.status
        self.current_url = page.final_url or url
        self._popups = dict(page.popups)

    def find_elements(self, by: str, selector: str) -> list[FakeElement]:
        if selector in self._popups:
            return [FakeElement(lambda s=selector: self._click(s))]
        return []

    def _click(self, selector: str) -> None:
        self.page_source = self._popups.pop(selector)

    def set_page_load_timeout(self, seconds: float) -> None:
        pass

    def execute_script(self, script: str, *args: Any) -> Any:
        if "responseStatus" in script:                      # the navigation's HTTP status (browser._status)
            return self.status
        return "complete"

    def quit(self) -> None:
        self.quit_called = True


def article_html(title: str, paragraphs: list[str], extra_body: str = "") -> str:
    """A plain article page with site chrome around it (navigation, a footer) like a real news site."""
    ps = "\n".join(f"<p>{htmllib.escape(p)}</p>" for p in paragraphs)
    return (f"<html><head><title>{htmllib.escape(title)} | News</title>"
            f'<meta property="article:published_time" content="2026-10-05T07:30:00-04:00"></head><body>'
            f"<nav><a href='/'>Home</a> <a href='/markets'>Markets</a> <a href='/login'>Sign in</a></nav>"
            f"<main><article><h1>{htmllib.escape(title)}</h1>{ps}</article></main>{extra_body}"
            f"<footer><p>Copyright 2026 Example Media. All rights reserved. Terms. Privacy.</p></footer></body></html>")


def chrome_error_html(host: str, code: str) -> str:
    """Chrome's own "This site can't be reached" page as the driver returns it (shape of a page saved in the live
    check of 2026-10-16: body class "neterror", div "main-frame-error", the code in the page data; title = the host)."""
    return (f'<html dir="ltr" lang="en"><head><title>{host}</title></head><body class="neterror" style="font-size: '
            f'75%"><div id="main-frame-error" class="interstitial-wrapper"><h1>This site can\u2019t be reached</h1>'
            f'<p>The webpage at https://{host}/ might be temporarily down or it may have moved permanently to a new web '
            f'address.</p><div class="error-code">{code}</div></div><script>var loadTimeData = {{"errorCode":"{code}"'
            f'}};</script></body></html>')


def release_paragraphs(title: str) -> list[str]:
    """A press-release-like body of its own for every title (facts that differ from release to release), then the
    boilerplate the reader removes (about the company, safe harbour, contacts, the wire's SOURCE line)."""
    seed = int(hashlib.sha256(title.encode("utf-8")).hexdigest()[:8], 16)
    words = [w.strip(",.:;").lower() for w in title.split() if w.strip(",.:;")]
    city = ("NEW YORK", "BOSTON", "MIAMI", "AUSTIN", "SAN DIEGO", "DENVER")[seed % 6]
    month = ("November", "December", "January", "February")[seed % 4]
    a, b, c = 3 + seed % 97, 11 + seed % 53, 2 + seed % 29
    w = words + ["program"] * 4                         # one- or two-word titles still fill every slot
    quarter = ("first", "second", "third", "fourth")[seed % 4]
    # As long as a real release (the reader's minimum for a full article read in the browser is 1,400 characters);
    # every sentence carries the title's words or the release's own figures, so two releases never share a text.
    return [f"{city}, Oct. 5, 2026 /PRNewswire/ -- {title}. Under the terms announced today, {' '.join(words[:4])} "
            f"covers {c} sites and an initial {a}.{seed % 10} million dollars of committed volume, recognised from "
            f"{month}.",
            f"Management said {' '.join(words[-4:])} should add about {b} percent to revenue over {c + 1} quarters, "
            f"with code {seed % 100000} assigned to the program and the first step due in {month}.",
            f"The {w[0]} {w[1]} plan runs in {c} phases: phase one opens {a} sites in {month}, phase two adds {b} more "
            f"in the {quarter} quarter, and {seed % 9 + 2} partners join the {w[-1]} effort at the start.",
            f"Finance chief Alex {city.title()} said the {w[2]} terms carry {b + 4} percent gross margin in year one, "
            f"{c + 7} percent by year three, and a {a % 10 + 1}.{seed % 7} million dollar reserve for the {w[1]} "
            f"rollout.",
            f"Customers in {c + 3} states asked for the {w[0]} service; {a + 5} of them signed letters of intent worth "
            f"{b + 2}.{seed % 5} million dollars, and {seed % 13 + 3} more are in talks for {month} start dates.",
            f"The board approved the {w[-2]} budget of {a + b}.{seed % 3} million dollars on a {seed % 5 + 4} to 1 "
            f"vote, with {c} directors present, and set a review of the {w[-1]} results for the {quarter} quarter.",
            f"Analysts at {c + 2} firms expect the {w[1]} {w[2]} line to reach {a + 9} sites by {month} 2027, with "
            f"{b - 3} percent of units shipped from the {city.title()} plant and {seed % 11 + 1} new hires there.",
            f"Over the {c + 4} months to {month}, {w[0]} orders rose {a % 40 + 5} percent while {w[-1]} costs fell "
            f"{b % 9 + 1}.{seed % 8} percent, leaving {c + a % 7} open positions and a {quarter}-quarter target of "
            f"{a + c}.{seed % 6} million dollars in new {w[1]} bookings.",
            "About Example Holdings",
            "Example Holdings, Inc. (NASDAQ: EXH) is a technology company headquartered in New York.",
            "Forward-Looking Statements",
            "This press release contains forward-looking statements that involve risks and uncertainties.",
            "Media Contact:", "Jane Doe", "press@example.com",
            "SOURCE Example Holdings, Inc."]


def edgar_exhibit(filename: str, title_lines: list[str], paragraphs: list[str]) -> str:
    """A press release as EDGAR serves a filed 8-K exhibit: the "Exhibit 99.1" label, the title (on one or more
    lines), the release, inside EDGAR's SGML filing wrapper (the shape of the exhibits saved on 2026-10-27)."""
    head = "".join(f"<p><b>{htmllib.escape(t)}</b></p>" for t in title_lines)
    body = "".join(f"<p>{htmllib.escape(p)}</p>" for p in paragraphs)
    return (f"<DOCUMENT>\n<TYPE>EX-99.1\n<SEQUENCE>2\n<FILENAME>{filename}\n<DESCRIPTION>EX-99.1\n<TEXT>\n"
            f"<html><head><title>EX-99.1</title></head><body><p>Exhibit 99.1</p>{head}{body}</body></html>\n"
            f"</TEXT>\n</DOCUMENT>\n")


def finviz_article_html(title: str, paragraphs: list[str]) -> str:
    """The layout of a Finviz-hosted article page (catalog section news.article)."""
    body = "".join(f"<p>{htmllib.escape(p)}</p>" for p in paragraphs)
    return ("<html><head><title>" + htmllib.escape(title) + "</title></head><body><div class='content'>"
            "<div class='news-content'><div class='w-full max-w-200'><div class='flex flex-col gap-6'><div>"
            f"<h1 class='title m-0'>{htmllib.escape(title)}</h1><div class='news-publish-info'>"
            "<div class='grow self-center'>By Staff | October 05, 2026, 07:30 AM</div></div></div>"
            f"<div class='text-justify'>{body}</div><div class='max-w-full'>ad</div>"
            "<div><h2>Latest News</h2><table><tr><td>13 min</td><td>Other story</td></tr></table></div>"
            "</div></div></div></div></body></html>")


@lru_cache(maxsize=1)
def fixture_headlines() -> dict[str, tuple[str, str]]:
    """Every news link in the fixture quote pages -> (headline, source), parsed from the pages themselves."""
    from company.services.finviz.parsers.quote import parse_news
    out: dict[str, tuple[str, str]] = {}
    for rel, _field in QUOTE_FIXTURES.values():
        soup = BeautifulSoup((FIX / rel).read_text(encoding="utf-8"), "lxml")
        for row in parse_news(soup):
            if row.get("news_link"):
                out.setdefault(row["news_link"], (row["news_headline"], row.get("news_source") or ""))
    return out


class SyntheticWeb:
    """url -> FakePage: an article page for every fixture headline link, a short "page not found" for anything else.
    `overrides` (url -> FakePage or Exception) replace pages for a test."""

    def __init__(self, overrides: Optional[dict[str, Any]] = None) -> None:
        self.overrides = dict(overrides or {})
        self.index = fixture_headlines()

    def __call__(self, url: str) -> Any:
        if url in self.overrides:
            return self.overrides[url]
        found = self.index.get(url)
        if found is None:
            return FakePage(article_html("Page not found", ["Sorry, this page does not exist."]), title="Not found")
        title, _source = found
        return FakePage(article_html(title, release_paragraphs(title)), title=title)


def offline_browser(web: Optional[SyntheticWeb] = None, settings: Optional[NewsSettings] = None) -> BrowserSession:
    s = settings or NewsSettings.load(ROOT / "config" / "news.yaml")
    t = {"now": 0.0}

    def sleep(seconds: float) -> None:
        t["now"] += seconds
    return BrowserSession(s.browser, factory=lambda _s: FakeDriver(web or SyntheticWeb()), clock=lambda: t["now"],
                          sleep=sleep)


def offline_reader(finviz: Any, now: Callable[[], dt.datetime], web: Optional[SyntheticWeb] = None,
                   settings: Optional[NewsSettings] = None, edgar: Any = None) -> NewsReader:
    s = settings or NewsSettings.load(ROOT / "config" / "news.yaml")
    return NewsReader(s, finviz, offline_browser(web, s), edgar if edgar is not None else
                      Edgar(s.sec, ROOT / "data" / "edgar-unused"), now=now)
