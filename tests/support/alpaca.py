"""A fake Alpaca market-data API for offline tests (D47): daily bars, splits, news (D62), paging, failures."""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from company.services.prices.alpaca import AlpacaBars, PricesConfig, mock_transport, session_date

ROOT = Path(__file__).resolve().parents[2]
KEY_ID, SECRET = "test-key-id", "test-secret-value"
NY = ZoneInfo("America/New_York")


def bar_stamp(d: dt.date) -> str:
    """Alpaca stamps a daily bar with midnight New York, written in UTC (04:00Z in summer, 05:00Z in winter)."""
    return dt.datetime.combine(d, dt.time(0, 0), NY).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeAlpaca:
    """bars: {(ticker, date): (open, close) or (open, high, low, close[, volume])};
    splits: [(ticker, kind, ex_date, new_rate, old_rate)]; news: Alpaca's news items as dicts (test values)."""

    def __init__(self, bars: dict[tuple[str, dt.date], tuple[float, float]] | None = None,
                 splits: list[tuple[str, str, dt.date, float, float]] | None = None, page_size: int | None = None,
                 statuses: list[int] | None = None, fail_symbols: set[str] | None = None,
                 news: list[dict[str, Any]] | None = None) -> None:
        self.bars = dict(bars or {})
        self.news = list(news or [])
        self.splits = list(splits or [])
        self.page_size = page_size
        self.statuses = list(statuses or [])        # forced statuses for the next requests (e.g. [429])
        self.fail_symbols = set(fail_symbols or ())
        self.requests: list[tuple[str, dict[str, str]]] = []
        self.headers: list[dict[str, str]] = []

    def __call__(self, path: str, params: dict[str, str], headers: dict[str, str]) -> tuple[int, Any, None]:
        self.requests.append((path, params))
        self.headers.append(headers)
        if self.statuses:
            return self.statuses.pop(0), {"message": "forced"}, None
        if headers.get("apca-api-key-id") != KEY_ID or headers.get("apca-api-secret-key") != SECRET:
            return 401, {"message": "unauthorized."}, None
        symbols = params.get("symbols", "").split(",")
        if self.fail_symbols & set(symbols):
            return 500, {"message": "boom"}, None
        if path == "/v2/stocks/bars":
            return self._bars(params, symbols)
        if path == "/v1beta1/news":
            return self._news(params, set(symbols))
        if path == "/v1/corporate-actions":
            fwd = [self._split(s) for s in self.splits if s[0] in symbols and s[1] == "forward_split"]
            rev = [self._split(s) for s in self.splits if s[0] in symbols and s[1] == "reverse_split"]
            return 200, {"corporate_actions": {"forward_splits": fwd, "reverse_splits": rev},
                         "next_page_token": None}, None
        return 404, {"message": "not found"}, None

    def _news(self, params: dict[str, str], symbols: set[str]) -> tuple[int, Any, None]:
        when = lambda v: dt.datetime.fromisoformat(v.replace("Z", "+00:00"))       # noqa: E731
        lo, hi = when(params["start"]), when(params["end"])
        rows = sorted((n for n in self.news if set(n["symbols"]) & symbols and lo <= when(n["created_at"]) <= hi),
                      key=lambda n: (n["created_at"], n["id"]))
        offset = int(params.get("page_token") or 0)
        size = min(self.page_size or 50, int(params.get("limit") or 10))
        nxt = str(offset + size) if offset + size < len(rows) else None
        return 200, {"news": rows[offset:offset + size], "next_page_token": nxt}, None

    @staticmethod
    def _split(s: tuple) -> dict[str, Any]:
        ticker, _kind, ex, new, old = s
        return {"id": f"{ticker}-{ex}", "symbol": ticker, "cusip": "000000000", "new_rate": new, "old_rate": old,
                "process_date": ex.isoformat(), "ex_date": ex.isoformat()}

    def _bars(self, params: dict[str, str], symbols: list[str]) -> tuple[int, Any, None]:
        lo = session_date(params["start"])
        hi = dt.datetime.fromisoformat(params["end"].replace("Z", "+00:00"))
        rows = []
        for (t, d), values in sorted(self.bars.items()):
            if len(values) == 2:
                o, c = values
                h, lo_, v = max(o, c), min(o, c), 1000
            else:
                o, h, lo_, c, v = (*values, 1000)[:5]
            stamp = dt.datetime.fromisoformat(bar_stamp(d).replace("Z", "+00:00"))
            if t in symbols and d >= lo and stamp < hi:
                rows.append((t, {"t": bar_stamp(d), "o": o, "h": h, "l": lo_, "c": c, "v": v,
                                 "n": 10, "vw": (o + c) / 2}))
        offset = int(params.get("page_token") or 0)
        size = self.page_size or len(rows) or 1
        out: dict[str, list] = {}
        for t, r in rows[offset:offset + size]:
            out.setdefault(t, []).append(r)
        nxt = str(offset + size) if offset + size < len(rows) else None
        return 200, {"bars": out, "next_page_token": nxt, "currency": "USD"}, None


def settings(**update: Any):
    s = PricesConfig.load(ROOT / "config" / "prices.yaml").alpaca
    return s.model_copy(update=update) if update else s


def alpaca_client(fake: FakeAlpaca, now: Any, web_log: Any = None, key_id: str = KEY_ID,
                  secret: str = SECRET, **update: Any) -> AlpacaBars:
    """`now`: a datetime, or a callable such as a FakeClock's now (the SIP 15-minute rule follows it)."""
    clock = {"t": 0.0}

    def sleep(s: float) -> None:
        clock["t"] += s

    return AlpacaBars(key_id, secret, settings(**update), web_log=web_log, transport=mock_transport(fake),
                      clock=lambda: clock["t"], sleep=sleep, now=now if callable(now) else (lambda: now))
