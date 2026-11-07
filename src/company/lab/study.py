"""Event studies (Phase 6 step 1, D56): how the firm's trade (buy at the next open, the rules of
config/measurement.yaml, the assumed costs) has done after simple price-and-volume events in small caps, before any
agent looks at them. The results are the base rates the agents must beat.

Per symbol and session t (a completed session whose previous session also has a bar):
- universe on t, from the bars only: close >= the firm's price floor (`min_price`; `lab study` reads it from the
  last-close bound of config/finviz_rules.yaml, $5 since D57), 20-session average volume >= 200,000 shares (the screen
  rules), 20-session average dollar volume <= $100 million (a stand-in for "small cap": the market-cap history is not
  in the data);
- events: `gainer_rvol` (close +10 % or more over the previous close on 3 x the average volume or more), `gap_up_rvol`
  (open +10 % or more, 3 x volume), `loser_rvol` (close -10 % or less, 3 x volume), and `baseline`, a fixed 1-in-40
  sample of all universe days (the unconditional rate);
- the trade: entry at the open of the next session (SPY's bars give the sessions), then Audit's `first_exit` and
  `round_trip_cost` (dollar volume of session t), SPY from the entry open to the exit close. A symbol whose bars end
  before the time exit leaves at its last close (delisted names stay in); no bar on the entry session is `no_entry`;
  an event whose window touches a split ex-date is left out and counted (raw prices).

Statistics per setup, rule and period (all; in-sample before `holdout_from`; holdout from it): trades, days, mean and
median net return, win rate, mean excess over SPY, average cost, exits; a 95 % interval of the mean from a bootstrap
that resamples whole entry days (events of one day move together).
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import random
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from company.departments.audit.exits import DayBar, Exit, Rule, first_exit
from company.departments.audit.trades import CostSettings, round_trip_cost

from .data import BENCHMARK, bars_of, splits_by_symbol, symbols_with_bars

LOOKBACK = 20
MIN_PRICE, MIN_AVG_VOLUME, MAX_AVG_DOLLAR_VOLUME = 5.0, 200_000, 100e6      # MIN_PRICE: the firm's floor (D57)
MOVE, RVOL = 0.10, 3.0
BASELINE_EVERY = 40
SETUPS = ("gainer_rvol", "gap_up_rvol", "loser_rvol", "baseline")
# Bought at the open of the signal session (the firm's own trade: a pre-market gap bought at that day's open):
# `gap_up_open5` / `gap_up_open10` open 5 % / 10 % or more over the previous close; `baseline_open` the same fixed sample
# of days, bought at their open (exit_grid.py, the Lab's exit-rule study).
OPEN_SETUPS = ("gap_up_open5", "gap_up_open10", "baseline_open")
OPEN_GAP_SMALL, OPEN_GAP_LARGE = 0.05, 0.10
# Also bought at the signal session's open, with the symbol's SEC filings (earnings.py, the earnings study): the session
# that first opens after an earnings release (8-K item 2.02), with any gap, a gap up of 5 % / 10 % or more, or a gap down
# of 5 % or more; gaps of 5 % or more of US filers away from any release (`gap_up5_no_earn`) and of symbols not in
# EDGAR's current ticker list (`gap_up5_unlisted`: delisted or renamed, their releases unknown).
EARNINGS_SETUPS = ("earn_all", "earn_gap_up5", "earn_gap_up10", "earn_gap_down5", "gap_up5_no_earn", "gap_up5_unlisted")
# Also bought at the signal session's open, with the symbol's insider purchases (insiders.py, the insider study): the
# first session after directors' or officers' open-market purchases became public (Form 4), any (`ins_buy`), $100,000
# or more (`ins_buy_100k`), or with 3 or more such buyers in 30 days (`ins_cluster3`).
INSIDER_SETUPS = ("ins_buy", "ins_buy_100k", "ins_cluster3")
SPY_TREND = 50                  # sessions of SPY's average for the market condition
PRICE_BUCKETS = ((5.0, "< $5"), (20.0, "$5-20"), (float("inf"), ">= $20"))
BOOTSTRAP = 1000


@dataclass(frozen=True, slots=True)                   # about a million in the exit-rule study
class LabTrade:
    setup: str
    symbol: str
    signal: dt.date
    entry: dt.date
    rule: str
    entry_open: float
    exit_at: dt.date
    exit_reason: str
    gross: float
    cost: float
    net: float
    spy: float
    excess: float


@dataclass(frozen=True)
class SymbolEarnings:
    """One symbol's earnings releases, from its SEC filings (earnings.py)."""
    listed: bool                              # in EDGAR's current ticker list, its filings fetched
    us_filer: bool = False                    # it files 10-Q / 10-K (a foreign filer's results come in 6-K)
    reactions: dict = field(default_factory=dict)   # session -> "before_open" | "after_close": the first open after
    near: frozenset = frozenset()             # sessions within 2 of any release, also the excluded ones


