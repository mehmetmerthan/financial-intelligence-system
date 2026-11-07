"""The agent replay (D62): the firm's news analyst and CEO, as they run live, on past gaps the models cannot know.

- **The window:** sessions from 2026-07-01 to 2026-10-27. The models' training data ends before July 2026 (Opus 5.5:
  June 2026, documented; Fable 5.1 and Opus 5.5 named no event of July-October 2026 when asked, 2026-11-07). The last
  session leaves the primary rule's 5 sessions inside the Lab's bars.
- **The candidates:** each session's gaps of 5 % or more at the open in the pre-open universe (`gap_up_open5`, the
  firm's trade, D58), at most `PER_DAY` per session in a fixed pseudo-random order (sha256 of symbol and day), so the
  sample stands for all gaps, not for a chosen kind.
- **What the analyst gets** (the live input's structure, prompt v5 and its validator unchanged):
  - the quote from the daily bars before the open: the pre-market price (taken as the session's first trade, the
    firm's entry), the previous close, the gap, performance, 52-week range, moving averages, RSI, ATR, volatility;
    fundamentals, float, short interest, sector and earnings dates are not in the Lab and the input says so;
  - the news list: Alpaca's items tagged with the symbol from the 7 days before the open, newest first (up to 20),
    and each 8-K / 6-K press release (EX-99) accepted in those 7 days, from SEC EDGAR;
  - the full texts (at most 6, 12,000 characters each, 48,000 in all, as live): the press releases first, then
    Alpaca's article contents, newest first; boilerplate trimmed by the news reader's own trimmer;
  - the insider rows: directors' and officers' open-market purchases (Form 4) of the 90 days before; no ratings.
- **The CEO** (prompt v4, its validator unchanged) gets each session's successful assessments, as live: at least 3,
  picks only among `up` ratings, at most 5.
- **Spend:** in its own ledger (`data/lab/replay/company.db`), never in the production database, so the daily runs'
  monthly cap is not touched; the replay stops at `cap_usd`.
- **The tests, fixed before any call was made:**
  - *adds value:* the CEO's picks minus all replayed gaps (the same days resampled) above zero, with the 95 %
    interval above zero;
  - *profitable:* the CEO's picks' mean net above zero, with the interval above zero;
  - the same two for the analyst's `up` ratings with confidence 4 or 5 (the CEO's pool).
  One period only (the models have not seen it); with about 80 sessions the intervals are wide, so only a large
  effect can pass.
"""
from __future__ import annotations

import bisect
import concurrent.futures as cf
import datetime as dt
import hashlib
import json
import logging
import sqlite3
import threading
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable

from bs4 import BeautifulSoup

from company.core.agent import to_json_text
from company.core.clock import NY
from company.departments.audit.exits import Rule
from company.departments.audit.trades import CostSettings
from company.departments.executive.schemas import prediction_set_validator
from company.departments.research.department import Research
from company.departments.research.schemas import assessment_validator, input_articles, input_headlines
from company.llm.gateway import StructuredOutcome
from company.services.news.edgar import EdgarError, title_lines
from company.services.news.extract import cap_text, trim_boilerplate

from .data import bars_of
from .dilution import contrast
from .exit_grid import bootstrap, interval, mean
from .news import WINDOW_DAYS, load_headlines, open_at
from .study import LabTrade, StudyResult, pct, run_study, summary

log = logging.getLogger(__name__)
START, END = dt.date(2026, 7, 1), dt.date(2026, 10, 27)
PER_DAY = 8
CAP_USD = 300.0
THREADS = 6
NEWS_LIST, TEXTS, TEXT_CHARS, TOTAL_CHARS = 20, 6, 12_000, 48_000        # the analyst's live input limits
INSIDER_DAYS = 90
RELEASE_FORMS = ("8-K", "6-K")
MIN_ASSESSMENTS = 3
MIN_TRADES, MIN_DAYS = 30, 10          # a test needs at least this many trades on this many sessions
SCHEMA = (
    "CREATE TABLE IF NOT EXISTS replay_exhibits (accession TEXT PRIMARY KEY, symbol TEXT, url TEXT, title TEXT, "
    "text TEXT, status TEXT, note TEXT)",
    "CREATE TABLE IF NOT EXISTS replay_assessments (day TEXT, symbol TEXT, status TEXT, direction TEXT, "
    "confidence INTEGER, expected_move TEXT, news_verdict TEXT, pricing_case TEXT, assessment TEXT, snapshot TEXT, "
    "note TEXT, call_id INTEGER, done_at TEXT, PRIMARY KEY (day, symbol))",
    "CREATE TABLE IF NOT EXISTS replay_decisions (day TEXT PRIMARY KEY, status TEXT, picks TEXT, output TEXT, "
    "note TEXT, call_id INTEGER, done_at TEXT)",
)


