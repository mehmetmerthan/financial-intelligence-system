"""The news reader (decision D46): the full text of a candidate's recent news, for the analyst's one call.

Per candidate: plan (select.py) -> read the events in order until `news_texts` texts are found. Per event, its
headlines' links in the preferred order (a Finviz-hosted copy through the Finviz gateway, any other page with the
browser; no site is skipped in advance), then the fallbacks in `fallback_order`: the headline's copy on the ticker's
Yahoo Finance news page (opened at most once per candidate, the copy found by title; owner 2026-10-26), the issuing
wire's own page found by its site search (off until verified), the SEC exhibit (when the contact email is set in .env,
`sec.contact_email_env`; only when it is the headline's release, edgar.release_match). A text that repeats one
already read (same 8-word shingles) counts as the same event.
Limits: `news_texts` texts, each cut to `news_text_chars` characters after the boilerplate is removed,
`news_total_chars` in total (the lowest-priority texts are trimmed first, and dropped when that leaves too little), the
time (`stop_at` and `max_seconds_per_candidate`), the page opens per candidate and the Finviz article budget. Every
headline gets an outcome: read, same event, over the limit, no text found (with the reason), skipped (an AP earnings
snapshot, never opened) or older. Every try records its site and outcome; `coverage()["sites"]` counts the outcomes
per site, so the stored runs show which sites really show a subscription or login wall (owner decision 2026-10-16: a
link is tried once, a walled page is recorded and not used).

Per-run site stop (owner decision 2026-10-16): a site that shows a bot check or refuses the connection is not opened
again in the same run; its remaining links are recorded as `site_stopped` with the reason, and those headlines go
straight to their fallbacks (the event's other links, such as a Finviz-hosted or Yahoo copy, then the SEC exhibit). The
next run tries the site again. robots.txt is not read (owner decision 2026-10-16).

Finviz-hosted article pages are Finviz loads: they go through FinvizGateway.news_article (counted with the run's
loads), never past `finviz_left()` (the run cap minus a reserve for the quote pages still to load) or
`finviz_articles_per_run`, and not at all after the first block of the day (D46).
"""
from __future__ import annotations

import datetime as dt
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable, Optional
from urllib.parse import quote_plus, urljoin, urlparse

from bs4 import BeautifulSoup

from company.services.finviz.errors import (ArticleBlockedError, BlockedError, CapExceededError, FetchError,
                                            FinvizGatewayError, ParseError, ValidationError)

from .browser import BrowserSession
from .edgar import Edgar, add_business_days, release_match
from .extract import (Extracted, cap_text, extract_html, from_blocks, headline_overlap, shingle_overlap,
                      teaser_check)
from .select import AP_SNAPSHOT, Event, Headline, is_press_release, plan_reading, tokens
from .settings import NewsSettings

TEXT_STATUS = {"read": "read in full", "same_event": "same event as", "over_limit": "not read: over the limit",
               "no_text": "no text found", "skipped": "skipped"}
STOP_SITE_ON = {"bot_check": "showed a bot check", "connection_error": "refused the connection"}
CRASH = "the browser connection broke"      # in the note of a page lost to a crash (browser.py), retries included


@dataclass(frozen=True)
class InputLimits:
    texts: int = 6                    # news_texts
    text_chars: int = 12_000          # news_text_chars (about 3,000 tokens)
    total_chars: int = 48_000         # news_total_chars (about 12,000 tokens)

    @classmethod
    def from_agent(cls, limits: dict[str, int]) -> "InputLimits":
        return cls(texts=limits.get("news_texts", 6), text_chars=limits.get("news_text_chars", 12_000),
                   total_chars=limits.get("news_total_chars", 48_000))


@dataclass
class Article:
    ref: str
    position: int
    headline: str
    source: str
    date: str
    role: str
    url: str
    site: str
    kind: str                         # finviz | wire | free | other | sec
    method: str                       # gateway | browser | edgar
    title: str
    published: str
    text: str
    chars_extracted: int
    chars_trimmed: int
    removed: list[str]
    truncated: bool
    fetched_at: dt.datetime
    seconds: float

    def for_analyst(self) -> dict[str, Any]:
        return {"id": self.ref, "headline": self.headline, "date": self.date, "source": self.source, "site": self.site,
                "role": self.role, "text": self.text, "cut_at_limit": self.truncated, "removed": list(self.removed)}