@dataclass(frozen=True)
class SymbolInsider:
    """One symbol's insider-purchase events, from the SEC's Form 4 data sets (insiders.py)."""
    known: bool                               # its issuer's filings are known (by CIK), so no event means none
    events: dict = field(default_factory=dict)      # signal session -> frozenset of INSIDER_SETUPS hit there


@dataclass(frozen=True)
class Features:
    """What was known at an earnings- or insider-study event's open, for the conditions of the report."""
    gap: float                                # open / previous close - 1
    prior: float | None                       # previous close / the close 20 sessions before the signal session - 1
    spy_up: bool | None                       # SPY's previous close above its 50-session average
    timing: str | None                        # the release: before_open | after_close; None away from any


@dataclass
class StudyResult:
    trades: list[LabTrade] = field(default_factory=list)
    counts: Counter = field(default_factory=Counter)
    first: dt.date | None = None
    last: dt.date | None = None
    min_price: float = MIN_PRICE
    features: dict = field(default_factory=dict)     # (symbol, signal) -> Features (the earnings study only)
    spy_up: dict = field(default_factory=dict)       # signal session -> SPY's trend before its open


def sampled(symbol: str, day: dt.date) -> bool:
    """The fixed 1-in-BASELINE_EVERY sample of universe days (the same on every run)."""
    h = int(hashlib.sha256(f"{symbol}:{day.isoformat()}".encode()).hexdigest()[:8], 16)
    return h % BASELINE_EVERY == 0


