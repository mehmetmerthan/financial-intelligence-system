"""Alpaca daily bars and splits (decision D47): the open of every session, closes for Finviz gaps, a cross-check.

A network module of the price service (allowlist in tests/finviz/test_architecture.py, D32). The keys come from the
environment (.env is loaded at start): they are sent only as Alpaca's auth headers and are never logged or printed.

Facts from Alpaca's documentation (checked 2026-10-16, docs.alpaca.markets): the free Basic plan allows 200 historical
requests per minute and serves SIP (consolidated) data whose end is at least 15 minutes old; daily bars carry the New
York date (timestamp truncated to the day in New York); their open and close come from consolidated trades under
Alpaca's trade-condition rules, which is close to but not guaranteed to be the official auction price, hence the
cross-check against Finviz's Prev Close (the official close). Splits come from /v1/corporate-actions.

One request at a time, at least `min_delay_s` apart; retries only for 429 and 5xx. Every request is appended to the web
log (source alpaca).

The asset list (D56, owner go 2026-11-05): one read-only request, GET /v2/assets on the host `assets_base_url` (the
paper-trading host the keys belong to), for the Lab's survivorship-safe universe (active and delisted symbols). No other
path on that host is used: no orders, positions or account (tests/test_architecture_company.py).

News (D62): GET /v1beta1/news on the market-data host, the headlines (Benzinga and others) with their creation time,
symbols and, where Alpaca has one, a summary or content, for the Lab's news studies and agent replays. D53 found the
content too thin to replace the analyst's full texts; the headlines and their times are what the Lab uses.
"""
from __future__ import annotations

import datetime as dt
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional
from zoneinfo import ZoneInfo

import httpx
import yaml
from pydantic import BaseModel, ConfigDict, Field

from company.services.web_log import WebLog

NY = ZoneInfo("America/New_York")
SOURCE = "alpaca.sip.daily_bar"          # the label of every value taken from Alpaca's daily bars
SPLITS_SOURCE = "alpaca.corporate_actions"
SIP_DELAY = dt.timedelta(minutes=16)     # Basic plan: SIP data must end at least 15 minutes ago
ASSETS_PATH = "/v2/assets"               # D56: the only path ever requested on the trading host (read-only list)
NEWS_PATH = "/v1beta1/news"              # D62: news headlines on the market-data host
NEWS_PAGE = 50                           # the documented maximum per page


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AlpacaSettings(_Strict):
    base_url: str
    key_id_env: str
    secret_env: str
    feed: str
    adjustment: str
    timeout_s: float = Field(gt=0)
    symbols_per_request: int = Field(ge=1, le=200)
    min_delay_s: float = Field(ge=0)
    retries: int = Field(ge=0)
    backoff_s: list[float]
    page_limit: int = Field(ge=1, le=10000)
    assets_base_url: str                     # D56: GET /v2/assets only


class PriceMeasurement(_Strict):
    close_check_threshold_pct: float = Field(gt=0)


class PricesConfig(_Strict):
    alpaca: AlpacaSettings
    measurement: PriceMeasurement

    @classmethod
    def load(cls, path: Path) -> "PricesConfig":
        return cls.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


class AlpacaError(Exception):
    """Alpaca refused or failed a request after the allowed retries (the message never contains a key)."""


@dataclass(frozen=True)
class Bar:
    ticker: str
    session: dt.date
    open: Optional[float]
    high: Optional[float]
    low: Optional[float]
    close: Optional[float]
    volume: Optional[float]


@dataclass(frozen=True)
class Split:
    ticker: str
    kind: str                            # forward_split | reverse_split
    ex_date: dt.date
    new_rate: float
    old_rate: float

    @property
    def price_factor(self) -> float:
        """Multiply a price from on or after the ex-date by this to compare it with one from before."""
        return self.new_rate / self.old_rate


@dataclass(frozen=True)
class Asset:
    symbol: str
    name: str
    exchange: str
    status: str                          # active | inactive (delisted or renamed)
    asset_class: str
    tradable: bool
    shortable: bool = False              # Alpaca lends it for short sales today (D65)
    easy_to_borrow: bool = False         # on Alpaca's easy-to-borrow list today (D65)