def prepare(conn: sqlite3.Connection) -> None:
    for statement in SCHEMA:
        conn.execute(statement)


def now_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


# ----------------------------------------------------------------------------- the candidates
def order_key(symbol: str, day: dt.date) -> str:
    return hashlib.sha256(f"replay:{symbol}:{day.isoformat()}".encode()).hexdigest()


def select_events(trades: list[LabTrade], start: dt.date | None = None, end: dt.date | None = None,
                  per_day: int = PER_DAY) -> list[tuple[dt.date, str]]:
    start, end = start or START, end or END
    by_day: dict[dt.date, set[str]] = defaultdict(set)
    for t in trades:
        if t.setup == "gap_up_open5" and start <= t.signal <= end:
            by_day[t.signal].add(t.symbol)
    return [(d, s) for d in sorted(by_day) for s in sorted(by_day[d], key=lambda s: order_key(s, d))[:per_day]]


# ----------------------------------------------------------------------------- texts
def html_text(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style"]):
        tag.decompose()
    return "\n".join(line for line in (" ".join(x.split()) for x in soup.get_text("\n").splitlines()) if line)


def clean(text: str, limit: int) -> tuple[str, list[str], bool]:
    trimmed, removed = trim_boilerplate(text)
    capped, cut = cap_text(trimmed, limit)
    return capped, removed, cut


def release_filings(conn: Any, symbol: str, day: dt.date) -> list[tuple[str, str, dt.datetime, int]]:
    """(accession, form, accepted, cik) of the symbol's 8-K / 6-K accepted in the 7 days before the open."""
    end = open_at(day)
    out = []
    for acc, form, accepted, cik in conn.execute(
            "SELECT accession, form, accepted, cik FROM filings WHERE symbol = ? AND form IN (?, ?) AND accepted IS "
            "NOT NULL AND filed >= ? AND filed <= ?", (symbol, *RELEASE_FORMS,
                                                       (day - dt.timedelta(days=WINDOW_DAYS + 1)).isoformat(),
                                                       day.isoformat())):
        when = dt.datetime.fromisoformat(accepted)
        if end - dt.timedelta(days=WINDOW_DAYS) <= when < end:
            out.append((acc, form, when, cik))
    return sorted(out, key=lambda r: r[2], reverse=True)


@dataclass
class ExhibitSummary:
    filings: int = 0
    stored: int = 0
    without_exhibit: int = 0
    failed: int = 0
    requests: int = 0
    refused: str = ""
    errors: list[str] = field(default_factory=list)


def fetch_exhibits(conn: sqlite3.Connection, edgar: Any, events: list[tuple[dt.date, str]]) -> ExhibitSummary:
    """The press releases (EX-99) of the events' 8-K / 6-K filings, once each (live, SEC only)."""
    prepare(conn)
    out = ExhibitSummary()
    done = {r[0] for r in conn.execute("SELECT accession FROM replay_exhibits WHERE status != 'failed'")}
    wanted = {}
    for day, symbol in events:
        for acc, form, when, cik in release_filings(conn, symbol, day):
            wanted.setdefault(acc, (symbol, form, when, cik))
    out.filings = len(wanted)
    for acc, (symbol, form, when, cik) in sorted(wanted.items()):
        if acc in done:
            continue
        try:
            ex, used = edgar.exhibit(int(cik), acc, when.date(), form)
            out.requests += used
        except EdgarError as e:
            out.failed += 1
            out.errors.append(f"{symbol} {acc}: {e}")
            conn.execute("INSERT OR REPLACE INTO replay_exhibits VALUES (?, ?, '', '', '', 'failed', ?)",
                         (acc, symbol, str(e)[:300]))
            conn.commit()
            if edgar.refused:
                out.refused = edgar.refused
                break
            continue
        if ex is None:
            out.without_exhibit += 1
            conn.execute("INSERT OR REPLACE INTO replay_exhibits VALUES (?, ?, '', '', '', 'none', 'no EX-99')",
                         (acc, symbol))
        else:
            lines = title_lines(ex.html)
            conn.execute("INSERT OR REPLACE INTO replay_exhibits VALUES (?, ?, ?, ?, ?, 'ok', '')",
                         (acc, symbol, ex.url, " ".join(lines[:2])[:300], html_text(ex.html)))
            out.stored += 1
        conn.commit()
    return out


# ----------------------------------------------------------------------------- the analyst's input
def _pct(a: float | None, b: float | None) -> float | None:
    return round((a / b - 1) * 100, 2) if a and b else None


def rsi(closes: list[float], n: int = 14) -> float | None:
    if len(closes) <= n:
        return None
    gains = losses = 0.0
    for k in range(1, n + 1):
        d = closes[k] - closes[k - 1]
        gains, losses = gains + max(d, 0), losses + max(-d, 0)
    ag, al = gains / n, losses / n
    for k in range(n + 1, len(closes)):
        d = closes[k] - closes[k - 1]
        ag, al = (ag * (n - 1) + max(d, 0)) / n, (al * (n - 1) + max(-d, 0)) / n
    return round(100.0 if al == 0 else 100 - 100 / (1 + ag / al), 1)


def quote_of(symbol: str, day: dt.date, rows: list[tuple], company: str, exchange: str) -> dict[str, Any] | None:
    days = [dt.date.fromisoformat(r[0]) for r in rows]
    k = bisect.bisect_left(days, day)
    if k >= len(rows) or days[k] != day or k < 21 or not rows[k][1]:
        return None
    price = rows[k][1]
    past = rows[:k]
    closes = [r[4] for r in past if r[4]]
    prev = closes[-1]
    year = past[-252:]

    def perf(n: int) -> float | None:
        return _pct(price, closes[-n - 1]) if len(closes) > n else None

    def sma(n: int) -> float | None:
        return _pct(price, sum(closes[-n:]) / n) if len(closes) >= n else None

    trs = [max(h - lo, abs(h - pc), abs(lo - pc)) for (_, _, h, lo, _, _), pc in
           zip(past[-14:], [r[4] for r in past[-15:-1]]) if h and lo and pc]
    ranges = [(h - lo) / c * 100 for (_, _, h, lo, c, _) in past[-21:] if h and lo and c]
    hi52, lo52 = max(r[2] for r in year if r[2]), min(r[3] for r in year if r[3])
    when = dt.datetime.combine(day, dt.time(9, 29), tzinfo=NY).isoformat()
    header = {"ticker": symbol, "company": company or None, "exchange": exchange or None, "price": price,
              "price_datetime": when, "price_session": "premarket", "change_pct": _pct(price, prev),
              "change_usd": round(price - prev, 4)}
    snapshot = {"price": price, "prev_close": prev, "change_pct": _pct(price, prev),
                "avg_volume": round(sum(r[5] or 0 for r in past[-63:]) / min(63, len(past))),
                "perf_week": perf(5), "perf_month": perf(21), "perf_quarter": perf(63), "perf_half_y": perf(126),
                "perf_year": perf(252), "high_52w_price": hi52, "high_52w_distance": _pct(price, hi52),
                "low_52w_price": lo52, "low_52w_distance": _pct(price, lo52), "sma20": sma(20), "sma50": sma(50),
                "sma200": sma(200), "rsi14": rsi(closes[-100:]), "atr14": round(sum(trs) / len(trs), 4) if trs else None,
                "volatility_week": round(sum(ranges[-5:]) / len(ranges[-5:]), 2) if ranges else None,
                "volatility_month": round(sum(ranges) / len(ranges), 2) if ranges else None}
    return {"fetched_at": when, "header": header, "snapshot": snapshot,
            "notes": ["Built from daily bars before this session's open. Not available in this input: fundamentals, "
                      "valuation, market cap, float, short interest, analyst targets, the earnings date, sector, "
                      "industry and the company description; the pre-market volume is not known."]}


def insider_rows(conn: Any, cik: int | None, day: dt.date) -> list[dict[str, Any]]:
    if cik is None:
        return []
    rows = conn.execute(
        "SELECT f.filed, p.trans_date, p.shares, p.price, o.director, o.officer, o.title FROM insider_filings f "
        "JOIN insider_purchases p ON p.accession = f.accession JOIN insider_owners o ON o.accession = f.accession "
        "WHERE f.issuer_cik = ? AND f.filed >= ? AND f.filed < ? AND f.plan = 0 AND (o.director = 1 OR o.officer = 1) "
        "ORDER BY f.filed DESC", (cik, (day - dt.timedelta(days=INSIDER_DAYS)).isoformat(), day.isoformat()))
    out = []
    for filed, traded, shares, price, director, officer, title in rows.fetchall()[:10]:
        if not shares or not price:
            continue
        rel = title or ("Officer" if officer else "Director")
        out.append({"insider_trade_date": traded, "insider_relationship": rel, "insider_transaction": "Buy",
                    "insider_cost": price, "insider_shares": shares, "insider_value": round(shares * price),
                    "insider_sec_form4": filed})
    return out


def build_input(conn: Any, day: dt.date, symbol: str, rows: list[tuple], names: dict[str, tuple[str, str]],
                headlines: list[Any], ciks: dict[str, int | None]) -> dict[str, Any] | None:
    company, exchange = names.get(symbol, ("", ""))
    quote = quote_of(symbol, day, rows, company, exchange)
    if quote is None:
        return None
    end = open_at(day)
    fetched = (end - dt.timedelta(minutes=1)).isoformat()
    items = [h for h in headlines if end - dt.timedelta(days=WINDOW_DAYS) <= h.created_at < end]
    entries: list[dict[str, Any]] = []
    for acc, form, when, _cik in release_filings(conn, symbol, day):
        row = conn.execute("SELECT title, text, url, status FROM replay_exhibits WHERE accession = ?",
                           (acc,)).fetchone()
        if row is None or row[3] != "ok" or not row[1].strip():
            continue
        title = row[0] or f"{form} press release"
        entries.append({"when": when, "headline": title, "source": f"SEC EDGAR ({form})", "site": "sec.gov",
                        "role": "press_release", "text": row[1], "kind": "sec"})
    for h in sorted(items, key=lambda h: h.created_at, reverse=True):
        body = html_text(h.content) if h.content.strip() else ""
        entries.append({"when": h.created_at, "headline": h.headline, "source": h.source.capitalize() or "Benzinga",
                        "site": "benzinga.com" if h.source == "benzinga" else h.source, "role": "other",
                        "text": body, "kind": "news"})
    entries.sort(key=lambda e: (e["kind"] != "sec", -e["when"].timestamp()))
    articles, total = [], 0
    for e in entries:
        if not e["text"]:
            e["label"] = "no text found (the news feed has no text for this item)"
            continue
        if len(articles) >= TEXTS or total >= TOTAL_CHARS:
            e["label"] = "not read: over the limit"
            continue
        text, removed, cut = clean(e["text"], min(TEXT_CHARS, TOTAL_CHARS - total))
        if len(text) < 200:
            e["label"] = "no text found (too short after trimming)"
            continue
        ref = f"A{len(articles) + 1}"
        e["label"] = f"read in full: {ref}"
        total += len(text)
        articles.append({"id": ref, "headline": e["headline"], "date": e["when"].astimezone(NY).date().isoformat(),
                         "source": e["source"], "site": e["site"], "role": e["role"], "text": text,
                         "cut_at_limit": cut, "removed": removed})
    listed = sorted(entries, key=lambda e: e["when"], reverse=True)[:NEWS_LIST]
    keep = {id(e) for e in listed} | {id(e) for e in entries if e.get("label", "").startswith("read in full")}
    shown = [e for e in sorted(entries, key=lambda e: e["when"], reverse=True) if id(e) in keep]
    news = {"fetched_at": fetched,
            "news": [{"news_datetime": e["when"].astimezone(NY).isoformat(), "news_headline": e["headline"],
                      "news_source": e["source"], "full_text": e["label"]} for e in shown],
            "notes": [f"{len(shown)} of {len(entries)} headlines of the 7 days before the open (Alpaca's news feed and "
                      "SEC press releases; other sources are not in this input)"]}
    insider = insider_rows(conn, ciks.get(symbol), day)
    data = {"quote": quote, "news": news, "articles": articles,
            "analyst_ratings": {"fetched_at": fetched, "analyst_ratings": [],
                                "notes": ["analyst ratings are not available in this input"]},
            "insider": {"fetched_at": fetched, "insider_trading": insider,
                        "notes": ["open-market purchases by directors and officers (SEC Form 4) of the 90 days before; "
                                  "sales and other transactions are not in this input"]}}
    gap = quote["snapshot"]["change_pct"]
    return {"ticker": symbol, "data": data,
            "screener_reason": f"Up {gap:.1f}% pre-market (a gap of 5% or more before the open).",
            "history": {"earlier_assessments": [], "earlier_picks": [], "ticker": symbol}}


# ----------------------------------------------------------------------------- the calls
@dataclass
class ReplaySummary:
    events: int = 0
    assessed: int = 0
    failed: int = 0
    skipped: int = 0
    no_input: int = 0
    days: int = 0
    decided: int = 0
    picks: int = 0
    budget_stop: bool = False
    errors: list[str] = field(default_factory=list)


def run_analysts(conn: sqlite3.Connection, analyst: Any, mandate: str, events: list[tuple[dt.date, str]],
                 threads: int = THREADS, progress: Callable[[str], None] = lambda _: None) -> ReplaySummary:
    prepare(conn)
    out = ReplaySummary(events=len(events))
    done = {(r[0], r[1]) for r in conn.execute("SELECT day, symbol FROM replay_assessments WHERE status != 'failed'")}
    names = {}
    for s, n, e in conn.execute("SELECT symbol, name, exchange FROM assets"):
        names.setdefault(s, (n, e))
    ciks = {s: c for s, c in conn.execute("SELECT symbol, cik FROM filings_fetched")}
    headlines, _ = load_headlines(conn)
    jobs = []
    for day, symbol in events:
        if (day.isoformat(), symbol) in done:
            out.skipped += 1
            continue
        snap = build_input(conn, day, symbol, bars_of(conn, symbol), names, headlines.get(symbol, []), ciks)
        if snap is None:
            out.no_input += 1
            continue
        jobs.append((day, symbol, snap))
    lock = threading.Lock()
    stop = threading.Event()

    def one(job: tuple) -> tuple:
        day, symbol, snap = job
        if stop.is_set():
            return day, symbol, snap, None
        data = snap["data"]
        validator = assessment_validator(symbol, input_headlines(data), input_articles(data))
        try:
            return day, symbol, snap, analyst.run(Research._analyst_task(snap, ""), mandate=mandate,
                                                  validators=[validator], subject=f"replay {symbol} {day}")
        except Exception as e:                     # recorded as this event's failure and retried by the next run
            log.exception("replay %s %s: the analyst call failed", symbol, day)
            return day, symbol, snap, StructuredOutcome(status="failed", errors=[f"{type(e).__name__}: {e}"[:300]])

    with cf.ThreadPoolExecutor(max_workers=threads) as pool:
        for n, (day, symbol, snap, res) in enumerate(pool.map(one, jobs), start=1):
            if res is None:
                continue
            with lock:
                if res.status == "ok":
                    a = res.value
                    row = ("assessed", a.direction, a.confidence, a.expected_move, a.news_verdict, a.pricing_case,
                           a.model_dump_json(), "")
                    out.assessed += 1
                else:
                    row = ("failed", None, None, None, None, None, None, f"{res.status}: {'; '.join(res.errors)}"[:500])
                    out.failed += 1
                    out.errors.append(f"{symbol} {day}: {row[-1]}")
                    if res.status == "budget_reached":
                        out.budget_stop = True
                        stop.set()
                conn.execute("INSERT OR REPLACE INTO replay_assessments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             (day.isoformat(), symbol, row[0], row[1], row[2], row[3], row[4], row[5], row[6],
                              to_json_text(snap), row[7], res.last_call_id, now_utc()))
                conn.commit()
                if n % 25 == 0:
                    progress(f"{n}/{len(jobs)} assessments; {out.failed} failed")
    return out


