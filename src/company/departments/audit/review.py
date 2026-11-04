"""Run review (owner request 2026-10-10): one Markdown file showing how the agents worked in one run, written for
every rehearsal and, on request, for a daily run (the header says which; nothing is loaded from Finviz).

Sections, in order: (1) the board messages, so the hand-offs are visible; (2) the screener's tool calls, screens and
candidates; (3) per candidate the input the analyst saw, the news reading (every headline's outcome with the sources
tried, then the complete texts the analyst received, D46) and the full assessment; (4) the CEO's output in full; (5)
every LLM call with tokens, cost and latency, then the totals. API errors are quoted verbatim. Everything is read from
the database (messages, stored requests and responses, D38), so the review shows exactly what the agents saw. Written
in English, because it quotes the agents' English inputs and outputs for the owner and the architecture desk.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sqlalchemy import select

from company.core.clock import NY
from company.llm.replay import load_request
from company.services.database.engine import Database
from company.services.database.repositories import Blobs
from company.services.database.tables import (AssessmentRow, BaselineRow, CandidateRow, DecisionRow, LlmCallRow,
                                              MessageRow, NewsArticleRow, NewsItemRow, PredictionRow, RunRow,
                                              ScreenRow)
from company.services.news import coverage_line, sites_line

from .reports import cell, usd

QUOTE_KEYS = ("price", "prev_close", "change_pct", "price_label", "price_datetime", "price_session", "ext_price",
              "ext_change_pct", "volume", "avg_volume", "rel_volume", "market_cap", "shares_float", "short_float",
              "short_ratio", "earnings_date", "earnings_timing", "earnings_is_upcoming", "eps_surprise_pct",
              "revenue_surprise_pct", "perf_week", "perf_month", "rsi14", "high_52w_distance", "low_52w_distance",
              "insider_own", "insider_trans", "inst_own", "recom", "target_price", "sector", "industry", "country",
              "exchange")
ARG_CHARS = 160
RESULT_CHARS = 300


def write_review(db: Database, reports_dir: Path, run_id: str) -> Path:
    text = review(db, run_id)
    reports_dir.mkdir(parents=True, exist_ok=True)
    path = reports_dir / f"review-{run_id}.md"
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def review(db: Database, run_id: str) -> str:
    with db.session() as s:
        run = s.get(RunRow, run_id)
        if run is None:
            raise KeyError(f"run {run_id} not found in {db.url}")
        calls = list(s.scalars(select(LlmCallRow).where(LlmCallRow.run_id == run_id).order_by(LlmCallRow.id)))
        lines = _header(run, calls)
        lines += _board(list(s.scalars(select(MessageRow).where(MessageRow.run_id == run_id)
                                       .order_by(MessageRow.seq))))
        lines += _screener(s, run_id, [c for c in calls if c.agent == "screener_specialist"])
        lines += _candidates(s, run_id, calls)
        lines += _ceo(s, run_id, [c for c in calls if c.agent == "ceo"])
        lines += _calls(calls)
    return "\n".join(lines) + "\n"


# ----------------------------------------------------------------------------- helpers
def _t(at: Any) -> str:
    return at.astimezone(NY).strftime("%H:%M:%S") if at else "—"


def _short(value: Any, limit: int) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _num(v: Any) -> str:
    return "—" if v is None else str(v)


def _verbatim(text: str) -> list[str]:
    return ["```text", text, "```"]


def _response(s: Any, call: LlmCallRow) -> dict[str, Any] | None:
    return json.loads(Blobs.get(s, call.response_blob)) if call.response_blob else None


def _answer_text(resp: dict[str, Any] | None) -> str:
    return "".join(b.get("text", "") for b in (resp or {}).get("content", []) if b.get("type") == "text")


def _tool_result_payload(block: dict[str, Any]) -> tuple[Any, str]:
    content = block.get("content")
    if isinstance(content, list):
        content = "".join(b.get("text", "") for b in content if isinstance(b, dict))
    text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
    try:
        return json.loads(text), text
    except (TypeError, ValueError):
        return None, text


# ----------------------------------------------------------------------------- sections
def _header(run: RunRow, calls: list[LlmCallRow]) -> list[str]:
    snap = run.config_snapshot or {}
    reh = snap.get("rehearsal") or snap.get("ask") or {}
    specs = snap.get("specs", {})
    ended = f", ended {_t(run.ended_at)}" if run.ended_at else ""
    rehearsal = run.kind in ("rehearsal", "ask")
    company = snap.get("company", {})
    title = {"rehearsal": "Rehearsal", "ask": "Ask"}.get(run.kind, "Run")
    out = [f"# {title} review — run `{run.id}`", "",
           f"- Kind: {run.kind}; status: **{run.status}**; target session {run.trading_date}; started "
           f"{run.started_at.astimezone(NY):%Y-%m-%d %H:%M:%S} New York{ended}"]
    if rehearsal:
        out += [f"- Candidates allowed: {reh.get('max_candidates', company.get('max_candidates'))}; gates and "
                f"deadlines: {reh.get('gates_and_deadlines', '—')} (run window and cutoffs ignored)",
                f"- Task-message note: {reh.get('task_note') or '(none)'}",
                f"- API key check (zero cost): {'; '.join(reh.get('key_check', [])) or '—'}"]
    else:
        cuts = company.get("run", {})
        out += [f"- Candidates allowed: {company.get('max_candidates')}; cutoffs (New York): analysts "
                f"{cuts.get('analyst_cutoff', '—')}, CEO {cuts.get('decision_cutoff', '—')}; calibration: "
                f"{'yes' if run.calibration else 'no'}"]
    out += ["- Models: " + "; ".join(f"{n} {d.get('model')} (effort {d.get('effort')}, max_tokens "
                                     f"{d.get('max_tokens')}, timeout {d.get('timeout_s')} s)"
                                     for n, d in sorted(specs.items())),
            f"- Finviz page loads: {run.finviz_requests}; LLM calls: {len(calls)}; cost {usd(run.cost_usd)}",
            "- Excluded from every scorecard, cohort and memory brief; written to the dry-run database." if rehearsal
            else f"- Measured and part of the scorecard: cohort key `{run.cohort_key or '—'}`, "
                 f"{'owns the day slot' if run.slot else 'no slot'}.", ""]
    if run.notes:
        out += ["Run notes:", ""] + [f"- {cell(n)}" for n in run.notes] + [""]
    return out


def _board(messages: list[MessageRow]) -> list[str]:
    out = ["## 1. Board messages (hand-offs in sequence)", "",
           "| # | Time (New York) | Type | Author | Subject | Status | Note |", "|---|---|---|---|---|---|---|"]
    for m in messages:
        p = m.payload or {}
        out.append(f"| {m.seq} | {_t(m.created_at)} | `{m.type}` | {m.author} | {m.subject or ''} | "
                   f"{p.get('status', '')} | {cell(_short(p.get('note', ''), 160))} |")
    return out + [""]


def _screener(s: Any, run_id: str, calls: list[LlmCallRow]) -> list[str]:
    out = ["## 2. Screener specialist", "", "### Tool calls", ""]
    last = next((c for c in reversed(calls) if c.request_blobs), None)
    if last is None:
        out += ["The screener made no LLM call.", ""]
    else:
        out += _tool_calls(s, last)
    screens = list(s.scalars(select(ScreenRow).where(ScreenRow.run_id == run_id)
                             .order_by(ScreenRow.attempt, ScreenRow.n)))
    out += ["### Screens", ""]
    if not screens:
        out += ["No screen was executed.", ""]
    else:
        out += ["| Screen | Id | Kind | Filters or preset | Signal | Sort | Finviz total | Loaded | Dropped (empty) | "
                "Left | Accepted |", "|---|---|---|---|---|---|---|---|---|---|---|"]
        for sc in screens:
            sort = ("-" if sc.descending else "") + sc.sort if sc.sort else ""
            dropped = "—" if sc.rows_dropped is None else f"{sc.rows_dropped} ({sc.rows_dropped_empty or 0})"
            name = cell(sc.preset or ", ".join(sc.filters) or "—")
            out.append(f"| {sc.attempt}.{sc.n} | {sc.id} | {sc.kind} | {name} | {sc.signal or ''} | {sort} | "
                       f"{_num(sc.total)} | {_num(sc.rows_loaded)} | {dropped} | "
                       f"{len(sc.rows)} | {'yes' if sc.accepted else 'no'} |")
        out += [""] + [f"- Screen {sc.attempt}.{sc.n} rationale: {cell(sc.rationale) or '—'}" for sc in screens]
        out.append("")
    cands = list(s.scalars(select(CandidateRow).where(CandidateRow.run_id == run_id).order_by(CandidateRow.id)))
    ids = {sc.id: f"{sc.attempt}.{sc.n}" for sc in screens}
    out += ["### Candidates", ""]
    if not cands:
        out += ["No candidate was proposed.", ""]
    else:
        out += ["| Ticker | Screen | Proposed by | Reason | Status |", "|---|---|---|---|---|"]
        out += [f"| {c.ticker} | {ids.get(c.screen_id, c.screen_id)} | "
                f"{'code (candidate rule)' if c.added_by_code else 'specialist'} | {cell(c.reason)} | {c.status} |"
                for c in cands]
        out.append("")
    proposed = s.scalars(select(MessageRow).where(MessageRow.run_id == run_id,
                                                  MessageRow.type == "candidates.proposed")
                         .order_by(MessageRow.seq.desc())).first()
    payload = (proposed.payload or {}) if proposed is not None else {}
    if payload.get("note"):                              # "candidate rule: ..." (or why the step failed)
        note = cell(payload["note"])
        out += [f"{note[:1].upper()}{note[1:]}.", ""]
    if payload.get("left_out"):
        out += ["### Usable rows the specialist left out", "", "| Ticker | Screen | Reason |", "|---|---|---|"]
        out += [f"| {x.get('ticker')} | {ids.get(x.get('screen_id'), x.get('screen_id'))} | {cell(x.get('reason', ''))} |"
                for x in payload["left_out"]]
        out.append("")
    base = s.scalars(select(BaselineRow).where(BaselineRow.run_id == run_id)).first()
    out += [f"Random baseline: {', '.join(base.tickers) or '—'} (from {base.universe_size} screen rows, seed "
            f"{base.seed})." if base else "Random baseline: not drawn.", ""]
    return out


def _tool_calls(s: Any, last: LlmCallRow) -> list[str]:
    """The screener's whole tool loop from its last stored request (append-only) and that call's response."""
    req = load_request(s, last.request_blobs)
    messages = list(req.messages)
    resp = _response(s, last)
    if resp is not None:
        messages.append({"role": "assistant", "content": resp.get("content", [])})
    uses: list[tuple[int, dict[str, Any]]] = []
    results: dict[str, dict[str, Any]] = {}
    turn = 0
    for m in messages:
        content = m.get("content")
        if not isinstance(content, list):
            continue
        if m.get("role") == "assistant":
            turn += 1
            uses += [(turn, b) for b in content if b.get("type") == "tool_use"]
        else:
            results.update({b.get("tool_use_id"): b for b in content if b.get("type") == "tool_result"})
    if not uses:
        return ["The screener called no tool.", ""]
    out = ["| # | Turn | Tool | Arguments | Result |", "|---|---|---|---|---|"]
    for i, (turn, u) in enumerate(uses, 1):
        r = results.get(u.get("id"))
        out.append(f"| {i} | {turn} | `{u.get('name')}` | {cell(_short(u.get('input', {}), ARG_CHARS))} | "
                   f"{cell(_result_summary(r))} |")
    return out + [""]


def _result_summary(block: dict[str, Any] | None) -> str:
    if block is None:
        return "not executed (no tool result)"
    data, text = _tool_result_payload(block)
    if block.get("is_error"):
        if isinstance(data, dict):
            problem = data.get("problem") or data.get("error") or text
            hint = f"; suggestions: {data['suggestions']}" if data.get("suggestions") else ""
            return "**error:** " + _short(f"{problem}{hint}", RESULT_CHARS)
        return "**error:** " + _short(text, RESULT_CHARS)
    if isinstance(data, dict):
        if "screen_id" in data:
            notes = "; ".join(data.get("notes") or [])
            rows = len(data.get("rows") or [])
            return (f"screen_id {data['screen_id']}: total {data.get('total', '—')}, {rows} rows"
                    + (f" ({_short(notes, 200)})" if notes else ""))
        if "url" in data:
            return f"built: {data['url']}"
        rows = data.get("rows")
        if isinstance(rows, list):
            return f"ok: {len(rows)} rows"
    return f"ok ({len(text)} characters)"


def _candidates(s: Any, run_id: str, calls: list[LlmCallRow]) -> list[str]:
    out = ["## 3. Candidates: the analyst's input and assessment", ""]
    cands = list(s.scalars(select(CandidateRow).where(CandidateRow.run_id == run_id).order_by(CandidateRow.id)))
    if not cands:
        return out + ["No candidate.", ""]
    notes = {m.subject: (m.payload or {}) for m in s.scalars(
        select(MessageRow).where(MessageRow.run_id == run_id, MessageRow.type == "assessment.completed"))}
    done = s.scalars(select(MessageRow).where(MessageRow.run_id == run_id,
                                              MessageRow.type == "assessments.completed")).first()
    coverage = (done.payload or {}).get("news_coverage") if done is not None else None
    if coverage:
        out += [f"News reading (D46), this run: {coverage_line(coverage)}.", "",
                f"Outcome per site tried (no site is skipped in advance; a wall is recorded): {sites_line(coverage)}.", ""]
    for c in cands:
        out += [f"### {c.ticker} — {c.status}", ""]
        a = s.scalars(select(AssessmentRow).where(AssessmentRow.run_id == run_id,
                                                  AssessmentRow.ticker == c.ticker)).first()
        mine = [x for x in calls if x.agent == "news_analyst" and x.subject == c.ticker]
        snapshot = json.loads(Blobs.get(s, a.input_blob)) if a else _input_from_request(s, mine)
        if snapshot is None:
            out += ["The analyst received no input (no data was prepared).", ""]
        else:
            out += _analyst_input(snapshot)
        out += _news_reading(s, run_id, c.ticker)
        if a is not None:
            out += _assessment(a)
            note = notes.get(c.ticker, {}).get("note", "")
            if note:
                out += [f"Note: {cell(note)}", ""]
        else:
            note = notes.get(c.ticker, {}).get("note", "")
            out += [f"**No assessment.** Status {c.status}" + (f": {cell(note)}" if note else "."), ""]
        for x in mine:
            if x.error:
                out += [f"API error of call {x.id} (verbatim):"] + _verbatim(x.error) + [""]
    return out


def _input_from_request(s: Any, calls: list[LlmCallRow]) -> dict[str, Any] | None:
    """The analyst's input from its first stored request: the JSON blocks of the task message."""
    first = next((c for c in calls if c.request_blobs), None)
    if first is None:
        return None
    req = load_request(s, first.request_blobs)
    content = req.messages[0]["content"]
    text = content if isinstance(content, str) else "".join(b.get("text", "") for b in content)
    blocks = [b.split("\n```", 1)[0] for b in text.split("```json\n")[1:]]
    if not blocks:
        return None
    reason = text.split("proposed it because: ", 1)[1].split("\n\n", 1)[0] if "proposed it because: " in text else ""
    return {"screener_reason": reason, "data": json.loads(blocks[0]),
            "history": json.loads(blocks[1]) if len(blocks) > 1 else []}