@dataclass(frozen=True)
class NewsItem:
    id: int
    headline: str
    created_at: dt.datetime              # when Alpaca's source published it (UTC as given, kept with its offset)
    updated_at: Optional[dt.datetime]
    symbols: tuple[str, ...]
    source: str
    author: str
    summary: str
    content: str
    url: str


@dataclass
class BarsResult:
    bars: dict[tuple[str, dt.date], Bar] = field(default_factory=dict)
    requests: int = 0
    failed: list[str] = field(default_factory=list)       # tickers of chunks whose request failed
    errors: list[str] = field(default_factory=list)


def session_date(stamp: str) -> dt.date:
    """A daily bar's RFC-3339 timestamp -> its New York date (Alpaca truncates daily bars to the New York day)."""
    t = dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError(f"bar timestamp without a zone: {stamp!r}")
    return t.astimezone(NY).date()


class AlpacaBars:
    name = SOURCE

    def __init__(self, key_id: str, secret: str, settings: AlpacaSettings, web_log: WebLog | None = None,
                 transport: Any = None, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep, now: Callable[[], dt.datetime] | None = None) -> None:
        if not key_id or not secret:
            raise ValueError("Alpaca needs both keys")
        self.s = settings
        self.log = web_log or WebLog(None)
        self.clock, self.sleep = clock, sleep
        self._now = now or (lambda: dt.datetime.now(dt.timezone.utc))
        self._last = -1e9
        headers = {"APCA-API-KEY-ID": key_id, "APCA-API-SECRET-KEY": secret, "Accept": "application/json"}
        self._client = httpx.Client(base_url=settings.base_url.rstrip("/"), timeout=settings.timeout_s,
                                    headers=headers, transport=transport)
        self._assets_client = httpx.Client(base_url=settings.assets_base_url.rstrip("/"), timeout=60,
                                           headers=headers, transport=transport)

    @classmethod
    def from_env(cls, settings: AlpacaSettings, environ: Mapping[str, str], **kw: Any) -> "AlpacaBars | None":
        """None when the keys are not set (the company then runs on Finviz closes only, as before D47)."""
        key_id, secret = environ.get(settings.key_id_env, ""), environ.get(settings.secret_env, "")
        return cls(key_id, secret, settings, **kw) if key_id and secret else None

    # ------------------------------------------------------------------ public
    def daily_bars(self, tickers: Iterable[str], start: dt.date, end: dt.date) -> BarsResult:
        """Raw daily bars of `tickers` for the sessions start..end (New York dates, inclusive)."""
        tickers = sorted({t.upper() for t in tickers})
        out = BarsResult()
        lo, hi = self._window(start, end)
        if hi <= lo:
            out.errors.append(f"no completed SIP data yet for {start}..{end} (the free plan needs an end 15 minutes ago)")
            return out
        for i in range(0, len(tickers), self.s.symbols_per_request):
            chunk = tickers[i:i + self.s.symbols_per_request]
            params: dict[str, Any] = {"symbols": ",".join(chunk), "timeframe": "1Day", "start": _rfc(lo),
                                      "end": _rfc(hi), "adjustment": self.s.adjustment, "feed": self.s.feed,
                                      "limit": self.s.page_limit, "sort": "asc"}
            try:
                for page in self._pages("/v2/stocks/bars", params, out):
                    for sym, rows in (page.get("bars") or {}).items():
                        for r in rows or []:
                            bar = _bar(sym, r)
                            if start <= bar.session <= end:
                                out.bars[(bar.ticker, bar.session)] = bar
            except AlpacaError as e:
                out.failed += chunk
                out.errors.append(f"{','.join(chunk)}: {e}")
        return out

    def splits(self, tickers: Iterable[str], start: dt.date, end: dt.date) -> tuple[list[Split], int, list[str]]:
        """Forward and reverse splits with an ex-date in start..end."""
        tickers = sorted({t.upper() for t in tickers})
        found: list[Split] = []
        errors: list[str] = []
        counter = BarsResult()
        for i in range(0, len(tickers), self.s.symbols_per_request):
            chunk = tickers[i:i + self.s.symbols_per_request]
            params: dict[str, Any] = {"symbols": ",".join(chunk), "types": "forward_split,reverse_split",
                                      "start": start.isoformat(), "end": end.isoformat(), "limit": 1000}
            try:
                for page in self._pages("/v1/corporate-actions", params, counter):
                    actions = page.get("corporate_actions") or {}
                    for key, kind in (("forward_splits", "forward_split"), ("reverse_splits", "reverse_split")):
                        for a in actions.get(key) or []:
                            found.append(Split(ticker=str(a["symbol"]).upper(), kind=kind,
                                               ex_date=dt.date.fromisoformat(a["ex_date"]),
                                               new_rate=float(a["new_rate"]), old_rate=float(a["old_rate"])))
            except (AlpacaError, KeyError, ValueError, TypeError) as e:
                errors.append(f"splits {','.join(chunk)}: {type(e).__name__}: {e}")
        return found, counter.requests, errors

    def news(self, tickers: Iterable[str], start: dt.datetime, end: dt.datetime,
             include_content: bool = True) -> tuple[list[NewsItem], int, list[str]]:
        """Every news item tagged with one of `tickers` and created in start..end (aware datetimes), oldest first ->
        (items, requests, errors). A chunk whose request fails is named in the errors; its items are missing."""
        tickers = sorted({t.upper() for t in tickers})
        counter = BarsResult()
        items: dict[int, NewsItem] = {}
        errors: list[str] = []
        for i in range(0, len(tickers), self.s.symbols_per_request):
            chunk = tickers[i:i + self.s.symbols_per_request]
            params: dict[str, Any] = {"symbols": ",".join(chunk), "start": _rfc(start), "end": _rfc(end),
                                      "limit": NEWS_PAGE, "sort": "asc",
                                      "include_content": "true" if include_content else "false"}
            try:
                for page in self._pages(NEWS_PATH, params, counter):
                    for r in page.get("news") or []:
                        item = _news(r)
                        items[item.id] = item
            except (AlpacaError, KeyError, ValueError, TypeError) as e:
                errors.append(f"news {','.join(chunk)}: {type(e).__name__}: {e}")
        return sorted(items.values(), key=lambda n: (n.created_at, n.id)), counter.requests, errors

    def assets(self, status: str) -> tuple[list[Asset], int]:
        """Every US equity with this status (active | inactive) from the read-only asset list (D56) -> (assets,
        requests)."""
        if status not in ("active", "inactive"):
            raise ValueError(f"asset status must be active or inactive, not {status!r}")
        counter = BarsResult()
        rows = self._get(ASSETS_PATH, {"status": status, "asset_class": "us_equity"}, counter,
                         client=self._assets_client, base_url=self.s.assets_base_url)
        if not isinstance(rows, list):
            raise AlpacaError(f"the asset list is not a list: {type(rows).__name__}")
        return [Asset(symbol=str(r.get("symbol", "")).upper(), name=str(r.get("name") or ""),
                      exchange=str(r.get("exchange") or ""), status=str(r.get("status") or ""),
                      asset_class=str(r.get("class") or ""), tradable=bool(r.get("tradable")),
                      shortable=bool(r.get("shortable")), easy_to_borrow=bool(r.get("easy_to_borrow")))
                for r in rows], counter.requests

    def close(self) -> None:
        self._client.close()
        self._assets_client.close()

    # ------------------------------------------------------------------ internals
    def _window(self, start: dt.date, end: dt.date) -> tuple[dt.datetime, dt.datetime]:
        lo = dt.datetime.combine(start, dt.time(0, 0), NY)
        hi = dt.datetime.combine(end + dt.timedelta(days=1), dt.time(0, 0), NY)
        return lo, min(hi, self._now().astimezone(NY) - SIP_DELAY)

    def _pages(self, path: str, params: dict[str, Any], counter: BarsResult):
        token = None
        while True:
            q = dict(params, **({"page_token": token} if token else {}))
            data = self._get(path, q, counter)
            yield data
            token = data.get("next_page_token")
            if not token:
                return

    def _get(self, path: str, params: dict[str, Any], counter: BarsResult, client: Any = None,
             base_url: str | None = None) -> Any:
        attempt = 0
        client = client or self._client
        while True:
            wait = self._last + self.s.min_delay_s - self.clock()
            if wait > 0:
                self.sleep(wait)
            t0 = self.clock()
            url = f"{(base_url or self.s.base_url).rstrip('/')}{path}"
            try:
                r = client.get(path, params=params)
            except httpx.HTTPError as e:
                self._last = self.clock()
                counter.requests += 1
                self.log.write(url, "ERR", "alpaca", self._last - t0, f"{type(e).__name__}")
                if attempt >= self.s.retries:
                    raise AlpacaError(f"network error: {type(e).__name__}: {e}") from None
                self.sleep(self._backoff(attempt))
                attempt += 1
                continue
            self._last = self.clock()
            counter.requests += 1
            self.log.write(url, r.status_code, "alpaca", self._last - t0,
                           f"{params.get('symbols', '')[:120]} {params.get('start', '')}..{params.get('end', '')}")
            if r.status_code == 200:
                try:
                    return r.json()
                except ValueError as e:
                    raise AlpacaError(f"response is not JSON: {e}") from None
            if r.status_code in (429,) or r.status_code >= 500:
                if attempt >= self.s.retries:
                    raise AlpacaError(f"HTTP {r.status_code} after {attempt + 1} attempts")
                retry_after = r.headers.get("retry-after")
                self.sleep(float(retry_after) if retry_after and retry_after.isdigit() else self._backoff(attempt))
                attempt += 1
                continue
            if r.status_code in (401, 403):
                raise AlpacaError(f"HTTP {r.status_code}: the keys were refused or the plan does not cover this request "
                                  f"({_message(r)})")
            raise AlpacaError(f"HTTP {r.status_code}: {_message(r)}")

    def _backoff(self, attempt: int) -> float:
        b = self.s.backoff_s or [2.0]
        return b[min(attempt, len(b) - 1)]


