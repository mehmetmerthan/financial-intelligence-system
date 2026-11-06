"""The earnings study (Phase 6 step 2, after D58): how the firm's trade has done on earnings reactions, the pool its
screens draw from (Finviz's "earnings yesterday after the close" and "today before the open").

- **Releases:** an 8-K (not an amendment) with item 2.02 "Results of Operations", from the Lab's SEC filings
  (filings.py). Its acceptance time (New York) dates the release; the 8-K's report date must be the same day, else the
  filing came on another day than the release and is left out (counted). Accepted during a regular session
  (09:30-16:00): left out, because the reaction began before any open (counted).
- **The reaction session:** the first session whose open follows the acceptance: the same day before 09:30
  (`before_open`), else the next session (`after_close`, also for releases on days without a session).
- **The trade:** bought at the reaction session's open, as the firm buys (study.py, the pre-open universe and costs),
  under the rules of config/measurement.yaml.
- **Setups** (study.EARNINGS_SETUPS, fixed before the data was read): every reaction (`earn_all`); reactions opening
  5 % or more up (`earn_gap_up5`), 10 % or more up (`earn_gap_up10`), 5 % or more down (`earn_gap_down5`); as controls,
  gaps of 5 % or more of US filers at least 3 sessions from any release (`gap_up5_no_earn`) and of symbols EDGAR's
  ticker list no longer holds (`gap_up5_unlisted`); and `baseline_open`.
- **Conditions** for the earnings gap-ups and gap-downs (fixed before the data was read): the gap's size; the return
  over the 20 sessions before (the "depressed base" the agents cite); SPY above or below its 50-session average; the
  entry price; the release's timing. Each cell before and from the holdout day: about 30 cells, so one in 20 can look
  good by chance. Only a cell above zero in both periods, with a holdout interval above zero, counts as confirmed.
"""
from __future__ import annotations

import bisect
import datetime as dt
from collections import Counter, defaultdict
from typing import Any, Callable

from company.departments.audit.exits import Rule
from company.departments.audit.trades import CostSettings

from .data import BENCHMARK, symbols_with_bars
from .exit_grid import bootstrap, interval, mean
from .filings import NOT_LISTED, prepare
from .study import EARNINGS_SETUPS, Features, LabTrade, StudyResult, SymbolEarnings, pct, run_study, summary

OPEN, CLOSE = dt.time(9, 30), dt.time(16, 0)
NEAR = 2                                       # sessions on each side of a release kept out of the no-earnings control
SETUPS = EARNINGS_SETUPS + ("baseline_open",)
US_FORMS = ("10-Q", "10-K", "10-Q/A", "10-K/A")


def reaction(accepted: dt.datetime, report_date: dt.date | None, sessions: list[dt.date],
             session_set: set[dt.date]) -> tuple[dt.date | None, str]:
    """-> (the reaction session or None, its timing or why there is none)."""
    day, t = accepted.date(), accepted.time()
    if report_date != day:
        return None, "filed_another_day"
    if day in session_set:
        if t < OPEN:
            return day, "before_open"
        if t < CLOSE:
            return None, "during_session"
    k = bisect.bisect_right(sessions, day)
    if k >= len(sessions):
        return None, "after_the_data"
    return sessions[k], "after_close"


def load_earnings(conn: Any, sessions: list[dt.date], since: dt.date,
                  counts: Counter) -> dict[str, SymbolEarnings]:
    """Every fetched symbol's releases and reaction sessions, from the filings table."""
    prepare(conn)
    session_set = set(sessions)
    fetched ={s: (cik, note) for s, cik, note in conn.execute(
        "SELECT symbol, cik, note FROM filings_fetched WHERE since = ?", (since.isoformat(),))}
    by_symbol: dict[str, list[tuple]] = defaultdict(list)
    for symbol, form, accepted, report, items in conn.execute(
            "SELECT symbol, form, accepted, report_date, items FROM filings"):
        by_symbol[symbol].append((form, accepted, report, items))
    out: dict[str, SymbolEarnings] = {}
    for symbol, (cik, note) in fetched.items():
        if cik is None:
            counts["symbols_not_listed" if note == NOT_LISTED else "symbols_without_cik"] += 1
            out[symbol] = SymbolEarnings(listed=False)
            continue
        counts["symbols_listed"] += 1
        rows = by_symbol.get(symbol, [])
        us = any(form in US_FORMS for form, *_ in rows)
        counts["symbols_us_filers"] += us
        reactions: dict[dt.date, str] = {}
        near: set[dt.date] = set()
        for form, accepted, report, items in rows:
            if form != "8-K" or "2.02" not in (items or "").split(","):
                continue
            counts["releases"] += 1
            if not accepted:
                counts["release:no_acceptance_time"] += 1
                continue
            when = dt.datetime.fromisoformat(accepted)
            k = bisect.bisect_left(sessions, when.date())
            near.update(sessions[j] for j in range(max(0, k - NEAR), min(len(sessions), k + NEAR + 1)))
            session, why = reaction(when, dt.date.fromisoformat(report) if report else None, sessions, session_set)
            counts[f"release:{why}"] += 1
            if session is not None:
                reactions.setdefault(session, why)
        out[symbol] = SymbolEarnings(listed=True, us_filer=us, reactions=reactions, near=frozenset(near))
    return out