def events_of(symbol: str, rows: list[tuple], sessions: list[dt.date], index: dict[dt.date, int],
              splits: list[dt.date], rules: list[Rule], costs: CostSettings, spy: dict[dt.date, tuple],
              out: StudyResult, setups: tuple[str, ...] = SETUPS, earn: SymbolEarnings | None = None,
              insider: SymbolInsider | None = None) -> None:
    """The events of one symbol. Close setups (SETUPS) are known after session t's close and bought at the next open;
    open setups (OPEN_SETUPS, EARNINGS_SETUPS, INSIDER_SETUPS) are known at session t's open and bought at that open,
    so their universe and costs use only what was known before it: the previous close against the floor, the previous
    session's dollar volume. The earnings setups need the symbol's filings (`earn`), the insider setups its insider
    purchases (`insider`)."""
    min_price = out.min_price
    close_setups = [s for s in setups if s in SETUPS]
    open_setups = [s for s in setups if s in OPEN_SETUPS + EARNINGS_SETUPS + INSIDER_SETUPS]
    days = [dt.date.fromisoformat(r[0]) for r in rows]
    pos = {d: k for k, d in enumerate(days)}
    for i in range(LOOKBACK, len(rows)):
        d = days[i]
        si = index.get(d)
        if si is None or si == 0 or days[i - 1] != sessions[si - 1]:
            continue
        _, o, _h, _l, c, v = rows[i]
        pc, pv = rows[i - 1][4], rows[i - 1][5]
        if not (o and c and pc and v is not None):
            continue
        window = rows[i - LOOKBACK:i]
        avg_volume = sum(r[5] or 0 for r in window) / LOOKBACK
        avg_dollar = sum((r[4] or 0) * (r[5] or 0) for r in window) / LOOKBACK
        if avg_volume < MIN_AVG_VOLUME or avg_dollar > MAX_AVG_DOLLAR_VOLUME:
            continue
        if close_setups and c >= min_price:
            out.counts["universe_days"] += 1
            rvol = v / avg_volume
            hits = {"gainer_rvol": rvol >= RVOL and c / pc - 1 >= MOVE,
                    "gap_up_rvol": rvol >= RVOL and o / pc - 1 >= MOVE,
                    "loser_rvol": rvol >= RVOL and c / pc - 1 <= -MOVE,
                    "baseline": sampled(symbol, d)}
            found = [s for s in close_setups if hits[s]]
            if found:
                trade(symbol, d, found, si + 1, c * v, rows, days, pos, sessions, days[i - LOOKBACK], splits, rules,
                      costs, spy, out)
        if open_setups and pc >= min_price:
            out.counts["open_universe_days"] += 1
            gap = o / pc - 1
            hits = {"gap_up_open5": gap >= OPEN_GAP_SMALL, "gap_up_open10": gap >= OPEN_GAP_LARGE,
                    "baseline_open": sampled(symbol, d)}
            timing = None
            if earn is not None:
                timing = earn.reactions.get(d)
                hits.update({"earn_all": timing is not None,
                             "earn_gap_up5": timing is not None and gap >= OPEN_GAP_SMALL,
                             "earn_gap_up10": timing is not None and gap >= OPEN_GAP_LARGE,
                             "earn_gap_down5": timing is not None and gap <= -OPEN_GAP_SMALL,
                             "gap_up5_no_earn": earn.us_filer and d not in earn.near and gap >= OPEN_GAP_SMALL,
                             "gap_up5_unlisted": not earn.listed and gap >= OPEN_GAP_SMALL})
            if insider is not None:
                hit = insider.events.get(d, frozenset())
                hits.update({s: s in hit for s in INSIDER_SETUPS})
            found = [s for s in open_setups if hits.get(s)]
            if found:
                if earn is not None or insider is not None:
                    before = rows[i - LOOKBACK][4]
                    out.features[(symbol, d)] = Features(gap, pc / before - 1 if before else None, out.spy_up.get(d),
                                                         timing)
                trade(symbol, d, found, si, pc * (pv or 0) or None, rows, days, pos, sessions, days[i - LOOKBACK],
                      splits, rules, costs, spy, out)


def trade(symbol: str, signal: dt.date, setups: list[str], entry_si: int, dollar_volume: float | None,
          rows: list[tuple], days: list[dt.date], pos: dict[dt.date, int], sessions: list[dt.date],
          window_start: dt.date, splits: list[dt.date], rules: list[Rule], costs: CostSettings,
          spy: dict[dt.date, tuple], out: StudyResult) -> None:
    """Every rule's trade from the open of session `entry_si`, or the count of why there is none."""
    longest = max(r.horizon for r in rules)
    if entry_si + longest >= len(sessions):
        out.counts.update(f"{s}:incomplete" for s in setups)
        return
    entry = sessions[entry_si]
    last_exit = sessions[entry_si + longest]
    if any(window_start < x <= last_exit for x in splits):
        out.counts.update(f"{s}:split_excluded" for s in setups)
        return
    k = pos.get(entry)
    if k is None or not rows[k][1]:
        out.counts.update(f"{s}:no_entry" for s in setups)
        return
    entry_open = rows[k][1]
    cost = round_trip_cost(entry_open, dollar_volume, costs)
    for rule in rules:
        time_exit = sessions[entry_si + rule.horizon]
        path: list[DayBar] = []
        for j in range(k, len(rows)):
            if days[j] > time_exit:
                break
            _, oj, hj, lj, cj, _vj = rows[j]
            path.append(DayBar(days[j], entry_open if j == k else oj, hj, lj, cj))
        ex: Exit | None = first_exit(entry_open, path, rule)
        if ex is None:
            last = path[-1]
            ex = Exit(last.session, last.close, "time" if last.session == time_exit else "last_close")
        spy_in, spy_out = spy.get(entry), spy.get(ex.session)
        if spy_in is None or spy_out is None:
            out.counts["spy_missing"] += 1
            continue
        gross = ex.price / entry_open - 1
        net = gross - cost
        spy_ret = spy_out[1] / spy_in[0] - 1
        for s in setups:
            out.trades.append(LabTrade(s, symbol, signal, entry, rule.name, entry_open, ex.session, ex.reason, gross,
                                       cost, net, spy_ret, net - spy_ret))
    out.counts.update(f"{s}:traded" for s in setups)


