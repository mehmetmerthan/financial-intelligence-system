"""Audit department (code only in v0): step 1 price capture, step 2 outcome measurement, step 6 random baseline.

A code step always publishes its message with a status, also when it fails (the error is logged with its traceback
and recorded in the message), so a gap in price capture or measurement never stops the day's analysis (v0 §10).
A Finviz block is the exception: it is raised, and the runtime stops the run.

Prices (D30, owner decision 2026-10-09): each pre-market run stores Prev Close as the close of the last completed
session for every tracked ticker and SPY (v0 §6.2). With Alpaca keys (D47, owner decision 2026-10-16; D51) step 1 also
stores each session's open, high, low and volume from Alpaca's daily bars, fills a close Finviz did not capture and
cross-checks the closes both have; step 2 then measures the open-based outcomes and the trade outcomes (the primary
measure, `trades.py`) next to the close-to-close ones.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import logging
import random
import traceback

from sqlalchemy import select

from company.core.clock import NY
from company.core.contracts import AlpacaCapture, BaselineDrawn, CandidatesProposed, OutcomesMeasured, PricesCaptured
from company.core.department import Department, RunContext
from company.core.message import Message
from company.services.database.tables import BaselineRow, PriceBarRow, PriceCaptureRow
from company.services.finviz.errors import BlockedError, CapExceededError

from .bars import capture_alpaca
from .insider_book import measure_book
from .measure import Backfill, capture_targets, measure, measure_open
from .trades import measure_trades

log = logging.getLogger("company.audit")
CAPTURE_WINDOW = (dt.time(7, 0), dt.time(9, 30))     # pre-market on a trading day: Prev Close = last session's close


class Audit(Department):
    name = "audit"
    subscribes_to = ("run.started", "prices.captured", "candidates.proposed")
    publishes = ("prices.captured", "outcomes.measured", "baseline.drawn")

    def handle(self, message: Message, ctx: RunContext) -> None:
        steps = {"run.started": (self.capture, PricesCaptured), "prices.captured": (self.measure, OutcomesMeasured),
                 "candidates.proposed": (self.baseline, BaselineDrawn)}
        if message.type not in steps:
            raise ValueError(f"audit does not handle {message.type}")
        work, contract = steps[message.type]
        try:
            work(message, ctx)
        except (BlockedError, CapExceededError):
            raise
        except Exception as e:                              # logged and published as failed, never swallowed
            log.error("audit %s failed:\n%s", message.type, "".join(traceback.format_exception(type(e), e,
                                                                                               e.__traceback__)))
            with ctx.transaction(self.name) as tx:
                tx.publish(contract(status="failed", note=f"{type(e).__name__}: {e}"))

    # ------------------------------------------------------------------ step 1
    def capture(self, message: Message, ctx: RunContext) -> None:
        now = ctx.now()
        fields = self._capture_finviz(ctx, now)
        alpaca = self._capture_alpaca(ctx, now)
        with ctx.transaction(self.name) as tx:
            tx.publish(PricesCaptured(**fields, alpaca=alpaca))

    def _capture_finviz(self, ctx: RunContext, now: dt.datetime) -> dict:
        """Finviz's Prev Close (the primary close, D30) before the open; -> the PricesCaptured fields."""
        t = now.astimezone(NY)
        if not (ctx.calendar.is_trading_day(t.date()) and CAPTURE_WINDOW[0] <= t.time() < CAPTURE_WINDOW[1]):
            return {"status": "skipped", "note": "closes are captured only pre-market on trading days (07:00-09:30 "
                                                 "New York), when Prev Close is the last session's close"}
        session = ctx.calendar.last_completed_session(now)
        try:
            with ctx.db.session() as s:
                targets = capture_targets(s, ctx.calendar, session, list(ctx.config.horizons))
                stored = set(s.scalars(select(PriceBarRow.ticker).where(PriceBarRow.session == session,
                                                                        PriceBarRow.close.is_not(None))))
            todo = [x for x in targets if x not in stored]
            if not todo:
                return {"status": "done", "session": session, "note": "already captured"}
            source = ctx.service("prices")
            cap = ctx.finviz_call(source.capture, todo, session)
            with ctx.transaction(self.name) as tx:
                row = PriceCaptureRow(run_id=ctx.run_id, session=session, source=source.name, requested=todo,
                                      returned=sorted(cap.closes), failed_chunks=list(cap.failed),
                                      session_state=ctx.calendar.session(now)[0], captured_at=now)
                tx.session.add(row)
                tx.session.flush()
                rows = {b.ticker: b for b in tx.session.scalars(select(PriceBarRow).where(
                    PriceBarRow.session == session, PriceBarRow.ticker.in_(sorted(cap.closes))))}
                for ticker, close in sorted(cap.closes.items()):
                    bar = rows.get(ticker)
                    if bar is None:            # an open-only row (Alpaca) gets its close here; nothing is replaced
                        tx.session.add(PriceBarRow(ticker=ticker, session=session, close=close,
                                                   close_source=source.name, capture_id=row.id))
                    elif bar.close is None:
                        bar.close, bar.close_source = close, source.name
            return {"status": "failed" if cap.failed else "done", "session": session, "requested": len(todo),
                    "returned": len(cap.closes), "missing": list(cap.missing), "failed": list(cap.failed),
                    "note": "; ".join(cap.errors)}
        except (BlockedError, CapExceededError):
            raise
        except Exception as e:                              # logged and reported; Alpaca can still fill the gap
            log.error("audit Finviz capture failed:\n%s", "".join(traceback.format_exception(type(e), e,
                                                                                             e.__traceback__)))
            return {"status": "failed", "session": session, "note": f"{type(e).__name__}: {e}"}

    def _capture_alpaca(self, ctx: RunContext, now: dt.datetime) -> AlpacaCapture:
        """Alpaca's daily bars (D47): opens, closes for Finviz gaps, the close cross-check, splits."""
        client = ctx.services.get("bars")
        if client is None:
            return AlpacaCapture(status="not_configured")
        cfg = ctx.services.get("prices_config")
        threshold = cfg.measurement.close_check_threshold_pct if cfg else 0.5
        try:
            with ctx.transaction(self.name) as tx:
                return capture_alpaca(tx.session, ctx.calendar, now, list(ctx.config.horizons), client, threshold,
                                      run_id=ctx.run_id)
        except Exception as e:                              # logged and reported, never swallowed
            log.error("audit Alpaca capture failed:\n%s", "".join(traceback.format_exception(type(e), e,
                                                                                             e.__traceback__)))
            return AlpacaCapture(status="failed", errors=[f"{type(e).__name__}: {e}"])

    # ------------------------------------------------------------------ step 2
    def measure(self, message: Message, ctx: RunContext) -> None:
        backfill = Backfill() if ctx.services.get("bars") is not None else None
        with ctx.transaction(self.name) as tx:
            horizons = list(ctx.config.horizons)
            counts = measure(tx.session, ctx.calendar, ctx.now(), horizons, backfill)
            opens = measure_open(tx.session, ctx.calendar, ctx.now(), horizons, backfill) if backfill else {}
            settings = ctx.services.get("trades")
            trades = measure_trades(tx.session, ctx.calendar, ctx.now(), settings) if backfill and settings else {}
            book, note = {}, ""
            if backfill and settings:
                try:                                 # the book never stops the measurement of the firm's picks
                    book = measure_book(tx.session, ctx.calendar, ctx.now(), ctx.services["bars"], settings.costs)
                except Exception as e:               # logged and in the step's note (the daily report shows it)
                    log.exception("run %s: the insider book's measurement failed", ctx.run_id)
                    note = f"insider book not measured: {type(e).__name__}: {e}"[:500]
                if book.get("errors"):
                    note = "insider book: " + "; ".join(book["errors"])[:500]
            tx.publish(OutcomesMeasured(status="done", **counts, open_measured=opens.get("measured", 0),
                                        book_open=book.get("open", 0), book_closed=book.get("closed", 0),
                                        book_no_entry=book.get("no_entry", 0), note=note,
                                        open_pending=opens.get("pending", 0),
                                        open_missing_data=opens.get("missing_data", 0) + opens.get("ticker_missing", 0),
                                        trade_measured=trades.get("measured", 0), trade_pending=trades.get("pending", 0),
                                        trade_no_entry=trades.get("no_entry", 0),
                                        trade_missing_data=trades.get("missing_data", 0)))

    # ------------------------------------------------------------------ step 6
    def baseline(self, message: Message, ctx: RunContext) -> None:
        proposed: CandidatesProposed = message.parsed()
        with ctx.transaction(self.name) as tx:
            if proposed.status != "done":
                tx.publish(BaselineDrawn(status="skipped", note=f"no accepted screens (step 3 {proposed.status})"))
                return
            seed = baseline_seed(ctx.run_id)
            tickers = draw(proposed.universe, ctx.config.baseline_size, seed)
            tx.session.add(BaselineRow(run_id=ctx.run_id, tickers=tickers, seed=seed,
                                       universe_size=len(set(proposed.universe)), drawn_at=ctx.now()))
            note = "" if len(tickers) == ctx.config.baseline_size else \
                f"the universe has {len(set(proposed.universe))} tickers; drew {len(tickers)}"
            tx.publish(BaselineDrawn(status="done", tickers=tickers, seed=seed,
                                     universe_size=len(set(proposed.universe)), note=note))


def baseline_seed(run_id: str) -> int:
    """Stored with the draw; derived from the run id, so the draw can be repeated exactly."""
    return int(hashlib.sha256(run_id.encode("utf-8")).hexdigest()[:8], 16)


def draw(universe: list[str], size: int, seed: int) -> list[str]:
    """Uniform draw of min(size, universe) tickers from the sorted, deduplicated universe (v0 §6.1)."""
    pool = sorted(set(universe))
    return sorted(random.Random(seed).sample(pool, min(size, len(pool))))
