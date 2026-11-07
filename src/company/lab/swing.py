"""Short-term strategies (D65, 2026-11-07): the owner's brief of 2026-11-07 asks for trades held from one session to
about a week and a system that makes money, tested on history first. Three strategies; their setups, rules, cost
assumptions and the pass test were fixed in this docstring before any of their results was read.

Data: the Lab's daily bars (raw, SIP; active and delisted symbols, D56), two periods in their own databases:
- 2020-01-01 to 2023-12-31 from data/lab-2020.db. Out of sample for the gap fade: only the long side of these gaps,
  under the firm's stop-and-target rule, had been read there (D62);
- 2024-01-01 onwards from data/lab.db, with the holdout from 2025-07-01.
SPY's, QQQ's and IWM's bars from 2019 for the ETF strategy are in data/lab.db's `etf_bars`, and Alpaca's list of the
stocks it lends today in `borrow` (`company lab swing-data --go`).

Universe (small caps, as in study.py): the firm's price floor, a 20-session average volume of 200,000 shares or more
and a 20-session average dollar volume of $100 million or less, over the 20 sessions before the signal session.

1. `fade` (short): a small cap that opens 10 % or more above its previous close (`fade_gap10`, primary; `fade_gap20`,
   20 % or more) is sold short at that open. The universe and the cost use only what was known before the open: the
   previous close against the floor, the previous session's dollar volume. Rules:
   - `s_stop20_5` (primary): a buy stop 20 % above the entry; else bought back at the close 5 sessions after the
     entry session;
   - `s_time0` (the entry session's close), `s_time1`, `s_time5`: no stop.
   A stop touched inside a session fills at the stop; a later session that opens above it fills at that open (a gap).
   The borrow costs 20 % a year of the entry value for every calendar day held. That is an assumption: easy-to-borrow
   stocks cost far less, and hard-to-borrow ones more.
2. `pullback` (long): a small cap that closes above its 100-session average of closes with a 2-session RSI below 10
   (`pullback_rsi2`) is bought at the next session's open. Rules:
   - `l_sma5_5` (primary): sold at the first close above the 5-session average of closes, from the entry session's
     close on, or at the close 5 sessions after the entry session;
   - `l_time1`, `l_time3`, `l_time5`.
3. `etf_dip` (long): SPY, QQQ or IWM closes above its 200-session average with a 2-session RSI below 10
   (`etf_rsi2`) and is bought at the next open. Rules: `l_sma5_10` (primary: as above, at most 10 sessions),
   `l_time5`.

One position per symbol and strategy at a time: a signal whose entry falls on or before the primary rule's exit of
the symbol's previous trade is skipped (`busy`).

Costs: the Audit's round trip of config/measurement.yaml (half spread by price plus slippage by dollar volume, both
sides). For the ETFs that is about 0.26 %, far more than their real spread. A symbol whose bars end early leaves at
its last close, so delisted names stay in. No bar on the entry session is `no_entry`. An event whose window touches a
split ex-date is left out and counted, because the prices are raw.

The pass test of a strategy (its primary setup and rule), all after costs and the borrow:
- 2020-2023: the mean net return per trade above 0, and the lower end of its 95 % interval (a bootstrap over entry
  days) above 0;
- 2024 onwards: the same, and the holdout's mean above 0;
- the mean above 0 in at least 5 of the 7 years 2020-2026.
Reported but not part of the test:
- the other setups and rules;
- doubled costs, and a 100 % borrow;
- the shorts in symbols Alpaca lends today (today's list, so delisted names drop out);
- the market's trend (SPY above or below its 50-session average);
- months, and the open positions.
"""
from __future__ import annotations

import datetime as dt
import sqlite3
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Iterable

from company.departments.audit.exits import Exit
from company.departments.audit.trades import CostSettings, round_trip_cost

from .data import BENCHMARK, bars_of, splits_by_symbol, symbols_with_bars
from .study import day_bootstrap

