"""One-off check of what the screener's price columns mean before the open (docs/versions/v0.md §6.2).

Three page loads: one screener page with the price-bar columns for SPY + two liquid stocks, and the quote pages of
SPY and the first stock, which label the regular-session price separately from the extended-hours price. The
comparison shows whether Open/High/Low/Price/Volume refer to the last completed session or to the pre-market, and
whether Prev Close is the last completed session's close. A person confirms the result against a public chart.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from company.core.clock import NY

TICKERS = ("SPY", "MSFT", "AAPL")
QUOTES = ("SPY", "MSFT")
WINDOW = (dt.time(7, 0), dt.time(9, 15))


def in_window(now: dt.datetime, calendar: Any) -> bool:
    t = now.astimezone(NY)
    return calendar.is_trading_day(t.date()) and WINDOW[0] <= t.time() < WINDOW[1]


def _same(a: Any, b: Any) -> bool:
    return a is not None and b is not None and abs(float(a) - float(b)) < 0.005


def verify(gw: Any, now: dt.datetime, calendar: Any) -> dict[str, Any]:
    bars = gw.price_bars(list(TICKERS))
    out: dict[str, Any] = {"checked_at": now.astimezone(NY).isoformat(),
                           "last_completed_session": calendar.last_completed_session(now).isoformat(),
                           "requests_used": bars.meta.requests_used, "tickers": {}, "errors": list(bars.errors)}
    screener = {r.ticker: r.model_dump(mode="json") for r in bars.rows}
    for t in QUOTES:
        q = gw.get_quote(t)
        out["requests_used"] += q.meta.requests_used
        h, s = q.header.model_dump(mode="json"), q.snapshot.model_dump(mode="json")
        sc = screener.get(t, {})
        out["tickers"][t] = {
            "screener": sc,
            "quote": {"price": h.get("price"), "price_datetime": h.get("price_datetime"),
                      "price_session": h.get("price_session"), "ext_price": h.get("ext_price"),
                      "ext_price_datetime": h.get("ext_price_datetime"), "prev_close": s.get("prev_close"),
                      "volume": s.get("volume")},
            "findings": {
                "prev_close_is_last_regular_close": _same(sc.get("prev_close"), h.get("price")),
                "price_is_last_regular_close": _same(sc.get("price"), h.get("price")),
                "price_is_extended_hours_price": _same(sc.get("price"), h.get("ext_price")),
                "volume_is_last_session_volume": sc.get("volume") is not None and s.get("volume") is not None
                and int(sc["volume"]) == int(s["volume"])},
        }
    for t in TICKERS:
        if t not in QUOTES:
            out["tickers"][t] = {"screener": screener.get(t, {})}
    out["missing"] = bars.missing_tickers + bars.failed_tickers
    return out


def report(d: dict[str, Any]) -> str:
    lines = [f"verify-prices at {d['checked_at']} (last completed session {d['last_completed_session']}), "
             f"{d['requests_used']} page loads"]
    for t, v in d["tickers"].items():
        sc = v["screener"]
        lines.append(f"  {t} screener: open {sc.get('open_price')} high {sc.get('high_price')} low {sc.get('low_price')} "
                     f"price {sc.get('price')} prev_close {sc.get('prev_close')} volume {sc.get('volume')}")
        if "quote" in v:
            q = v["quote"]
            lines.append(f"  {t} quote:    price {q['price']} at {q['price_datetime']} ({q['price_session']}), "
                         f"ext {q['ext_price']} at {q['ext_price_datetime']}, prev_close {q['prev_close']}, "
                         f"volume {q['volume']}")
            lines.append("  " + t + " findings: " + ", ".join(f"{k}={'yes' if ok else 'no'}"
                                                            for k, ok in v["findings"].items()))
    if d["missing"] or d["errors"]:
        lines.append(f"  PROBLEMS: missing {d['missing']}, errors {d['errors']}")
    return "\n".join(lines)
