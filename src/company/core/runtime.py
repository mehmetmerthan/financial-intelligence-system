"""The step engine: runs the ordered step table of one run (docs/versions/v0.md §4; plan G3).

For each step it takes the trigger message from the board, applies the step's cutoff gate, hands the message to the
step's department (in-process, synchronous) and records the status the department published. A rerun resumes:
pending, interrupted (`running`) and `blocked` steps run again; done, failed, late, skipped and budget_reached steps
never do. Failure policy (v0 §10): a Finviz block stops the run; credit exhaustion or bad credentials stop every LLM
step; any other error fails its step, and the steps that need its message are skipped. Nothing is swallowed: every
failure is logged and recorded with its step.
"""
from __future__ import annotations

import logging
import traceback

from company.llm.providers.base import ProviderBudgetExhausted, ProviderStop
from company.services.database.repositories import Runs
from company.services.finviz.errors import BlockedError, CapExceededError

from .config import StepConfig
from .department import RunContext

log = logging.getLogger("company.runtime")
NEVER_RETRIED = frozenset({"done", "failed", "late", "skipped", "budget_reached"})
PROBLEMS = frozenset({"failed", "late", "blocked", "budget_reached"})


class Runtime:
    def __init__(self, steps: list[StepConfig]) -> None:
        self.steps = list(steps)
        self.emitter = {s.emits: s for s in self.steps}

    def run(self, ctx: RunContext, llm_stop: str | None = None) -> dict[int, str]:
        """Run every unfinished step; returns {step id: status}. `llm_stop` (a status) skips all LLM steps."""
        stopped = False
        for step in self.steps:
            current = self._status(ctx, step.id)
            if current in NEVER_RETRIED:
                continue
            if stopped:
                self._set(ctx, step, "skipped", "the run stopped after a Finviz block")
                continue
            if step.llm and llm_stop:
                self._set(ctx, step, llm_stop, f"no LLM step runs: {llm_stop}")
                continue
            trigger = ctx.board.latest(ctx.run_id, step.trigger)
            if trigger is None:
                up = self.emitter.get(step.trigger)
                up_status = self._status(ctx, up.id) if up else "missing"
                inherited = up_status if up_status in ("late", "budget_reached", "blocked") else "skipped"
                self._set(ctx, step, inherited, f"no {step.trigger} message (step {up.id if up else '?'} {up_status})")
                continue
            gate = getattr(ctx.plan, step.gate) if step.gate else None
            if gate is not None and ctx.now() >= gate:
                self._set(ctx, step, "late", f"{step.gate} ({gate.isoformat()}) passed before the step started")
                continue
            self._set(ctx, step, "running")
            dept = ctx.board.departments[step.department]
            try:
                dept.handle(trigger, ctx)
            except (BlockedError, CapExceededError) as e:
                self._fail(ctx, step, "blocked", e)
                stopped = True
                continue
            except ProviderStop as e:
                llm_stop = "budget_reached" if isinstance(e, ProviderBudgetExhausted) else "failed"
                self._fail(ctx, step, llm_stop, e)
                continue
            except Exception as e:                       # recorded and logged with its traceback, never swallowed
                self._fail(ctx, step, "failed", e)
                continue
            out = ctx.board.latest(ctx.run_id, step.emits)
            if out is None:
                self._set(ctx, step, "failed", f"{step.department} published no {step.emits} message")
            else:
                result = out.parsed()
                self._set(ctx, step, result.status, getattr(result, "note", ""))
        return self.statuses(ctx)

    # ------------------------------------------------------------------ bookkeeping
    def statuses(self, ctx: RunContext) -> dict[int, str]:
        with ctx.db.session() as s:
            rows = Runs.steps(s, ctx.run_id)
        return {sid: r.status for sid, r in rows.items()}

    @staticmethod
    def _status(ctx: RunContext, step_id: int) -> str:
        with ctx.db.session() as s:
            row = Runs.steps(s, ctx.run_id).get(step_id)
        return row.status if row else "pending"

    @staticmethod
    def _set(ctx: RunContext, step: StepConfig, status: str, note: str = "") -> None:
        with ctx.db.session() as s:
            Runs.set_step(s, ctx.run_id, step.id, status, ctx.now(), note[:2000])
        level = logging.WARNING if status in PROBLEMS or status == "skipped" else logging.INFO
        log.log(level, "run %s step %s (%s): %s%s", ctx.run_id, step.id, step.name, status,
                f" - {note}" if note else "")

    def _fail(self, ctx: RunContext, step: StepConfig, status: str, e: BaseException) -> None:
        log.error("run %s step %s (%s) raised:\n%s", ctx.run_id, step.id, step.name,
                  "".join(traceback.format_exception(type(e), e, e.__traceback__)))
        self._set(ctx, step, status, f"{type(e).__name__}: {e}")
        with ctx.db.session() as s:
            Runs.add_note(s, ctx.run_id, f"step {step.id} {status}: {type(e).__name__}: {e}"[:2000])