LOOKBACK = 20
MIN_AVG_VOLUME, MAX_AVG_DOLLAR_VOLUME = 200_000, 100e6
FADE_GAPS = (("fade_gap10", 0.10), ("fade_gap20", 0.20))
PULLBACK_TREND, ETF_TREND, SMA_EXIT = 100, 200, 5
RSI_BELOW = 10.0
ETFS = ("SPY", "QQQ", "IWM")
ETF_START = dt.date(2019, 1, 2)
BORROW_PER_YEAR, STRESS_BORROW_PER_YEAR = 0.20, 1.00
SPY_TREND = 50
PERIOD_A = (dt.date(2020, 1, 1), dt.date(2023, 12, 31))
PERIOD_B_FROM = dt.date(2024, 1, 1)
YEARS = tuple(range(2020, 2027))
MIN_POSITIVE_YEARS = 5

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS etf_bars (symbol TEXT, day TEXT, o REAL, h REAL, l REAL, c REAL, v REAL, "
    "PRIMARY KEY (symbol, day)) WITHOUT ROWID",
    "CREATE TABLE IF NOT EXISTS borrow (symbol TEXT, status TEXT, shortable INTEGER, easy_to_borrow INTEGER, at TEXT, "
    "PRIMARY KEY (symbol, status))",
)


@dataclass(frozen=True)
class SwingRule:
    name: str
    horizon: int                          # sessions after the entry session; the time exit is that session's close
    stop_pct: float | None = None         # shorts: a buy stop this far above the entry
    sma_exit: bool = False                # longs: leave at the first close above the 5-session average of closes


@dataclass(frozen=True)
class Strategy:
    name: str
    side: str                             # long | short
    setups: tuple[str, ...]
    rules: tuple[SwingRule, ...]
    primary_setup: str
    primary_rule: str

    def rule(self, name: str) -> SwingRule:
        return next(r for r in self.rules if r.name == name)


FADE = Strategy("fade", "short", ("fade_gap10", "fade_gap20"),
                (SwingRule("s_stop20_5", 5, stop_pct=20), SwingRule("s_time0", 0), SwingRule("s_time1", 1),
                 SwingRule("s_time5", 5)), "fade_gap10", "s_stop20_5")
PULLBACK = Strategy("pullback", "long", ("pullback_rsi2",),
                    (SwingRule("l_sma5_5", 5, sma_exit=True), SwingRule("l_time1", 1), SwingRule("l_time3", 3),
                     SwingRule("l_time5", 5)), "pullback_rsi2", "l_sma5_5")
ETF_DIP = Strategy("etf_dip", "long", ("etf_rsi2",),
                   (SwingRule("l_sma5_10", 10, sma_exit=True), SwingRule("l_time5", 5)), "etf_rsi2", "l_sma5_10")
STRATEGIES = (FADE, PULLBACK, ETF_DIP)


@dataclass(frozen=True, slots=True)
class SwingTrade:
    strategy: str
    setup: str
    rule: str
    side: str
    symbol: str
    signal: dt.date
    entry: dt.date
    exit_at: dt.date
    exit_reason: str                      # stop | signal | time | last_close
    entry_price: float
    gross: float
    cost: float
    borrow: float
    net: float
    spy_up: bool | None                   # SPY's previous close above its 50-session average at the signal
    gap: float | None = None              # the fade: the open over the previous close


@dataclass
class SwingResult:
    trades: list[SwingTrade] = field(default_factory=list)
    counts: Counter = field(default_factory=Counter)
    first: dt.date | None = None
    last: dt.date | None = None


# ----------------------------------------------------------------------------- indicators
def _rsi(up: float, down: float) -> float:
    if down == 0:
        return 100.0 if up > 0 else 50.0
    return 100 - 100 / (1 + up / down)


def rsi2(closes: list[float]) -> list[float | None]:
    """Wilder's 2-session RSI of a close series (None for the first two closes)."""
    out: list[float | None] = [None] * len(closes)
    if len(closes) < 3:
        return out
    ups = [max(closes[i] - closes[i - 1], 0.0) for i in range(1, len(closes))]
    downs = [max(closes[i - 1] - closes[i], 0.0) for i in range(1, len(closes))]
    up, down = (ups[0] + ups[1]) / 2, (downs[0] + downs[1]) / 2
    out[2] = _rsi(up, down)
    for i in range(3, len(closes)):
        up, down = (up + ups[i - 1]) / 2, (down + downs[i - 1]) / 2
        out[i] = _rsi(up, down)
    return out


def spy_trend(sessions: list[dt.date], closes: list[float]) -> dict[dt.date, bool]:
    """Per session: SPY's previous close above the average of its 50 closes before it (known before the open)."""
    return {sessions[k]: closes[k - 1] > sum(closes[k - SPY_TREND:k]) / SPY_TREND
            for k in range(SPY_TREND, len(sessions))}