def run_earnings_study(conn: Any, rules: list[Rule], costs: CostSettings, min_price: float,
                       since: dt.date) -> tuple[StudyResult, Counter]:
    sessions = sorted(dt.date.fromisoformat(r[0]) for r in conn.execute(
        "SELECT day FROM bars WHERE symbol = ? AND o IS NOT NULL AND c IS NOT NULL", (BENCHMARK,)))
    coverage: Counter = Counter()
    earnings = load_earnings(conn, sessions, since, coverage)
    if not earnings:
        raise ValueError("data/lab.db has no SEC filings yet: run `company lab filings --go` first")
    unknown = SymbolEarnings(listed=True)            # not fetched (yet, or failed): in no earnings setup or control
    for symbol in symbols_with_bars(conn):
        if symbol != BENCHMARK and symbol not in earnings:
            earnings[symbol] = unknown
            coverage["symbols_not_fetched"] += 1
    return run_study(conn, rules, costs, min_price=min_price, setups=SETUPS, earnings=earnings), coverage


# ----------------------------------------------------------------------------- the report
CONDITIONS: dict[str, list[tuple[str, Callable[[Features, LabTrade], bool]]]] = {
    "gap size": [
        ("5-10 %", lambda f, t: 0.05 <= abs(f.gap) < 0.10), ("10-20 %", lambda f, t: 0.10 <= abs(f.gap) < 0.20),
        ("20 % or more", lambda f, t: abs(f.gap) >= 0.20)],
    "20 sessions before": [
        ("down 15 % or more", lambda f, t: f.prior is not None and f.prior <= -0.15),
        ("between", lambda f, t: f.prior is not None and -0.15 < f.prior < 0.15),
        ("up 15 % or more", lambda f, t: f.prior is not None and f.prior >= 0.15)],
    "market (SPY vs its 50-session average)": [
        ("above", lambda f, t: f.spy_up is True), ("below", lambda f, t: f.spy_up is False)],
    "entry price": [
        ("under $10", lambda f, t: t.entry_open < 10), ("$10-20", lambda f, t: 10 <= t.entry_open < 20),
        ("$20 or more", lambda f, t: t.entry_open >= 20)],
    "release": [
        ("before the open", lambda f, t: f.timing == "before_open"),
        ("after the close", lambda f, t: f.timing == "after_close")],
}
SPLIT_SETUPS = ("earn_gap_up5", "earn_gap_down5")


