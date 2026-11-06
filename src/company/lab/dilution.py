"""The dilution study (after D59): would the Risk department's veto (D55, shadow mode) have helped the firm's trade?

- **The trades:** the open setups of study.py, gaps of 5 % / 10 % or more bought at their own open (the firm's trade,
  D58) and `baseline_open`, with the pre-open universe, exits and costs of the other studies.
- **The flags:** the Risk department's own rule functions (departments/risk/rules.py) with config/risk.yaml as it is,
  applied at the signal session's open to the symbol's SEC filings accepted before 09:30 New York (the Lab's filings,
  filings.py) and to its reverse splits with an ex-date on or before that day (Alpaca's, in data/lab.db). Each trade
  falls in one group: `veto` (a veto rule matched), `warn` (warnings only), `clean`, or `unknown` (the symbol is not in
  EDGAR's current ticker list or was not fetched: its filings are unknown, so it is kept out of the comparison).
- **Not tested:** thin liquidity (the universe's floors, 200,000 shares and $5, leave almost no name under $1 million
  a day), reverse splits announced for a later ex-date (the data has no announcement dates), and the warning forms
  S-3ASR / F-3ASR (filings.py does not keep them). Windows reaching before the data are incomplete there: the filings
  start a month before the first session, the reverse splits on 2024-01-02.
- **Fixed before the data was read:** the setups, the groups and the test. The veto is confirmed when the veto group's
  mean is below the clean group's both before and from the holdout day, and the holdout interval of that difference is
  below zero. Intervals resample whole entry days (the trades of one day move together).
"""
from __future__ import annotations

import bisect
import datetime as dt
import random
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Iterable

from company.core.clock import NY
from company.core.contracts import RiskFlag
from company.departments.audit.exits import Rule
from company.departments.audit.trades import CostSettings
from company.departments.risk.rules import RiskSettings, filing_flags, split_flags
from company.services.news.edgar import Filing
from company.services.prices.alpaca import Split

from .data import BENCHMARK, symbols_with_bars
from .exit_grid import bootstrap, interval, mean
from .filings import NOT_LISTED, prepare
from .study import BOOTSTRAP, OPEN_SETUPS, LabTrade, StudyResult, pct, run_study, summary

SETUPS = OPEN_SETUPS
GROUPS = ("veto", "warn", "clean", "unknown")
OPEN = dt.time(9, 30)
AHEAD = 5                                  # calendar days: a filing accepted the evening before carries the next date


@dataclass
class SymbolFilings:
    known: bool                            # in EDGAR's current ticker list, its filings fetched
    filings: list[Filing] = field(default_factory=list)      # sorted by filing date
    filed: list[dt.date] = field(default_factory=list)       # their filing dates, for bisect


@dataclass
class DilutionResult:
    study: StudyResult
    flags: dict = field(default_factory=dict)                 # (symbol, signal) -> list[RiskFlag] | None (unknown)
    coverage: Counter = field(default_factory=Counter)

    def group(self, t: LabTrade) -> str:
        return group_of(self.flags.get((t.symbol, t.signal)))


def group_of(flags: list[RiskFlag] | None) -> str:
    if flags is None:
        return "unknown"
    if any(f.severity == "veto" for f in flags):
        return "veto"
    return "warn" if flags else "clean"


def load_filings(conn: Any, since: dt.date, coverage: Counter) -> dict[str, SymbolFilings]:
    """Every fetched symbol's filings as services.news.edgar.Filing (what the Risk rules read)."""
    prepare(conn)
    rows: dict[str, list[Filing]] = defaultdict(list)
    for symbol, form, filed, accession, items, accepted, report in conn.execute(
            "SELECT symbol, form, filed, accession, items, accepted, report_date FROM filings"):
        rows[symbol].append(Filing(form=form, filed=dt.date.fromisoformat(filed), accession=accession,
                                   items=tuple(x for x in (items or "").split(",") if x), url="",
                                   accepted=dt.datetime.fromisoformat(accepted) if accepted else None,
                                   report_date=dt.date.fromisoformat(report) if report else None))
    out: dict[str, SymbolFilings] = {}
    for symbol, cik, note in conn.execute("SELECT symbol, cik, note FROM filings_fetched WHERE since = ?",
                                          (since.isoformat(),)):
        if cik is None:
            coverage["symbols_not_listed" if note == NOT_LISTED else "symbols_without_cik"] += 1
            out[symbol] = SymbolFilings(known=False)
            continue
        coverage["symbols_known"] += 1
        found = sorted(rows.get(symbol, []), key=lambda f: f.filed)
        out[symbol] = SymbolFilings(known=True, filings=found, filed=[f.filed for f in found])
    return out


