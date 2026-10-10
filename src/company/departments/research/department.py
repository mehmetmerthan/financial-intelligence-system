"""Research department: step 3 (screens and candidates) and step 4 (one assessment per candidate).

Step 3 runs the screener specialist's tool loop; the accepted attempt's screens become the baseline universe.
Step 4 prepares each candidate's data in code (quote, news, ratings, insider: one page load), adds the memory brief,
stores the exact input and asks the news analyst. Candidates are independent; a failed one does not stop the step.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import func, select

from company.core.agent import to_json_text
from company.core.contracts import (AssessmentCompleted, AssessmentsCompleted, CandidateInfo, CandidatesProposed,
                                    ScreenInfo)
from company.core.department import Department, RunContext
from company.core.message import Message
from company.llm.providers.base import ToolSpec, canonical_json
from company.services.database.repositories import Blobs
from company.services.database.tables import AssessmentRow, CandidateRow, ScreenRow
from company.services.finviz.errors import FetchError, ParseError, ValidationError
from company.services.finviz.tool_specs import tool_definitions

from .schemas import assessment_validator, candidate_list_validator, input_headlines
from .tools import ScreenerTools

STATUS_OF = {"refused": "refused", "truncated": "truncated", "invalid_output": "failed", "failed": "failed"}
log = logging.getLogger("company.research")
NEWS_TABLE_MISSING = "news_table_missing"
LAYOUT_MIN_PAGES = 3                         # missing news tables on >half of at least 3 pages = layout change


class DataQuality:
    """Per run: quote pages loaded, pages without a news table, cells kept as raw text (owner decision 2026-10-09)."""

    def __init__(self) -> None:
        self.pages = 0
        self.news_missing: list[str] = []
        self.warnings: dict[str, list[str]] = {}
        self.layout_change = ""

    def add(self, ticker: str, data: dict[str, Any]) -> None:
        self.pages += 1
        if any(n.startswith(NEWS_TABLE_MISSING) for n in data["news"].get("notes", [])):
            self.news_missing.append(ticker)
        fields = [w["field"] for w in data["quote"].get("parse_warnings", [])]
        if fields:
            self.warnings[ticker] = fields
        n = len(self.news_missing)
        if n >= LAYOUT_MIN_PAGES and n > self.pages / 2:
            self.layout_change = (f"probable Finviz layout change: {n} of {self.pages} quote pages in this run have no "
                                  f"news table ({', '.join(self.news_missing)})")


class Research(Department):
    name = "research"
    subscribes_to = ("outcomes.measured", "candidates.proposed")
    publishes = ("candidates.proposed", "assessment.completed", "assessments.completed")

    def handle(self, message: Message, ctx: RunContext) -> None:
        if message.type == "outcomes.measured":
            self.screen(ctx)
        elif message.type == "candidates.proposed":
            self.assess(message.parsed(), ctx)
        else:
            raise ValueError(f"research does not handle {message.type}")

    # ================================================================== step 3
    def screen(self, ctx: RunContext) -> None:
        plan, cfg = ctx.plan, ctx.config
        agent = ctx.service("agents")["screener_specialist"]
        gw = ctx.service("finviz")
        with ctx.db.session() as s:
            attempt = (s.scalar(select(func.max(ScreenRow.attempt)).where(ScreenRow.run_id == ctx.run_id)) or 0) + 1
        tools = ScreenerTools(ctx, gw, attempt=attempt, allowed=agent.config.tools,
                              max_screens=cfg.screens.max_screens, max_pages=cfg.screens.max_pages,
                              max_columns=cfg.screens.max_columns,
                              caller_prefix=ctx.services.get("caller_prefix", "research.screen"))
        specs = [ToolSpec(**d) for d in tool_definitions(gw.catalog, gw.root, agent.config.tools, gw.rules)]
        left = agent.gateway.budget.remaining(ctx.now())
        step_budget = left - (3 * plan.analyst_reserve_usd + plan.ceo_hold_back_usd)
        out = agent.run(self._screener_task(ctx), mandate=ctx.service("mandate"),
                        validators=[candidate_list_validator(tools.executed, plan.max_candidates)], tools=specs,
                        execute_tools=tools, step_limit=cfg.tool_step_limit, step_budget_usd=step_budget,
                        run_id=ctx.run_id, cutoff=plan.analyst_cutoff, deadline=plan.decision_cutoff,
                        hold_back_usd=plan.ceo_hold_back_usd)
        with ctx.transaction(self.name) as tx:
            if out.status != "ok":
                status = {"late": "late", "budget_reached": "budget_reached"}.get(out.status, "failed")
                tx.publish(CandidatesProposed(status=status, attempt=attempt,
                                              note=f"screener specialist: {out.status}: {'; '.join(out.errors)}"))
                return
            notes = {n.screen_id: n.rationale for n in out.value.screens}
            screens = list(tx.session.scalars(select(ScreenRow).where(ScreenRow.run_id == ctx.run_id,
                                                                      ScreenRow.attempt == attempt)))
            universe: set[str] = set()
            infos = []
            for row in screens:
                row.accepted, row.rationale = True, notes.get(row.id, "")
                tickers = [r["ticker"] for r in row.rows if r.get("ticker")]
                universe.update(tickers)
                infos.append(ScreenInfo(screen_id=row.id, kind=row.kind, filters=row.filters, signal=row.signal,
                                        sort=row.sort, preset=row.preset, rationale=row.rationale, total=row.total,
                                        tickers=tickers))
            picks = []
            for c in out.value.candidates:
                t = c.ticker.upper()
                tx.session.add(CandidateRow(run_id=ctx.run_id, ticker=t, reason=c.reason, screen_id=c.screen_id))
                picks.append(CandidateInfo(ticker=t, reason=c.reason, screen_id=c.screen_id))
            tx.publish(CandidatesProposed(status="done", attempt=attempt, screens=infos, candidates=picks,
                                          universe=sorted(universe)))

    def _screener_task(self, ctx: RunContext) -> str:
        p, s = ctx.plan, ctx.config.screens
        last = ctx.calendar.last_completed_session(ctx.now())
        return (_note(p.task_note) + f"Today's run is for the regular session that opens {p.open_at.isoformat()} "
                f"(New York). The last completed session is {last.isoformat()}; Prev Close is its close.\n\n"
                f"Limits today: at most {s.max_screens} screens (run_screen or run_preset_screen calls), "
                f"{s.max_pages} pages each, {s.max_columns} columns per custom screen; at most {p.max_candidates} "
                "candidates.\n\nBuild and run your screens, then answer with the candidate list.")

    # ================================================================== step 4
    def assess(self, proposed: CandidatesProposed, ctx: RunContext) -> None:
        if proposed.status != "done":
            status = proposed.status if proposed.status in ("late", "budget_reached") else "skipped"
            with ctx.transaction(self.name) as tx:
                tx.publish(AssessmentsCompleted(status=status, note=f"step 3 ended {proposed.status}"))
            return
        plan = ctx.plan
        agent = ctx.service("agents")["news_analyst"]
        done = {m.subject: m.parsed() for m in ctx.board.messages(ctx.run_id, "assessment.completed")}
        lists: dict[str, list[str]] = {"assessed": [], "failed": [], "late": [], "budget_skipped": []}
        quality = DataQuality()
        stop: str | None = None
        for c in proposed.candidates:
            if c.ticker in done:                                      # resume: never assess twice
                result = done[c.ticker]
            elif quality.layout_change:
                result = self._record(ctx, AssessmentCompleted(ticker=c.ticker, status="failed",
                                                               note=f"not started: {quality.layout_change}"))
            elif stop is not None:
                result = self._record(ctx, AssessmentCompleted(ticker=c.ticker, status=stop, note="not started"))
            elif ctx.now() >= plan.analyst_cutoff:
                stop = "late"
                result = self._record(ctx, AssessmentCompleted(ticker=c.ticker, status="late",
                                                               note="analyst_cutoff passed"))
            else:
                result = self._assess_one(ctx, agent, c, quality)
                if result.status in ("late", "budget_skipped"):
                    stop = result.status
            key = "failed" if result.status in ("failed", "refused", "truncated") else result.status
            lists[key].append(c.ticker)
        status = ("failed" if quality.layout_change else "late" if lists["late"]
                  else "budget_reached" if lists["budget_skipped"] else "done")
        if quality.layout_change:
            log.error("run %s: %s", ctx.run_id, quality.layout_change)
        with ctx.transaction(self.name) as tx:
            tx.publish(AssessmentsCompleted(status=status, note=quality.layout_change, quote_pages=quality.pages,
                                            news_table_missing=quality.news_missing,
                                            parse_warnings=quality.warnings, **lists))

    def _assess_one(self, ctx: RunContext, agent: Any, c: CandidateInfo, quality: DataQuality) -> AssessmentCompleted:
        plan, gw = ctx.plan, ctx.service("finviz")
        if ctx.finviz_left() < 1:
            return self._record(ctx, AssessmentCompleted(ticker=c.ticker, status="failed",
                                                         note="the run's Finviz page-load budget is used up"))
        try:
            data = self._inputs(ctx, gw, c.ticker, agent.config.input_limits)
        except (ValidationError, FetchError, ParseError) as e:
            return self._record(ctx, AssessmentCompleted(ticker=c.ticker, status="failed",
                                                         note=f"data: {type(e).__name__}: {e}"))
        quality.add(c.ticker, data)
        if quality.layout_change:                                     # stop before spending on broken pages
            return self._record(ctx, AssessmentCompleted(ticker=c.ticker, status="failed",
                                                         note=quality.layout_change))
        history = ctx.service("memory").ticker_history(c.ticker, ctx.now(), ctx.run_id)
        snapshot = {"ticker": c.ticker, "screener_reason": c.reason, "data": data, "history": history}
        out = agent.run(self._analyst_task(snapshot, plan.task_note), mandate=ctx.service("mandate"),
                        validators=[assessment_validator(c.ticker, input_headlines(data))], run_id=ctx.run_id,
                        subject=c.ticker,
                        cutoff=plan.analyst_cutoff, deadline=plan.decision_cutoff,
                        hold_back_usd=plan.ceo_hold_back_usd)
        if out.status == "late":
            return self._record(ctx, AssessmentCompleted(ticker=c.ticker, status="late", note="; ".join(out.errors)))
        if out.status == "budget_reached":
            return self._record(ctx, AssessmentCompleted(ticker=c.ticker, status="budget_skipped",
                                                         note="; ".join(out.errors)))
        if out.status != "ok":
            return self._record(ctx, AssessmentCompleted(ticker=c.ticker, status=STATUS_OF.get(out.status, "failed"),
                                                         note=f"{out.status}: {'; '.join(out.errors)}"))
        a = out.value.model_copy(update={"ticker": c.ticker})
        with ctx.transaction(self.name) as tx:
            cand = tx.session.scalars(select(CandidateRow).where(CandidateRow.run_id == ctx.run_id,
                                                                 CandidateRow.ticker == c.ticker)).one()
            cand.status = "assessed"
            row = AssessmentRow(run_id=ctx.run_id, candidate_id=cand.id, ticker=c.ticker, direction=a.direction,
                                confidence=a.confidence, expected_move=a.expected_move, news_verdict=a.news_verdict,
                                pricing_case=a.pricing_case,
                                catalyst=a.catalyst, evidence=[e.model_dump() for e in a.evidence],
                                red_flags=a.red_flags, thesis_breakers=a.thesis_breakers, summary=a.summary,
                                input_blob=Blobs.put(tx.session, canonical_json(snapshot)),
                                llm_call_id=out.last_call_id, assessed_at=ctx.now())
            tx.session.add(row)
            tx.session.flush()
            result = AssessmentCompleted(ticker=c.ticker, status="assessed", assessment=a, assessment_id=row.id)
            tx.publish(result, subject=c.ticker)
        return result

    def _record(self, ctx: RunContext, result: AssessmentCompleted) -> AssessmentCompleted:
        if result.status != "assessed":                       # every failure is logged, never only stored
            log.warning("run %s candidate %s: %s - %s", ctx.run_id, result.ticker, result.status, result.note)
        with ctx.transaction(self.name) as tx:
            cand = tx.session.scalars(select(CandidateRow).where(CandidateRow.run_id == ctx.run_id,
                                                                 CandidateRow.ticker == result.ticker)).first()
            if cand is not None:
                cand.status = result.status
            tx.publish(result, subject=result.ticker)
        return result

    @staticmethod
    def _inputs(ctx: RunContext, gw: Any, ticker: str, limits: dict[str, int]) -> dict[str, Any]:
        """Quote, news, ratings and insider rows (one page load; the gateway caches the page for the others)."""
        def call(name: str, **kw: Any) -> dict[str, Any]:
            return _compact(ctx.finviz_call(gw.call, name, {"ticker": ticker, **kw}).to_dict())
        return {"quote": call("get_quote"), "news": call("get_news", limit=limits.get("get_news", 20)),
                "analyst_ratings": call("get_analyst_ratings", limit=limits.get("get_analyst_ratings", 10)),
                "insider": call("get_insider", limit=limits.get("get_insider", 10))}

    @staticmethod
    def _analyst_task(snapshot: dict[str, Any], note: str = "") -> str:
        return (_note(note) + f"Candidate: {snapshot['ticker']}. The screener specialist proposed it because: "
                f"{snapshot['screener_reason']}\n\nData (fetched before the open):\n```json\n"
                f"{to_json_text(snapshot['data'])}\n```\n\nThe firm's history with this ticker:\n```json\n"
                f"{to_json_text(snapshot['history'])}\n```\n\nWrite the assessment.")


def _note(note: str) -> str:
    """A run's extra task line (a rehearsal), placed first so it frames the data below."""
    return f"{note}\n\n" if note else ""


def _compact(result: dict[str, Any]) -> dict[str, Any]:
    """Drop what an agent cannot use: page URLs in meta and links in news rows (agents never browse, D16)."""
    out = {k: v for k, v in result.items() if k != "meta"}
    meta = result.get("meta") or {}
    out["fetched_at"] = meta.get("fetched_at")
    if meta.get("notes"):
        out["notes"] = meta["notes"]
    if meta.get("parse_warnings"):
        out["parse_warnings"] = meta["parse_warnings"]
    for item in out.get("news") or []:
        item.pop("news_link", None)
    return json.loads(json.dumps(out, default=str))