def ceo_task(day: dt.date, assessments: list[dict[str, Any]], history: dict[str, Any]) -> str:
    """The CEO's live task text (departments/executive/department.py `_task`), for a replayed session."""
    return (f"Decision for the regular session that opens {open_at(day).isoformat()} (New York).\n\n"
            f"Today's assessments:\n```json\n{to_json_text(assessments)}\n```\n\n"
            f"The firm's history with these tickers:\n```json\n{to_json_text(history)}\n```\n\n"
            "Choose today's predictions.")


def run_ceo(conn: sqlite3.Connection, ceo: Any, mandate: str, days: list[dt.date], out: ReplaySummary,
            threads: int = THREADS) -> None:
    prepare(conn)
    done = {r[0] for r in conn.execute("SELECT day FROM replay_decisions WHERE status != 'failed'")}
    jobs = []
    for day in days:
        if day.isoformat() in done:
            continue
        rows = conn.execute("SELECT symbol, assessment FROM replay_assessments WHERE day = ? AND status = 'assessed' "
                            "ORDER BY symbol", (day.isoformat(),)).fetchall()
        if len(rows) < MIN_ASSESSMENTS:
            conn.execute("INSERT OR REPLACE INTO replay_decisions VALUES (?, 'insufficient_input', '[]', '', ?, NULL, "
                         "?)", (day.isoformat(), f"{len(rows)} assessments", now_utc()))
            continue
        assessments = [json.loads(a) for _, a in rows]
        directions = {s: a["direction"] for (s, _), a in zip(rows, assessments)}
        history = {s: {"earlier_assessments": [], "earlier_picks": [], "ticker": s} for s, _ in rows}
        jobs.append((day, ceo_task(day, assessments, history), directions))
    conn.commit()

    def one(job: tuple) -> tuple:
        day, task, directions = job
        try:
            return day, ceo.run(task, mandate=mandate, validators=[prediction_set_validator(directions)],
                                subject=f"replay ceo {day}")
        except Exception as e:                     # recorded as this session's failure and retried by the next run
            log.exception("replay CEO %s: the call failed", day)
            return day, StructuredOutcome(status="failed", errors=[f"{type(e).__name__}: {e}"[:300]])

    with cf.ThreadPoolExecutor(max_workers=threads) as pool:
        for day, res in pool.map(one, jobs):
            out.days += 1
            if res.status == "ok":
                picks = [{"ticker": p.ticker.upper(), "rank": p.rank, "conviction": p.conviction}
                         for p in res.value.predictions]
                conn.execute("INSERT OR REPLACE INTO replay_decisions VALUES (?, 'made', ?, ?, '', ?, ?)",
                             (day.isoformat(), json.dumps(picks), res.value.model_dump_json(), res.last_call_id,
                              now_utc()))
                out.decided += 1
                out.picks += len(picks)
            else:
                note = f"{res.status}: {'; '.join(res.errors)}"[:500]
                conn.execute("INSERT OR REPLACE INTO replay_decisions VALUES (?, 'failed', '[]', '', ?, ?, ?)",
                             (day.isoformat(), note, res.last_call_id, now_utc()))
                out.errors.append(f"CEO {day}: {note}")
                if res.status == "budget_reached":
                    out.budget_stop = True
            conn.commit()