def load_reverse_splits(conn: Any) -> dict[str, list[Split]]:
    out: dict[str, list[Split]] = defaultdict(list)
    for symbol, ex, kind, old, new in conn.execute(
            "SELECT symbol, ex_date, kind, old_rate, new_rate FROM splits WHERE kind = 'reverse_split'"):
        out[symbol].append(Split(ticker=symbol, kind=kind, ex_date=dt.date.fromisoformat(ex), new_rate=new,
                                 old_rate=old))
    return out


def known_at_open(f: Filing, day: dt.date) -> bool:
    if f.accepted is not None:
        return f.accepted < dt.datetime.combine(day, OPEN, tzinfo=NY)
    return f.filed < day


def flags_at(symbol: str, day: dt.date, filings: SymbolFilings | None, splits: Iterable[Split],
             s: RiskSettings) -> list[RiskFlag] | None:
    """The Risk rules' flags at the open of `day`, from what was known then; None when the filings are unknown."""
    if filings is None or not filings.known:
        return None
    lo = bisect.bisect_left(filings.filed, day - dt.timedelta(days=s.lookback_days))
    hi = bisect.bisect_right(filings.filed, day + dt.timedelta(days=AHEAD))
    seen = [f for f in filings.filings[lo:hi] if known_at_open(f, day)]
    past = [sp for sp in splits if sp.ex_date <= day]
    return filing_flags(seen, day, s) + split_flags(past, symbol, day, s)


def run_dilution_study(conn: Any, rules: list[Rule], costs: CostSettings, min_price: float, settings: RiskSettings,
                       since: dt.date) -> DilutionResult:
    coverage: Counter = Counter()
    filings = load_filings(conn, since, coverage)
    if not filings:
        raise ValueError("data/lab.db has no SEC filings yet: run `company lab filings --go` first")
    for symbol in symbols_with_bars(conn):
        if symbol != BENCHMARK and symbol not in filings:
            coverage["symbols_not_fetched"] += 1
    splits = load_reverse_splits(conn)
    study = run_study(conn, rules, costs, min_price=min_price, setups=SETUPS)
    out = DilutionResult(study=study, coverage=coverage)
    for t in study.trades:
        key = (t.symbol, t.signal)
        if key not in out.flags:
            out.flags[key] = flags_at(t.symbol, t.signal, filings.get(t.symbol), splits.get(t.symbol, []), settings)
            coverage[f"events:{group_of(out.flags[key])}"] += 1
    return out


def contrast(items: list[tuple[dt.date, str, float]], a: set[str], b: set[str],
             seed: int = 7) -> tuple[float, float, float]:
    """The mean net of the trades in groups `a` minus the mean in groups `b` -> (value, 95 % low, 95 % high), the
    interval from resampling whole entry days (both means from the same resampled days)."""
    by_day: dict[dt.date, dict[str, list[float]]] = defaultdict(lambda: defaultdict(lambda: [0.0, 0]))
    for day, group, net in items:
        cell = by_day[day][group]
        cell[0] += net
        cell[1] += 1
    days = [{g: tuple(v) for g, v in groups.items()} for groups in by_day.values()]

    def value(sample: Iterable[dict]) -> float:
        sa = na = sb = nb = 0.0
        for groups in sample:
            for g, (s, n) in groups.items():
                if g in a:
                    sa, na = sa + s, na + n
                if g in b:
                    sb, nb = sb + s, nb + n
        return sa / na - sb / nb if na and nb else float("nan")

    point = value(days)
    if len(days) < 2 or point != point:
        return point, float("nan"), float("nan")
    rng = random.Random(seed)
    values = sorted(v for v in (value(rng.choice(days) for _ in range(len(days))) for _ in range(BOOTSTRAP))
                    if v == v)
    if not values:
        return point, float("nan"), float("nan")
    return point, values[int(0.025 * len(values))], values[int(0.975 * len(values)) - 1]