@dataclass
class ItemOutcome:
    position: int
    headline: str
    source: str
    when: Optional[dt.datetime]
    link: str
    fresh: bool
    event: Optional[int] = None
    role: str = "older"
    status: str = "older"             # read | same_event | over_limit | no_text | skipped | older
    reason: str = ""
    article: str = ""
    attempts: list[dict[str, Any]] = field(default_factory=list)

    def label(self) -> str:
        """The line the analyst sees next to the headline (fresh headlines and the catalyst story only)."""
        if self.status == "read":
            return f"{TEXT_STATUS['read']}: {self.article}"
        if self.status == "same_event":
            return f"{TEXT_STATUS['same_event']} {self.article}" if self.article else TEXT_STATUS["same_event"]
        if self.status == "over_limit":
            return f"{TEXT_STATUS['over_limit']} ({self.reason})" if self.reason else TEXT_STATUS["over_limit"]
        if self.status == "no_text":
            return f"{TEXT_STATUS['no_text']} ({self.reason})" if self.reason else TEXT_STATUS["no_text"]
        if self.status == "skipped":
            return f"{TEXT_STATUS['skipped']}: {self.reason}"
        return ""


@dataclass
class NewsPack:
    items: list[ItemOutcome]
    articles: list[Article]
    catalyst_position: Optional[int] = None
    catalyst_note: str = ""
    events: int = 0
    seconds: float = 0.0
    page_opens: int = 0
    finviz_loads: int = 0
    edgar_requests: int = 0
    retries: int = 0                  # pages opened once more after a Chrome restart
    notes: list[str] = field(default_factory=list)

    def coverage(self) -> dict[str, Any]:
        fresh = [i for i in self.items if i.fresh or i.role == "catalyst"]
        sites: dict[str, Counter] = {}
        for i in self.items:
            for a in i.attempts:
                if a.get("site"):
                    sites.setdefault(a["site"], Counter())[a.get("outcome") or "none"] += 1
        return {"fresh": len([i for i in self.items if i.fresh]), "events": self.events, "read": len(self.articles),
                "sources": dict(Counter(a.kind for a in self.articles)),
                "same_event": sum(i.status == "same_event" for i in fresh),
                "skipped": sum(i.status == "skipped" for i in fresh),
                "over_limit": dict(Counter(i.reason for i in fresh if i.status == "over_limit")),
                "no_text": dict(Counter(i.reason for i in fresh if i.status == "no_text")),
                "seconds": round(self.seconds, 1), "page_opens": self.page_opens, "finviz_loads": self.finviz_loads,
                "edgar_requests": self.edgar_requests, "sites": {k: dict(v) for k, v in sorted(sites.items())},
                "retries": self.retries,
                "lost_to_crash": [f"#{i.position} {i.headline[:80]}" for i in fresh if i.status == "no_text"
                                  and any(CRASH in str(a.get("note") or "") for a in i.attempts)]}


@dataclass
class _Run:
    """Per run (one reader serves one run at a time): the Finviz article state."""
    run_id: str
    finviz_used: int = 0
    finviz_off: str = ""              # finviz_blocked | finviz_layout | finviz_cap: no more article pages this run
    parse_failures: int = 0
    stopped_sites: dict[str, str] = field(default_factory=dict)    # site -> why it is skipped for the rest of the run
    sec_refused: str = ""             # SEC's refusal, noted once (EDGAR is not asked again this run)