def run_study(conn: Any, rules: list[Rule], costs: CostSettings, min_price: float = MIN_PRICE,
              setups: tuple[str, ...] = SETUPS, earnings: dict[str, SymbolEarnings] | None = None,
              insiders: dict[str, SymbolInsider] | None = None) -> StudyResult:
    """`earnings`: every symbol's releases (earnings.py), needed by EARNINGS_SETUPS; a symbol it lacks counts as not
    listed. `insiders`: every symbol's insider-purchase events (insiders.py), needed by INSIDER_SETUPS; a symbol it
    lacks has none."""
    unknown = [s for s in setups if s not in SETUPS + OPEN_SETUPS + EARNINGS_SETUPS + INSIDER_SETUPS]
    if unknown:
        raise ValueError(f"unknown setups {unknown}")
    if earnings is None and any(s in EARNINGS_SETUPS for s in setups):
        raise ValueError("the earnings setups need the symbols' filings (earnings.py)")
    if insiders is None and any(s in INSIDER_SETUPS for s in setups):
        raise ValueError("the insider setups need the symbols' insider purchases (insiders.py)")
    out = StudyResult(min_price=min_price)
    spy_rows = bars_of(conn, BENCHMARK)
    spy = {dt.date.fromisoformat(r[0]): (r[1], r[4]) for r in spy_rows if r[1] and r[4]}
    sessions = sorted(spy)
    if len(sessions) < LOOKBACK + 2:
        raise ValueError(f"the Lab has {len(sessions)} SPY sessions; fetch the bars first (company lab fetch --go)")
    out.first, out.last = sessions[0], sessions[-1]
    index = {d: i for i, d in enumerate(sessions)}
    closes = [spy[d][1] for d in sessions]
    out.spy_up = {sessions[k]: closes[k - 1] > sum(closes[k - SPY_TREND:k]) / SPY_TREND
                  for k in range(SPY_TREND, len(sessions))}
    unlisted = SymbolEarnings(listed=False)
    no_insider = SymbolInsider(known=False)
    splits = splits_by_symbol(conn)
    for symbol in symbols_with_bars(conn):
        if symbol == BENCHMARK:
            continue
        out.counts["symbols"] += 1
        events_of(symbol, bars_of(conn, symbol), sessions, index, splits.get(symbol, []), rules, costs, spy, out,
                  setups, None if earnings is None else earnings.get(symbol, unlisted),
                  None if insiders is None else insiders.get(symbol, no_insider))
    return out


# ----------------------------------------------------------------------------- statistics
def day_bootstrap(trades: list[LabTrade], seed: int = 7) -> tuple[float, float]:
    """95 % interval of the mean net return, resampling whole entry days."""
    by_day: dict[dt.date, list[float]] = defaultdict(list)
    for t in trades:
        by_day[t.entry].append(t.net)
    groups = [(sum(v), len(v)) for v in by_day.values()]
    if len(groups) < 2:
        return float("nan"), float("nan")
    rng = random.Random(seed)
    means = []
    for _ in range(BOOTSTRAP):
        total = n = 0
        for _k in range(len(groups)):
            s, c = groups[rng.randrange(len(groups))]
            total += s
            n += c
        means.append(total / n)
    means.sort()
    return means[int(0.025 * BOOTSTRAP)], means[int(0.975 * BOOTSTRAP) - 1]


def summary(trades: list[LabTrade]) -> dict[str, Any]:
    if not trades:
        return {"n": 0}
    nets = [t.net for t in trades]
    low, high = day_bootstrap(trades)
    exits = Counter(t.exit_reason for t in trades)
    return {"n": len(trades), "days": len({t.entry for t in trades}), "mean": statistics.fmean(nets),
            "median": statistics.median(nets), "win": sum(x > 0 for x in nets) / len(nets),
            "excess": statistics.fmean(t.excess for t in trades), "cost": statistics.fmean(t.cost for t in trades),
            "gross": statistics.fmean(t.gross for t in trades), "low": low, "high": high,
            "exits": {k: exits[k] / len(trades) for k in ("stop", "target", "time", "last_close")}}