# ----------------------------------------------------------------------------- one trade
@dataclass
class _Series:
    symbol: str
    rows: list[tuple]
    days: list[dt.date]
    pos: dict[dt.date, int]
    splits: list[dt.date]

    @classmethod
    def of(cls, symbol: str, rows: Iterable[tuple], splits: list[dt.date]) -> "_Series":
        kept = [r for r in rows if r[1] and r[2] and r[3] and r[4] and r[5] is not None]
        days = [dt.date.fromisoformat(r[0]) for r in kept]
        return cls(symbol, kept, days, {d: k for k, d in enumerate(days)}, splits)


def trade(strategy: Strategy, setups: list[str], s: _Series, signal: dt.date, entry_si: int,
          dollar_volume: float | None, window_start: dt.date, sessions: list[dt.date], costs: CostSettings,
          spy_up: bool | None, out: SwingResult, borrow_per_year: float = BORROW_PER_YEAR,
          gap: float | None = None) -> dt.date | None:
    """Every rule's trade from the open of session `entry_si`, or the count of why there is none. Returns the primary
    rule's exit session (the symbol is busy until then)."""
    longest = max(r.horizon for r in strategy.rules)
    if entry_si + longest >= len(sessions):
        out.counts.update(f"{x}:incomplete" for x in setups)
        return None
    entry = sessions[entry_si]
    if any(window_start < x <= sessions[entry_si + longest] for x in s.splits):
        out.counts.update(f"{x}:split_excluded" for x in setups)
        return None
    k = s.pos.get(entry)
    if k is None:
        out.counts.update(f"{x}:no_entry" for x in setups)
        return None
    price = s.rows[k][1]
    cost = round_trip_cost(price, dollar_volume, costs)
    primary_exit = None
    for rule in strategy.rules:
        time_exit = sessions[entry_si + rule.horizon]
        ex: Exit | None = None
        last: tuple[dt.date, float] = (entry, s.rows[k][4])
        stop = price * (1 + rule.stop_pct / 100) if rule.stop_pct else None
        for j in range(k, len(s.rows)):
            if s.days[j] > time_exit:
                break
            _, o, h, _l, c, _v = s.rows[j]
            last = (s.days[j], c)
            if stop is not None:
                if j > k and o >= stop:
                    ex = Exit(s.days[j], o, "stop")
                    break
                if h >= stop:
                    ex = Exit(s.days[j], stop, "stop")
                    break
            if rule.sma_exit and j >= SMA_EXIT - 1:
                if c > sum(s.rows[m][4] for m in range(j - SMA_EXIT + 1, j + 1)) / SMA_EXIT:
                    ex = Exit(s.days[j], c, "signal")
                    break
        if ex is None:
            ex = Exit(last[0], last[1], "time" if last[0] == time_exit else "last_close")
        if strategy.side == "long":
            gross, borrow = ex.price / price - 1, 0.0
        else:
            gross = 1 - ex.price / price
            borrow = (ex.session - entry).days * borrow_per_year / 360
        if rule.name == strategy.primary_rule:
            primary_exit = ex.session
        for x in setups:
            out.trades.append(SwingTrade(strategy.name, x, rule.name, strategy.side, s.symbol, signal, entry,
                                         ex.session, ex.reason, price, gross, cost, borrow, gross - cost - borrow,
                                         spy_up, gap))
    out.counts.update(f"{x}:traded" for x in setups)
    return primary_exit