class NewsReader:
    def __init__(self, settings: NewsSettings, gateway: Any, browser: BrowserSession | None, edgar: Edgar | None,
                 now: Callable[[], dt.datetime], elapsed: Callable[[], float] = time.monotonic) -> None:
        self.s = settings
        self.gateway, self.browser, self.edgar = gateway, browser, edgar
        self.now, self.elapsed = now, elapsed
        self._run = _Run("")
        self._ticker = ""
        self._yahoo: Optional[dict[str, Any]] = None      # the candidate's Yahoo news page: status and its links
        self._limits: tuple[dt.datetime, float] = (dt.datetime.max.replace(tzinfo=dt.timezone.utc), float("inf"))

    # ------------------------------------------------------------------ public
    def link_kind(self, link: str) -> str:
        if not link:
            return "none"
        if self.gateway is not None and self.gateway.is_news_link(link):
            return "finviz"
        if not link.startswith(("http://", "https://")):
            return "none"
        host = (urlparse(link).hostname or "").lower().removeprefix("www.")
        src = self.s.sources

        def on(domains: list[str]) -> bool:
            return any(host == d or host.endswith("." + d) for d in domains)
        if on(src.wire_domains):
            return "wire"
        if on(src.free_copy_domains):
            return "free"
        return "other"

    def read(self, run_id: str, ticker: str, news: dict[str, Any], run_at: dt.datetime, stop_at: dt.datetime,
             limits: InputLimits, finviz_call: Callable[..., Any], finviz_left: Callable[[], int]) -> NewsPack:
        """`news`: get_news output with links (all headlines on the page); `finviz_left()`: page loads the article
        pages may still use (the run's cap minus the reserve for quote pages still to load)."""
        if self._run.run_id != run_id:
            self._run = _Run(run_id)
            if self.browser is not None:
                self.browser.begin_run(run_id)
        self._ticker = ticker
        self._yahoo = None                                # at most one Yahoo news page per candidate
        self._retries = 0
        stopped_before = set(self._run.stopped_sites)
        t0 = self.elapsed()
        self._limits = (stop_at, t0)                      # for a retry after a browser restart (_open)
        headlines = [Headline(position=i, when=_when(n.get("news_datetime")), title=n.get("news_headline") or "",
                              source=n.get("news_source") or "", link=n.get("news_link") or "")
                     for i, n in enumerate(news.get("news") or [])]
        why = news.get("why_moving") or {}
        plan = plan_reading(headlines, why.get("why_moving_headline") or "", _when(why.get("why_moving_datetime")),
                            run_at, self.s.selection, self.link_kind)
        fresh = {h.position for h in plan.fresh}
        items = {h.position: ItemOutcome(h.position, h.title, h.source, h.when, h.link, h.position in fresh)
                 for h in headlines}
        for e in plan.events:
            for m in e.members:
                items[m.position].event, items[m.position].role = e.number, e.role
                items[m.position].status = "pending"
        for h in plan.skipped:                            # no page, no fallback, no reading time (owner 2026-10-27)
            it = items[h.position]
            it.role = "catalyst" if h == plan.catalyst else "other"
            it.status, it.reason = "skipped", AP_SNAPSHOT
        pack = NewsPack(items=[], articles=[], catalyst_position=plan.catalyst.position if plan.catalyst else None,
                        catalyst_note=plan.catalyst_note, events=len(plan.events))
        opens = {"n": 0}
        stop = ""
        for e in plan.events:
            if len(pack.articles) >= limits.texts:
                self._mark(items, e, "over_limit", f"{limits.texts} texts reached")
                continue
            if not stop:
                if self.now() >= stop_at:
                    stop = "time limit (analyst cutoff near)"
                elif self.elapsed() - t0 >= self.s.limits.max_seconds_per_candidate:
                    stop = f"time limit ({self.s.limits.max_seconds_per_candidate:g} s per candidate)"
                elif opens["n"] >= self.s.limits.max_page_opens_per_candidate:
                    stop = f"{self.s.limits.max_page_opens_per_candidate} page opens per candidate"
            if stop:
                self._mark(items, e, "over_limit", stop)
                continue
            art, reason = self._read_event(ticker, e, items, run_at, stop_at, t0, limits, opens, finviz_call,
                                           finviz_left, pack)
            if art is None:
                self._mark(items, e, "no_text", reason)
                continue
            # the same text only when most of both match: a short notice whose text is mostly the company's About
            # section is not the same as another release that carries it too (DEA, rehearsal 20261027-8d59b2)
            same = next((a for a in pack.articles if shingle_overlap(a.text, art.text, base="longer")
                         >= self.s.selection.same_text_overlap), None)
            if same is not None:
                self._mark(items, e, "same_event", "same text as an earlier article", same.ref)
                continue
            art.ref = f"A{len(pack.articles) + 1}"
            pack.articles.append(art)
            for m in e.members:
                it = items[m.position]
                it.article = art.ref
                it.status = "read" if m.position == art.position else "same_event"
        self._total_limit(pack, items, limits)
        pack.items = [items[h.position] for h in headlines]
        for it in pack.items:
            if it.status == "pending":          # cannot happen: every planned headline gets an outcome above
                it.status, it.reason = "no_text", "not attempted"
        pack.seconds = self.elapsed() - t0
        pack.page_opens = opens["n"]
        pack.retries = self._retries
        if self._run.finviz_off:
            pack.notes.append(f"Finviz article pages off for this run: {self._run.finviz_off}")
        pack.notes += [f"site stopped for this run: {why}" for site, why in self._run.stopped_sites.items()
                       if site not in stopped_before]
        refused = getattr(self.edgar, "refused", "")
        if refused and not self._run.sec_refused:
            self._run.sec_refused = refused
            pack.notes.append(f"SEC EDGAR stopped for this run after a refusal ({refused})")
        return pack

    def browser_counts(self) -> dict[str, int]:
        """Chrome starts (the first one and every one after a restart) and restarts so far; the department takes the
        run's share."""
        b = self.browser
        return {"starts": b.started, "restarts": b.restarts} if b is not None else {}

    def close(self) -> None:
        if self.browser is not None:
            self.browser.close()

    # ------------------------------------------------------------------ one event
    def _read_event(self, ticker: str, e: Event, items: dict[int, ItemOutcome], run_at: dt.datetime,
                    stop_at: dt.datetime, t0: float, limits: InputLimits, opens: dict, finviz_call: Callable[..., Any],
                    finviz_left: Callable[[], int], pack: NewsPack) -> tuple[Optional[Article], str]:
        reason = "no link"
        seen: set[str] = set()
        for m in e.members:
            if not m.link or m.link in seen:
                continue
            seen.add(m.link)
            if self._out_of_time(stop_at, t0, opens):
                return None, reason
            art, attempt = self._try_link(m, e.role, limits, opens, finviz_call, finviz_left, pack)
            items[m.position].attempts.append(attempt)
            if art is not None:
                return art, ""
            reason = attempt["outcome"]
        rep = e.members[0]
        for fallback in self.s.sources.fallback_order:
            if self._out_of_time(stop_at, t0, opens):
                break
            if fallback == "yahoo_news" and self.s.sources.yahoo_news.enabled:
                if self._yahoo_copy_tried(seen):    # its own Yahoo copy failed: the news page would give that link
                    continue
                art, attempt = self._yahoo_news(ticker, e, seen, limits, opens)
            elif fallback == "wire_search" and self.s.sources.wire_search.enabled and \
                    is_press_release(rep, self.s.selection.press_release_sources):
                art, attempt = self._wire_search(rep, e.role, limits, opens)
            elif fallback == "sec_exhibit" and self.edgar is not None and self.edgar.enabled and \
                    e.role in ("catalyst", "press_release"):
                art, attempt = self._sec(ticker, e, run_at, limits, pack)
            else:
                continue
            items[rep.position].attempts.append(attempt)
            if art is not None:
                return art, ""
            if reason == "no link":             # a link's own failure (e.g. a bot check) says more than a fallback's
                reason = attempt["outcome"]
        return None, reason

    def _open(self, url: str, opens: dict, kind: str = "news") -> Any:
        """A browser page; when the browser connection broke on it and Chrome is restarted (within MAX_RESTARTS), the
        same page once more on the new Chrome, if the time, the reading cutoff and the page-open limit allow (owner
        2026-10-27); a failed retry keeps both reasons."""
        page = self.browser.open(url, kind=kind)
        opens["n"] += 1
        if page.broken and not self.browser.unavailable and not self._out_of_time(*self._limits, opens):
            first = page.note
            page = self.browser.open(url, kind=kind)
            opens["n"] += 1
            page.retried = True
            self._retries += 1
            page.note = (f"retried after a browser restart (first try: {first})" if page.status == "ok"
                         else f"{page.note}; first try: {first}")[:400]
        return page

    def _out_of_time(self, stop_at: dt.datetime, t0: float, opens: dict) -> bool:
        return (self.now() >= stop_at or self.elapsed() - t0 >= self.s.limits.max_seconds_per_candidate
                or opens["n"] >= self.s.limits.max_page_opens_per_candidate)

    def _try_link(self, m: Headline, role: str, limits: InputLimits, opens: dict, finviz_call: Callable[..., Any],
                  finviz_left: Callable[[], int], pack: NewsPack) -> tuple[Optional[Article], dict[str, Any]]:
        kind = self.link_kind(m.link)
        attempt: dict[str, Any] = {"url": m.link, "site": site_of(m.link, kind), "kind": kind, "method": "",
                                   "outcome": "", "seconds": 0.0, "note": ""}
        if kind == "none":
            attempt.update(method="none", outcome="no link")
            return None, attempt
        if kind != "finviz" and attempt["site"] in self._run.stopped_sites:
            attempt.update(method="none", outcome="site_stopped", note=self._run.stopped_sites[attempt["site"]])
            return None, attempt
        t = self.elapsed()
        if kind == "finviz":
            attempt["method"] = "gateway"
            art = self._finviz(m, role, limits, opens, finviz_call, finviz_left, attempt, pack)
        else:
            attempt["method"] = "browser"
            art = self._browser(m, kind, role, limits, opens, attempt)
            if art is None:
                self._stop_site(attempt["site"], attempt["outcome"])
        attempt["seconds"] = round(self.elapsed() - t, 2)
        if art is not None:
            attempt["outcome"] = "read"
            art.seconds = attempt["seconds"]
        return art, attempt

    def _finviz(self, m: Headline, role: str, limits: InputLimits, opens: dict, finviz_call: Callable[..., Any],
                finviz_left: Callable[[], int], attempt: dict, pack: NewsPack) -> Optional[Article]:
        run = self._run
        if run.finviz_off:
            attempt["outcome"] = run.finviz_off
            return None
        if run.finviz_used >= self.s.limits.finviz_articles_per_run or finviz_left() < 1:
            attempt["outcome"] = "finviz_budget"
            return None
        try:
            data = finviz_call(self.gateway.news_article, m.link)
        except ArticleBlockedError as e:
            run.finviz_off = "finviz_blocked"
            attempt.update(outcome="finviz_blocked", note=str(e)[:200])
            return None
        except BlockedError as e:                 # the circuit breaker is open: the next quote page will stop the run
            run.finviz_off = "finviz_blocked"
            attempt.update(outcome="finviz_blocked", note=str(e)[:200])
            return None
        except CapExceededError as e:
            run.finviz_off = "finviz_cap"
            attempt.update(outcome="finviz_budget", note=str(e)[:200])
            return None
        except ParseError as e:
            run.parse_failures += 1
            if run.parse_failures >= self.s.limits.finviz_parse_failures_to_stop:
                run.finviz_off = "finviz_layout"
            attempt.update(outcome="parse_error", note=str(e)[:200])
            return None
        except (FetchError, ValidationError, FinvizGatewayError) as e:
            status = getattr(e, "status", None)
            attempt.update(outcome=f"http_{status}" if status else "error", note=str(e)[:200])
            return None
        used = int(data.get("requests_used") or 0)
        run.finviz_used += used
        pack.finviz_loads += used
        if used:
            opens["n"] += 1
        ex = from_blocks(data.get("blocks") or [], data.get("title") or "", data.get("byline") or "", m.title,
                         self.s.extraction)
        url = data.get("url") or m.link
        return self._article(m, role, ex, url, "finviz", "gateway", limits, attempt)

    def _browser(self, m: Headline, kind: str, role: str, limits: InputLimits, opens: dict,
                 attempt: dict) -> Optional[Article]:
        if self.browser is None:
            attempt["outcome"] = "reader_unavailable"
            return None
        if self.browser.unavailable:
            attempt.update(outcome="browser_unavailable", note=self.browser.unavailable[:200])
            return None
        page = self._open(m.link, opens)
        if page.status != "ok":
            attempt.update(outcome="browser_unavailable" if page.status == "unavailable" else page.status,
                           note=page.note[:400])
            return None
        retry = page.note if page.retried else ""         # the crash note stays next to the success (owner 2026-10-27)
        if retry:
            attempt["note"] = retry[:400]
        ex = teaser_check(extract_html(page.html, page.final_url or m.link, m.title, self.s.extraction), self.s.extraction)
        if page.actions:
            attempt["note"] = _joined(retry, "; ".join(page.actions)[:200])
        return self._article(m, role, ex, page.final_url or m.link, kind, "browser", limits, attempt)

    def _wire_search(self, rep: Headline, role: str, limits: InputLimits,
                     opens: dict) -> tuple[Optional[Article], dict[str, Any]]:
        ws = self.s.sources.wire_search
        template = next((v for k, v in ws.templates.items() if k.casefold() == rep.source.casefold()), None)
        pattern = next((v for k, v in ws.result_link_patterns.items() if k.casefold() == rep.source.casefold()), "")
        attempt: dict[str, Any] = {"url": "", "site": "", "kind": "wire", "method": "browser", "outcome": "no_match",
                                   "seconds": 0.0, "note": "wire site search"}
        if template is None or self.browser is None or self.browser.unavailable:
            attempt["outcome"] = "no_search_for_source" if template is None else "browser_unavailable"
            return None, attempt
        t = self.elapsed()
        url = template.format(query=quote_plus(rep.title))
        attempt["url"], attempt["site"] = url, site_of(url, "wire")
        if attempt["site"] in self._run.stopped_sites:
            attempt.update(outcome="site_stopped", note=self._run.stopped_sites[attempt["site"]])
            return None, attempt
        page = self._open(url, opens, kind="search")
        if page.status != "ok":
            attempt.update(outcome=page.status, seconds=round(self.elapsed() - t, 2))
            self._stop_site(attempt["site"], page.status)
            return None, attempt
        soup = BeautifulSoup(page.html, "lxml")
        best, score = None, 0.0
        for a in soup.find_all("a", href=True):
            if pattern and pattern not in a["href"]:
                continue
            sim = min(headline_overlap(rep.title, a.get_text(" ", strip=True)),
                      headline_overlap(a.get_text(" ", strip=True), rep.title))
            if sim > score:
                best, score = a, sim
        if best is None or score < ws.min_title_similarity or \
                opens["n"] >= self.s.limits.max_page_opens_per_candidate:
            attempt["seconds"] = round(self.elapsed() - t, 2)
            return None, attempt
        target = urljoin(url, best["href"])
        attempt["url"] = target
        page = self._open(target, opens)
        if page.retried:
            attempt["note"] = _joined(attempt["note"], page.note)
        art = None
        if page.status == "ok":
            ex = teaser_check(extract_html(page.html, page.final_url or target, rep.title, self.s.extraction),
                              self.s.extraction)
            art = self._article(rep, role, ex, page.final_url or target, "wire", "browser", limits, attempt)
        else:
            attempt["outcome"] = page.status
        if art is None:
            self._stop_site(site_of(target, "wire"), attempt["outcome"])
        attempt["seconds"] = round(self.elapsed() - t, 2)
        if art is not None:
            attempt["outcome"] = "read"
        return art, attempt

    def _yahoo_copy_tried(self, tried: set[str]) -> bool:
        """One of the event's failed links is on Yahoo's own site (an AP "Earnings Snapshot" too short, say): the news
        page would only list that link again (rehearsal 20261027-8d59b2: about 7.5 s each, no text)."""
        host = (urlparse(self.s.sources.yahoo_news.url).hostname or "").lower().removeprefix("www.")
        return any((urlparse(link).hostname or "").lower().removeprefix("www.") == host for link in tried)

    def _yahoo_news(self, ticker: str, e: Event, tried: set[str], limits: InputLimits,
                    opens: dict) -> tuple[Optional[Article], dict[str, Any]]:
        """The event's Yahoo Finance copy: the ticker's Yahoo news page (opened once per candidate), the link whose text
        matches one of the event's headlines best (at least `min_title_similarity` both ways), read in the browser."""
        yn = self.s.sources.yahoo_news
        url = yn.url.format(ticker=quote_plus(ticker))
        attempt: dict[str, Any] = {"url": url, "site": site_of(url, "free"), "kind": "free", "method": "browser",
                                   "outcome": "no_match", "seconds": 0.0, "note": "", "via": "yahoo_news"}
        if self.browser is None or self.browser.unavailable:
            attempt["outcome"] = "reader_unavailable" if self.browser is None else "browser_unavailable"
            return None, attempt
        if attempt["site"] in self._run.stopped_sites:
            attempt.update(outcome="site_stopped", note=self._run.stopped_sites[attempt["site"]])
            return None, attempt
        t = self.elapsed()
        retried: list[str] = []                           # crash notes of pages read on a restarted Chrome
        if self._yahoo is None:
            page = self._open(url, opens, kind="yahoo_news")
            if page.retried and page.status == "ok":
                retried.append(f"Yahoo news page {page.note}")
            self._yahoo = {"status": page.status, "note": page.note,
                           "links": _page_links(page.html, page.final_url or url) if page.status == "ok" else []}
            if page.status != "ok":
                self._stop_site(attempt["site"], page.status)
        if self._yahoo["status"] != "ok":
            attempt.update(outcome=f"news_page_{self._yahoo['status']}", note=str(self._yahoo["note"])[:200],
                           seconds=round(self.elapsed() - t, 2))
            return None, attempt
        best, score, member = "", 0.0, e.members[0]
        for m in e.members:
            for text, href in self._yahoo["links"]:
                sim = min(headline_overlap(m.title, text), headline_overlap(text, m.title))
                if sim > score:
                    best, score, member = href, sim, m
        if not best or score < yn.min_title_similarity or best in tried:
            miss = ("the Yahoo copy is the link already tried" if best and score >= yn.min_title_similarity else
                    f"the Yahoo news page lists no matching headline (best {score:.2f} of {len(self._yahoo['links'])} "
                    "links)")
            attempt.update(note=_joined(miss, *retried), seconds=round(self.elapsed() - t, 2))
            return None, attempt
        if opens["n"] >= self.s.limits.max_page_opens_per_candidate:
            attempt.update(outcome="over_limit", note="page opens per candidate", seconds=round(self.elapsed() - t, 2))
            return None, attempt
        attempt["url"] = best
        page = self._open(best, opens)
        if page.retried and page.status == "ok":
            retried.append(page.note)
        art = None
        if page.status == "ok":
            ex = teaser_check(extract_html(page.html, page.final_url or best, member.title, self.s.extraction),
                              self.s.extraction)
            art = self._article(member, e.role, ex, page.final_url or best, "free", "browser", limits, attempt)
        else:
            attempt.update(outcome=page.status, note=_joined(*retried, page.note))
            self._stop_site(site_of(best, "free"), page.status)
        attempt["seconds"] = round(self.elapsed() - t, 2)
        if art is not None:
            attempt.update(outcome="read", note=_joined(f"Yahoo copy from the ticker's Yahoo news page (title match "
                                                        f"{score:.2f})", *retried))
            art.seconds = attempt["seconds"]
        elif retried and attempt["outcome"] != page.status:      # the copy was too short, say: keep the crash note
            attempt["note"] = _joined(attempt["note"], *retried)
        return art, attempt

    def _sec(self, ticker: str, e: Event, run_at: dt.datetime, limits: InputLimits,
             pack: NewsPack) -> tuple[Optional[Article], dict[str, Any]]:
        """The EX-99 exhibit of an 8-K filed around the event's headlines, given as a headline's text only when it is
        that release (owner 2026-10-27): filed within `max_business_days_apart` business days of the headline and its
        own title matching the headline (edgar.release_match); otherwise no_match with the reason."""
        sec = self.s.sec
        attempt: dict[str, Any] = {"url": f"sec:{ticker}", "site": "sec.gov", "kind": "sec", "method": "edgar",
                                   "outcome": "no_match", "seconds": 0.0, "note": ""}
        t = self.elapsed()
        days = sorted({(m.when or run_at).date() for m in e.members})
        look = self.edgar.press_releases(ticker, add_business_days(days[0], -sec.max_business_days_apart),
                                         min(add_business_days(days[-1], sec.max_business_days_apart), run_at.date()))
        pack.edgar_requests += look.requests
        names = frozenset(tokens(look.company)) | {ticker.lower()}
        rejected: list[str] = []
        art = None
        for ex_doc in look.exhibits:
            match, member = None, e.members[0]
            for m in e.members:
                mt = release_match(ex_doc, m.title, (m.when or run_at).date(), names, sec)
                if match is None or (mt.ok, mt.score) > (match.ok, match.score):
                    match, member = mt, m
            name = f"{ex_doc.form} {ex_doc.url.rsplit('/', 1)[-1]}"
            if not match.ok:
                rejected.append(f"{name}: {match.reason}")
                continue
            attempt.update(url=ex_doc.url, note="")
            # the title match decided that this is the release: the extractor's own headline check is not repeated
            ex = extract_html(ex_doc.html, ex_doc.url, member.title,
                              self.s.extraction.model_copy(update={"headline_overlap_min": 0.0}))
            ex.title = match.title
            art = self._article(member, e.role, ex, ex_doc.url, "sec", "edgar", limits, attempt)
            if art is not None:
                attempt["note"] = f"{name} filed {ex_doc.filed}: its title matches the headline {match.score:.2f}"
                break
        attempt["seconds"] = round(self.elapsed() - t, 2)
        if art is not None:
            attempt["outcome"] = "read"
            return art, attempt
        if getattr(self.edgar, "refused", ""):
            attempt.update(outcome="refused", note=look.note[:400])
        elif attempt["outcome"] == "no_match":
            attempt["note"] = "; ".join(rejected + ([look.note] if look.note else []))[:400] or "no EX-99 exhibit"
        return art, attempt

    def _article(self, m: Headline, role: str, ex: Extracted, url: str, kind: str, method: str, limits: InputLimits,
                 attempt: dict) -> Optional[Article]:
        if ex.status != "ok":
            attempt["outcome"] = ex.status
            attempt["note"] = (attempt.get("note") or ex.note)[:200]
            return None
        text, truncated = cap_text(ex.text, limits.text_chars)
        return Article(ref="", position=m.position, headline=m.title, source=m.source,
                       date=m.when.date().isoformat() if m.when else "", role=role, url=url,
                       site=(urlparse(url).hostname or "").removeprefix("www.") if url.startswith("http") else kind,
                       kind=kind, method=method, title=ex.title, published=ex.published, text=text,
                       chars_extracted=ex.chars_extracted, chars_trimmed=ex.chars_trimmed, removed=list(ex.removed),
                       truncated=truncated, fetched_at=self.now(), seconds=0.0)

    def _stop_site(self, site: str, outcome: str) -> None:
        """After a bot check or a refused connection: skip the site's other links for the rest of this run."""
        if site and outcome in STOP_SITE_ON and site not in self._run.stopped_sites:
            self._run.stopped_sites[site] = (f"{site} {STOP_SITE_ON[outcome]} earlier in this run ({self._ticker}, "
                                             f"{self.now().isoformat(timespec='minutes')}); tried again next run")

    # ------------------------------------------------------------------ limits
    @staticmethod
    def _mark(items: dict[int, ItemOutcome], e: Event, status: str, reason: str, article: str = "") -> None:
        for m in e.members:
            it = items[m.position]
            it.status, it.reason, it.article = status, reason, article

    def _total_limit(self, pack: NewsPack, items: dict[int, ItemOutcome], limits: InputLimits) -> None:
        """Trim the lowest-priority texts (read last) until the candidate's total fits; drop one trimmed too far."""
        while pack.articles and sum(len(a.text) for a in pack.articles) > limits.total_chars:
            last = pack.articles[-1]
            excess = sum(len(a.text) for a in pack.articles) - limits.total_chars
            keep = len(last.text) - excess
            if keep >= self.s.extraction.min_chars_after_char_limit:
                last.text, _ = cap_text(last.text, keep)
                last.truncated = True
                continue
            pack.articles.pop()
            for it in items.values():
                if it.article == last.ref:
                    it.status, it.reason, it.article = "over_limit", f"{limits.total_chars} characters per candidate", ""


