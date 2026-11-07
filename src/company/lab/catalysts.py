"""The catalyst study (D62): do gaps with fresh news do better than gaps without, and does any kind of news pay?

- **The trades:** `gap_up_open5` of study.py (a gap of 5 % or more bought at that day's open, the firm's trade,
  D58), with the pre-open universe, exits and costs of the other studies; `baseline_open` as the random day.
- **The news known at the open** (news.py, Alpaca's items tagged with the symbol): *fresh* = created from the previous
  session's 16:00 close to the session's 09:30 open, New York time; *recent* = the 7 days before the open.
- **Groups** (each gap in one): `fresh` (at least one fresh item), `stale` (none fresh, at least one in the 7 days),
  `none` (no item in the 7 days), `unknown` (the session's news was not fetched).
- **The kind of news** of a fresh gap: the first match, in this order, of fixed patterns on its fresh headlines
  (`KINDS`): offering, deal, fda_clinical, earnings, analyst, contract; else `other`.
- **The tests, fixed before the data was read:**
  - the news filter (as Chan, 2003, found for large stocks: moves with news continue, moves without reverse): fresh
    minus none is above zero before and from the holdout day, with the holdout interval above zero;
  - a kind of news is confirmed when its gaps' mean net is above zero in both periods with the holdout interval
    above zero (an edge after costs). With 7 kinds, one can pass by chance about once in eight studies.
  The conditions inside `fresh` (section 4) are for reading, not tests.
"""
from __future__ import annotations

import bisect
import datetime as dt
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable

from company.core.clock import NY
from company.departments.audit.exits import Rule
from company.departments.audit.trades import CostSettings

from .data import BENCHMARK, symbols_with_bars
from .dilution import contrast
from .exit_grid import bootstrap, interval, mean
from .news import Headline, WINDOW_DAYS, load_headlines, open_at
from .study import Features, LabTrade, StudyResult, SymbolEarnings, pct, run_study, summary

SETUPS = ("gap_up_open5", "baseline_open")
GROUPS = ("fresh", "stale", "none", "unknown")
CLOSE = dt.time(16, 0)
KINDS: tuple[tuple[str, re.Pattern], ...] = tuple((k, re.compile(p, re.I)) for k, p in (
    ("offering", r"\b(offering|private placement|registered direct|at-the-market|prices? .{0,40}(shares|units|notes)|"
                 r"warrants?)\b"),
    ("deal", r"\b(acquires?|acquisition|acquired|merger|merge|buyout|take[- ]private|tender offer|"
             r"definitive agreement)\b"),
    ("fda_clinical", r"\b(fda|approval|approved|approves|clearance|clinical|trial|phase (1|2|3|i|ii|iii)|topline|"
                     r"pivotal|endpoint)\b"),
    ("earnings", r"\b(earnings|results|quarter|q[1-4]|fiscal|revenue|eps|guidance|outlook)\b"),
    ("analyst", r"\b(upgrades?|upgraded|initiates?|initiated|price target|raises? (its )?(price )?target|"
                r"outperform|overweight|buy rating)\b"),
    ("contract", r"\b(contract|awarded|award|orders?|partnership|partners|collaboration|agreement|licens\w*)\b"),
))
KIND_NAMES = tuple(k for k, _ in KINDS) + ("other",)


def kind_of(headlines: list[str]) -> str:
    for name, pattern in KINDS:
        if any(pattern.search(h) for h in headlines):
            return name
    return "other"


@dataclass(frozen=True)
class GapNews:
    group: str
    fresh: int                            # fresh items
    recent: int                           # items in the 7 days
    kind: str | None                      # the kind of a fresh gap
    sources: tuple[str, ...] = ()


@dataclass
class CatalystResult:
    study: StudyResult
    news: dict = field(default_factory=dict)             # (symbol, signal) of a gap -> GapNews
    coverage: Counter = field(default_factory=Counter)

    def group(self, t: LabTrade) -> str:
        n = self.news.get((t.symbol, t.signal))
        return n.group if n else "unknown"


def news_at(items: list[Headline], times: list[dt.datetime], day: dt.date, previous: dt.date) -> GapNews:
    start = dt.datetime.combine(previous, CLOSE, tzinfo=NY)
    end = open_at(day)
    lo7 = bisect.bisect_left(times, end - dt.timedelta(days=WINDOW_DAYS))
    lo = bisect.bisect_left(times, start)
    hi = bisect.bisect_left(times, end)
    fresh = items[max(lo, lo7):hi]
    recent = hi - lo7
    if fresh:
        return GapNews("fresh", len(fresh), recent, kind_of([h.headline for h in fresh]),
                       tuple(sorted({h.source for h in fresh})))
    return GapNews("stale" if recent else "none", 0, recent, None)