# ----------------------------------------------------------------------------- the small caps
def small_cap_events(s: _Series, sessions: list[dt.date], index: dict[dt.date, int], costs: CostSettings,
                     min_price: float, trend: dict[dt.date, bool], out: SwingResult,
                     strategies: tuple[Strategy, ...] = (FADE, PULLBACK)) -> None:
    rows, days = s.rows, s.days
    closes = [r[4] for r in rows]
    rsi = rsi2(closes) if PULLBACK in strategies else []
    prefix = [0.0]
    for c in closes:
        prefix.append(prefix[-1] + c)
    busy: dict[str, dt.date] = {}
    for i in range(LOOKBACK, len(rows)):
        d = days[i]
        si = index.get(d)
        if si is None or si == 0 or days[i - 1] != sessions[si - 1]:
            continue
        window = rows[i - LOOKBACK:i]
        avg_volume = sum(r[5] for r in window) / LOOKBACK
        avg_dollar = sum(r[4] * r[5] for r in window) / LOOKBACK
        if avg_volume < MIN_AVG_VOLUME or avg_dollar > MAX_AVG_DOLLAR_VOLUME:
            continue
        o, c, v = rows[i][1], rows[i][4], rows[i][5]
        pc, pv = rows[i - 1][4], rows[i - 1][5]
        if FADE in strategies and pc >= min_price:
            out.counts["fade_universe_days"] += 1
            gap = o / pc - 1
            found = [name for name, at_least in FADE_GAPS if gap >= at_least]
            if found:
                if d <= busy.get("fade", dt.date.min):
                    out.counts.update(f"{x}:busy" for x in found)
                else:
                    ended = trade(FADE, found, s, d, si, pc * pv, days[i - LOOKBACK], sessions, costs,
                                  trend.get(d), out, gap=gap)
                    if ended:
                        busy["fade"] = ended
        if PULLBACK in strategies and c >= min_price and i >= PULLBACK_TREND:
            out.counts["pullback_universe_days"] += 1
            average = (prefix[i + 1] - prefix[i + 1 - PULLBACK_TREND]) / PULLBACK_TREND
            if c > average and rsi[i] is not None and rsi[i] < RSI_BELOW and si + 1 < len(sessions):
                if sessions[si + 1] <= busy.get("pullback", dt.date.min):
                    out.counts["pullback_rsi2:busy"] += 1
                else:
                    ended = trade(PULLBACK, ["pullback_rsi2"], s, d, si + 1, c * v, days[i - PULLBACK_TREND],
                                  sessions, costs, trend.get(d), out)
                    if ended:
                        busy["pullback"] = ended


def benchmark_sessions(rows: list[tuple]) -> tuple[list[dt.date], list[float]]:
    pairs = [(dt.date.fromisoformat(r[0]), r[4]) for r in rows if r[1] and r[4]]
    return [p[0] for p in pairs], [p[1] for p in pairs]


def run_small_caps(conn: Any, costs: CostSettings, min_price: float,
                   strategies: tuple[Strategy, ...] = (FADE, PULLBACK)) -> SwingResult:
    out = SwingResult()
    sessions, closes = benchmark_sessions(bars_of(conn, BENCHMARK))
    if len(sessions) < LOOKBACK + 2:
        raise ValueError(f"the Lab database has {len(sessions)} SPY sessions; fetch the bars first")
    out.first, out.last = sessions[0], sessions[-1]
    index = {d: i for i, d in enumerate(sessions)}
    trend = spy_trend(sessions, closes)
    splits = splits_by_symbol(conn)
    for symbol in symbols_with_bars(conn):
        if symbol == BENCHMARK:
            continue
        out.counts["symbols"] += 1
        small_cap_events(_Series.of(symbol, bars_of(conn, symbol), splits.get(symbol, [])), sessions, index, costs,
                         min_price, trend, out, strategies)
    return out


