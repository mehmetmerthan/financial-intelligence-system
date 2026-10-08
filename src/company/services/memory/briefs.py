"""Memory briefs (docs/01-architecture.md §5; decision D34).

v0 gives agents ticker-level history only: the firm's earlier assessments and picks of the same ticker and their
outcomes as measured at decision time. The current run is excluded, and an outcome not measured by then shows as
`pending`. The aggregate briefs (track record, screen performance) stay in the interface behind config flags that
are off in v0; switching one on starts a new cohort (D35).
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import select

from company.core.config import MemoryConfig
from company.services.database.engine import Database
from company.services.database.tables import (AssessmentRow, DecisionRow, OutcomeRow, PredictionRow, RunRow)


class MemoryService:
    def __init__(self, db: Database, flags: MemoryConfig) -> None:
        self.db, self.flags = db, flags

    def ticker_history(self, ticker: str, as_of: dt.datetime, exclude_run_id: str) -> dict[str, Any] | None:
        if not self.flags.ticker_history:
            return None
        n = self.flags.history_items
        with self.db.session() as s:
            a_rows = s.execute(
                select(AssessmentRow, RunRow.trading_date).join(RunRow, RunRow.id == AssessmentRow.run_id)
                .where(AssessmentRow.ticker == ticker, AssessmentRow.run_id != exclude_run_id,
                       AssessmentRow.assessed_at <= as_of, RunRow.kind == "daily")
                .order_by(AssessmentRow.assessed_at.desc()).limit(n)).all()
            p_rows = s.execute(
                select(PredictionRow, DecisionRow.decided_at, RunRow.trading_date)
                .join(DecisionRow, DecisionRow.id == PredictionRow.decision_id)
                .join(RunRow, RunRow.id == PredictionRow.run_id)
                .where(PredictionRow.ticker == ticker, PredictionRow.run_id != exclude_run_id,
                       DecisionRow.decided_at <= as_of, RunRow.kind == "daily")
                .order_by(DecisionRow.decided_at.desc()).limit(n)).all()
            assessments = [{"session": day.isoformat() if day else None, "direction": a.direction,
                            "confidence": a.confidence, "expected_move": a.expected_move,
                            "news_verdict": a.news_verdict, "outcomes": self._outcomes(s, "candidate", a.id, as_of)}
                           for a, day in a_rows]
            picks = [{"session": day.isoformat() if day else None, "conviction": p.conviction, "rank": p.rank,
                      "outcomes": self._outcomes(s, "prediction", p.id, as_of)} for p, _at, day in p_rows]
        return {"ticker": ticker, "earlier_assessments": assessments, "earlier_picks": picks}

    @staticmethod
    def _outcomes(s: Any, subject_type: str, subject_id: int, as_of: dt.datetime) -> dict[str, Any]:
        """horizon -> {return_pct, excess_pct} as measured by `as_of`, else a status or 'pending'."""
        out: dict[str, Any] = {}
        rows = s.scalars(select(OutcomeRow).where(OutcomeRow.subject_type == subject_type,
                                                  OutcomeRow.subject_id == subject_id).order_by(OutcomeRow.horizon))
        for o in rows:
            key = f"{o.horizon}_sessions"
            if o.measured_at is None or o.measured_at > as_of or o.status == "pending":
                out[key] = "pending"
            elif o.status == "measured":
                out[key] = {"return_pct": round(o.ret * 100, 2), "excess_pct": round(o.excess * 100, 2)}
            else:
                out[key] = o.status                       # missing_data | ticker_missing
        return out

    def track_record(self, as_of: dt.datetime) -> None:
        """Aggregate scorecard numbers for the CEO: off in v0 (D34)."""
        if self.flags.track_record:
            raise NotImplementedError("the track-record brief is not built in v0 (decision D34)")
        return None

    def screen_performance(self, as_of: dt.datetime) -> None:
        """How earlier screens' candidates performed, for the screener specialist: off in v0 (D34)."""
        if self.flags.screen_performance:
            raise NotImplementedError("the screen-performance brief is not built in v0 (decision D34)")
        return None