def _analyst_input(snapshot: dict[str, Any]) -> list[str]:
    data = snapshot.get("data", {})
    quote = data.get("quote", {})
    fields = {**(quote.get("snapshot") or {}), **(quote.get("header") or {})}
    out = ["#### Input the analyst saw", "", f"Screener's reason: {cell(snapshot.get('screener_reason', ''))}", "",
           f"Fetched at {quote.get('fetched_at', '—')}.", "",
           "| Field | Value |", "|---|---|"]
    out += [f"| {k} | {cell(fields[k])} |" for k in QUOTE_KEYS if k in fields]
    out.append("")
    for block in ("quote", "news", "analyst_ratings", "insider"):
        extra = data.get(block, {})
        for n in extra.get("notes") or []:
            out.append(f"- {block} note: {cell(n)}")
        for w in extra.get("parse_warnings") or []:
            out.append(f"- {block} parse warning: {cell(w)}")
    why = data.get("news", {}).get("why_moving") or {}
    line = (f"{why.get('why_moving_datetime', '—')} — {cell(why['why_moving_headline'])}"
            if why.get("why_moving_headline") else "none on the page.")
    out += ["", "Why is it moving (Finviz's one-line note, shown above the price on the quote page; a summary, not an "
            "independent source): " + line]
    news = data.get("news", {}).get("news") or []
    out += ["", f"Headlines ({len(news)}):", ""]
    if news:
        out += ["| Date | Source | Headline | Full text |", "|---|---|---|---|"]
        out += [f"| {n.get('news_datetime', '—')} | {cell(n.get('news_source') or '—')} | "
                f"{cell(n.get('news_headline', ''))} | {cell(n.get('full_text') or '—')} |" for n in news]
    else:
        out.append("No headlines.")
    ratings = data.get("analyst_ratings", {}).get("analyst_ratings") or []
    out += ["", f"Analyst ratings ({len(ratings)}):", ""]
    if ratings:
        out += ["| Date | Action | Analyst | Rating | Price target |", "|---|---|---|---|---|"]
        for r in ratings:
            rating = " → ".join(x for x in (r.get("rating_change_from"), r.get("rating_change_to")) if x) or "—"
            target = " → ".join(str(x) for x in (r.get("rating_price_target_from"),
                                                 r.get("rating_price_target_to")) if x is not None) or "—"
            out.append(f"| {r.get('rating_date', '—')} | {cell(r.get('rating_action') or '—')} | "
                       f"{cell(r.get('rating_analyst') or '—')} | {cell(rating)} | {target} |")
    else:
        out.append("No analyst ratings.")
    insider = data.get("insider", {}).get("insider_trading") or []
    out += ["", f"Insider rows ({len(insider)}):", ""]
    if insider:
        out += ["| Date | Insider | Relationship | Transaction | Cost | Shares | Value | Form 4 |",
                "|---|---|---|---|---|---|---|---|"]
        out += [f"| {r.get('insider_trade_date', '—')} | {cell(r.get('insider_name', ''))} | "
                f"{cell(r.get('insider_relationship', ''))} | {r.get('insider_transaction', '')} | "
                f"{_num(r.get('insider_cost'))} | {_num(r.get('insider_shares'))} | {_num(r.get('insider_value'))} | "
                f"{r.get('insider_sec_form4', '—')} |" for r in insider]
    else:
        out.append("No insider rows.")
    history = snapshot.get("history")
    shown = {k: v for k, v in data.items() if k != "articles"}
    articles = data.get("articles") or []
    out += ["", "History with this ticker: " + (f"`{_short(history, 400)}`" if history else "none."), "",
            "<details><summary>Complete input as the analyst received it (JSON"
            + (f"; the {len(articles)} full texts are shown below under News reading" if articles else "")
            + ")</summary>", "", "```json", json.dumps(shown, ensure_ascii=False, indent=1), "```", "", "</details>", ""]
    return out