def run_catalyst_study(conn: Any, rules: list[Rule], costs: CostSettings, min_price: float) -> CatalystResult:
    by_symbol, done = load_headlines(conn)
    if not done:
        raise ValueError("data/lab.db has no news yet: run `company lab news --go` first")
    sessions = sorted(dt.date.fromisoformat(r[0]) for r in conn.execute(
        "SELECT day FROM bars WHERE symbol = ? AND o IS NOT NULL AND c IS NOT NULL", (BENCHMARK,)))
    previous = {sessions[k]: sessions[k - 1] for k in range(1, len(sessions))}
    times = {s: [h.created_at for h in items] for s, items in by_symbol.items()}
    # run_study computes the features (the gap, the 20 sessions before, SPY's trend) for setups with filings data;
    # an empty listing per symbol gives them without adding an earnings setup
    listed = SymbolEarnings(listed=True)
    study = run_study(conn, rules, costs, min_price=min_price, setups=SETUPS,
                      earnings={s: listed for s in symbols_with_bars(conn)})
    out = CatalystResult(study=study)
    for t in study.trades:
        key = (t.symbol, t.signal)
        if t.setup != "gap_up_open5" or key in out.news:
            continue
        if t.signal not in done or t.signal not in previous:
            out.news[key] = GapNews("unknown", 0, 0, None)
        else:
            items = by_symbol.get(t.symbol, [])
            out.news[key] = news_at(items, times.get(t.symbol, []), t.signal, previous[t.signal])
        n = out.news[key]
        out.coverage[f"gaps:{n.group}"] += 1
        if n.kind:
            out.coverage[f"kind:{n.kind}"] += 1
    out.coverage["sessions_with_news_fetched"] = len(done)
    return out


# ----------------------------------------------------------------------------- the verdicts and the report
def periods(holdout_from: dt.date) -> tuple[tuple[str, Callable[[LabTrade], bool]], ...]:
    return (("all", lambda t: True), (f"before {holdout_from}", lambda t: t.entry < holdout_from),
            (f"from {holdout_from} (holdout)", lambda t: t.entry >= holdout_from))


def filter_verdict(result: CatalystResult, primary: str, holdout_from: dt.date) -> dict[str, Any]:
    trades = [t for t in result.study.trades if t.setup == "gap_up_open5" and t.rule == primary]
    out: dict[str, Any] = {}
    for period, keep in (("before", lambda t: t.entry < holdout_from), ("holdout", lambda t: t.entry >= holdout_from)):
        items = [(t.entry, result.group(t), t.net) for t in trades if keep(t)]
        out[period] = {"diff": contrast(items, {"fresh"}, {"none"}), "fresh_vs_all": contrast(items, {"fresh"},
                                                                                             {"fresh", "stale", "none"})}
    b, h = out["before"]["diff"], out["holdout"]["diff"]
    out["confirmed"] = b[0] > 0 and h[0] > 0 and h[1] > 0
    return out


def kind_verdict(trades: list[LabTrade], holdout_from: dt.date) -> dict[str, Any]:
    before = [t.net for t in trades if t.entry < holdout_from]
    after = [(t.entry, t.net) for t in trades if t.entry >= holdout_from]
    lo, hi = bootstrap(after)
    mb, mh = mean(before), mean([x for _, x in after])
    return {"n": len(trades), "before": mb, "holdout": mh, "low": lo, "high": hi,
            "confirmed": mb > 0 and mh > 0 and lo > 0}


CONDITIONS: dict[str, list[tuple[str, Callable[[GapNews, Features, LabTrade], bool]]]] = {
    "fresh items": [("1", lambda n, f, t: n.fresh == 1), ("2-3", lambda n, f, t: 2 <= n.fresh <= 3),
                    ("4 or more", lambda n, f, t: n.fresh >= 4)],
    "gap size": [("5-10 %", lambda n, f, t: f.gap < 0.10), ("10-20 %", lambda n, f, t: 0.10 <= f.gap < 0.20),
                 ("20 % or more", lambda n, f, t: f.gap >= 0.20)],
    "20 sessions before": [
        ("down 15 % or more", lambda n, f, t: f.prior is not None and f.prior <= -0.15),
        ("between", lambda n, f, t: f.prior is not None and -0.15 < f.prior < 0.15),
        ("up 15 % or more", lambda n, f, t: f.prior is not None and f.prior >= 0.15)],
    "market (SPY vs its 50-session average)": [
        ("above", lambda n, f, t: f.spy_up is True), ("below", lambda n, f, t: f.spy_up is False)],
    "entry price": [("under $10", lambda n, f, t: t.entry_open < 10),
                    ("$10-20", lambda n, f, t: 10 <= t.entry_open < 20),
                    ("$20 or more", lambda n, f, t: t.entry_open >= 20)],
}