# ----------------------------------------------------------------------------- the report
@dataclass
class ReplayResult:
    trades: dict = field(default_factory=dict)        # (symbol, day) -> the primary rule's LabTrade
    others: dict = field(default_factory=dict)        # (symbol, day, rule) -> LabTrade
    assessments: dict = field(default_factory=dict)   # (symbol, day) -> row dict
    picks: dict = field(default_factory=dict)         # (symbol, day) -> {rank, conviction}
    decisions: Counter = field(default_factory=Counter)
    study: StudyResult | None = None


def load_replay(conn: Any, rules: list[Rule], costs: CostSettings, min_price: float, primary: str) -> ReplayResult:
    prepare(conn)
    study = run_study(conn, rules, costs, min_price=min_price, setups=("gap_up_open5",))
    out = ReplayResult(study=study)
    for t in study.trades:
        if t.rule == primary:
            out.trades[(t.symbol, t.signal)] = t
        out.others[(t.symbol, t.signal, t.rule)] = t
    for day, symbol, status, direction, conf, move, verdict, case in conn.execute(
            "SELECT day, symbol, status, direction, confidence, expected_move, news_verdict, pricing_case "
            "FROM replay_assessments"):
        out.assessments[(symbol, dt.date.fromisoformat(day))] = {
            "status": status, "direction": direction, "confidence": conf, "expected_move": move,
            "news_verdict": verdict, "pricing_case": case}
    for day, status, picks in conn.execute("SELECT day, status, picks FROM replay_decisions"):
        out.decisions[status] += 1
        for p in json.loads(picks or "[]"):
            out.picks[(p["ticker"], dt.date.fromisoformat(day))] = p
    return out