def _news_reading(s: Any, run_id: str, ticker: str) -> list[str]:
    """D46: every headline's outcome with the sources tried, then the complete texts the analyst received."""
    items = list(s.scalars(select(NewsItemRow).where(NewsItemRow.run_id == run_id, NewsItemRow.ticker == ticker)
                           .order_by(NewsItemRow.position)))
    arts = sorted(s.scalars(select(NewsArticleRow).where(NewsArticleRow.run_id == run_id,
                                                         NewsArticleRow.ticker == ticker)),
                  key=lambda a: int(a.ref[1:]) if a.ref[1:].isdigit() else 0)
    if not items:
        return []
    out = ["#### News reading (full texts)", "",
           "| # | Date | Source | Headline | Event | Role | Outcome | Sources tried |", "|---|---|---|---|---|---|---|---|"]
    for i in items:
        if i.status == "older":
            continue
        outcome = {"read": f"read: {i.article_ref}", "same_event": f"same event as {i.article_ref or '—'}"}.get(
            i.status, f"{i.status.replace('_', ' ')}: {i.reason}" if i.reason else i.status)
        tried = "; ".join(f"{a.get('method') or '—'} {_host(a.get('url', ''))} {a.get('outcome', '')} "
                          f"({a.get('seconds', 0)} s)" + (f" [{a['note']}]" if a.get("note") else "")
                          for a in i.attempts) or "—"
        when = i.news_datetime.astimezone(NY).strftime("%Y-%m-%d %H:%M") if i.news_datetime else "—"
        out.append(f"| {i.position} | {when} | {cell(i.news_source or '—')} | {cell(i.headline)} | {i.event or '—'} | "
                   f"{i.role} | {cell(outcome)} | {cell(tried)} |")
    older = sum(1 for i in items if i.status == "older")
    out += ["", f"Older headlines in the list (no full text): {older}.", ""]
    for a in arts:
        out += [f"##### {a.ref} — {cell(a.headline)}", "",
                f"- Headline date {a.headline_date or '—'}, source {cell(a.news_source or '—')}; role of the event: "
                f"{next((i.role for i in items if i.position == a.position), '—')}",
                f"- Read from {a.url} ({a.source_kind}, via {a.method}) in {a.seconds:.1f} s; page title: "
                f"{cell(a.title or '—')}; published: {a.published or '—'}",
                f"- Characters: {a.chars_extracted} extracted, {a.chars_trimmed} after removing "
                f"{', '.join(a.removed) or 'nothing'}, {len(a.text)} given"
                + (" (cut at the limit)" if a.truncated else ""), "", "````text", a.text, "````", ""]
    return out