# ----------------------------------------------------------------------------- the report
FLAG_CELLS = (("offering", "veto"), ("offering", "warn"), ("unregistered_sale", "veto"),
              ("delisting_notice", "warn"), ("reverse_split", "veto"), ("reverse_split", "warn"))
KEPT, ALL = {"warn", "clean"}, {"veto", "warn", "clean"}


def verdict(result: DilutionResult, setup: str, primary: str, holdout_from: dt.date) -> dict[str, Any]:
    """The veto test of one setup (fixed before the data was read)."""
    trades = [t for t in result.study.trades if t.setup == setup and t.rule == primary]
    out: dict[str, Any] = {}
    for period, keep in (("before", lambda t: t.entry < holdout_from), ("holdout", lambda t: t.entry >= holdout_from)):
        items = [(t.entry, result.group(t), t.net) for t in trades if keep(t)]
        known = [x for x in items if x[1] != "unknown"]
        out[period] = {"known": len(known), "vetoed": sum(x[1] == "veto" for x in known),
                       "diff": contrast(items, {"veto"}, {"clean"}), "effect": contrast(items, KEPT, ALL)}
    b, h = out["before"]["diff"], out["holdout"]["diff"]
    out["confirmed"] = b[0] < 0 and h[0] < 0 and h[2] < 0
    return out