def mock_transport(responder: Callable[[str, dict[str, str], dict[str, str]], tuple[int, Any, dict | None]]) -> Any:
    """Fake transport for tests: responder(path, query, headers) -> (status, JSON body, headers)."""
    from urllib.parse import parse_qs

    def handler(request: httpx.Request) -> httpx.Response:
        query = {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}
        status, body, headers = responder(request.url.path, query, dict(request.headers))
        return httpx.Response(status, json=body, headers=headers or {})
    return httpx.MockTransport(handler)


def _rfc(t: dt.datetime) -> str:
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _num(v: Any) -> Optional[float]:
    return None if v is None else float(v)


def _bar(symbol: str, r: dict) -> Bar:
    return Bar(ticker=symbol.upper(), session=session_date(r["t"]), open=_num(r.get("o")), high=_num(r.get("h")),
               low=_num(r.get("l")), close=_num(r.get("c")), volume=_num(r.get("v")))


def _message(r: httpx.Response) -> str:
    try:
        body = r.json()
        return str(body.get("message") or body)[:200]
    except ValueError:
        return r.text[:200]


def _when(value: Any) -> Optional[dt.datetime]:
    if not value:
        return None
    t = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def _news(r: dict) -> NewsItem:
    created = _when(r.get("created_at"))
    if created is None:
        raise ValueError(f"news item {r.get('id')} has no created_at")
    return NewsItem(id=int(r["id"]), headline=str(r.get("headline") or ""), created_at=created,
                    updated_at=_when(r.get("updated_at")),
                    symbols=tuple(str(s).upper() for s in r.get("symbols") or []), source=str(r.get("source") or ""),
                    author=str(r.get("author") or ""), summary=str(r.get("summary") or ""),
                    content=str(r.get("content") or ""), url=str(r.get("url") or ""))
