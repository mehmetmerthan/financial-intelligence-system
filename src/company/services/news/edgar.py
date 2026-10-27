"""SEC EDGAR: a company press release filed as an 8-K exhibit (EX-99), the official fallback source (decision D46).

A network module (allowlist in tests/finviz/test_architecture.py, D32). EDGAR's fair-access rules: a declared
User-Agent with a contact address ("<name> <email>"; the address comes from the .env variable named by
config/news.yaml sec.contact_email_env, set by the owner and never in git; without it this source is off) and at most
10 requests per second (`min_delay_s` keeps it to 2). At most `max_requests_per_lookup` requests per headline: the
ticker-to-CIK map (cached for the New York day), the company's filing list, then per recent 8-K its index and the
exhibit. A refusal (HTTP 403, or 429 for the rate limit) stops EDGAR for the rest of the run (owner 2026-10-27).
Every request is appended to the web log (source edgar).
"""
from __future__ import annotations

import datetime as dt
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

import httpx

from company.services.web_log import WebLog

from .settings import SecSettings

EXHIBIT_NAME = re.compile(r"ex[-_]?99", re.I)
REFUSED = (403, 429)                    # SEC's refusal and its rate-limit reply


class EdgarError(Exception):
    """EDGAR failed or refused a request (recorded with the headline's outcome)."""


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
    html: str
    filed: dt.date
    form: str
    requests: int


@dataclass
class Lookup:
    exhibits: list[Exhibit] = field(default_factory=list)
    requests: int = 0
    note: str = ""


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
            cik, used = self._cik(ticker)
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
                folder = f"{self.s.base_url}/Archives/edgar/data/{cik}/{acc.replace('-', '')}"
                index = self._json(f"{folder}/index.json")
                out.requests += 1
                names = [i.get("name", "") for i in index.get("directory", {}).get("item", [])]
                ex = [n for n in names if EXHIBIT_NAME.search(n) and n.lower().endswith((".htm", ".html", ".txt"))]
                if not ex:
                    continue
                url = f"{folder}/{sorted(ex)[0]}"
                html = self._text(url)
                out.requests += 1
                out.exhibits.append(Exhibit(url=url, html=html, filed=filed, form=form, requests=out.requests))
            if not filings:
                out.note = f"no {'/'.join(self.s.forms)} filed {since}..{until}"
        except EdgarError as e:
            out.note = str(e)[:300]
        return out

    def close(self) -> None:
        self._client.close()

    # ------------------------------------------------------------------ internals
    def _cik(self, ticker: str) -> tuple[Optional[int], int]:
        """-> (CIK or None, requests made). The ticker map is cached for the day in `cache_dir`."""
        path = self.cache_dir / "company_tickers.json"
        used = 0
        data: Any = None
        if path.exists():
            rec = json.loads(path.read_text(encoding="utf-8"))
            if rec.get("day") == self._today().isoformat():
                data = rec["data"]
        if data is None:
            data = self._json(f"{self.s.base_url}/files/company_tickers.json")
            used = 1
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"day": self._today().isoformat(), "data": data}), encoding="utf-8")
        for row in data.values():
            if str(row.get("ticker", "")).upper() == ticker.upper():
                return int(row["cik_str"]), used
        return None, used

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
            raise EdgarError(f"SEC refused the request ({self.refused}); no more EDGAR requests this run")
        if r.status_code != 200:
            raise EdgarError(f"HTTP {r.status_code} for {url}")
        return r

    def _json(self, url: str) -> Any:
        try:
            return self._get(url).json()
        except ValueError as e:
            raise EdgarError(f"not JSON: {url}: {e}") from None

    def _text(self, url: str) -> str:
        return self._get(url).text
