"""Research department: step 3 (screens and candidates) and step 4 (one assessment per candidate).

Step 3 runs the screener specialist's tool loop; the accepted attempt's screens become the baseline universe.
Step 4 prepares each candidate's data in code (quote, news, ratings, insider: one page load), has the news reader
fetch the full text of the recent news (D46: the article pages behind the headlines, read by code), adds the memory
brief, stores the exact input and asks the news analyst in one call. Candidates are independent; a failed one does
not stop the step. A candidate the Risk step (step 8, run before step 4) vetoed is recorded `vetoed` and not assessed,
so the CEO never sees it (D60).
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any, Optional

from sqlalchemy import func, select

from company.core.agent import to_json_text
from company.core.clock import NY
from company.core.contracts import (AssessmentCompleted, AssessmentsCompleted, CandidateInfo, CandidatesProposed,
                                    RiskAssessed, ScreenInfo)
from company.core.department import Department, RunContext
from company.core.message import Message
from company.llm.providers.base import ToolSpec, canonical_json
from company.services.database.repositories import Blobs, Runs
from company.services.database.tables import AssessmentRow, CandidateRow, NewsArticleRow, NewsItemRow, ScreenRow
from company.services.finviz.errors import BlockedError, CapExceededError, FetchError, ParseError, ValidationError
from company.services.finviz.normalize import MONTHS, latest_year
from company.services.finviz.tool_specs import tool_definitions
from company.services.news import Article, InputLimits, ItemOutcome, NewsPack

from .insider_scan import scan as scan_insiders
from .schemas import assessment_validator, candidate_list_validator, input_articles, input_headlines
from .tools import ScreenerTools

STATUS_OF = {"refused": "refused", "truncated": "truncated", "invalid_output": "failed", "failed": "failed"}
log = logging.getLogger("company.research")
NEWS_TABLE_MISSING = "news_table_missing"
LAYOUT_MIN_PAGES = 3                         # missing news tables on >half of at least 3 pages = layout change
NEWS_PAGE = 100                              # all headlines on the quote page: the reader needs every fresh one (D46)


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
    subscribes_to = ("outcomes.measured", "candidates.proposed", "prices.captured")
    publishes = ("candidates.proposed", "assessment.completed", "assessments.completed", "insiders.scanned")

    def handle(self, message: Message, ctx: RunContext) -> None:
        if message.type == "prices.captured":           # step 9, the insider book (D63): code only
            scan_insiders(ctx, ctx.service("insider_book"), ctx.services.get("insider_floor"), self.name)
        elif message.type == "outcomes.measured":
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
                                                                      ScreenRow.attempt == attempt)
                                              .order_by(ScreenRow.n)))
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
            days = _fresh_days(ctx)
            usable = usable_rows(screens, ctx.now(), days)
            proposed = len(picks)
            target, added = fill_candidates([p.ticker for p in picks], usable, plan.max_candidates)
            left = {x.ticker.upper(): x.reason for x in out.value.left_out}
            for u in added:                          # the candidate rule (owner 2026-10-26), marked as the code's
                reason = (f"Added by code (the specialist proposed {proposed} of {target}): row {u.row} of screen "
                          f"{u.n}, newest headline {u.news_time}"
                          + (f"; left out by the specialist: {left[u.ticker]}" if u.ticker in left else ""))
                tx.session.add(CandidateRow(run_id=ctx.run_id, ticker=u.ticker, reason=reason, screen_id=u.screen_id,
                                            added_by_code=True))
                picks.append(CandidateInfo(ticker=u.ticker, reason=reason, screen_id=u.screen_id, added_by_code=True))
            note = (f"candidate rule: the smaller of the limit ({plan.max_candidates}) and the usable rows with a "
                    f"headline from the last {days} days ({len(usable)}) is {target}; the specialist proposed "
                    f"{proposed}; the code added {len(added)}" +
                    (f" ({', '.join(u.ticker for u in added)})" if added else ""))
            tx.publish(CandidatesProposed(status="done", attempt=attempt, screens=infos, candidates=picks,
                                          universe=sorted(universe), note=note,
                                          left_out=[x.model_dump() for x in out.value.left_out]))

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
        vetoed = risk_vetoes(ctx)
        lists: dict[str, list[str]] = {"assessed": [], "failed": [], "late": [], "budget_skipped": [], "vetoed": []}
        quality = DataQuality()
        coverage: list[dict[str, Any]] = []
        stop: str | None = None
        reader = ctx.services.get("news")
        counts = getattr(reader, "browser_counts", None)
        before = counts() if counts else {}
        try:
            for n, c in enumerate(proposed.candidates):
                if c.ticker in done:                                      # resume: never assess twice
                    result = done[c.ticker]
                elif c.ticker.upper() in vetoed:                          # D60: no assessment, so no pick
                    result = self._record(ctx, AssessmentCompleted(ticker=c.ticker, status="vetoed",
                                                                   note=vetoed[c.ticker.upper()]))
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
                    later = sum(1 for x in proposed.candidates[n + 1:]
                                if x.ticker not in done and x.ticker.upper() not in vetoed)
                    result = self._assess_one(ctx, agent, c, quality, later, coverage)
                    if result.status in ("late", "budget_skipped"):
                        stop = result.status
                key = "failed" if result.status in ("failed", "refused", "truncated") else result.status
                lists[key].append(c.ticker)
        finally:
            if reader is not None:
                reader.close()                                            # the browser closes after the last candidate
        chrome = {k: v - before.get(k, 0) for k, v in counts().items()} if counts else {}
        status = ("failed" if quality.layout_change else "late" if lists["late"]
                  else "budget_reached" if lists["budget_skipped"] else "done")
        if quality.layout_change:
            log.error("run %s: %s", ctx.run_id, quality.layout_change)
        with ctx.transaction(self.name) as tx:
            tx.publish(AssessmentsCompleted(status=status, note=quality.layout_change, quote_pages=quality.pages,
                                            news_table_missing=quality.news_missing,
                                            parse_warnings=quality.warnings,
                                            news_coverage=_sum_coverage(coverage, chrome),
                                            **lists))

    def _assess_one(self, ctx: RunContext, agent: Any, c: CandidateInfo, quality: DataQuality, later: int = 0,
                    coverage: list[dict[str, Any]] | None = None) -> AssessmentCompleted:
        plan, gw = ctx.plan, ctx.service("finviz")
        if ctx.finviz_left() < 1:
            return self._record(ctx, AssessmentCompleted(ticker=c.ticker, status="failed",
                                                         note="the run's Finviz page-load budget is used up"))
        try:
            data, news_full = self._inputs(ctx, gw, c.ticker, agent.config.input_limits)
        except (ValidationError, FetchError, ParseError) as e:
            return self._record(ctx, AssessmentCompleted(ticker=c.ticker, status="failed",
                                                         note=f"data: {type(e).__name__}: {e}"))
        quality.add(c.ticker, data)
        if quality.layout_change:                                     # stop before spending on broken pages
            return self._record(ctx, AssessmentCompleted(ticker=c.ticker, status="failed",
                                                         note=quality.layout_change))
        pack = self._news_pack(ctx, c.ticker, news_full, agent.config.input_limits, later)
        if pack is not None and coverage is not None:
            coverage.append({**pack.coverage(), "ticker": c.ticker})
        data = _with_news(data, pack, agent.config.input_limits.get("get_news", 20))
        history = ctx.service("memory").ticker_history(c.ticker, ctx.now(), ctx.run_id)
        snapshot = {"ticker": c.ticker, "screener_reason": c.reason, "data": data, "history": history}
        validator = assessment_validator(c.ticker, input_headlines(data), input_articles(data))
        out = agent.run(self._analyst_task(snapshot, plan.task_note), mandate=ctx.service("mandate"),
                        validators=[validator],
                        run_id=ctx.run_id, subject=c.ticker,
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
            dropped, cut = getattr(validator, "dropped", 0), getattr(validator, "cut", 0)
            note = "; ".join(x for x in (f"{dropped} empty evidence row(s) dropped" if dropped else "",
                                         f"{cut} evidence row(s) beyond the first 5 dropped" if cut else "") if x)
            result = AssessmentCompleted(ticker=c.ticker, status="assessed", assessment=a, assessment_id=row.id,
                                         note=f"{note} (no repair)" if note else "")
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
    def _inputs(ctx: RunContext, gw: Any, ticker: str, limits: dict[str, int]) -> tuple[dict[str, Any], dict[str, Any]]:
        """Quote, news, ratings and insider rows (one page load; the gateway caches the page for the others).

        -> (the analyst's data, the full get_news result with links for the news reader). The news list holds every
        headline on the page here; _with_news later keeps the fresh ones and the older ones up to the get_news limit."""
        def call(name: str, **kw: Any) -> dict[str, Any]:
            return ctx.finviz_call(gw.call, name, {"ticker": ticker, **kw}).to_dict()
        quote = _compact(call("get_quote"))
        news_full = call("get_news", limit=NEWS_PAGE)
        data = {"quote": quote, "news": _compact(json.loads(json.dumps(news_full, default=str))),
                "analyst_ratings": _compact(call("get_analyst_ratings", limit=limits.get("get_analyst_ratings", 10))),
                "insider": _compact(call("get_insider", limit=limits.get("get_insider", 10)))}
        return data, news_full

    def _news_pack(self, ctx: RunContext, ticker: str, news_full: dict[str, Any], limits: dict[str, int],
                   later: int) -> Optional[NewsPack]:
        """The full texts of the candidate's recent news (D46): read now, or reused from this run's rows on a resume.
        None when no news reader is configured (the headline list then stays as before D46)."""
        reader = ctx.services.get("news")
        if reader is None:
            return None
        stored = _stored_pack(ctx, ticker)
        if stored is not None:
            return stored
        gw = ctx.service("finviz")
        reserve = later * reader.s.limits.finviz_reserve_per_candidate
        stop_at = ctx.plan.analyst_cutoff - dt.timedelta(minutes=reader.s.limits.stop_reading_minutes_before_cutoff)
        run_at = _run_start(ctx)
        try:
            pack = reader.read(ctx.run_id, ticker, news_full, run_at, stop_at, InputLimits.from_agent(limits),
                               lambda fn, *a: ctx.finviz_call(fn, *a), lambda: ctx.finviz_left() - reserve)
        except (BlockedError, CapExceededError):               # a Finviz block or the cap still stops the run
            raise
        except Exception as e:                                 # never the whole step (rehearsal 2026-10-26)
            log.exception("run %s candidate %s: the news reader failed; the analyst gets the headlines without texts",
                          ctx.run_id, ticker)
            with ctx.db.session() as s:
                Runs.add_note(s, ctx.run_id, f"news reader failed for {ticker} (headlines without texts): "
                                             f"{type(e).__name__}: {str(e)[:200]}")
            return None
        for note in pack.notes:
            log.warning("run %s candidate %s: %s", ctx.run_id, ticker, note)
        failed = {k: v for k, v in pack.coverage()["no_text"].items()}
        if failed:
            log.info("run %s candidate %s news: no text for %s", ctx.run_id, ticker, failed)
        shown = _shown_positions(pack, limits.get("get_news", 20))
        with ctx.transaction(self.name) as tx:
            for it in pack.items:
                if it.position not in shown:
                    continue
                tx.session.add(NewsItemRow(run_id=ctx.run_id, ticker=ticker, position=it.position, headline=it.headline,
                                           news_source=it.source, news_datetime=it.when, link=it.link, fresh=it.fresh,
                                           event=it.event, role=it.role, status=it.status, reason=it.reason[:64],
                                           article_ref=it.article, attempts=it.attempts))
            for a in pack.articles:
                tx.session.add(NewsArticleRow(run_id=ctx.run_id, ticker=ticker, ref=a.ref, position=a.position,
                                              headline=a.headline, news_source=a.source, headline_date=a.date, url=a.url,
                                              site=a.site, source_kind=a.kind, method=a.method, title=a.title[:500],
                                              published=str(a.published)[:64], text=a.text,
                                              chars_extracted=a.chars_extracted, chars_trimmed=a.chars_trimmed,
                                              removed=a.removed, truncated=a.truncated, fetched_at=a.fetched_at,
                                              seconds=a.seconds))
        return pack

    @staticmethod
    def _analyst_task(snapshot: dict[str, Any], note: str = "") -> str:
        return (_note(note) + f"Candidate: {snapshot['ticker']}. The screener specialist proposed it because: "
                f"{snapshot['screener_reason']}\n\nData (fetched before the open):\n```json\n"
                f"{to_json_text(snapshot['data'])}\n```\n\nThe firm's history with this ticker:\n```json\n"
                f"{to_json_text(snapshot['history'])}\n```\n\nWrite the assessment.")


@dataclass(frozen=True)
class Usable:
    """A usable row: a row of the run's screens whose newest headline is from the last `days` days (News Time)."""
    ticker: str
    screen_id: int
    n: int                                   # the screen's number in the run
    row: int                                 # the row's place in the screen (its sort order), from 1
    news_time: str


NEWS_AGE = re.compile(r"(\d+)\s*(min|mins|minute|minutes|hour|hours|hr|hrs|day|days)", re.I)
NEWS_DAY = re.compile(r"([A-Z][a-z]{2})-(\d{1,2})")


def risk_vetoes(ctx: RunContext) -> dict[str, str]:
    """D60: the candidates this run's Risk step (step 8, before step 4) vetoed -> why. Empty in shadow mode and when
    the step did not finish (no veto is applied then; the report shows the step's status)."""
    message = ctx.board.latest(ctx.run_id, "risk.assessed")
    if message is None:
        return {}
    risk: RiskAssessed = message.parsed()
    if risk.mode != "veto" or risk.status != "done":
        return {}
    return {c.ticker.upper(): ("vetoed by the Risk rules: " + "; ".join(
        f"{f.code}: {f.detail}" for f in c.flags if f.severity == "veto"))[:500]
        for c in risk.checks if c.role == "candidate" and c.would_veto}


def headline_fresh(news_time: Any, now: dt.datetime, days: int) -> bool:
    """Finviz's News Time ("33 min", "2 hours" for today's news, "Oct-14" before) within `days` days of `now` (New
    York dates); an unknown or empty value is not fresh."""
    text = str(news_time or "").strip()
    m = NEWS_AGE.fullmatch(text)
    if m:
        n, unit = int(m[1]), m[2].lower()
        hours = n / 60 if unit.startswith("min") else n * 24 if unit.startswith("day") else n
        return hours <= days * 24
    m = NEWS_DAY.fullmatch(text)
    if m and m[1] in MONTHS:
        today = now.astimezone(NY).date()
        return (today - latest_year(MONTHS[m[1]], int(m[2]), today)).days <= days
    return False


def usable_rows(screens: list[ScreenRow], now: dt.datetime, days: int) -> list[Usable]:
    """The usable rows in screen order (screens by number, rows in their sort order), each ticker once, never SPY."""
    out: list[Usable] = []
    seen: set[str] = set()
    for sc in sorted(screens, key=lambda r: r.n):
        for k, r in enumerate(sc.rows, 1):
            t = str(r.get("ticker") or "").upper()
            if t and t != "SPY" and t not in seen and headline_fresh(r.get("news_time"), now, days):
                seen.add(t)
                out.append(Usable(t, sc.id, sc.n, k, str(r.get("news_time"))))
    return out


def fill_candidates(proposed: list[str], usable: list[Usable], max_candidates: int) -> tuple[int, list[Usable]]:
    """The candidate rule (owner 2026-10-26): target = min(max_candidates, usable rows). When the specialist proposed
    fewer than the target, the usable rows it did not propose are added in screen order until the list has `target`
    candidates; -> (target, the rows added)."""
    target = min(max_candidates, len(usable))
    have = {t.upper() for t in proposed}
    added: list[Usable] = []
    for u in usable:
        if len(have) + len(added) >= target:
            break
        if u.ticker not in have:
            added.append(u)
    return target, added


def _fresh_days(ctx: RunContext) -> int:
    """The news reader's fresh window (news.yaml selection.fresh_days), 7 without a reader."""
    reader = ctx.services.get("news")
    return int(getattr(getattr(getattr(reader, "s", None), "selection", None), "fresh_days", 7) or 7)


def _note(note: str) -> str:
    """A run's extra task line (a rehearsal), placed first so it frames the data below."""
    return f"{note}\n\n" if note else ""


def _run_start(ctx: RunContext) -> dt.datetime:
    """The run's start: the fresh window (7 days before the run) is counted from it, also on a resume."""
    with ctx.db.session() as s:
        return Runs.get(s, ctx.run_id).started_at


def _shown_positions(pack: NewsPack, older_limit: int) -> set[int]:
    """Headlines in the analyst's list: every fresh one and the catalyst story, then older ones up to the limit."""
    shown: set[int] = set()
    for it in sorted(pack.items, key=lambda i: i.position):
        if it.status != "older" or len(shown) < older_limit:
            shown.add(it.position)
    return shown


def _with_news(data: dict[str, Any], pack: Optional[NewsPack], older_limit: int) -> dict[str, Any]:
    """The analyst's news input (D46): the headline list with each fresh headline's text outcome, the full texts.

    Built from the pack's items (not from the page rows), so a resumed run shows exactly what was stored even if the
    page has gained headlines since; times are New York times, the dates the articles carry."""
    news = dict(data["news"])
    if pack is None:                                   # no reader: the headline list as before D46
        news["news"] = list(news.get("news") or [])[:older_limit]
        return {**data, "news": news}
    by_pos = {it.position: it for it in pack.items}
    listed = []
    for pos in sorted(_shown_positions(pack, older_limit)):
        it = by_pos[pos]
        row = {"news_datetime": it.when.astimezone(NY).isoformat() if it.when else None, "news_headline": it.headline,
               "news_source": it.source or None}
        listed.append({**row, "full_text": it.label()} if it.status != "older" else row)
    news["news"] = listed
    if pack.catalyst_position is not None and news.get("why_moving"):
        cat = by_pos.get(pack.catalyst_position)
        if cat is not None:
            news["why_moving"] = {**news["why_moving"], "catalyst_headline": cat.headline,
                                  "full_text": cat.label()}
    return {**data, "news": news, "articles": [a.for_analyst() for a in pack.articles]}


def _stored_pack(ctx: RunContext, ticker: str) -> Optional[NewsPack]:
    """This run's stored news rows for the ticker (a resumed run reuses them instead of reading again)."""
    with ctx.db.session() as s:
        items = list(s.scalars(select(NewsItemRow).where(NewsItemRow.run_id == ctx.run_id, NewsItemRow.ticker == ticker)
                               .order_by(NewsItemRow.position)))
        if not items:
            return None
        arts = list(s.scalars(select(NewsArticleRow).where(NewsArticleRow.run_id == ctx.run_id,
                                                           NewsArticleRow.ticker == ticker).order_by(NewsArticleRow.ref)))
    outcomes = [ItemOutcome(position=i.position, headline=i.headline, source=i.news_source, when=i.news_datetime,
                            link=i.link, fresh=i.fresh, event=i.event, role=i.role, status=i.status, reason=i.reason,
                            article=i.article_ref, attempts=list(i.attempts)) for i in items]
    articles = [Article(ref=a.ref, position=a.position, headline=a.headline, source=a.news_source, date=a.headline_date,
                        role=next((i.role for i in items if i.position == a.position), "other"), url=a.url,
                        site=a.site, kind=a.source_kind, method=a.method, title=a.title, published=a.published,
                        text=a.text, chars_extracted=a.chars_extracted, chars_trimmed=a.chars_trimmed,
                        removed=list(a.removed), truncated=a.truncated, fetched_at=a.fetched_at, seconds=a.seconds)
                for a in sorted(arts, key=lambda x: int(x.ref[1:]))]
    catalyst = next((i.position for i in items if i.role == "catalyst"), None)
    return NewsPack(items=outcomes, articles=articles, catalyst_position=catalyst,
                    events=len({i.event for i in items if i.event is not None}))


def _sum_coverage(parts: list[dict[str, Any]], chrome: dict[str, int] | None = None) -> dict[str, Any]:
    """The run's news coverage (the daily report's line): sums over the candidates read in this pass, with the
    browser's share of the pass (`chrome`: Chrome starts and restarts) and its retries and texts lost to a crash."""
    if not parts:
        return {}
    out: dict[str, Any] = {"candidates": len(parts)}
    for key in ("fresh", "events", "read", "same_event", "skipped", "page_opens", "finviz_loads", "edgar_requests"):
        out[key] = sum(int(p.get(key) or 0) for p in parts)
    out["seconds"] = round(sum(float(p.get("seconds") or 0) for p in parts), 1)
    for key in ("sources", "over_limit", "no_text"):
        total: Counter = Counter()
        for p in parts:
            total.update(p.get(key) or {})
        out[key] = dict(total)
    sites: dict[str, Counter] = {}
    for p in parts:
        for site, outcomes in (p.get("sites") or {}).items():
            sites.setdefault(site, Counter()).update(outcomes)
    out["sites"] = {k: dict(v) for k, v in sorted(sites.items())}
    out["chrome"] = {"starts": int((chrome or {}).get("starts", 0)), "restarts": int((chrome or {}).get("restarts", 0)),
                     "retries": sum(int(p.get("retries") or 0) for p in parts),
                     "lost_to_crash": [f"{p.get('ticker', '')} {x}".strip() for p in parts
                                       for x in p.get("lost_to_crash") or []]}
    return out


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
