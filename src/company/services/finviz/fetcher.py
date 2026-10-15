"""The only module that talks HTTP to Finviz.

- One request at a time across processes: a file lock plus a minimum delay since the last request (gateway
  state file and the last line of logs/requests.log, so mapping scripts are respected too).
- Parsed-result cache by page URL (owner decision 2026-10-07): the page-level parser runs in memory and only its
  result (visible display strings) is written to data/cache/; raw HTML never touches disk here.
- Retries only for network errors and HTTP 5xx; 403 / 429 / CAPTCHA -> BlockedError at once and a circuit
  breaker that refuses Finviz requests for the cooldown. Cached results are still served while it is open.
- Finviz-hosted article pages (`kind="article"`, decision D46) have their own rule: no retries, and a 403 / 429 /
  CAPTCHA stops article pages for the rest of the New York day (ArticleBlockedError) without opening the circuit
  breaker, so an article page can never stop a run.
- Daily request cap (America/New_York day). Every request is appended to logs/requests.log (source=gateway).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urljoin, urlparse
from zoneinfo import ZoneInfo

import filelock
import httpx

from .errors import ArticleBlockedError, BlockedError, CapExceededError, FetchError

SOURCE = "gateway"
LOG_HEADER = "timestamp\turl\tstatus\tsource\tnote"
DEFAULT_BASE_URL = "https://finviz.com"
# Same markers as scripts/mapping/http_test.py (checked in the first 20,000 characters of the body).
CHALLENGE_MARKERS = ("cf-chl", "challenge-platform", "captcha", "Just a moment...", "Attention Required")
REDIRECTS = (301, 302, 303, 307, 308)
CACHE_MAX_AGE_SECONDS = 86400  # cache files older than this are deleted when a new entry is written


@dataclass
class FetcherSettings:
    request_log: Path
    state_path: Path
    lock_path: Path
    cache_dir: Path
    base_url: str = DEFAULT_BASE_URL
    user_agent: str = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36")
    timezone: str = "America/New_York"
    connect_timeout: float = 10
    read_timeout: float = 30
    min_delay: float = 4
    lock_timeout: float = 300
    retries: int = 2
    backoff: list[float] = field(default_factory=lambda: [2.0, 6.0])
    cooldown_minutes: float = 30
    daily_cap: int = 500
    max_redirects: int = 3


@dataclass
class FetchResult:
    data: Any
    url: str
    fetched_at: dt.datetime
    from_cache: bool
    requests_used: int
    notes: list[str] = field(default_factory=list)


class SimulatedNetworkError(Exception):
    """Raised by a test responder to simulate a network failure (see mock_transport)."""


def mock_transport(responder: Callable[[str], tuple[int, str, dict | None]]):
    """Fake transport for tests: responder(url) -> (status, body, headers); raise SimulatedNetworkError to fail."""
    def handler(request):
        try:
            status, body, headers = responder(str(request.url))
        except SimulatedNetworkError as e:
            raise httpx.ConnectError(str(e), request=request) from None
        return httpx.Response(status, text=body, headers=headers or {})
    return httpx.MockTransport(handler)


class Fetcher:
    def __init__(self, settings: FetcherSettings, transport=None, clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.s = settings
        self.clock, self.sleep = clock, sleep
        self.tz = ZoneInfo(settings.timezone)
        self.base_url = settings.base_url.rstrip("/")
        self.host = urlparse(self.base_url).hostname or ""
        self._client = httpx.Client(
            headers={"User-Agent": settings.user_agent,
                     "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                     "Accept-Language": "en-US,en;q=0.9"},
            timeout=httpx.Timeout(settings.read_timeout, connect=settings.connect_timeout),
            follow_redirects=False, transport=transport)
        for p in (settings.state_path, settings.lock_path, settings.request_log):
            p.parent.mkdir(parents=True, exist_ok=True)
        settings.cache_dir.mkdir(parents=True, exist_ok=True)
        self._lock = filelock.FileLock(str(settings.lock_path), timeout=settings.lock_timeout)

    # ------------------------------------------------------------------ public
    def absolute(self, url: str) -> str:
        if url.startswith(("http://", "https://")):
            if (urlparse(url).hostname or "").removeprefix("www.") != self.host.removeprefix("www."):
                raise FetchError("refusing a non-Finviz URL", url)
            return url
        return self.base_url + "/" + url.lstrip("/")

    def now(self) -> dt.datetime:
        return dt.datetime.fromtimestamp(self.clock(), self.tz)

    def is_news_link(self, link: str) -> bool:
        """A Finviz-hosted article link as listed in a quote page's news table (/news/<id>/<slug>)."""
        if not link:
            return False
        if link.startswith(("http://", "https://")):
            if (urlparse(link).hostname or "").removeprefix("www.") != self.host.removeprefix("www."):
                return False
            link = urlparse(link).path
        return bool(re.match(r"^/news/\d+/", link))

    def get(self, url: str, parse: Callable[[str, str, dt.datetime], Any], parser_id: str, ttl: float,
            note: str = "", kind: str = "page") -> FetchResult:
        """Cached parsed result for `url`, else one (lock-serialised, delayed, logged) download + parse + cache."""
        url = self.absolute(url)
        key = hashlib.sha256(f"{parser_id}\n{url}".encode()).hexdigest()[:40]
        notes: list[str] = []
        hit = self._cache_get(key, ttl, notes)
        if hit is not None:
            return hit
        try:
            with self._lock:
                hit = self._cache_get(key, ttl, notes)  # another process may have fetched it meanwhile
                if hit is not None:
                    return hit
                if kind == "article":
                    self._article_gate(url)
                text, final_url, used, fetched_at = self._download(url, note, kind)
                data = parse(text, final_url, fetched_at)  # ParseError propagates; nothing is cached then
                self._cache_put(key, url, parser_id, fetched_at, data)
        except filelock.Timeout:
            raise FetchError(f"the Finviz request lock ({self.s.lock_path}) was busy for {self.s.lock_timeout} s",
                             url) from None
        return FetchResult(data, url, fetched_at, False, used, notes)

    def status(self) -> dict:
        st = self._state()
        now = self.clock()
        day = self.now().date().isoformat()
        open_ = st.get("breaker_until", 0) > now
        articles_blocked = st.get("articles_blocked_day") == day
        return {"day": day, "requests_today": st.get("requests_today", 0) if st.get("day") == day else 0,
                "daily_cap": self.s.daily_cap, "breaker_open": open_,
                "breaker_until": self._iso(st["breaker_until"]) if open_ else None,
                "breaker_reason": st.get("breaker_reason") if open_ else None,
                "articles_blocked": articles_blocked,
                "articles_blocked_reason": st.get("articles_blocked_reason") if articles_blocked else None}

    # ------------------------------------------------------------------ download
    def _article_gate(self, url: str) -> None:
        st = self._state()
        if st.get("articles_blocked_day") == self.now().date().isoformat():
            raise ArticleBlockedError(st.get("articles_blocked_reason") or "blocked earlier today", url)

    def _block_articles(self, reason: str) -> None:
        st = self._state()
        st["articles_blocked_day"] = self.now().date().isoformat()
        st["articles_blocked_reason"] = reason
        self._save_state(st)

    def _download(self, url: str, note: str, kind: str = "page") -> tuple[str, str, int, dt.datetime]:
        used, attempt, hops, cur = 0, 0, 0, url
        retries = 0 if kind == "article" else self.s.retries
        while True:
            self._gate(cur)
            try:
                resp = self._client.get(cur)
            except httpx.HTTPError as e:
                used += 1
                self._record(cur, "ERR", f"{note} network error {type(e).__name__}".strip())
                if attempt >= retries:
                    raise FetchError(f"network error after {attempt + 1} attempts: {type(e).__name__}: {e}", url) from None
                self.sleep(self._backoff(attempt))
                attempt += 1
                continue
            used += 1
            fetched_at = self.now()
            body = resp.text
            marker = next((m for m in CHALLENGE_MARKERS if m in body[:20000]), None)
            self._record(cur, resp.status_code, (note + (f" challenge marker {marker!r}" if marker else "")).strip())
            if resp.status_code in (403, 429) or marker:
                reason = f"HTTP {resp.status_code}" + (f" with challenge marker {marker!r}" if marker else "")
                if kind == "article":            # D46: stop article pages for the day; the breaker stays closed
                    self._block_articles(reason)
                    raise ArticleBlockedError(reason, cur)
                raise BlockedError(reason, self._open_breaker(reason), cur)
            if resp.status_code >= 500:
                if attempt >= retries:
                    raise FetchError(f"HTTP {resp.status_code} after {attempt + 1} attempts", url, resp.status_code)
                self.sleep(self._backoff(attempt))
                attempt += 1
                continue
            if resp.status_code in REDIRECTS:
                nxt = urljoin(cur, resp.headers.get("location", ""))
                hops += 1
                if (urlparse(nxt).hostname or "").removeprefix("www.") != self.host.removeprefix("www."):
                    raise FetchError(f"redirect to another host: {nxt}", url, resp.status_code)
                if hops > self.s.max_redirects:
                    raise FetchError(f"more than {self.s.max_redirects} redirects", url, resp.status_code)
                cur = nxt
                continue
            if resp.status_code != 200:
                raise FetchError(f"HTTP {resp.status_code}", cur, resp.status_code)
            return body, cur, used, fetched_at

    def _backoff(self, attempt: int) -> float:
        b = self.s.backoff or [2.0]
        return b[min(attempt, len(b) - 1)]

    def _gate(self, url: str) -> None:
        """Before every request (lock held): circuit breaker, daily cap, minimum delay."""
        st = self._state()
        now = self.clock()
        if st.get("breaker_until", 0) > now:
            raise BlockedError(st.get("breaker_reason") or "circuit breaker open", self._iso(st["breaker_until"]), url)
        day = self.now().date().isoformat()
        count = st.get("requests_today", 0) if st.get("day") == day else 0
        if count >= self.s.daily_cap:
            raise CapExceededError("daily_requests", self.s.daily_cap, count,
                                   f"daily request cap reached ({count} of {self.s.daily_cap}) for {day} "
                                   f"({self.s.timezone}); it resets at midnight there")
        last = max(st.get("last_request_at", 0), self._last_log_epoch())
        wait = last + self.s.min_delay - now
        if wait > 0:
            self.sleep(wait)

    def _record(self, url: str, status: int | str, note: str) -> None:
        now = self.clock()
        st = self._state()
        day = self.now().date().isoformat()
        st["requests_today"] = (st.get("requests_today", 0) if st.get("day") == day else 0) + 1
        st["day"], st["last_request_at"] = day, now
        self._save_state(st)
        new = not self.s.request_log.exists()
        stamp = dt.datetime.fromtimestamp(now).astimezone().isoformat(timespec="seconds")
        with self.s.request_log.open("a", encoding="utf-8") as fh:
            if new:
                fh.write(LOG_HEADER + "\n")
            fh.write(f"{stamp}\t{url}\t{status}\t{SOURCE}\t{note.replace(chr(9), ' ').replace(chr(10), ' ')}\n")

    def _open_breaker(self, reason: str) -> str:
        st = self._state()
        st["breaker_until"] = self.clock() + self.s.cooldown_minutes * 60
        st["breaker_reason"] = reason
        self._save_state(st)
        return self._iso(st["breaker_until"])

    def _iso(self, epoch: float) -> str:
        return dt.datetime.fromtimestamp(epoch, self.tz).isoformat(timespec="seconds")

    def _last_log_epoch(self) -> float:
        p = self.s.request_log
        if not p.exists():
            return 0.0
        with p.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - 4096))
            lines = [x for x in fh.read().decode("utf-8", "replace").splitlines() if x.strip() and x != LOG_HEADER]
        if not lines:
            return 0.0
        try:
            return dt.datetime.fromisoformat(lines[-1].split("\t", 1)[0]).timestamp()
        except ValueError:
            return 0.0  # a partial last line (another writer mid-append) holds no timestamp yet

    # ------------------------------------------------------------------ state and cache files
    def _state(self) -> dict:
        p = self.s.state_path
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

    def _save_state(self, st: dict) -> None:
        tmp = self.s.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(st, indent=2), encoding="utf-8")
        os.replace(tmp, self.s.state_path)

    def _cache_get(self, key: str, ttl: float, notes: list[str]) -> FetchResult | None:
        p = self.s.cache_dir / f"{key}.json"
        if not p.exists():
            return None
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            p.unlink()
            notes.append(f"corrupt cache entry {p.name} discarded")
            return None
        if self.clock() - rec["fetched_epoch"] > ttl:
            return None
        return FetchResult(rec["data"], rec["url"], dt.datetime.fromisoformat(rec["fetched_at"]), True, 0, notes)

    def _cache_put(self, key: str, url: str, parser_id: str, fetched_at: dt.datetime, data: Any) -> None:
        d = self.s.cache_dir
        now = self.clock()
        for old in d.glob("*.json"):
            if now - old.stat().st_mtime > CACHE_MAX_AGE_SECONDS:
                old.unlink()
        tmp = d / f"{key}.tmp"
        tmp.write_text(json.dumps({"url": url, "parser": parser_id, "fetched_at": fetched_at.isoformat(),
                                   "fetched_epoch": fetched_at.timestamp(), "data": data}, ensure_ascii=False),
                       encoding="utf-8")
        os.replace(tmp, d / f"{key}.json")