def verdict(sel: list[LabTrade], pool: list[LabTrade]) -> dict[str, Any]:
    keys = {(t.symbol, t.signal) for t in sel}
    items = [(t.entry, "sel", t.net) for t in sel] + [(t.entry, "pool", t.net) for t in pool]
    diff = contrast(items, {"sel"}, {"pool"})
    lo, hi = bootstrap([(t.entry, t.net) for t in sel])
    enough = len(sel) >= MIN_TRADES and len({t.entry for t in sel}) >= MIN_DAYS     # a handful proves nothing
    return {"n": len(sel), "mean": mean([t.net for t in sel]), "low": lo, "high": hi, "diff": diff, "enough": enough,
            "adds_value": enough and diff[0] > 0 and diff[1] > 0,
            "profitable": enough and mean([t.net for t in sel]) > 0 and lo > 0, "keys": keys}


def replay_report(result: ReplayResult, rules: list[Rule], primary: str, spend: dict[str, float]) -> str:
    assessed = {k: v for k, v in result.assessments.items() if v["status"] == "assessed" and k in result.trades}
    pool = [result.trades[k] for k in assessed]
    groups: list[tuple[str, Callable[[dict], bool]]] = [
        ("all replayed gaps (assessed)", lambda a: True),
        ("up, confidence 4-5", lambda a: a["direction"] == "up" and (a["confidence"] or 0) >= 4),
        ("up, confidence 1-3", lambda a: a["direction"] == "up" and (a["confidence"] or 0) <= 3),
        ("unclear", lambda a: a["direction"] == "unclear"),
        ("down", lambda a: a["direction"] == "down")]
    days = sorted({k[1] for k in assessed})
    lines = [f"# Lab: the agents replayed on gaps after their training data ({dt.date.today()})", "",
             f"Sessions {days[0] if days else '-'} to {days[-1] if days else '-'} ({len(days)}); candidates: up to "
             f"{PER_DAY} gaps of 5 % or more per session in a fixed pseudo-random order; the news analyst (prompt "
             "v5) and the CEO (prompt v4) with the live models and settings, from what was known before each open "
             "(daily bars, Alpaca's news feed, SEC press releases, Form 4 purchases). Entry at the open; exits and "
             "costs as in config/measurement.yaml; returns net of costs. The tests were fixed before any call.",
             f"Assessments: {Counter(v['status'] for v in result.assessments.values())}; CEO sessions: "
             f"{dict(result.decisions)}; picks: {len(result.picks)}. Spend: analyst ${spend.get('news_analyst', 0):.2f}, "
             f"CEO ${spend.get('ceo', 0):.2f} (the replay's own ledger).", "",
             f"## 1. By the analyst's rating (primary rule {primary})", "",
             "| Group | Trades | Days | Mean net | 95 % interval | Median | Win rate | Minus all replayed | 95 % interval |",
             "|" + "---|" * 9]
    for name, test in groups:
        sel = [result.trades[k] for k, a in assessed.items() if test(a)]
        if not sel:
            continue
        m, v = summary(sel), verdict(sel, pool)
        lines.append(f"| {name} | {m['n']} | {m['days']} | {pct(m['mean'])} | {interval(m['low'], m['high'])} | "
                     f"{pct(m['median'])} | {m['win'] * 100:.0f} % | {pct(v['diff'][0])} | "
                     f"{interval(v['diff'][1], v['diff'][2])} |")
    picks = [result.trades[k] for k in result.picks if k in result.trades]
    top = [result.trades[k] for k, p in result.picks.items() if k in result.trades and p["rank"] == 1]
    lines += ["", "## 2. The CEO's picks", "",
              "| Group | Trades | Days | Mean net | 95 % interval | Median | Win rate | Minus all replayed | 95 % interval |",
              "|" + "---|" * 9]
    for name, sel in (("all picks", picks), ("rank 1", top)):
        if not sel:
            continue
        m, v = summary(sel), verdict(sel, pool)
        lines.append(f"| {name} | {m['n']} | {m['days']} | {pct(m['mean'])} | {interval(m['low'], m['high'])} | "
                     f"{pct(m['median'])} | {m['win'] * 100:.0f} % | {pct(v['diff'][0])} | "
                     f"{interval(v['diff'][1], v['diff'][2])} |")
    lines += ["", "Other rules (mean net per trade): " + "; ".join(
        f"{r.name}: picks {pct(mean([result.others[(k[0], k[1], r.name)].net for k in result.picks if (k[0], k[1], r.name) in result.others]))}"
        f", all {pct(mean([result.others[(k[0], k[1], r.name)].net for k in assessed if (k[0], k[1], r.name) in result.others]))}"
        for r in rules if r.name != primary), ""]
    lines += ["## 3. By the analyst's reading (primary rule; for reading)", "",
              "| Field | Value | Trades | Mean net | Win rate |", "|---|---|---|---|---|"]
    for fld in ("news_verdict", "pricing_case", "expected_move"):
        for value in sorted({a[fld] for a in assessed.values() if a[fld]}):
            sel = [result.trades[k] for k, a in assessed.items() if a[fld] == value]
            lines.append(f"| {fld} | {value} | {len(sel)} | {pct(mean([t.net for t in sel]))} | "
                         f"{sum(t.net > 0 for t in sel) / len(sel) * 100:.0f} % |")
    up45 = [result.trades[k] for k, a in assessed.items() if a["direction"] == "up" and (a["confidence"] or 0) >= 4]
    vc, va = verdict(picks, pool) if picks else None, verdict(up45, pool) if up45 else None
    lines += ["", "## 4. The tests", "",
              "- The CEO's picks add value (minus all replayed gaps above zero, interval above zero): "
              + ("yes" if vc and vc["adds_value"] else "no") + ".",
              "- The CEO's picks are profitable after costs (mean above zero, interval above zero): "
              + ("yes" if vc and vc["profitable"] else "no") + ".",
              "- The analyst's up 4-5 add value: " + ("yes" if va and va["adds_value"] else "no")
              + "; profitable: " + ("yes" if va and va["profitable"] else "no")
              + ("" if va and va["enough"] else f" (too few trades to test: {va['n'] if va else 0}; at least "
                 f"{MIN_TRADES} on {MIN_DAYS} sessions)") + ".", "",
              "Read with care: the input is thinner than live (no Finviz page: fundamentals, float, short interest, "
              "ratings and most news sources are missing), the price before the open is taken as the session's "
              "first trade, the costs are assumptions, and about 80 sessions leave wide intervals.", ""]
    return "\n".join(lines)