def earnings_report(result: StudyResult, coverage: Counter, rules: list[Rule], primary: str,
                    holdout_from: dt.date, since: dt.date) -> str:
    before = lambda t: t.entry < holdout_from                      # noqa: E731
    after = lambda t: t.entry >= holdout_from                      # noqa: E731
    by: dict[tuple[str, str], list[LabTrade]] = defaultdict(list)
    for t in result.trades:
        by[(t.setup, t.rule)].append(t)
    c = result.counts
    lines = [f"# Lab: earnings reactions bought at their open ({dt.date.today()})", "",
             f"Data: Alpaca daily bars (raw, SIP), {result.first} to {result.last}, {c['symbols']} symbols with bars "
             f"(D56); SEC EDGAR filings since {since}: {coverage['symbols_listed']} symbols in EDGAR's current ticker "
             f"list ({coverage['symbols_us_filers']} US filers with 10-Q / 10-K), {coverage['symbols_not_listed']} "
             "not in it (delisted or renamed: their releases are unknown)"
             + (f", {coverage['symbols_not_fetched']} not fetched (in no earnings setup or control: rerun "
                "`company lab filings --go`)." if coverage["symbols_not_fetched"] else "."),
             f"Releases (8-K item 2.02): {coverage['releases']}; with a reaction session: "
             f"{coverage['release:before_open']} before the open, {coverage['release:after_close']} after the close; "
             f"left out: {coverage['release:during_session']} accepted during a session, "
             f"{coverage['release:filed_another_day']} filed on another day than the release, "
             f"{coverage['release:no_acceptance_time']} without an acceptance time, "
             f"{coverage['release:after_the_data']} after the data.",
             f"Universe per day, from what was known before its open: previous close >= ${result.min_price:g}, "
             "20-session average volume >= 200,000, 20-session average dollar volume <= $100 million. Entry at the "
             "open of the reaction session; exits and costs as in config/measurement.yaml (assumed costs); returns "
             "net of costs. Setups and conditions were fixed before the data was read.", "",
             "Counts per setup: " + "; ".join(
                 f"{s}: traded {c[f'{s}:traded']}, split excluded {c[f'{s}:split_excluded']}, too recent "
                 f"{c[f'{s}:incomplete']}" for s in SETUPS), ""]

    lines += [f"## 1. The setups under the primary rule ({primary})", "",
              "| Setup | Period | Trades | Days | Mean net | 95 % interval | Median | Win rate | vs SPY | Avg cost | "
              "Stop / target / time / last close |", "|" + "---|" * 11]
    for s in SETUPS:
        for label, keep in (("all", lambda t: True), (f"before {holdout_from}", before),
                            (f"from {holdout_from} (holdout)", after)):
            m = summary([t for t in by[(s, primary)] if keep(t)])
            if not m["n"]:
                continue
            e = m["exits"]
            lines.append(f"| {s} | {label} | {m['n']} | {m['days']} | {pct(m['mean'])} | {interval(m['low'], m['high'])}"
                         f" | {pct(m['median'])} | {m['win'] * 100:.0f} % | {pct(m['excess'])} | {pct(m['cost'])} | "
                         f"{e['stop'] * 100:.0f} / {e['target'] * 100:.0f} / {e['time'] * 100:.0f} / "
                         f"{e['last_close'] * 100:.0f} % |")
    lines += ["", "Other rules (mean net per trade, all periods): " + "; ".join(
        f"{s}: " + ", ".join(f"{r.name} {pct(mean([t.net for t in by[(s, r.name)]]))}" for r in rules
                             if r.name != primary) for s in SETUPS if by[(s, primary)]), ""]

    confirmed, promising = [], []
    for s in SPLIT_SETUPS:
        lines += [f"## 2. {s} by condition (primary rule)", "",
                  f"| Condition | Value | Trades | Mean net, all | Before {holdout_from} | Holdout | Holdout 95 % "
                  "interval | Win rate |", "|" + "---|" * 8]
        trades = by[(s, primary)]
        for name, cells in CONDITIONS.items():
            for value, test in cells:
                sel = [t for t in trades if test(result.features[(t.symbol, t.signal)], t)]
                if not sel:
                    continue
                ins = [t.net for t in sel if before(t)]
                out = [(t.entry, t.net) for t in sel if after(t)]
                lo, hi = bootstrap(out)
                mi, mo = mean(ins), mean([x for _, x in out])
                win = sum(t.net > 0 for t in sel) / len(sel)
                lines.append(f"| {name} | {value} | {len(sel)} | {pct(mean([t.net for t in sel]))} | {pct(mi)} | "
                             f"{pct(mo)} | {interval(lo, hi)} | {win * 100:.0f} % |")
                if mi > 0 and mo > 0:
                    (confirmed if lo > 0 else promising).append(
                        f"{s}, {name}: {value} ({len(sel)} trades; before {pct(mi)}, holdout {pct(mo)}, "
                        f"interval {interval(lo, hi)})")
        lines.append("")
    lines += ["## 3. What holds up", "",
              "Confirmed (above zero before and on the holdout, holdout interval above zero): "
              + ("; ".join(confirmed) if confirmed else "none") + ".",
              "Above zero in both periods, holdout interval including zero (worth watching, not a rule): "
              + ("; ".join(promising) if promising else "none") + ".", "",
              "Read with care: the costs are assumptions; a stop fills at its price; the release time is the 8-K's "
              "acceptance, which can trail the press release; the symbols EDGAR no longer lists have no releases "
              "here, so the earnings setups miss most delisted names (see gap_up5_unlisted); the agents read the "
              "news and pick among these, so their bar is the matching setup here, not zero.", ""]
    return "\n".join(lines)
