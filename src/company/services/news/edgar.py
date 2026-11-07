"""SEC EDGAR: a company press release filed as an 8-K exhibit (EX-99), the official fallback source (decision D46).

A network module (allowlist in tests/finviz/test_architecture.py, D32). EDGAR's fair-access rules: a declared
User-Agent with a contact address ("<name> <email>"; the address comes from the .env variable named by
config/news.yaml sec.contact_email_env, set by the owner and never in git; without it this source is off) and at most
10 requests per second (`min_delay_s` keeps it to 2). At most `max_requests_per_lookup` requests per headline: the
ticker-to-CIK map (cached for the New York day), the company's filing list, then per recent 8-K its index and the
exhibit. A refusal (HTTP 403, or 429 for the rate limit) stops EDGAR for the rest of the run (owner 2026-10-27).
Every request is appended to the web log (source edgar).

EDGAR serves an exhibit inside its SGML filing wrapper (<DOCUMENT><TYPE>..<FILENAME>..<TEXT>document</TEXT>); only the
document inside <TEXT> is kept (`unwrap`), since the generic extractor finds no text in the wrapped page (live check
2026-10-27). An exhibit is a headline's text only when it is that release (`release_match`, owner 2026-10-27).

The Lab also reads through this module: a company's full filing history (`history`, D59) and SEC's published data
files under base_url/files/ (`download`: the quarterly insider data sets, D61).
"""
from __future__ import annotations

import datetime as dt
import json
import re
import time
from dataclasses import dataclass, field
from functools import cached_property
from itertools import zip_longest
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

import httpx
from bs4 import BeautifulSoup

from company.core.clock import NY
from company.services.web_log import WebLog

from .select import tokens
from .settings import SecSettings

EXHIBIT_NAME = re.compile(r"ex[-_]?99", re.I)
REFUSED = (403, 429)                    # SEC's refusal and its rate-limit reply
WRAPPED = re.compile(r"\s*<DOCUMENT>", re.I)
TEXT_TAG = re.compile(r"<TEXT>", re.I)
# The release's title is in its first text lines, before the dateline ("WASHINGTON, D.C. - October 26, 2026 - ...")
LINE_TAGS = ["p", "div", "td", "th", "li", "h1", "h2", "h3", "h4", "h5", "h6"]
EXHIBIT_LABEL = re.compile(r"(exhibit|ex\.?)\s*99(\.\d+)?", re.I)
DATELINE = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4}\b", re.I)
TITLE_ZONE_CHARS = 200_000              # the top of the exhibit is enough (exhibits run to 1 MB of inline styles)
TITLE_LINES = 8                         # at most this many lines before the dateline
TITLE_RUN = 3                           # a title split over up to three lines
BODY_LINE_CHARS = 300                   # a longer line is the release's first paragraph, past the title


class EdgarError(Exception):
    """EDGAR failed or refused a request (recorded with the headline's outcome); `status` is the HTTP status of a
    reply other than 200, else None."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def mock_transport(responder: Callable[[str, dict[str, str]], tuple[int, Any, Optional[dict]]]) -> Any:
    """Fake transport for tests: responder(url, request headers) -> (status, body: JSON-able or text, headers)."""
    def handler(request: httpx.Request) -> httpx.Response:
        status, body, headers = responder(str(request.url), dict(request.headers))
        if isinstance(body, (dict, list)):
            return httpx.Response(status, json=body, headers=headers or {})
        return httpx.Response(status, text=str(body), headers=headers or {})
    return httpx.MockTransport(handler)


@dataclass
class Exhibit:
    url: str
    html: str                           # the document inside EDGAR's wrapper
    filed: dt.date
    form: str
    requests: int

    @cached_property
    def lines(self) -> list[str]:
        return title_lines(self.html)


@dataclass
class Lookup:
    exhibits: list[Exhibit] = field(default_factory=list)
    requests: int = 0
    note: str = ""
    company: str = ""                   # the company's name in EDGAR's ticker list


@dataclass
class Match:
    ok: bool
    title: str = ""                     # the release's own title as found at the top of the exhibit
    score: float = 0.0
    reason: str = ""


def unwrap(page: str) -> str:
    """The document inside EDGAR's SGML filing wrapper; a page without the wrapper as it is."""
    if not WRAPPED.match(page[:200]):
        return page
    start = TEXT_TAG.search(page, 0, 5000)
    if start is None:
        return page
    end = page.lower().rfind("</text>")
    return page[start.end():end if end > start.end() else len(page)].strip()