def _host(url: str) -> str:
    from urllib.parse import urlparse
    if url.startswith("/"):
        return url[:60]
    return (urlparse(url).hostname or url)[:60]


def _assessment(a: AssessmentRow) -> list[str]:
    out = ["#### Assessment", "",
           f"- Direction **{a.direction}**, confidence **{a.confidence}**, pricing case **{a.pricing_case or '—'}**, "
           f"expected move {a.expected_move}, news verdict {a.news_verdict}",
           f"- Catalyst: {cell(a.catalyst)}",
           f"- Summary: {cell(a.summary)}",
           "- Red flags: " + ("; ".join(cell(x) for x in a.red_flags) or "none"),
           "- Thesis breakers: " + ("; ".join(cell(x) for x in a.thesis_breakers) or "none"), ""]
    if a.evidence:
        out += ["| Evidence date | Source | Headline | Article | Quote | Why it matters |", "|---|---|---|---|---|---|"]
        out += [f"| {e.get('date', '')} | {cell(e.get('source', ''))} | {cell(e.get('headline', ''))} | "
                f"{e.get('article') or '—'} | {cell(e.get('quote') or '—')} | {cell(e.get('why', ''))} |"
                for e in a.evidence]
    else:
        out.append("Evidence: none.")
    return out + [""]


