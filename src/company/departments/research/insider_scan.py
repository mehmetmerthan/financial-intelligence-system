"""Step 9, the insider book's scan (D63): the day's new paper positions from Finviz's insider page, before the open.

- **The buys:** the page's rows (`/insidertrading?tc=1`, buys only, newest first, one page load) with transaction
  `Buy`, by a director or an officer (core/insider_book.py `is_insider`), a value above zero, traded at most
  `stale_days` before the Form 4 was filed and not after it, and filed on or after the previous session's date and
  before the target session's date. That is the Lab's "new on the first session after its filing date" (D61).
- **The universe** (the Lab's pre-open universe): the previous close at or above the firm's price floor
  (config/finviz_rules.yaml), a `lookback_sessions` average volume of at least `min_avg_volume` and an average dollar
  volume of at most `max_avg_dollar_volume`, from Alpaca's daily bars of the sessions before the target session.
- **One position per ticker and entry session;** a ticker with a position entered in the last `cooldown_sessions`
  sessions gets none (the Lab's rule). The entry is the target session's open; step 2 measures it.
- **When the page does not reach back** to the previous session (more than 200 buys since), the step notes it: some
  buys of that session are missing.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from typing import Any

from sqlalchemy import select

from company.core.clock import NY
from company.core.contracts import InsidersScanned
from company.core.insider_book import InsiderBookSettings, is_insider, is_officer
from company.core.department import RunContext
from company.services.database.tables import InsiderSignalRow


def new_buys(rows: list[dict[str, Any]], previous: dt.date, target: dt.date,
             settings: InsiderBookSettings) -> dict[str, list[dict[str, Any]]]:
    """Ticker -> its buys filed in [previous, target) under the module's rules."""
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        filed: dt.datetime | None = r.get("insider_sec_form4")
        traded: dt.date | None = r.get("insider_trade_date")
        value = r.get("insider_value") or 0
        if r.get("insider_transaction") != "Buy" or not is_insider(r.get("insider_relationship") or ""):
            continue
        if filed is None or traded is None or value <= 0 or not r.get("ticker"):
            continue
        day = filed.astimezone(NY).date()
        if not previous <= day < target:
            continue
        if not day - dt.timedelta(days=settings.stale_days) <= traded <= day:
            continue
        out[str(r["ticker"]).upper()].append(r)
    return out


def universe(bars: dict[tuple[str, dt.date], Any], ticker: str, target: dt.date, floor: float,
             settings: InsiderBookSettings) -> tuple[dict[str, float] | None, str]:
    """The pre-open universe check from the bars before `target` -> (figures, "") or (None, why not)."""
    rows = sorted((d, b) for (t, d), b in bars.items() if t == ticker and d < target and b.close and b.volume)
    if len(rows) < settings.lookback_sessions:
        return None, f"{len(rows)} sessions of bars before {target} (needs {settings.lookback_sessions})"
    window = [b for _, b in rows[-settings.lookback_sessions:]]
    prev = window[-1]
    avg_volume = sum(b.volume for b in window) / len(window)
    avg_dollar = sum(b.close * b.volume for b in window) / len(window)
    if prev.close < floor:
        return None, f"previous close ${prev.close:.2f} under the ${floor:g} floor"
    if avg_volume < settings.min_avg_volume:
        return None, f"average volume {avg_volume:,.0f} under {settings.min_avg_volume:,.0f}"
    if avg_dollar > settings.max_avg_dollar_volume:
        return None, f"average dollar volume ${avg_dollar / 1e6:,.0f}M over ${settings.max_avg_dollar_volume / 1e6:,.0f}M"
    return {"prev_close": prev.close, "avg_volume": avg_volume, "avg_dollar_volume": avg_dollar,
            "prev_dollar_volume": prev.close * prev.volume}, ""