def title_lines(html: str) -> list[str]:
    """The exhibit's first text lines up to its dateline or first paragraph (at most TITLE_LINES), the "Exhibit 99.1"
    label left out: where the release's title is."""
    soup = BeautifulSoup(html[:TITLE_ZONE_CHARS], "lxml")
    out: list[str] = []
    for tag in soup.find_all(LINE_TAGS):
        if tag.find(LINE_TAGS):
            continue
        line = " ".join(tag.get_text(" ").split())
        if not line or EXHIBIT_LABEL.fullmatch(line):
            continue
        if DATELINE.search(line[:100]) or len(line) > BODY_LINE_CHARS:
            break
        out.append(line)
        if len(out) >= TITLE_LINES:
            break
    return out


def title_similarity(headline: str, title: str, names: frozenset[str]) -> float:
    """The Yahoo fallback's rule: the share of shared words, the smaller of both ways; the company's own name left
    out, since every release of the company carries it."""
    h, t = set(tokens(headline)) - names, set(tokens(title)) - names
    if not h or not t:
        return 0.0
    shared = len(h & t)
    return min(shared / len(h), shared / len(t))


def release_title(lines: list[str], headline: str, names: frozenset[str]) -> tuple[str, float]:
    """-> (title, score): of every run of 1..TITLE_RUN consecutive lines, the one that matches the headline best (a
    title is often split over two or three lines: "EASTERLY GOVERNMENT PROPERTIES" / "REPORTS THIRD QUARTER ...")."""
    best, score = "", 0.0
    for i in range(len(lines)):
        for j in range(i + 1, min(i + TITLE_RUN, len(lines)) + 1):
            run = " ".join(lines[i:j])
            s = title_similarity(headline, run, names)
            if s > score:
                best, score = run, s
    return best, score


def add_business_days(day: dt.date, n: int) -> dt.date:
    step = 1 if n >= 0 else -1
    for _ in range(abs(n)):
        day += dt.timedelta(days=step)
        while day.weekday() >= 5:
            day += dt.timedelta(days=step)
    return day


def business_days_apart(a: dt.date, b: dt.date) -> int:
    """Weekdays after the earlier date up to the later one. A holiday counts as a business day, so the window is never
    wider than SEC's own."""
    lo, hi = sorted((a, b))
    return sum(1 for i in range(1, (hi - lo).days + 1) if (lo + dt.timedelta(days=i)).weekday() < 5)


def release_match(ex: Exhibit, headline: str, day: dt.date, names: frozenset[str], s: SecSettings) -> Match:
    """Is the exhibit the headline's release (owner 2026-10-27)? Filed within `max_business_days_apart` business days
    of the headline's date, and the release's own title (`release_title`) matching the headline by at least
    `min_title_similarity` both ways (the Yahoo fallback's rule)."""
    reasons = []
    apart = business_days_apart(ex.filed, day)
    if apart > s.max_business_days_apart:
        reasons.append(f"filed {ex.filed}, {apart} business days from the headline's {day} "
                       f"(at most {s.max_business_days_apart})")
    title, score = release_title(ex.lines, headline, names)
    if not ex.lines:
        reasons.append("no title found at the top of the exhibit")
    elif score < s.min_title_similarity:
        found = title or " / ".join(ex.lines[:2])
        reasons.append(f"its title {found[:90]!r} matches the headline {score:.2f} (at least {s.min_title_similarity})")
    return Match(ok=not reasons, title=title, score=round(score, 2), reason="; ".join(reasons))


