"""Risk department (D55, D60; docs/departments/risk.md): step 8, code only, before the assessments.

On `candidates.proposed` it checks every candidate and every random-baseline ticker:
- SEC filings of the last `lookback_days` (offerings, 8-K items 3.02 and 3.01): one request per ticker, through the
  news reader's EDGAR client (`services["edgar"]`, on when the contact email is in .env);
- reverse splits (one Alpaca corporate-actions request);
- the average dollar volume of the last sessions (one Alpaca bars request).

It publishes `risk.assessed` with every flag and whether a veto rule matched. In veto mode (D60, `config/risk.yaml`)
step 4 does not assess a vetoed candidate, so the CEO never sees or picks it; baseline names are only flagged. In
shadow mode nothing is removed. The daily report shows the flags either way.
A source that does not answer is named per ticker (`missing`); the step fails only on an error of its own.
"""
from __future__ import annotations

import datetime as dt
import logging
import traceback

from company.core.clock import ny_date
from company.core.contracts import BaselineDrawn, CandidatesProposed, RiskAssessed, RiskCheck
from company.core.department import Department, RunContext
from company.core.message import Message

from .headlines import headline_flags
from .rules import RiskSettings, dollar_volume, filing_flags, liquidity_flags, split_flags

log = logging.getLogger("company.risk")
BAR_DAYS = 45                        # calendar days of bars asked for the dollar volume (covers 20 sessions)


class Risk(Department):
    name = "risk"
    subscribes_to = ("candidates.proposed",)
    publishes = ("risk.assessed",)

    def __init__(self, settings: RiskSettings) -> None:
        self.s = settings

    def handle(self, message: Message, ctx: RunContext) -> None:
        if message.type != "candidates.proposed":
            raise ValueError(f"risk does not handle {message.type}")
        try:
            self.assess(message, ctx)
        except Exception as e:                              # logged and published as failed, never swallowed
            log.error("risk %s failed:\n%s", message.type, "".join(traceback.format_exception(type(e), e,
                                                                                              e.__traceback__)))
            with ctx.transaction(self.name) as tx:
                tx.publish(RiskAssessed(status="failed", note=f"{type(e).__name__}: {e}"[:500], mode=self.s.mode))

    def assess(self, message: Message, ctx: RunContext) -> None:
        proposed: CandidatesProposed = message.parsed()
        if proposed.status != "done":
            with ctx.transaction(self.name) as tx:
                tx.publish(RiskAssessed(status="skipped", note=f"no candidates (step 3 {proposed.status})",
                                        mode=self.s.mode))
            return
        roles = {c.ticker.upper(): "candidate" for c in proposed.candidates}
        drawn = ctx.board.latest(ctx.run_id, "baseline.drawn")
        if drawn is not None:
            base: BaselineDrawn = drawn.parsed()
            for t in base.tickers:
                roles.setdefault(t.upper(), "baseline")
        edgar = ctx.services.get("edgar")
        bars = ctx.services.get("bars")
        sec_on = edgar is not None and edgar.enabled
        if not roles or (not sec_on and bars is None):
            why = "no tickers to check" if not roles else \
                "no source: SEC EDGAR is off (no contact email in .env) and the Alpaca keys are not set"
            with ctx.transaction(self.name) as tx:
                tx.publish(RiskAssessed(status="skipped", note=why, mode=self.s.mode))
            return
        today = ny_date(ctx.now())
        tickers = sorted(roles)
        checks = {t: RiskCheck(ticker=t, role=roles[t]) for t in tickers}
        alpaca_requests = 0
        if bars is None:
            for c in checks.values():
                c.missing.append("alpaca: no keys in .env")
        else:
            splits, used, errors = bars.splits(tickers, today - dt.timedelta(days=self.s.reverse_split.warn_days),
                                               today + dt.timedelta(days=30))
            alpaca_requests += used
            last = ctx.calendar.previous_trading_day(today)
            got = bars.daily_bars(tickers, last - dt.timedelta(days=BAR_DAYS), last)
            alpaca_requests += got.requests
            for t, c in checks.items():
                if errors:
                    c.missing.append(f"alpaca_splits: {'; '.join(errors)[:200]}")
                else:
                    c.checked.append("alpaca_splits")
                    c.flags += split_flags(splits, t, today, self.s)
                if t in got.failed:
                    c.missing.append(f"alpaca_bars: {'; '.join(got.errors)[:200]}")
                    continue
                average, n = dollar_volume(got.bars.values(), t, self.s.liquidity.sessions)
                if n:
                    c.checked.append("alpaca_bars")
                    c.flags += liquidity_flags(average, n, self.s)
                else:
                    c.missing.append("alpaca_bars: no bar in the last sessions")
            if self.s.headlines is not None:         # D64: the kind of the fresh news since the previous close
                start, end = ctx.calendar.session_close(last), ctx.now()
                items, used, news_errors = bars.news(tickers, start, end)
                alpaca_requests += used
                for t, c in checks.items():
                    if news_errors:
                        c.missing.append(f"alpaca_news: {'; '.join(news_errors)[:200]}")
                        continue
                    c.checked.append("alpaca_news")
                    c.flags += headline_flags(items, t, start, end, self.s.headlines.veto_kinds)
        sec_requests = 0
        for t, c in checks.items():
            if not sec_on:
                c.missing.append("sec: off (no contact email in .env)")
                continue
            found = edgar.filings(t, today - dt.timedelta(days=self.s.lookback_days), today)
            sec_requests += found.requests
            if found.found and not found.note:
                c.checked.append("sec")
                c.flags += filing_flags(found.filings, today, self.s)
            else:
                c.missing.append(f"sec: {found.note or 'no answer'}")
        for c in checks.values():
            c.would_veto = any(f.severity == "veto" for f in c.flags)
        flagged = sum(bool(c.flags) for c in checks.values())
        vetoes = sum(c.would_veto for c in checks.values())
        vetoed = sum(c.would_veto for c in checks.values() if c.role == "candidate")
        gaps = sum(bool(c.missing) for c in checks.values())
        note = (f"{len(checks)} tickers checked ({sum(r == 'candidate' for r in roles.values())} candidates); "
                + (f"{flagged} flagged, {vetoed} candidates vetoed (not assessed)" if self.s.mode == "veto" else
                   f"{flagged} flagged, {vetoes} a veto would remove (shadow mode: none removed)")
                + (f"; {gaps} with a source missing" if gaps else ""))
        with ctx.transaction(self.name) as tx:
            tx.publish(RiskAssessed(status="done", note=note, mode=self.s.mode, checks=list(checks.values()),
                                    sec_requests=sec_requests, alpaca_requests=alpaca_requests))