def _page_links(html: str, base: str) -> list[tuple[str, str]]:
    """(text, absolute href) of a Yahoo news page's article links: on the page's own site, at least 4 words."""
    host = (urlparse(base).hostname or "").lower().removeprefix("www.")
    out, seen = [], set()
    for a in BeautifulSoup(html or "", "lxml").find_all("a", href=True):
        href = urljoin(base, a["href"])
        text = " ".join(a.get_text(" ", strip=True).split())
        h = (urlparse(href).hostname or "").lower().removeprefix("www.")
        if (h == host or h.endswith("." + host)) and len(text.split()) >= 4 and href not in seen and href != base:
            seen.add(href)
            out.append((text, href))
    return out


def site_of(link: str, kind: str) -> str:
    """The site a try went to: the link's host without "www." ("finviz" for a Finviz-hosted copy); "" for no link."""
    if kind == "finviz":
        return "finviz"
    if not link.startswith(("http://", "https://")):
        return ""
    return (urlparse(link).hostname or "").lower().removeprefix("www.")


def _when(value: Any) -> Optional[dt.datetime]:
    if not value:
        return None
    if isinstance(value, dt.datetime):
        return value
    try:
        t = dt.datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return t if t.tzinfo else None


def _joined(*notes: str, limit: int = 400) -> str:
    return "; ".join(n for n in notes if n)[:limit]