def _ceo(s: Any, run_id: str, calls: list[LlmCallRow]) -> list[str]:
    out = ["## 4. CEO", ""]
    d = s.scalars(select(DecisionRow).where(DecisionRow.run_id == run_id)).first()
    if d is None:
        out += ["The CEO step made no decision in this run.", ""]
    else:
        out += [f"- Decision: **{d.status}** at {_t(d.decided_at)} New York",
                f"- rejected_note: {cell(d.rejected_note) or '(empty)'}",
                f"- no_pick_reason: {cell(d.no_pick_reason) or '(empty)'}", ""]
        picks = list(s.scalars(select(PredictionRow).where(PredictionRow.decision_id == d.id)
                               .order_by(PredictionRow.rank)))
        for p in picks:
            out += [f"### Pick {p.rank}: {p.ticker}", "",
                    f"- Direction {p.direction}, conviction **{p.conviction}**, horizon {p.horizon_sessions} sessions",
                    f"- Thesis: {cell(p.thesis)}", f"- Invalidation: {cell(p.invalidation)}",
                    f"- rationale_tr: {cell(p.rationale_tr)}", ""]
    answer = next((c for c in reversed(calls) if c.status == "ok" and c.response_blob), None)
    if answer is not None:
        text = _answer_text(_response(s, answer))
        try:
            text = json.dumps(json.loads(text), ensure_ascii=False, indent=2)
        except ValueError:
            pass
        out += [f"The CEO's final answer (call {answer.id}) as returned:", "", "```json", text, "```", ""]
    for c in calls:
        if c.error:
            out += [f"API error of call {c.id} (verbatim):"] + _verbatim(c.error) + [""]
    return out


