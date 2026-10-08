"""Audit department (code only in v0): step 1 price capture, step 2 outcome measurement, step 6 random baseline.

A code step always publishes its message with a status, also when it fails (the error is logged with its traceback
and recorded in the message), so a gap in price capture or measurement never stops the day's analysis (v0 §10).
A Finviz block is the exception: it is raised, and the runtime stops the run.

Steps 1 and 2 are built after the pre-market price check of v0 §6.2 (owner and architecture desk, 2026-10-08);
until then they publish `failed` with a note saying so.
"""
from __future__ import annotations

import hashlib
import logging
import random
import traceback

from company.core.contracts import BaselineDrawn, CandidatesProposed, OutcomesMeasured, PricesCaptured
from company.core.department import Department, RunContext
from company.core.message import Message
from company.services.database.tables import BaselineRow
from company.services.finviz.errors import BlockedError, CapExceededError

log = logging.getLogger("company.audit")
NOT_BUILT = "not built yet: waits for the pre-market price check (docs/versions/v0.md §6.2)"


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
        with ctx.transaction(self.name) as tx:
            tx.publish(PricesCaptured(status="failed", note=NOT_BUILT))

    # ------------------------------------------------------------------ step 2
    def measure(self, message: Message, ctx: RunContext) -> None:
        with ctx.transaction(self.name) as tx:
            tx.publish(OutcomesMeasured(status="failed", note=NOT_BUILT))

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