def coverage_line(c: dict[str, Any]) -> str:
    """One-line English summary of a coverage dict (logs and the review); a run's coverage adds its Chrome starts,
    restarts, retries and the texts lost to a crash."""
    sources = ", ".join(f"{k} {v}" for k, v in sorted((c.get("sources") or {}).items())) or "none"
    failed = ", ".join(f"{k} {v}" for k, v in sorted((c.get("no_text") or {}).items())) or "none"
    over = sum((c.get("over_limit") or {}).values())
    chrome = c.get("chrome")
    lost = (chrome or {}).get("lost_to_crash") or []
    return (f"fresh headlines {c.get('fresh', 0)}, events {c.get('events', 0)}, texts read {c.get('read', 0)} "
            f"(sources: {sources}), same event {c.get('same_event', 0)}, skipped {c.get('skipped', 0)}, "
            f"over the limit {over}, no text: {failed}; "
            f"{c.get('page_opens', 0)} page opens, {c.get('finviz_loads', 0)} Finviz loads, "
            f"{c.get('edgar_requests', 0)} EDGAR requests, {c.get('seconds', 0)} s"
            + ("" if chrome is None else
               f"; Chrome starts {chrome.get('starts', 0)}, restarts {chrome.get('restarts', 0)}, retries "
               f"{chrome.get('retries', 0)}, texts lost to a crash: "
               + (f"{len(lost)} ({'; '.join(lost)})" if lost else "none")))


def sites_line(c: dict[str, Any]) -> str:
    """The outcome per site tried (owner decision 2026-10-16: which sites really show a wall), e.g.
    "barrons.com paywall 1; prnewswire.com read 2"."""
    return "; ".join(f"{site} " + ", ".join(f"{k} {v}" for k, v in sorted(outcomes.items()))
                     for site, outcomes in sorted((c.get("sites") or {}).items())) or "none"
