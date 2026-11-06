"""The exit-rule study (Phase 6, after D57): which exit rule suits the firm's own trade, before any agent looks.

The firm buys a pre-market mover at the open of the same session (the decision is due by 09:15 New York, the entry is
that session's open), so the setups here are bought at the open of their signal session (`study.OPEN_SETUPS`):
`gap_up_open5` and `gap_up_open10` (the open 5 % / 10 % or more over the previous close; the agents' picks open 10-20 %
up after earnings), and `baseline_open`, the fixed sample of universe days bought at their open. The universe and the
costs use only what was known before that open (the previous close against the firm's floor, 20-session averages, the
previous session's dollar volume).

Every trade is run under every rule of GRID, which was fixed before the data was read: hold for 0 (the entry session's
close), 1, 3, 5 or 10 sessions; the firm's primary rule; stops of 10, 15 and 20 % with and without the 20 % target; the
10 % stop checked on closes only (`Rule.stop_on_close`); the 10-session rule of config/measurement.yaml. Each rule is
compared with the primary rule on the same trades (paired: the mean of the per-trade differences, with a 95 % interval
from a bootstrap over entry days), before and from the holdout day. Choosing the best of many rules in-sample flatters
it; only its holdout difference counts, and only an interval above zero there would support a change.
"""
from __future__ import annotations

import datetime as dt
import random
import statistics
from collections import defaultdict
from typing import Any, Callable, Iterable

from company.departments.audit.exits import Rule
from company.departments.audit.trades import CostSettings

from .study import BOOTSTRAP, OPEN_SETUPS, LabTrade, StudyResult, pct, run_study, summary

PRIMARY = "stop10_target20_5"
GRID = (
    Rule("time_0", 0),
    Rule("time_1", 1),
    Rule("time_3", 3),
    Rule("time_5", 5),
    Rule("time_10", 10),
    Rule("stop10_5", 5, stop_pct=10),
    Rule("stop10close_5", 5, stop_pct=10, stop_on_close=True),
    Rule("stop15_5", 5, stop_pct=15),
    Rule("stop20_5", 5, stop_pct=20),
    Rule("target20_5", 5, target_pct=20),
    Rule(PRIMARY, 5, stop_pct=10, target_pct=20),
    Rule("stop10close_target20_5", 5, stop_pct=10, target_pct=20, stop_on_close=True),
    Rule("stop15_target20_5", 5, stop_pct=15, target_pct=20),
    Rule("stop15_target30_10", 10, stop_pct=15, target_pct=30),
)
RULE_TEXT = {
    "time_0": "the entry session's close", "time_1": "the close 1 session later", "time_3": "3 sessions later",
    "time_5": "5 sessions later", "time_10": "10 sessions later", "stop10_5": "10 % stop, 5 sessions",
    "stop10close_5": "10 % stop on closes, 5 sessions", "stop15_5": "15 % stop, 5 sessions",
    "stop20_5": "20 % stop, 5 sessions", "target20_5": "20 % target, 5 sessions",
    PRIMARY: "10 % stop, 20 % target, 5 sessions (the firm's primary rule)",
    "stop10close_target20_5": "10 % stop on closes, 20 % target, 5 sessions",
    "stop15_target20_5": "15 % stop, 20 % target, 5 sessions", "stop15_target30_10": "15 % stop, 30 % target, 10 sessions",
}


def check_primary(primary: Rule) -> None:
    """The grid's primary rule is the firm's (config/measurement.yaml), so the study measures the firm's trade."""
    mine = next(r for r in GRID if r.name == PRIMARY)
    if primary != mine:
        raise ValueError(f"config/measurement.yaml's primary rule {primary} is not the grid's {mine}; update GRID")


def run_exit_study(conn: Any, costs: CostSettings, min_price: float) -> StudyResult:
    return run_study(conn, list(GRID), costs, min_price=min_price, setups=OPEN_SETUPS)


# ----------------------------------------------------------------------------- statistics
def bootstrap(items: Iterable[tuple[dt.date, float]], seed: int = 7) -> tuple[float, float]:
    """95 % interval of the mean value, resampling whole entry days (as study.day_bootstrap)."""
    by_day: dict[dt.date, list[float]] = defaultdict(list)
    for day, value in items:
        by_day[day].append(value)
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


def paired(primary: list[LabTrade], other: list[LabTrade], keep: Callable[[LabTrade], bool]) -> list[tuple]:
    """(entry day, the other rule's net minus the primary's net) for every trade of one setup both rules have."""
    base = {(t.symbol, t.signal): t.net for t in primary if keep(t)}
    return [(t.entry, t.net - base[(t.symbol, t.signal)]) for t in other
            if keep(t) and (t.symbol, t.signal) in base]


def mean(values: list[float]) -> float:
    return statistics.fmean(values) if values else float("nan")


def interval(low: float, high: float) -> str:
    return f"{pct(low)} to {pct(high)}"