def dilution_report(result: DilutionResult, settings: RiskSettings, primary: str, holdout_from: dt.date,
                    since: dt.date) -> str:
    study, cov = result.study, result.coverage
    before = lambda t: t.entry < holdout_from                      # noqa: E731
    after = lambda t: t.entry >= holdout_from                      # noqa: E731
    by: dict[tuple[str, str], list[LabTrade]] = defaultdict(list)
    for t in study.trades:
        if t.rule == primary:
            by[(t.setup, result.group(t))].append(t)
    o, s = settings.offering, settings
    c = study.counts
    lines = [f"# Lab: the Risk veto on the firm's trade ({dt.date.today()})", "",
             f"Data: Alpaca daily bars (raw, SIP), {study.first} to {study.last}, {c['symbols']} symbols with bars "
             f"(D56); SEC EDGAR filings since {since}: {cov['symbols_known']} symbols known, "
             f"{cov['symbols_not_listed']} not in EDGAR's current ticker list (their trades are `unknown`)"
             + (f", {cov['symbols_not_fetched']} not fetched" if cov["symbols_not_fetched"] else "") + ".",
             f"Universe per day, from what was known before its open: previous close >= ${study.min_price:g}, "
             "20-session average volume >= 200,000, 20-session average dollar volume <= $100 million. Entry at the "
             "open of the signal session; exits and costs as in config/measurement.yaml (assumed costs); returns net "
             "of costs.",
             "The flags: the Risk department's rules (config/risk.yaml, D55, unchanged) at each signal session's open, "
             f"from the filings accepted before 09:30 New York: veto = a {', '.join(o.veto_forms)} filed within "
             f"{o.veto_days} days, or an 8-K item {s.unregistered_sale.item} within {s.unregistered_sale.veto_days} "
             f"days, or a reverse split within {s.reverse_split.veto_days} days; warn = any offering form within "
             f"{o.warn_days} days, an 8-K item {s.delisting_notice.item} within {s.delisting_notice.warn_days} days, "
             f"a reverse split within {s.reverse_split.warn_days} days. Not tested: thin liquidity (the universe "
             "excludes it), splits announced for a later date, S-3ASR / F-3ASR. Reverse splits are known from "
             "2024-01-02: the split windows are incomplete before 2024-04-01 (veto) and in 2024 (warn).",
             "Events per group: " + ", ".join(f"{g} {cov[f'events:{g}']}" for g in GROUPS)
             + ". The setups, the groups and the test were fixed before the data was read.", ""]

    lines += [f"## 1. The setups by Risk group (primary rule {primary})", "",
              "| Setup | Group | Period | Trades | Days | Mean net | 95 % interval | Median | Win rate | Avg cost | "
              "Stop / target / time / last close |", "|" + "---|" * 11]
    for setup in SETUPS:
        for g in GROUPS:
            for label, keep in (("all", lambda t: True), (f"before {holdout_from}", before),
                                (f"from {holdout_from} (holdout)", after)):
                m = summary([t for t in by[(setup, g)] if keep(t)])
                if not m["n"]:
                    continue
                e = m["exits"]
                lines.append(f"| {setup} | {g} | {label} | {m['n']} | {m['days']} | {pct(m['mean'])} | "
                             f"{interval(m['low'], m['high'])} | {pct(m['median'])} | {m['win'] * 100:.0f} % | "
                             f"{pct(m['cost'])} | {e['stop'] * 100:.0f} / {e['target'] * 100:.0f} / "
                             f"{e['time'] * 100:.0f} / {e['last_close'] * 100:.0f} % |")
    lines.append("")

    lines += ["## 2. By flag (primary rule; a trade with several flags counts in each)", "",
              f"| Setup | Flag | Trades | Mean net, all | Before {holdout_from} | Holdout | Holdout 95 % interval |",
              "|" + "---|" * 7]
    for setup in ("gap_up_open5", "baseline_open"):
        trades = [t for t in study.trades if t.setup == setup and t.rule == primary]
        for code, severity in FLAG_CELLS:
            sel = [t for t in trades if any(f.code == code and f.severity == severity
                                            for f in result.flags.get((t.symbol, t.signal)) or [])]
            if not sel:
                continue
            lo, hi = bootstrap([(t.entry, t.net) for t in sel if after(t)])
            lines.append(f"| {setup} | {code} ({severity}) | {len(sel)} | {pct(mean([t.net for t in sel]))} | "
                         f"{pct(mean([t.net for t in sel if before(t)]))} | "
                         f"{pct(mean([t.net for t in sel if after(t)]))} | {interval(lo, hi)} |")
    lines.append("")

    lines += ["## 3. What the veto would have done", "",
              "| Setup | Period | Known trades | Vetoed | Veto minus clean | 95 % interval | Average trade with the veto, "
              "change | 95 % interval |", "|" + "---|" * 8]
    confirmed = []
    for setup in SETUPS:
        v = verdict(result, setup, primary, holdout_from)
        for period, label in (("before", f"before {holdout_from}"), ("holdout", f"from {holdout_from} (holdout)")):
            p = v[period]
            d, e = p["diff"], p["effect"]
            share = p["vetoed"] / p["known"] if p["known"] else float("nan")
            lines.append(f"| {setup} | {label} | {p['known']} | {p['vetoed']} ({share * 100:.1f} %) | {pct(d[0])} | "
                         f"{interval(d[1], d[2])} | {pct(e[0])} | {interval(e[1], e[2])} |")
        if v["confirmed"]:
            confirmed.append(setup)
    lines += ["", "Confirmed (the veto group below the clean group before and on the holdout, the holdout interval "
              "of the difference below zero): " + (", ".join(confirmed) if confirmed else "none") + ".", "",
              "Read with care: the costs are assumptions; a stop fills at its price; the symbols EDGAR no longer lists "
              "are `unknown` here, and delisted names may have diluted more, so the veto's value may be understated; "
              "an offering filed after the open (the common one: shares sold into the spike) cannot be seen at entry "
              "and is not tested.", ""]
    return "\n".join(lines)
