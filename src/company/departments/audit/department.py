"""Audit department (code only in v0): step 1 price capture, step 2 outcome measurement, step 6 random baseline.

A code step always publishes its message with a status, also when it fails (the error is logged with its traceback
and recorded in the message), so a gap in price capture or measurement never stops the day's analysis (v0 §10).
A Finviz block is the exception: it is raised, and the runtime stops the run.

Prices are closes only (D30, owner decision 2026-10-09): each pre-market run stores Prev Close as the close of the
last completed session for every tracked ticker and SPY (v0 §6.2).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import logging
import random
import traceback

from sqlalchemy import select

from company.core.clock import NY
from company.core.contracts import BaselineDrawn, CandidatesProposed, OutcomesMeasured, PricesCaptured
from company.core.department import Department, RunContext
from company.core.message import Message
from company.services.database.tables import BaselineRow, PriceBarRow, PriceCaptureRow
from company.services.finviz.errors import BlockedError, CapExceededError

from .measure import capture_targets, measure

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
        t = now.astimezone(NY)
        if not (ctx.calendar.is_trading_day(t.date()) and CAPTURE_WINDOW[0] <= t.time() < CAPTURE_WINDOW[1]):
            with ctx.transaction(self.name) as tx:
                tx.publish(PricesCaptured(status="skipped", note="closes are captured only pre-market on trading days "
                                                                 "(07:00-09:30 New York), when Prev Close is the last "
                                                                 "session's close"))
            return
        session = ctx.calendar.last_completed_session(now)
        with ctx.db.session() as s:
            targets = capture_targets(s, ctx.calendar, session, list(ctx.config.horizons))
            stored = set(s.scalars(select(PriceBarRow.ticker).where(PriceBarRow.session == session)))
        todo = [x for x in targets if x not in stored]
        if not todo:
            with ctx.transaction(self.name) as tx:
                tx.publish(PricesCaptured(status="done", session=session, note="already captured"))
            return
        source = ctx.service("prices")
        cap = ctx.finviz_call(source.capture, todo, session)
        with ctx.transaction(self.name) as tx:
            row = PriceCaptureRow(run_id=ctx.run_id, session=session, source=source.name, requested=todo,
                                  returned=sorted(cap.closes), failed_chunks=list(cap.failed),
                                  session_state=ctx.calendar.session(now)[0], captured_at=now)
            tx.session.add(row)
            tx.session.flush()
            for ticker, close in sorted(cap.closes.items()):
                tx.session.add(PriceBarRow(ticker=ticker, session=session, close=close, capture_id=row.id))
            note = "; ".join(cap.errors)
            tx.publish(PricesCaptured(status="failed" if cap.failed else "done", session=session,
                                      requested=len(todo), returned=len(cap.closes), missing=list(cap.missing),
                                      failed=list(cap.failed), note=note))

    # ------------------------------------------------------------------ step 2
    def measure(self, message: Message, ctx: RunContext) -> None:
        with ctx.transaction(self.name) as tx:
            counts = measure(tx.session, ctx.calendar, ctx.now(), list(ctx.config.horizons))
            tx.publish(OutcomesMeasured(status="done", **counts))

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