def catalyst_report(result: CatalystResult, rules: list[Rule], primary: str, holdout_from: dt.date) -> str:
    study, cov = result.study, result.coverage
    per = periods(holdout_from)
    gaps = [t for t in study.trades if t.setup == "gap_up_open5"]
    by_rule: dict[str, list[LabTrade]] = defaultdict(list)
    for t in gaps:
        by_rule[t.rule].append(t)
    base = [t for t in study.trades if t.setup == "baseline_open" and t.rule == primary]
    c = study.counts
    lines = [f"# Lab: gaps with and without news ({dt.date.today()})", "",
             f"Data: Alpaca daily bars (raw, SIP), {study.first} to {study.last}, {c['symbols']} symbols (D56); "
             f"Alpaca's news items tagged with the gap stocks, the 7 days before each gap session's open "
             f"({cov['sessions_with_news_fetched']} sessions fetched).",
             "Universe per day, from what was known before its open: previous close >= "
             f"${study.min_price:g}, 20-session average volume >= 200,000, 20-session average dollar volume <= $100 "
             "million. Entry at the open of the gap session; exits and costs as in config/measurement.yaml (assumed "
             "costs); returns net of costs. Fresh news: items created from the previous session's 16:00 close to the "
             "09:30 open (New York). The groups, the kinds and the tests were fixed before the data was read.",
             "Gaps per group: " + ", ".join(f"{g} {cov[f'gaps:{g}']}" for g in GROUPS) + "; fresh gaps per kind: "
             + ", ".join(f"{k} {cov[f'kind:{k}']}" for k in KIND_NAMES) + ".", "",
             f"## 1. Gaps by news group (primary rule {primary})", "",
             "| Group | Period | Trades | Days | Mean net | 95 % interval | Median | Win rate | Stop / target / time / "
             "last close |", "|" + "---|" * 9]
    prim = by_rule[primary]
    for g in GROUPS:
        for label, keep in per:
            m = summary([t for t in prim if result.group(t) == g and keep(t)])
            if not m["n"]:
                continue
            e = m["exits"]
            lines.append(f"| {g} | {label} | {m['n']} | {m['days']} | {pct(m['mean'])} | {interval(m['low'], m['high'])}"
                         f" | {pct(m['median'])} | {m['win'] * 100:.0f} % | {e['stop'] * 100:.0f} / "
                         f"{e['target'] * 100:.0f} / {e['time'] * 100:.0f} / {e['last_close'] * 100:.0f} % |")
    for label, keep in per:
        m = summary([t for t in base if keep(t)])
        if m["n"]:
            lines.append(f"| baseline_open | {label} | {m['n']} | {m['days']} | {pct(m['mean'])} | "
                         f"{interval(m['low'], m['high'])} | {pct(m['median'])} | {m['win'] * 100:.0f} % | |")
    v = filter_verdict(result, primary, holdout_from)
    lines += ["", "| Period | Fresh minus none | 95 % interval | Fresh minus all gaps | 95 % interval |",
              "|---|---|---|---|---|"]
    for period, label in (("before", f"before {holdout_from}"), ("holdout", f"from {holdout_from} (holdout)")):
        d, a = v[period]["diff"], v[period]["fresh_vs_all"]
        lines.append(f"| {label} | {pct(d[0])} | {interval(d[1], d[2])} | {pct(a[0])} | {interval(a[1], a[2])} |")
    lines += ["", "Other rules, mean net per trade (before / holdout): " + "; ".join(
        f"{r.name}: " + ", ".join(
            f"{g} {pct(mean([t.net for t in by_rule[r.name] if result.group(t) == g and t.entry < holdout_from]))} / "
            f"{pct(mean([t.net for t in by_rule[r.name] if result.group(t) == g and t.entry >= holdout_from]))}"
            for g in ("fresh", "stale", "none")) for r in rules if r.name != primary), ""]

    lines += ["## 2. Fresh gaps by kind of news (primary rule; a test each)", "",
              f"| Kind | Trades | Mean net, all | Before {holdout_from} | Holdout | Holdout 95 % interval | Win rate |",
              "|" + "---|" * 7]
    confirmed = []
    for k in KIND_NAMES:
        sel = [t for t in prim if (result.news.get((t.symbol, t.signal)) or GapNews("", 0, 0, None)).kind == k]
        if not sel:
            continue
        kv = kind_verdict(sel, holdout_from)
        lines.append(f"| {k} | {kv['n']} | {pct(mean([t.net for t in sel]))} | {pct(kv['before'])} | "
                     f"{pct(kv['holdout'])} | {interval(kv['low'], kv['high'])} | "
                     f"{sum(t.net > 0 for t in sel) / len(sel) * 100:.0f} % |")
        if kv["confirmed"]:
            confirmed.append(k)
    lines.append("")

    lines += ["## 3. Fresh gaps by source (primary rule; for reading)", "",
              "| Source | Trades | Mean net, all | Before | Holdout |", "|---|---|---|---|---|"]
    by_source: dict[str, list[LabTrade]] = defaultdict(list)
    for t in prim:
        n = result.news.get((t.symbol, t.signal))
        for s in (n.sources if n else ()):
            by_source[s].append(t)
    for s, sel in sorted(by_source.items(), key=lambda kv: -len(kv[1]))[:8]:
        lines.append(f"| {s} | {len(sel)} | {pct(mean([t.net for t in sel]))} | "
                     f"{pct(mean([t.net for t in sel if t.entry < holdout_from]))} | "
                     f"{pct(mean([t.net for t in sel if t.entry >= holdout_from]))} |")
    lines.append("")

    promising = []
    lines += ["## 4. Fresh gaps by condition (primary rule; for reading, not tests)", "",
              f"| Condition | Value | Trades | Mean net, all | Before {holdout_from} | Holdout | Holdout 95 % interval |",
              "|" + "---|" * 7]
    fresh = [t for t in prim if result.group(t) == "fresh"]
    for name, cells in CONDITIONS.items():
        for value, test in cells:
            sel = [t for t in fresh if test(result.news[(t.symbol, t.signal)], study.features[(t.symbol, t.signal)],
                                            t)]
            if not sel:
                continue
            ins = [t.net for t in sel if t.entry < holdout_from]
            out = [(t.entry, t.net) for t in sel if t.entry >= holdout_from]
            lo, hi = bootstrap(out)
            mi, mo = mean(ins), mean([x for _, x in out])
            lines.append(f"| {name} | {value} | {len(sel)} | {pct(mean([t.net for t in sel]))} | {pct(mi)} | "
                         f"{pct(mo)} | {interval(lo, hi)} |")
            if mi > 0 and mo > 0:
                promising.append(f"{name}: {value} ({len(sel)} trades; before {pct(mi)}, holdout {pct(mo)}, "
                                 f"interval {interval(lo, hi)})")
    lines += ["", "## 5. Each kind against the other fresh gaps (primary rule)", "",
              "Kind minus the other fresh gaps, the same days resampled. `contract` and `deal` were seen to lose on "
              "2024-2026 after the tests were read; on an earlier period's database they are the out-of-sample avoid "
              "test of D62 (below zero with the interval below zero).", "",
              "| Kind | Period | Trades | Mean net | Minus other fresh gaps | 95 % interval |", "|" + "---|" * 6]
    for k in KIND_NAMES:
        for label, keep in per:
            items = []
            for t in fresh:
                if not keep(t):
                    continue
                n = result.news[(t.symbol, t.signal)]
                items.append((t.entry, "kind" if n.kind == k else "rest", t.net))
            sel = [x for _, g, x in items if g == "kind"]
            if not sel:
                continue
            d = contrast(items, {"kind"}, {"rest"})
            lines.append(f"| {k} | {label} | {len(sel)} | {pct(mean(sel))} | {pct(d[0])} | {interval(d[1], d[2])} |")
    lines += ["", "## 6. What holds up", "",
              "The news filter (fresh minus none above zero in both periods, holdout interval above zero): "
              + ("confirmed" if v["confirmed"] else "not confirmed") + ".",
              "Kinds of news with an edge after costs (above zero in both periods, holdout interval above zero): "
              + (", ".join(confirmed) if confirmed else "none") + ".",
              "Conditions of fresh gaps above zero in both periods (worth watching, not a rule): "
              + ("; ".join(promising) if promising else "none") + ".", "",
              "Read with care: Alpaca's news is not every source the analyst reads (D53), so `none` can hide news "
              "it did not carry; the kinds come from headline words, not from reading; the costs are assumptions.",
              ""]
    return "\n".join(lines)