def scan(ctx: RunContext, settings: InsiderBookSettings, floor: float | None, author: str) -> None:
    if not settings.enabled:
        with ctx.transaction(author) as tx:
            tx.publish(InsidersScanned(status="skipped", note="the insider book is off (config/insider_book.yaml)"))
        return
    bars_client = ctx.services.get("bars")
    if bars_client is None:                 # as the Risk step: no source, no step (a run without Alpaca keys)
        with ctx.transaction(author) as tx:
            tx.publish(InsidersScanned(status="skipped", note="the Alpaca keys are not set: the universe cannot be "
                                                              "checked, so no position is recorded"))
        return
    if not floor:
        raise ValueError("config/finviz_rules.yaml has no row bound prev_close.min (the insider book's price floor)")
    target = ctx.plan.target_session
    previous = ctx.calendar.previous_trading_day(target)
    gw = ctx.service("finviz")
    page = ctx.finviz_call(gw.insider_buys)
    rows = page["rows"]
    notes = []
    stamps = [r["insider_sec_form4"] for r in rows if r.get("insider_sec_form4")]
    if len(rows) >= 200 and stamps and min(stamps).astimezone(NY).date() >= previous:
        notes.append(f"the page's 200 buys reach back only to {min(stamps).astimezone(NY):%Y-%m-%d %H:%M}: some buys "
                     f"filed on {previous} may be missing")
    found = new_buys(rows, previous, target, settings)
    with ctx.db.session() as s:
        recent = {t for t, d in s.execute(select(InsiderSignalRow.ticker, InsiderSignalRow.entry_session))
                  if d < target and len(_sessions(ctx, d, target)) <= settings.cooldown_sessions}
        existing = {t for (t,) in s.execute(select(InsiderSignalRow.ticker)
                                            .where(InsiderSignalRow.entry_session == target))}
    tickers = sorted(t for t in found if t not in recent and t not in existing)
    bars = {}
    if tickers:
        res = bars_client.daily_bars(tickers, target - dt.timedelta(days=45), previous)
        bars = res.bars
        if res.errors:
            notes.append("Alpaca: " + "; ".join(res.errors)[:300])
    out, recorded = [], []
    exit_session = ctx.calendar.nth_session(target, settings.horizon_sessions + 1)
    with ctx.transaction(author) as tx:
        for t in tickers:
            figures, why = universe(bars, t, target, floor, settings)
            if figures is None:
                out.append(f"{t} {why}")
                continue
            buys = found[t]
            owners = [{"name": r.get("insider_name"), "relationship": r.get("insider_relationship"),
                       "trade_date": str(r.get("insider_trade_date")), "value": r.get("insider_value"),
                       "filed": r["insider_sec_form4"].isoformat()} for r in buys]
            tx.session.add(InsiderSignalRow(
                run_id=ctx.run_id, ticker=t, entry_session=target, exit_session=exit_session,
                horizon=settings.horizon_sessions, filed_at=max(r["insider_sec_form4"] for r in buys),
                buys=len(buys), buyers=len({r.get("insider_name") for r in buys}),
                officer=any(is_officer(r.get("insider_relationship") or "") for r in buys),
                value=float(sum(r["insider_value"] for r in buys)), owners=owners, created_at=ctx.now(),
                status="open", **figures))
            recorded.append(t)
        skipped = sorted((set(found) & recent) - existing)
        note = (f"{sum(len(v) for v in found.values())} new buys by directors or officers in {len(found)} tickers "
                f"(filed {previous} to before {target}); {len(recorded)} positions recorded, {len(out)} outside the "
                f"universe" + (f", {len(skipped)} inside a position's first {settings.cooldown_sessions} sessions"
                               if skipped else "") + "".join(f"; {n}" for n in notes))
        tx.publish(InsidersScanned(status="done", tickers=recorded, page_rows=len(rows),
                                   new_buys=sum(len(v) for v in found.values()), out_of_universe=out, note=note))


def _sessions(ctx: RunContext, first: dt.date, before: dt.date) -> list[dt.date]:
    """The trading days from `first` (included) up to `before` (excluded)."""
    out, d = [], first
    while d < before:
        if ctx.calendar.is_trading_day(d):
            out.append(d)
        d += dt.timedelta(days=1)
    return out