@dataclass(frozen=True)
class Filing:
    form: str
    filed: dt.date
    accession: str
    items: tuple[str, ...]            # 8-K item numbers ("3.02"), empty for other forms
    url: str                          # the primary document (or the filing's folder)
    accepted: dt.datetime | None = None    # EDGAR's acceptance time (given in UTC), in New York time
    report_date: dt.date | None = None     # the date of the event reported (8-K), or the period's end


def accepted_at(value: str) -> dt.datetime | None:
    """EDGAR's acceptanceDateTime ("2026-11-05T21:13:25.000Z", UTC: ETON's after-close 8-K was accepted at 16:13
    New York time, live check 2026-11-07) in New York time; None when absent or malformed."""
    if not value:
        return None
    try:
        when = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (when if when.tzinfo else when.replace(tzinfo=dt.timezone.utc)).astimezone(NY)


def filing_rows(block: Mapping[str, Any], cik: int, base_url: str) -> list[Filing]:
    """The filings of one columnar block of EDGAR's submissions JSON (its `recent` list, or an older page), in the
    block's order (newest first). Columns the block lacks count as empty."""
    out = []
    for form, day, acc, items, doc, accepted, report in zip_longest(
            block.get("form", []), block.get("filingDate", []), block.get("accessionNumber", []),
            block.get("items", []), block.get("primaryDocument", []), block.get("acceptanceDateTime", []),
            block.get("reportDate", []), fillvalue=""):
        folder = f"{base_url}/Archives/edgar/data/{cik}/{acc.replace('-', '')}"
        out.append(Filing(form=form, filed=dt.date.fromisoformat(day), accession=acc,
                          items=tuple(i.strip() for i in (items or "").split(",") if i.strip()),
                          url=f"{folder}/{doc}" if doc else folder, accepted=accepted_at(accepted),
                          report_date=dt.date.fromisoformat(report) if report else None))
    return out


@dataclass
class FilingList:
    filings: list[Filing] = field(default_factory=list)
    company: str = ""
    found: bool = False               # the ticker is in EDGAR's ticker list
    requests: int = 0
    note: str = ""                    # why nothing was read (off, refused, not listed, an error)