def _calls(calls: list[LlmCallRow]) -> list[str]:
    out = ["## 5. LLM calls", ""]
    if not calls:
        return out + ["No LLM call was made.", ""]
    out += ["| # | Agent | Subject | Purpose | Model | Effort | Status | Stop reason | Input | Output | Thinking | "
            "Cache write | Cache read | Cost | Latency |", "|" + "---|" * 15]
    for c in calls:
        cost = usd(c.cost_usd) if c.cost_usd is not None else f"{usd(c.reserved_usd)} reserved"
        latency = "—" if c.latency_ms is None else f"{c.latency_ms / 1000:.1f} s"
        out.append(f"| {c.id} | {c.agent} | {c.subject or ''} | {c.purpose} (step {c.step}, attempt {c.attempt}) | "
                   f"{c.model} | {c.effort} | {c.status} | {c.stop_reason or '—'} | {_num(c.input_tokens)} | "
                   f"{_num(c.output_tokens)} | {_num(c.thinking_tokens)} | {_num(c.cache_write_tokens)} | "
                   f"{_num(c.cache_read_tokens)} | {cost} | {latency} |")
    out += ["", "Totals:", "", "| Agent | Calls | Input | Output | Thinking | Cache write | Cache read | Cost | "
            "Latency (sum) |", "|---|---|---|---|---|---|---|---|---|"]
    groups: dict[str, list[LlmCallRow]] = {}
    for c in calls:
        groups.setdefault(c.agent, []).append(c)
    for name, group in [*groups.items(), ("all", calls)]:
        def total(attr: str, group: list[LlmCallRow] = group) -> int:
            return sum(getattr(c, attr) or 0 for c in group)
        cost = sum(c.cost_usd if c.cost_usd is not None else c.reserved_usd for c in group)
        latency = sum(c.latency_ms or 0 for c in group) / 1000
        label = f"**{name}**" if name == "all" else name
        out.append(f"| {label} | {len(group)} | {total('input_tokens')} | {total('output_tokens')} | "
                   f"{total('thinking_tokens')} | {total('cache_write_tokens')} | {total('cache_read_tokens')} | "
                   f"{usd(cost)} | {latency:.1f} s |")
    out += ["", "Output tokens include thinking (billed as output); thinking is shown only when the API reports it. "
            "A cost marked reserved had no usage reported and stays booked at its reservation.", ""]
    errors = [c for c in calls if c.error]
    if errors:
        out += ["API errors (verbatim):", ""]
        for c in errors:
            out += [f"Call {c.id} ({c.agent}{', ' + c.subject if c.subject else ''}):"] + _verbatim(c.error) + [""]
    return out
