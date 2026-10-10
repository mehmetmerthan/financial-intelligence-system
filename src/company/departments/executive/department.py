"""Executive department: step 5, the CEO's decision (docs/versions/v0.md §5.3).

Reads the day's assessments from the board, adds each ticker's history (D34), and asks the CEO for 0-5 long
predictions, only among candidates the analyst rated `up`. The decision time is stored; the entry session is the
first regular open strictly after it (D37).
Fewer than 3 successful assessments: the step is skipped with `insufficient_input` (v0 §10).
"""
from __future__ import annotations

from typing import Any

from company.core.agent import to_json_text
from company.core.contracts import AssessmentCompleted, AssessmentsCompleted, DecisionMade
from company.core.department import Department, RunContext
from company.core.message import Message
from company.services.database.tables import DecisionRow, PredictionRow

from .schemas import prediction_set_validator

MIN_ASSESSMENTS = 3
STEP_STATUS = {"late": "late", "budget_reached": "budget_reached"}


class Executive(Department):
    name = "executive"
    subscribes_to = ("assessments.completed",)
    publishes = ("decision.made",)

    def handle(self, message: Message, ctx: RunContext) -> None:
        if message.type != "assessments.completed":
            raise ValueError(f"executive does not handle {message.type}")
        self.decide(message.parsed(), ctx)

    def decide(self, summary: AssessmentsCompleted, ctx: RunContext) -> None:
        plan = ctx.plan
        assessed: list[AssessmentCompleted] = [
            r for r in (m.parsed() for m in ctx.board.messages(ctx.run_id, "assessment.completed"))
            if r.status == "assessed"]
        if len(assessed) < MIN_ASSESSMENTS:
            self._close(ctx, "skipped", "insufficient_input",
                        note=f"{len(assessed)} successful assessments; the CEO needs at least {MIN_ASSESSMENTS}")
            return
        agent = ctx.service("agents")["ceo"]
        memory = ctx.service("memory")
        now = ctx.now()
        inputs = {"assessments": [r.assessment.model_dump(mode="json") for r in assessed],
                  "history": {r.ticker: memory.ticker_history(r.ticker, now, ctx.run_id) for r in assessed}}
        out = agent.run(self._task(ctx, inputs), mandate=ctx.service("mandate"),
                        validators=[prediction_set_validator({r.ticker: r.assessment.direction for r in assessed})],
                        run_id=ctx.run_id,
                        cutoff=plan.decision_cutoff, deadline=plan.ceo_deadline)
        if out.status != "ok":
            decision = out.status if out.status in ("late", "budget_reached") else "failed"
            self._close(ctx, STEP_STATUS.get(out.status, "failed"), decision, call_id=out.last_call_id,
                        note=f"CEO: {out.status}: {'; '.join(out.errors)}")
            return
        ids = {r.ticker: r.assessment_id for r in assessed}
        picks = [p.model_copy(update={"ticker": p.ticker.upper()}) for p in out.value.predictions]
        self._close(ctx, "done", "made", call_id=out.last_call_id, picks=picks, ids=ids,
                    rejected_note=out.value.rejected_note, no_pick_reason=out.value.no_pick_reason)

    def _close(self, ctx: RunContext, status: str, decision: str, *, note: str = "", call_id: int | None = None,
               picks: list[Any] = (), ids: dict[str, int] | None = None, rejected_note: str = "",
               no_pick_reason: str = "") -> None:
        decided_at = ctx.now()
        with ctx.transaction(self.name) as tx:
            row = DecisionRow(run_id=ctx.run_id, status=decision, rejected_note=rejected_note,
                              no_pick_reason=no_pick_reason or note, decided_at=decided_at, llm_call_id=call_id)
            tx.session.add(row)
            tx.session.flush()
            for p in picks:
                assessment_id = ids[p.ticker]
                tx.session.add(PredictionRow(decision_id=row.id, run_id=ctx.run_id, assessment_id=assessment_id,
                                             ticker=p.ticker, direction=p.direction, conviction=p.conviction,
                                             horizon_sessions=p.horizon_sessions, rank=p.rank, thesis=p.thesis,
                                             invalidation=p.invalidation, rationale_tr=p.rationale_tr))
            tx.publish(DecisionMade(status=status, decision=decision, predictions=list(picks),
                                    rejected_note=rejected_note, no_pick_reason=no_pick_reason,
                                    decided_at=decided_at, note=note))

    @staticmethod
    def _task(ctx: RunContext, inputs: dict[str, Any]) -> str:
        note = f"{ctx.plan.task_note}\n\n" if ctx.plan.task_note else ""
        return (note + f"Decision for the regular session that opens {ctx.plan.open_at.isoformat()} (New York).\n\n"
                f"Today's assessments:\n```json\n{to_json_text(inputs['assessments'])}\n```\n\n"
                f"The firm's history with these tickers:\n```json\n{to_json_text(inputs['history'])}\n```\n\n"
                "Choose today's predictions.")