class Edgar:
    def __init__(self, settings: SecSettings, cache_dir: Path, web_log: WebLog | None = None, transport: Any = None,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
                 today: Callable[[], dt.date] | None = None) -> None:
        self.s = settings
        self.cache_dir = Path(cache_dir)
        self.log = web_log or WebLog(None)
        self.clock, self.sleep = clock, sleep
        self._today = today or dt.date.today
        self._last = -1e9
        self.refused = ""                   # set by a 403 or 429: no more requests this run
        self._client = httpx.Client(timeout=20, follow_redirects=False, transport=transport,
                                    headers={"User-Agent": settings.agent(), "Accept-Encoding": "gzip, deflate"})

    @classmethod
    def from_env(cls, settings: SecSettings, environ: Mapping[str, str], cache_dir: Path,
                 web_log: WebLog | None = None, **kw: Any) -> "Edgar":
        """The contact address from the environment (.env `contact_email_env`); unset, the source is off."""
        email = (environ.get(settings.contact_email_env) or "").strip() or None
        return cls(settings.model_copy(update={"contact_email": email}), cache_dir, web_log, **kw)

    @property
    def enabled(self) -> bool:
        return self.s.enabled

    def press_releases(self, ticker: str, since: dt.date, until: dt.date) -> Lookup:
        """EX-99 exhibits of the company's 8-K (or 6-K) filings filed since..until, newest first."""
        out = Lookup()
        if not self.enabled:
            out.note = f"SEC EDGAR is off: no contact email (.env {self.s.contact_email_env})"
            return out
        if self.refused:
            out.note = f"SEC EDGAR stopped for this run after a refusal ({self.refused})"
            return out
        budget = self.s.max_requests_per_lookup
        try:
            cik, out.company, used = self._cik(ticker)
            out.requests += used
            if cik is None:
                out.note = f"{ticker} is not in EDGAR's ticker list"
                return out
            subs = self._json(f"{self.s.data_url}/submissions/CIK{cik:010d}.json")
            out.requests += 1
            recent = subs.get("filings", {}).get("recent", {})
            rows = zip(recent.get("form", []), recent.get("filingDate", []), recent.get("accessionNumber", []))
            filings = [(form, dt.date.fromisoformat(day), acc) for form, day, acc in rows
                       if form in self.s.forms and since <= dt.date.fromisoformat(day) <= until]
            for form, filed, acc in filings[:self.s.max_filings]:
                if out.requests + 2 > budget:
                    out.note = f"request budget of {budget} reached"
                    break
                found, used = self.exhibit(cik, acc, filed, form)
                out.requests += used
                if found is not None:
                    out.exhibits.append(Exhibit(url=found.url, html=found.html, filed=filed, form=form,
                                                requests=out.requests))
            if not filings:
                out.note = f"no {'/'.join(self.s.forms)} filed {since}..{until}"
        except EdgarError as e:
            out.note = str(e)[:300]
        return out

    def exhibit(self, cik: int, accession: str, filed: dt.date, form: str) -> tuple[Optional[Exhibit], int]:
        """The EX-99 exhibit (a press release) of one filing: its index, then the first EX-99 document inside EDGAR's
        wrapper -> (the exhibit or None when the filing has none, requests). Raises EdgarError."""
        folder = f"{self.s.base_url}/Archives/edgar/data/{cik}/{accession.replace('-', '')}"
        index = self._json(f"{folder}/index.json")
        names = [i.get("name", "") for i in index.get("directory", {}).get("item", [])]
        ex = [n for n in names if EXHIBIT_NAME.search(n) and n.lower().endswith((".htm", ".html", ".txt"))]
        if not ex:
            return None, 1
        url = f"{folder}/{sorted(ex)[0]}"
        html = unwrap(self._text(url))
        return Exhibit(url=url, html=html, filed=filed, form=form, requests=2), 2

    def filings(self, ticker: str, since: dt.date, until: dt.date) -> FilingList:
        """Every filing in the company's recent-filings list filed since..until, newest first, with the 8-K item
        numbers: one request, plus the ticker map once a day (the Risk department, D55)."""
        out = FilingList()
        if not self.enabled:
            out.note = f"SEC EDGAR is off: no contact email (.env {self.s.contact_email_env})"
            return out
        if self.refused:
            out.note = f"SEC EDGAR stopped for this run after a refusal ({self.refused})"
            return out
        try:
            cik, out.company, used = self._cik(ticker)
            out.requests += used
            if cik is None:
                out.note = f"{ticker} is not in EDGAR's ticker list"
                return out
            out.found = True
            subs = self._json(f"{self.s.data_url}/submissions/CIK{cik:010d}.json")
            out.requests += 1
            recent = subs.get("filings", {}).get("recent", {})
            out.filings = [f for f in filing_rows(recent, cik, self.s.base_url) if since <= f.filed <= until]
        except (EdgarError, ValueError) as e:
            out.note = f"{type(e).__name__}: {e}"[:300]
        return out

    def ticker_map(self) -> tuple[dict[str, tuple[int, str]], int]:
        """-> ({ticker: (CIK, company name)} of EDGAR's current ticker list, requests made); cached for the day. The
        list holds today's tickers only: a delisted symbol is not in it (the Lab counts those)."""
        data, used = self._ticker_data()
        out: dict[str, tuple[int, str]] = {}
        for row in data.values():
            out.setdefault(str(row.get("ticker", "")).upper(), (int(row["cik_str"]), str(row.get("title") or "")))
        return out, used

    def history(self, cik: int, since: dt.date) -> tuple[list[Filing], int]:
        """Every filing of `cik` filed on or after `since` (the Lab's filings): the recent list, then each older page
        EDGAR names whose filings reach back past `since`. -> (filings newest first, requests). Raises EdgarError (a
        refusal also stops this client: `refused`)."""
        if not self.enabled:
            raise EdgarError(f"SEC EDGAR is off: no contact email (.env {self.s.contact_email_env})")
        if self.refused:
            raise EdgarError(f"SEC EDGAR stopped after a refusal ({self.refused})")
        subs = self._json(f"{self.s.data_url}/submissions/CIK{cik:010d}.json")
        used = 1
        blocks = [subs.get("filings", {}).get("recent", {})]
        for page in subs.get("filings", {}).get("files", []) or []:
            if str(page.get("filingTo") or "9999") >= since.isoformat() and page.get("name"):
                blocks.append(self._json(f"{self.s.data_url}/submissions/{page['name']}"))
                used += 1
        try:
            rows = [f for b in blocks for f in filing_rows(b, cik, self.s.base_url) if f.filed >= since]
        except ValueError as e:
            raise EdgarError(f"unreadable submissions of CIK {cik}: {e}") from None
        seen: set[str] = set()
        return [f for f in rows if not (f.accession in seen or seen.add(f.accession))], used

    def download(self, path: str) -> bytes:
        """One file of SEC's published data under `base_url` + `path` (the Lab's quarterly insider data sets): one
        request. Raises EdgarError (a refusal also stops this client: `refused`)."""
        if not self.enabled:
            raise EdgarError(f"SEC EDGAR is off: no contact email (.env {self.s.contact_email_env})")
        if self.refused:
            raise EdgarError(f"SEC EDGAR stopped after a refusal ({self.refused})")
        if not path.startswith("/files/"):
            raise ValueError(f"not a path of SEC's published files: {path!r}")
        return self._get(f"{self.s.base_url}{path}").content

    def close(self) -> None:
        self._client.close()

    # ------------------------------------------------------------------ internals
    def _ticker_data(self) -> tuple[Any, int]:
        """EDGAR's ticker list, cached for the day in `cache_dir`. -> (data, requests made)."""
        path = self.cache_dir / "company_tickers.json"
        if path.exists():
            rec = json.loads(path.read_text(encoding="utf-8"))
            if rec.get("day") == self._today().isoformat():
                return rec["data"], 0
        data = self._json(f"{self.s.base_url}/files/company_tickers.json")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"day": self._today().isoformat(), "data": data}), encoding="utf-8")
        return data, 1

    def _cik(self, ticker: str) -> tuple[Optional[int], str, int]:
        """-> (CIK or None, company name, requests made). The ticker map is cached for the day in `cache_dir`."""
        data, used = self._ticker_data()
        for row in data.values():
            if str(row.get("ticker", "")).upper() == ticker.upper():
                return int(row["cik_str"]), str(row.get("title") or ""), used
        return None, "", used

    def _get(self, url: str) -> httpx.Response:
        wait = self._last + self.s.min_delay_s - self.clock()
        if wait > 0:
            self.sleep(wait)
        t0 = self.clock()
        try:
            r = self._client.get(url)
        except httpx.HTTPError as e:
            self._last = self.clock()
            self.log.write(url, "ERR", "edgar", self._last - t0, type(e).__name__)
            raise EdgarError(f"network error: {type(e).__name__}: {e}") from None
        self._last = self.clock()
        self.log.write(url, r.status_code, "edgar", self._last - t0, "")
        if r.status_code in REFUSED:
            self.refused = f"HTTP {r.status_code} for {url}"
            raise EdgarError(f"SEC refused the request ({self.refused}); no more EDGAR requests this run",
                             r.status_code)
        if r.status_code != 200:
            raise EdgarError(f"HTTP {r.status_code} for {url}", r.status_code)
        return r

    def _json(self, url: str) -> Any:
        try:
            return self._get(url).json()
        except ValueError as e:
            raise EdgarError(f"not JSON: {url}: {e}") from None

    def _text(self, url: str) -> str:
        return self._get(url).text