def pct(x: float) -> str:
    return "—" if x != x else f"{x * 100:+.2f} %"


def report(result: StudyResult, rules: list[Rule], primary: str, holdout_from: dt.date) -> str:
    periods = (("all", lambda t: True), (f"before {holdout_from}", lambda t: t.entry < holdout_from),
               (f"from {holdout_from} (holdout)", lambda t: t.entry >= holdout_from))
    lines = [f"# Lab: event studies of the firm's trade ({dt.date.today()})", "",
             f"Data: Alpaca daily bars (raw, SIP), {result.first} to {result.last}, {result.counts['symbols']} symbols "
             f"with bars, active and delisted (D56); {result.counts['universe_days']:,} universe days.",
             f"Universe per day: close >= ${result.min_price:g}, 20-session average volume >= 200,000, 20-session "
             "average dollar volume <= $100 million (a stand-in for small caps). Entry at the next session's open; exits and costs as in "
             "config/measurement.yaml (assumed costs). Returns are net of costs; 'vs SPY' subtracts SPY's return over "
             "the same holding period. Intervals: 95 %, bootstrap over entry days.", "",
             "Counts per setup: " + "; ".join(
                 f"{s}: traded {result.counts[f'{s}:traded']}, no entry {result.counts[f'{s}:no_entry']}, split "
                 f"excluded {result.counts[f'{s}:split_excluded']}, too recent {result.counts[f'{s}:incomplete']}"
                 for s in SETUPS), ""]
    head = ("| Setup | Rule | Period | Trades | Days | Mean net | 95 % interval | Median | Win rate | vs SPY | Avg cost | "
            "Stop / target / time / last close |")
    lines += ["## Results", "", head, "|" + "---|" * 12]
    for s in SETUPS:
        for rule in rules:
            for label, keep in periods:
                sel = [t for t in result.trades if t.setup == s and t.rule == rule.name and keep(t)]
                m = summary(sel)
                if not m["n"]:
                    continue
                e = m["exits"]
                lines.append(f"| {s} | {rule.name}{' (primary)' if rule.name == primary else ''} | {label} | {m['n']} | "
                             f"{m['days']} | {pct(m['mean'])} | {pct(m['low'])} to {pct(m['high'])} | "
                             f"{pct(m['median'])} | {m['win'] * 100:.0f} % | {pct(m['excess'])} | {pct(m['cost'])} | "
                             f"{e['stop'] * 100:.0f} / {e['target'] * 100:.0f} / {e['time'] * 100:.0f} / "
                             f"{e['last_close'] * 100:.0f} % |")
    lines += ["", f"## The primary rule by entry price ({primary}, all periods)", "",
              "| Setup | Price | Trades | Mean net | 95 % interval | Win rate | Avg cost |", "|---|---|---|---|---|---|---|"]
    for s in SETUPS:
        lower = 0.0
        for upper, label in PRICE_BUCKETS:
            sel = [t for t in result.trades if t.setup == s and t.rule == primary and lower <= t.entry_open < upper]
            lower = upper
            m = summary(sel)
            if m["n"]:
                lines.append(f"| {s} | {label} | {m['n']} | {pct(m['mean'])} | {pct(m['low'])} to {pct(m['high'])} | "
                             f"{m['win'] * 100:.0f} % | {pct(m['cost'])} |")
    lines += ["", "Read with care: the costs are assumptions, daily bars cannot order a day's high and low (both levels "
              "in one bar count as the stop), and the universe is a price-and-volume stand-in without market caps or "
              "news. Four setups are reported, all fixed before the data was read; none was chosen after the fact.", ""]
    return "\n".join(lines)


def write_trades(path: Path, trades: list[LabTrade]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(LabTrade.__dataclass_fields__.keys())
        for t in trades:
            w.writerow([t.setup, t.symbol, t.signal, t.entry, t.rule, f"{t.entry_open:.4f}", t.exit_at, t.exit_reason,
                        f"{t.gross:.6f}", f"{t.cost:.6f}", f"{t.net:.6f}", f"{t.spy:.6f}", f"{t.excess:.6f}"])