# ----------------------------------------------------------------------------- the ETFs
def has_table(conn: Any, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone() is not None


def etf_rows(conn: Any, symbol: str) -> list[tuple]:
    return conn.execute("SELECT day, o, h, l, c, v FROM etf_bars WHERE symbol = ? ORDER BY day", (symbol,)).fetchall()


def run_etfs(conn: Any, costs: CostSettings) -> SwingResult:
    """The ETF strategy on data/lab.db's `etf_bars` (SPY's sessions; ETF splits are not checked: none of the three
    split in 2019-2026)."""
    out = SwingResult()
    sessions, closes = benchmark_sessions(etf_rows(conn, BENCHMARK))
    if len(sessions) < ETF_TREND + 2:
        raise ValueError(f"etf_bars has {len(sessions)} SPY sessions; run `company lab swing-data --go` first")
    out.first, out.last = sessions[0], sessions[-1]
    index = {d: i for i, d in enumerate(sessions)}
    trend = spy_trend(sessions, closes)
    for symbol in ETFS:
        s = _Series.of(symbol, etf_rows(conn, symbol), [])
        out.counts["symbols"] += 1
        series = [r[4] for r in s.rows]
        rsi = rsi2(series)
        prefix = [0.0]
        for c in series:
            prefix.append(prefix[-1] + c)
        busy = dt.date.min
        for i in range(ETF_TREND, len(s.rows)):
            d = s.days[i]
            si = index.get(d)
            if si is None or si == 0 or si + 1 >= len(sessions) or s.days[i - 1] != sessions[si - 1]:
                continue
            c, v = s.rows[i][4], s.rows[i][5]
            average = (prefix[i + 1] - prefix[i + 1 - ETF_TREND]) / ETF_TREND
            if c > average and rsi[i] is not None and rsi[i] < RSI_BELOW:
                if sessions[si + 1] <= busy:
                    out.counts["etf_rsi2:busy"] += 1
                    continue
                ended = trade(ETF_DIP, ["etf_rsi2"], s, d, si + 1, c * v, s.days[i - ETF_TREND], sessions, costs,
                              trend.get(d), out)
                if ended:
                    busy = ended
    return out


def easy_to_borrow(conn: Any) -> set[str] | None:
    if not has_table(conn, "borrow"):
        return None
    return {r[0] for r in conn.execute("SELECT symbol FROM borrow WHERE status = 'active' AND easy_to_borrow = 1")}


# ----------------------------------------------------------------------------- statistics
def stats(trades: list[SwingTrade]) -> dict[str, Any]:
    if not trades:
        return {"n": 0}
    nets = [t.net for t in trades]
    low, high = day_bootstrap(trades)          # duck-typed: entry and net
    exits = Counter(t.exit_reason for t in trades)
    return {"n": len(trades), "days": len({t.entry for t in trades}), "mean": statistics.fmean(nets),
            "median": statistics.median(nets), "win": sum(x > 0 for x in nets) / len(nets),
            "gross": statistics.fmean(t.gross for t in trades), "cost": statistics.fmean(t.cost for t in trades),
            "borrow": statistics.fmean(t.borrow for t in trades), "low": low, "high": high,
            "sum": sum(nets), "exits": {k: exits[k] / len(trades) for k in ("stop", "signal", "time", "last_close")}}


def pct(x: float) -> str:
    return "—" if x != x else f"{x * 100:+.2f} %"


@dataclass(frozen=True)
class Verdict:
    strategy: str
    a: dict
    b: dict
    holdout: dict
    years: dict                               # year -> stats
    positive_years: int
    passed: bool


def periods(strategy: Strategy, early: SwingResult | None, late: SwingResult | None
            ) -> tuple[list[SwingTrade], list[SwingTrade]]:
    """The strategy's trades of 2020-2023 and of 2024 onwards (the ETFs come from one result for both)."""
    a = [t for t in (early.trades if early else []) if t.strategy == strategy.name
         and PERIOD_A[0] <= t.entry <= PERIOD_A[1]]
    b = [t for t in (late.trades if late else []) if t.strategy == strategy.name and t.entry >= PERIOD_B_FROM]
    return a, b


def primary(strategy: Strategy, trades: Iterable[SwingTrade]) -> list[SwingTrade]:
    return [t for t in trades if t.setup == strategy.primary_setup and t.rule == strategy.primary_rule]


def verdict(strategy: Strategy, a: list[SwingTrade], b: list[SwingTrade], holdout_from: dt.date) -> Verdict:
    pa, pb = primary(strategy, a), primary(strategy, b)
    ma, mb = stats(pa), stats(pb)
    mh = stats([t for t in pb if t.entry >= holdout_from])
    years = {y: stats([t for t in pa + pb if t.entry.year == y]) for y in YEARS}
    positive = sum(1 for m in years.values() if m["n"] and m["mean"] > 0)
    ok = lambda m: bool(m["n"]) and m["mean"] > 0 and m["low"] > 0          # noqa: E731
    passed = ok(ma) and ok(mb) and bool(mh["n"]) and mh["mean"] > 0 and positive >= MIN_POSITIVE_YEARS
    return Verdict(strategy.name, ma, mb, mh, years, positive, passed)


def months(trades: list[SwingTrade]) -> dict[str, Any]:
    by: dict[tuple[int, int], list[float]] = defaultdict(list)
    for t in trades:
        by[(t.entry.year, t.entry.month)].append(t.net)
    if not by:
        return {"n": 0}
    means = {k: statistics.fmean(v) for k, v in by.items()}
    worst = min(means, key=means.get)
    best = max(means, key=means.get)
    return {"n": len(by), "positive": sum(1 for m in means.values() if m > 0), "worst": (worst, means[worst]),
            "best": (best, means[best]), "per_month": len(trades) / len(by)}


def open_positions(trades: list[SwingTrade]) -> tuple[int, float]:
    """The most positions open on one entry or exit day, and the average over the days with any position."""
    change: Counter = Counter()
    for t in trades:
        change[t.entry] += 1
        change[t.exit_at + dt.timedelta(days=1)] -= 1
    open_now, most, total, days = 0, 0, 0, 0
    day = min(change) if change else None
    end = max(change) if change else None
    while day is not None and day <= end:
        open_now += change.get(day, 0)
        if day.weekday() < 5 and open_now > 0:
            most, total, days = max(most, open_now), total + open_now, days + 1
        day += dt.timedelta(days=1)
    return most, (total / days if days else 0.0)


# ----------------------------------------------------------------------------- the report
def _row(label: str, m: dict) -> str:
    if not m["n"]:
        return f"| {label} | 0 | | | | | | | | | |"
    e = m["exits"]
    return (f"| {label} | {m['n']} | {m['days']} | {pct(m['mean'])} | {pct(m['low'])} to {pct(m['high'])} | "
            f"{pct(m['median'])} | {m['win'] * 100:.0f} % | {pct(m['gross'])} | {pct(m['cost'])} | "
            f"{pct(m['borrow'])} | {e['stop'] * 100:.0f} / {e['signal'] * 100:.0f} / {e['time'] * 100:.0f} / "
            f"{e['last_close'] * 100:.0f} % |")


def swing_report(early: SwingResult, late: SwingResult, etf: SwingResult | None, holdout_from: dt.date,
                 min_price: float, etb: set[str] | None, replay: dict[tuple[dt.date, str], str] | None = None
                 ) -> tuple[str, list[Verdict]]:
    lines = [f"# Lab: short-term strategies ({dt.date.today()}, D65)", "",
             f"Small caps: 2020-2023 from data/lab-2020.db ({early.first} to {early.last}, "
             f"{early.counts['symbols']} symbols) and 2024 onwards from data/lab.db ({late.first} to {late.last}, "
             f"{late.counts['symbols']} symbols); price floor ${min_price:g}, 20-session average volume >= 200,000, "
             f"average dollar volume <= $100 million. ETFs: "
             + (f"SPY, QQQ, IWM, {etf.first} to {etf.last}." if etf else "not run (no etf_bars).")
             + " Returns are per trade, after the assumed round-trip costs and, for shorts, a borrow of "
             f"{BORROW_PER_YEAR * 100:.0f} % a year. Intervals: 95 %, bootstrap over entry days. Setups, rules and the "
             "pass test were fixed before the results were read (`src/company/lab/swing.py`).", ""]
    verdicts: list[Verdict] = []
    data: dict[str, tuple[list[SwingTrade], list[SwingTrade]]] = {}
    for strategy in STRATEGIES:
        if strategy is ETF_DIP:
            if etf is None:
                continue
            both = [t for t in etf.trades if t.strategy == strategy.name]
            a = [t for t in both if PERIOD_A[0] <= t.entry <= PERIOD_A[1]]
            b = [t for t in both if t.entry >= PERIOD_B_FROM]
        else:
            a, b = periods(strategy, early, late)
        data[strategy.name] = (a, b)
        verdicts.append(verdict(strategy, a, b, holdout_from))
    lines += ["## The verdict (primary setup and rule)", "",
              "| Strategy | Side | Primary | 2020-2023 | 2024 onwards | Holdout (from "
              f"{holdout_from}) | Years above 0 | Passed |", "|---|---|---|---|---|---|---|---|"]
    for v in verdicts:
        strategy = next(s for s in STRATEGIES if s.name == v.strategy)
        cell = lambda m: (f"{pct(m['mean'])} ({pct(m['low'])} to {pct(m['high'])}), {m['n']} trades"   # noqa: E731
                          if m["n"] else "no trades")
        lines.append(f"| {v.strategy} | {strategy.side} | {strategy.primary_setup} / {strategy.primary_rule} | "
                     f"{cell(v.a)} | {cell(v.b)} | {pct(v.holdout['mean']) if v.holdout['n'] else '—'} | "
                     f"{v.positive_years} of {len(YEARS)} | {'**yes**' if v.passed else 'no'} |")
    head = ("| Period | Trades | Days | Mean net | 95 % interval | Median | Win rate | Gross | Cost | Borrow | "
            "Stop / signal / time / last close |")
    lines += ["", "## Every setup and rule", ""]
    for strategy in STRATEGIES:
        if strategy.name not in data:
            continue
        a, b = data[strategy.name]
        for setup in strategy.setups:
            for rule in strategy.rules:
                tag = " (primary)" if (setup, rule.name) == (strategy.primary_setup, strategy.primary_rule) else ""
                sel_a = [t for t in a if t.setup == setup and t.rule == rule.name]
                sel_b = [t for t in b if t.setup == setup and t.rule == rule.name]
                lines += [f"**{strategy.name} · {setup} · {rule.name}{tag}**", "", head, "|" + "---|" * 11,
                          _row("2020-2023", stats(sel_a)), _row("2024 onwards", stats(sel_b)),
                          _row(f"before {holdout_from}", stats([t for t in sel_b if t.entry < holdout_from])),
                          _row(f"holdout from {holdout_from}", stats([t for t in sel_b if t.entry >= holdout_from])),
                          ""]
    lines += ["## The primary rules by year", "",
              "| Strategy | Year | Trades | Mean net | 95 % interval | Win rate | Sum of net returns |",
              "|---|---|---|---|---|---|---|"]
    for v in verdicts:
        for y, m in v.years.items():
            if m["n"]:
                lines.append(f"| {v.strategy} | {y} | {m['n']} | {pct(m['mean'])} | {pct(m['low'])} to "
                             f"{pct(m['high'])} | {m['win'] * 100:.0f} % | {m['sum'] * 100:+.0f} % |")
    lines += ["", "The sum of net returns is what a book that puts the same amount into every trade gains, in units "
              "of that amount: +300 % with 1 % of the capital per trade is +3 % of the capital.", "",
              "## Months and open positions (primary rules, both periods)", "",
              "| Strategy | Months | Months above 0 | Worst month | Best month | Trades a month | Most open | "
              "Average open |", "|---|---|---|---|---|---|---|---|"]
    for strategy in STRATEGIES:
        if strategy.name not in data:
            continue
        a, b = data[strategy.name]
        p = primary(strategy, a + b)
        m = months(p)
        if not m["n"]:
            continue
        most, average = open_positions(p)
        (wy, wm), worst = m["worst"]
        (by_, bm), best = m["best"]
        lines.append(f"| {strategy.name} | {m['n']} | {m['positive']} | {wy}-{wm:02d}: {pct(worst)} | "
                     f"{by_}-{bm:02d}: {pct(best)} | {m['per_month']:.1f} | {most} | {average:.1f} |")
    lines += ["", "## Sensitivities (primary rules; not part of the test)", "",
              "| Strategy | Variant | 2020-2023 | 2024 onwards |", "|---|---|---|---|"]
    for strategy in STRATEGIES:
        if strategy.name not in data:
            continue
        a, b = (primary(strategy, x) for x in data[strategy.name])
        variants = [("doubled costs", lambda t: t.net - t.cost, None)]
        if strategy.side == "short":
            factor = STRESS_BORROW_PER_YEAR / BORROW_PER_YEAR - 1
            variants.append((f"borrow {STRESS_BORROW_PER_YEAR * 100:.0f} % a year",
                             lambda t, f=factor: t.net - t.borrow * f, None))
            if etb is not None:
                variants.append(("easy to borrow at Alpaca today", None, lambda t: t.symbol in etb))
        variants += [("SPY above its 50-session average", None, lambda t: t.spy_up is True),
                     ("SPY below it", None, lambda t: t.spy_up is False)]
        for label, value, keep in variants:
            cells = []
            for trades in (a, b):
                sel = [t for t in trades if keep is None or keep(t)]
                if not sel:
                    cells.append("—")
                    continue
                if value is not None:
                    xs = [value(t) for t in sel]
                    cells.append(f"{pct(statistics.fmean(xs))}, {len(sel)} trades")
                else:
                    m = stats(sel)
                    cells.append(f"{pct(m['mean'])} ({pct(m['low'])} to {pct(m['high'])}), {m['n']} trades")
            lines.append(f"| {strategy.name} | {label} | {cells[0]} | {cells[1]} |")
    if "fade" in data:
        a, b = (primary(FADE, x) for x in data["fade"])
        lines += ["", "## Exploratory: the fade by gap size and price (chosen after the test was fixed, not tested)", "",
                  "| Group | 2020-2023 | 2024 onwards |", "|---|---|---|"]
        groups = [("gap 10-20 %", lambda t: t.gap is not None and t.gap < 0.20),
                  ("gap 20-40 %", lambda t: t.gap is not None and 0.20 <= t.gap < 0.40),
                  ("gap 40 % or more", lambda t: t.gap is not None and t.gap >= 0.40),
                  ("entry $5-10", lambda t: t.entry_price < 10), ("entry $10-20", lambda t: 10 <= t.entry_price < 20),
                  ("entry $20 or more", lambda t: t.entry_price >= 20)]
        for label, keep in groups:
            cells = []
            for trades in (a, b):
                m = stats([t for t in trades if keep(t)])
                cells.append(f"{pct(m['mean'])} ({pct(m['low'])} to {pct(m['high'])}), {m['n']} trades"
                             if m["n"] else "—")
            lines.append(f"| {label} | {cells[0]} | {cells[1]} |")
        if replay:
            rated = defaultdict(list)
            for t in b:
                direction = replay.get((t.entry, t.symbol))
                if direction is not None:
                    rated[direction].append(t)
            if rated:
                lines += ["", "The replay's news analyst (D62) on the same gaps, July-October 2026 (the fade's primary "
                          "rule):", "", "| Analyst's direction | Trades | Mean net | Win rate |", "|---|---|---|---|"]
                for direction, trades in sorted(rated.items()):
                    m = stats(trades)
                    lines.append(f"| {direction} | {m['n']} | {pct(m['mean'])} | {m['win'] * 100:.0f} % |")
    lines += ["", "## Counts", "",
              "2020-2023 database: " + ", ".join(f"{k} {v}" for k, v in sorted(early.counts.items())), "",
              "2024 onwards database: " + ", ".join(f"{k} {v}" for k, v in sorted(late.counts.items())), ""]
    if etf:
        lines += ["ETFs: " + ", ".join(f"{k} {v}" for k, v in sorted(etf.counts.items())), ""]
    lines += ["Read with care: the costs and the borrow are assumptions; daily bars cannot order a day's high and low, "
              "so a short's stop counts when the day's high reaches it, even if the high came first; a short needs a "
              "lender, and the hard-to-borrow names among the gaps cannot be shorted at every broker; the entry is "
              "the official open, which a market-on-open order gets.", ""]
    return "\n".join(lines), verdicts


def replay_directions(conn: Any) -> dict[tuple[dt.date, str], str]:
    if not has_table(conn, "replay_assessments"):
        return {}
    return {(dt.date.fromisoformat(d), s): direction for d, s, direction in
            conn.execute("SELECT day, symbol, direction FROM replay_assessments WHERE status = 'ok' "
                         "AND direction IS NOT NULL")}


# ----------------------------------------------------------------------------- the data (live)
def store_swing_data(conn: sqlite3.Connection, client: Any, end: dt.date) -> tuple[list[str], int, list[str]]:
    """Alpaca's asset list with its lending flags (`borrow`) and the ETFs' daily bars (`etf_bars`) into the Lab's
    database -> (summary lines, requests, errors)."""
    for statement in SCHEMA:
        conn.execute(statement)
    lines: list[str] = []
    requests = 0
    stamp = dt.datetime.now(dt.timezone.utc).isoformat()
    for status in ("active", "inactive"):
        assets, used = client.assets(status)
        requests += used
        conn.executemany("INSERT OR REPLACE INTO borrow VALUES (?, ?, ?, ?, ?)",
                         [(a.symbol, status, int(a.shortable), int(a.easy_to_borrow), stamp) for a in assets])
        lines.append(f"assets {status}: {len(assets)}, shortable {sum(a.shortable for a in assets)}, easy to borrow "
                     f"{sum(a.easy_to_borrow for a in assets)}")
    got = client.daily_bars(list(ETFS), ETF_START, end)
    requests += got.requests
    rows = [(b.ticker, b.session.isoformat(), b.open, b.high, b.low, b.close, b.volume) for b in got.bars.values()]
    conn.executemany("INSERT OR REPLACE INTO etf_bars VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    conn.commit()
    per = Counter(r[0] for r in rows)
    lines.append(f"etf bars {ETF_START}..{end}: " + ", ".join(f"{s} {per[s]}" for s in ETFS))
    return lines, requests, list(got.errors)