def exit_report(result: StudyResult, holdout_from: dt.date) -> str:
    before = lambda t: t.entry < holdout_from                      # noqa: E731
    after = lambda t: t.entry >= holdout_from                      # noqa: E731
    by: dict[tuple[str, str], list[LabTrade]] = defaultdict(list)
    for t in result.trades:
        by[(t.setup, t.rule)].append(t)
    lines = [f"# Lab: exit rules for the firm's trade ({dt.date.today()})", "",
             f"Data: Alpaca daily bars (raw, SIP), {result.first} to {result.last}, {result.counts['symbols']} symbols "
             f"with bars, active and delisted (D56); {result.counts['open_universe_days']:,} universe days.",
             f"Universe per day, from what was known before its open: previous close >= ${result.min_price:g}, "
             "20-session average volume >= 200,000, 20-session average dollar volume <= $100 million (a stand-in for "
             "small caps). Entry at the open of the signal session, as the firm buys a pre-market mover at that "
             "day's open; costs as in config/measurement.yaml (assumed), by the entry open and the previous session's "
             "dollar volume. Returns are net of costs; 'vs SPY' subtracts SPY's return over the same holding period.",
             "Setups: gap_up_open5 / gap_up_open10, the open 5 % / 10 % or more over the previous close (no news or "
             "earnings filter: the bars have none); baseline_open, a fixed 1-in-40 sample of universe days. The "
             f"setups and the {len(GRID)} rules were fixed before the data was read.", "",
             "Counts per setup: " + "; ".join(
                 f"{s}: traded {result.counts[f'{s}:traded']}, no entry {result.counts[f'{s}:no_entry']}, split "
                 f"excluded {result.counts[f'{s}:split_excluded']}, too recent {result.counts[f'{s}:incomplete']}"
                 for s in OPEN_SETUPS), ""]

    lines += [f"## 1. The firm's trade under its primary rule ({PRIMARY})", "",
              "| Setup | Period | Trades | Days | Mean net | 95 % interval | Median | Win rate | vs SPY | Avg cost | "
              "Stop / target / time / last close |", "|" + "---|" * 11]
    for s in OPEN_SETUPS:
        for label, keep in (("all", lambda t: True), (f"before {holdout_from}", before),
                            (f"from {holdout_from} (holdout)", after)):
            m = summary([t for t in by[(s, PRIMARY)] if keep(t)])
            if not m["n"]:
                continue
            e = m["exits"]
            lines.append(f"| {s} | {label} | {m['n']} | {m['days']} | {pct(m['mean'])} | {interval(m['low'], m['high'])}"
                         f" | {pct(m['median'])} | {m['win'] * 100:.0f} % | {pct(m['excess'])} | {pct(m['cost'])} | "
                         f"{e['stop'] * 100:.0f} / {e['target'] * 100:.0f} / {e['time'] * 100:.0f} / "
                         f"{e['last_close'] * 100:.0f} % |")

    lines += ["", "## 2. Every rule (mean net per trade)", ""]
    for s in OPEN_SETUPS:
        lines += [f"### {s}", "", f"| Rule | Exit | Trades | Mean net, all | 95 % interval | Before {holdout_from} | "
                  "Holdout | Median | Win rate | vs SPY | Stop / target / time / last close |", "|" + "---|" * 11]
        for rule in GRID:
            sel = by[(s, rule.name)]
            if not sel:
                continue
            m = summary(sel)
            e = m["exits"]
            lines.append(f"| {rule.name} | {RULE_TEXT[rule.name]} | {m['n']} | {pct(m['mean'])} | "
                         f"{interval(m['low'], m['high'])} | {pct(mean([t.net for t in sel if before(t)]))} | "
                         f"{pct(mean([t.net for t in sel if after(t)]))} | {pct(m['median'])} | "
                         f"{m['win'] * 100:.0f} % | {pct(m['excess'])} | {e['stop'] * 100:.0f} / "
                         f"{e['target'] * 100:.0f} / {e['time'] * 100:.0f} / {e['last_close'] * 100:.0f} % |")
        lines.append("")

    lines += ["## 3. Each rule minus the primary rule, on the same trades", "",
              "The mean of the per-trade differences in net return (positive: the rule did better), with a 95 % "
              "interval from a bootstrap over entry days.", "",
              f"| Setup | Rule | Before {holdout_from} | 95 % interval | Holdout | 95 % interval |", "|" + "---|" * 6]
    best: dict[str, tuple[str, float]] = {}
    holdout: dict[tuple[str, str], tuple[float, float, float]] = {}
    for s in OPEN_SETUPS:
        for rule in GRID:
            if rule.name == PRIMARY:
                continue
            ins = paired(by[(s, PRIMARY)], by[(s, rule.name)], before)
            out = paired(by[(s, PRIMARY)], by[(s, rule.name)], after)
            if not ins and not out:
                continue
            mi, mo = mean([x for _, x in ins]), mean([x for _, x in out])
            li, hi = bootstrap(ins)
            lo, ho = bootstrap(out)
            holdout[(s, rule.name)] = (mo, lo, ho)
            if mi == mi and (s not in best or mi > best[s][1]):
                best[s] = (rule.name, mi)
            lines.append(f"| {s} | {rule.name} | {pct(mi)} | {interval(li, hi)} | {pct(mo)} | {interval(lo, ho)} |")

    lines += ["", "## 4. The best rule before the holdout, checked on the holdout", ""]
    for s in OPEN_SETUPS:
        if s not in best:
            continue
        name, mi = best[s]
        mo, lo, ho = holdout[(s, name)]
        if mi <= 0:
            verdict = "no rule beat the primary rule before the holdout"
        elif lo > 0:
            verdict = "it also beats the primary rule on the holdout (interval above zero)"
        else:
            verdict = "the holdout does not confirm it (interval includes zero or lies below it)"
        lines.append(f"- **{s}:** {name} ({RULE_TEXT[name]}), {pct(mi)} per trade over the primary rule before "
                     f"{holdout_from}; holdout {pct(mo)} ({interval(lo, ho)}): {verdict}.")
    lines += ["", "Read with care: the costs are assumptions and a stop fills at its price (a real stop order in a "
              "falling small cap fills lower, which flatters the intraday stops); daily bars cannot order a day's high "
              "and low (both levels in one bar count as the stop); a gap is not news: these setups mix earnings, "
              "deals, offerings and noise, while the agents pick read catalysts. The rules measure exits, not the "
              "agents.", ""]
    return "\n".join(lines)
