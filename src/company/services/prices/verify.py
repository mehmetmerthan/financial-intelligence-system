"""One-off check of what the screener's price columns show before the open (docs/versions/v0.md §6.2).

Three page loads: one screener page with the price-bar columns (Open, High, Low, Price, Prev Close, Change, Volume)
for SPY, a liquid large cap (MSFT) and a thinly traded small cap (KOSS), and the quote pages of MSFT and KOSS, which
show the regular-session price and the extended-hours price separately with their timestamps.

The output is raw and uninterpreted: values as the gateway parsed them (catalog keys; percent values in percent
points), the capture time in New York, and each page's fetch time. People compare it with official data for the last
session; no conclusion is drawn here.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from company.core.clock import NY

TICKERS = ("SPY", "MSFT", "KOSS")
QUOTES = ("MSFT", "KOSS")
WINDOW = (dt.time(7, 0), dt.time(9, 15))
HEADER_FIELDS = ("price_label", "price", "price_datetime", "change_usd", "change_pct", "ext_price_label", "ext_price",
                 "ext_price_datetime", "ext_change_usd", "ext_change_pct")
SNAPSHOT_FIELDS = ("prev_close", "price", "change_pct", "volume", "avg_volume", "rel_volume")
SCREENER_FIELDS = ("open_price", "high_price", "low_price", "price", "prev_close", "change_pct", "volume")


def in_window(now: dt.datetime, calendar: Any) -> bool:
    t = now.astimezone(NY)
    return calendar.is_trading_day(t.date()) and WINDOW[0] <= t.time() < WINDOW[1]


def _page(meta: Any) -> dict[str, Any]:
    return {"urls": list(meta.source_urls), "fetched_at": meta.fetched_at.astimezone(NY).isoformat()
            if meta.fetched_at else None, "from_cache": meta.from_cache, "page_loads": meta.requests_used,
            "notes": list(meta.notes)}


def verify(gw: Any, now: dt.datetime) -> dict[str, Any]:
    bars = gw.price_bars(list(TICKERS))
    rows = {r.ticker: r.model_dump(mode="json") for r in bars.rows}
    out: dict[str, Any] = {
        "captured_at_ny": now.astimezone(NY).isoformat(),
        "screener": {**_page(bars.meta),
                     "rows": {t: {k: rows.get(t, {}).get(k) for k in SCREENER_FIELDS} for t in TICKERS},
                     "missing_tickers": bars.missing_tickers, "failed_tickers": bars.failed_tickers,
                     "errors": list(bars.errors)},
        "quotes": {}}
    for t in QUOTES:
        q = gw.get_quote(t)
        h, s = q.header.model_dump(mode="json"), q.snapshot.model_dump(mode="json")
        out["quotes"][t] = {**_page(q.meta), "header": {k: h.get(k) for k in HEADER_FIELDS},
                            "snapshot": {k: s.get(k) for k in SNAPSHOT_FIELDS},
                            "computed_price_session": h.get("price_session")}
    out["page_loads"] = bars.meta.requests_used + sum(q["page_loads"] for q in out["quotes"].values())
    return out


def report(d: dict[str, Any]) -> str:
    sc = d["screener"]
    lines = [f"verify-prices — captured {d['captured_at_ny']} (New York), {d['page_loads']} page loads",
             "Values as parsed by the gateway; percent values in percent points; no interpretation.", "",
             f"Screener page (fetched {sc['fetched_at']}, from cache: {sc['from_cache']}):",
             "  ticker  " + "  ".join(f"{k:>12}" for k in SCREENER_FIELDS)]
    for t, row in sc["rows"].items():
        lines.append(f"  {t:<6}  " + "  ".join(f"{str(row[k]):>12}" for k in SCREENER_FIELDS))
    for t, q in d["quotes"].items():
        lines += ["", f"Quote page {t} (fetched {q['fetched_at']}, from cache: {q['from_cache']}):"]
        lines += [f"  header.{k}: {v}" for k, v in q["header"].items()]
        lines += [f"  snapshot.{k}: {v}" for k, v in q["snapshot"].items()]
        lines.append(f"  price_session (computed by the gateway from the fetch time, not shown by Finviz): "
                     f"{q['computed_price_session']}")
    problems = sc["missing_tickers"] + sc["failed_tickers"] + sc["errors"]
    if problems:
        lines += ["", f"PROBLEMS: missing {sc['missing_tickers']}, failed {sc['failed_tickers']}, "
                      f"errors {sc['errors']}"]
    return "\n".join(lines)
