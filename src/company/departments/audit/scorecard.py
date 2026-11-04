"""The scorecard (docs/versions/v0.md §6.4): per cohort (D35), the tracked groups per horizon, the main comparison on
paired days with a day-cluster bootstrap, analyst calibration, screen statistics and cost.

Uncertainty resamples run days, not single outcomes, because picks from the same day share market moves (D37). The
main comparison uses only days on which the CEO, the random baseline and the candidates all have measured outcomes.
Consecutive days' 5- and 10-session windows overlap, so day clusters are still correlated; the report says so.
"""
from __future__ import annotations

import datetime as dt
import random
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Iterable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from company.services.database.repositories import cohort_labels
from company.services.database.tables import (AssessmentRow, CandidateRow, DecisionRow, OpenOutcomeRow, OutcomeRow,
                                              PredictionRow, RunRow, ScreenRow)

GROUPS = ("ceo", "candidates", "baseline")
SUBJECT_GROUP = {"prediction": "ceo", "candidate": "candidates", "baseline": "baseline"}
PRICING_CASES = ("under_reaction", "over_reaction", "fully_priced", "no_catalyst")
VERDICT_WEEKS, VERDICT_PICKS = 4, 60


@dataclass
class Item:
    group: str
    day: dt.date
    cohort: str
    horizon: int
    status: str
    ret: float | None
    spy: float | None
    excess: float | None
    flags: list[str]
    confidence: int | None = None
    conviction: int | None = None                       # CEO picks
    pricing_case: str | None = None                     # the analyst's case (candidates, and CEO picks via theirs)
    direction: str | None = None
    news_verdict: str | None = None
    screen: str | None = None


@dataclass
class Stats:
    n: int = 0
    measured: int = 0
    mean_ret: float | None = None
    median_ret: float | None = None
    mean_excess: float | None = None
    median_excess: float | None = None
    share_up: float | None = None
    share_beat_spy: float | None = None
    missing_data: int = 0
    ticker_missing: int = 0
    flagged: int = 0
    ci: tuple[float, float] | None = None                 # day-cluster bootstrap interval of the mean excess


@dataclass
class CohortCard:
    key: str
    label: str
    first_day: dt.date | None
    last_day: dt.date | None
    runs: int
    picks: int
    groups: dict[tuple[str, int], Stats] = field(default_factory=dict)
    spy: dict[int, Stats] = field(default_factory=dict)
    paired: dict[int, dict[str, Any]] = field(default_factory=dict)
    by_confidence: list[dict[str, Any]] = field(default_factory=list)
    by_conviction: list[dict[str, Any]] = field(default_factory=list)
    by_pricing_case: list[dict[str, Any]] = field(default_factory=list)          # assessments
    picks_by_pricing_case: list[dict[str, Any]] = field(default_factory=list)    # CEO picks
    by_verdict: list[dict[str, Any]] = field(default_factory=list)
    screens: list[dict[str, Any]] = field(default_factory=list)
    cost: dict[str, Any] = field(default_factory=dict)
    verdict_ready: bool = False
    # D47: open-based measures next to the close-to-close ones (horizon 0 = the day-1 move)
    open_groups: dict[tuple[str, int], Stats] = field(default_factory=dict)
    open_spy: dict[int, Stats] = field(default_factory=dict)


def load(s: Session, table: Any = OutcomeRow) -> list[Item]:
    """Outcomes as scorecard items; `table` = OpenOutcomeRow for the open-based measures (D47)."""
    runs = {r.id: r for r in s.scalars(select(RunRow).where(RunRow.kind.in_(("daily", "dryrun"))))}
    assess = {a.id: a for a in s.scalars(select(AssessmentRow))}
    cands = {c.id: c for c in s.scalars(select(CandidateRow))}
    screens = {sc.id: sc for sc in s.scalars(select(ScreenRow))}
    picks = {p.id: p for p in s.scalars(select(PredictionRow))}
    items = []
    for o in s.scalars(select(table)):
        run = runs.get(o.run_id)
        if run is None:
            continue
        item = Item(SUBJECT_GROUP[o.subject_type], run.trading_date, run.cohort_key, o.horizon, o.status, o.ret,
                    o.spy_return, o.excess, list(o.flags))
        if o.subject_type == "candidate" and o.subject_id in assess:
            a = assess[o.subject_id]
            item.confidence, item.direction, item.news_verdict = a.confidence, a.direction, a.news_verdict
            item.pricing_case = a.pricing_case or None
            c = cands.get(a.candidate_id)
            sc = screens.get(c.screen_id) if c else None
            item.screen = (sc.preset or ", ".join(sc.filters) or "custom") if sc else None
        if o.subject_type == "prediction" and o.subject_id in picks:
            item.conviction = picks[o.subject_id].conviction
            source = assess.get(picks[o.subject_id].assessment_id)
            item.pricing_case = (source.pricing_case or None) if source else None
        items.append(item)
    return items


def describe(items: list[Item]) -> Stats:
    m = [i for i in items if i.status == "measured"]
    st = Stats(n=len(items), measured=len(m), missing_data=sum(i.status == "missing_data" for i in items),
               ticker_missing=sum(i.status == "ticker_missing" for i in items), flagged=sum(bool(i.flags) for i in m))
    if m:
        rets, exs = [i.ret for i in m], [i.excess for i in m]
        st.mean_ret, st.median_ret = statistics.fmean(rets), statistics.median(rets)
        st.mean_excess, st.median_excess = statistics.fmean(exs), statistics.median(exs)
        st.share_up = sum(r > 0 for r in rets) / len(rets)
        st.share_beat_spy = sum(e > 0 for e in exs) / len(exs)
    return st


def cluster_ci(by_day: dict[dt.date, list[float]], resamples: int, level: float,
               rng: random.Random) -> tuple[float, float] | None:
    """Percentile interval of the pooled mean, resampling whole days with replacement."""
    days = [d for d, v in sorted(by_day.items()) if v]
    if len(days) < 2:
        return None
    means = []
    for _ in range(resamples):
        pick = [by_day[days[rng.randrange(len(days))]] for _ in days]
        pooled = [x for day in pick for x in day]
        means.append(statistics.fmean(pooled))
    means.sort()
    lo = means[int((1 - level) / 2 * resamples)]
    hi = means[min(resamples - 1, int((1 + level) / 2 * resamples))]
    return lo, hi


def mean_ci(values: list[float], resamples: int, level: float, rng: random.Random) -> tuple[float, float] | None:
    return cluster_ci({dt.date(2000, 1, 1) + dt.timedelta(days=i): [v] for i, v in enumerate(values)}, resamples,
                      level, rng)


def _by_day(items: Iterable[Item]) -> dict[dt.date, list[float]]:
    out: dict[dt.date, list[float]] = defaultdict(list)
    for i in items:
        if i.status == "measured":
            out[i.day].append(i.excess)
    return out


def paired(items: list[Item], horizon: int, resamples: int, level: float, rng: random.Random) -> dict[str, Any]:
    """CEO minus baseline and CEO minus candidates on days where all three groups are measured."""
    per = {g: _by_day(i for i in items if i.group == g and i.horizon == horizon) for g in GROUPS}
    days = sorted(set.intersection(*(set(d for d, v in per[g].items() if v) for g in GROUPS)))
    out: dict[str, Any] = {"days": len(days)}
    for other in ("baseline", "candidates"):
        diffs = [statistics.fmean(per["ceo"][d]) - statistics.fmean(per[other][d]) for d in days]
        out[other] = {"mean_diff": statistics.fmean(diffs) if diffs else None,
                      "ci": mean_ci(diffs, resamples, level, rng)}
    return out


def build(s: Session, horizons: list[int], primary: int, resamples: int, level: float, seed: int) -> list[CohortCard]:
    items = load(s)
    open_items = load(s, OpenOutcomeRow)
    labels = cohort_labels(s)
    rng = random.Random(seed)
    runs = list(s.scalars(select(RunRow).where(RunRow.kind.in_(("daily", "dryrun"))).order_by(RunRow.started_at)))
    cards = []
    for key, label in labels.items():
        cohort_runs = [r for r in runs if r.cohort_key == key]
        picks = s.scalar(select(func.count()).select_from(PredictionRow).join(DecisionRow,
                                                                              DecisionRow.id == PredictionRow.decision_id)
                         .where(PredictionRow.run_id.in_([r.id for r in cohort_runs]))) or 0
        days = [r.trading_date for r in cohort_runs if r.trading_date]
        card = CohortCard(key, label, min(days) if days else None, max(days) if days else None, len(cohort_runs),
                          picks)
        mine = [i for i in items if i.cohort == key]
        for h in horizons:
            for g in GROUPS:
                gi = [i for i in mine if i.group == g and i.horizon == h]
                st = describe(gi)
                st.ci = cluster_ci(_by_day(gi), resamples, level, rng)
                card.groups[(g, h)] = st
            spy_days: dict[dt.date, float] = {}
            for i in mine:
                if i.horizon == h and i.status == "measured" and i.spy is not None:
                    spy_days.setdefault(i.day, i.spy)
            vals = list(spy_days.values())
            card.spy[h] = Stats(n=len(vals), measured=len(vals),
                                mean_ret=statistics.fmean(vals) if vals else None,
                                median_ret=statistics.median(vals) if vals else None,
                                share_up=sum(v > 0 for v in vals) / len(vals) if vals else None)
            card.paired[h] = paired(mine, h, resamples, level, rng)
        prim = [i for i in mine if i.group == "candidates" and i.horizon == primary and i.status == "measured"]
        for conf in range(1, 6):
            for direction in ("up", "down", "unclear"):
                rows = [i for i in prim if i.confidence == conf and i.direction == direction]
                if rows:
                    hits = [((i.ret > 0) if direction == "up" else (i.ret < 0)) for i in rows] \
                        if direction != "unclear" else []
                    card.by_confidence.append({"confidence": conf, "direction": direction, "n": len(rows),
                                               "mean_ret": statistics.fmean(i.ret for i in rows),
                                               "hit_rate": sum(hits) / len(hits) if hits else None})
        ceo = [i for i in mine if i.group == "ceo" and i.horizon == primary and i.status == "measured"]
        for conv in range(1, 6):                         # do low-conviction picks add anything? (desk, 2026-10-10)
            rows = [i for i in ceo if i.conviction == conv]
            if rows:
                card.by_conviction.append({"conviction": conv, "n": len(rows),
                                           "mean_ret": statistics.fmean(i.ret for i in rows),
                                           "mean_excess": statistics.fmean(i.excess for i in rows),
                                           "share_beat_spy": sum(i.excess > 0 for i in rows) / len(rows)})
        for case in PRICING_CASES:                       # which pricing case works? (desk, 2026-10-11)
            for direction in ("up", "down", "unclear"):
                rows = [i for i in prim if i.pricing_case == case and i.direction == direction]
                if rows:
                    hits = [((i.ret > 0) if direction == "up" else (i.ret < 0)) for i in rows] \
                        if direction != "unclear" else []
                    card.by_pricing_case.append({"pricing_case": case, "direction": direction, "n": len(rows),
                                                 "mean_ret": statistics.fmean(i.ret for i in rows),
                                                 "hit_rate": sum(hits) / len(hits) if hits else None})
            rows = [i for i in ceo if i.pricing_case == case]
            if rows:
                card.picks_by_pricing_case.append({"pricing_case": case, "n": len(rows),
                                                   "mean_ret": statistics.fmean(i.ret for i in rows),
                                                   "mean_excess": statistics.fmean(i.excess for i in rows),
                                                   "share_beat_spy": sum(i.excess > 0 for i in rows) / len(rows)})
        for verdict in ("genuine", "promotional", "mixed", "no_recent_news"):
            rows = [i for i in prim if i.news_verdict == verdict]
            if rows:
                card.by_verdict.append({"verdict": verdict, "n": len(rows),
                                        "mean_ret": statistics.fmean(i.ret for i in rows),
                                        "mean_excess": statistics.fmean(i.excess for i in rows)})
        for screen in sorted({i.screen for i in prim if i.screen}):
            rows = [i for i in prim if i.screen == screen]
            card.screens.append({"screen": screen, "n": len(rows),
                                 "mean_excess": statistics.fmean(i.excess for i in rows),
                                 "share_beat_spy": sum(i.excess > 0 for i in rows) / len(rows)})
        total = sum(r.cost_usd for r in cohort_runs)
        card.cost = {"runs": len(cohort_runs), "total_usd": total,
                     "per_run_usd": total / len(cohort_runs) if cohort_runs else None,
                     "per_prediction_usd": total / picks if picks else None}
        weeks = ((card.last_day - card.first_day).days / 7) if days else 0.0
        card.verdict_ready = weeks >= VERDICT_WEEKS and picks >= VERDICT_PICKS
        opens = [i for i in open_items if i.cohort == key]       # D47, computed last: earlier draws stay the same
        for h in [0, *horizons]:
            for g in GROUPS:
                gi = [i for i in opens if i.group == g and i.horizon == h]
                st = describe(gi)
                st.ci = cluster_ci(_by_day(gi), resamples, level, rng)
                card.open_groups[(g, h)] = st
            card.open_spy[h] = _spy_stats([i for i in opens if i.horizon == h])
        cards.append(card)
    return cards


def _spy_stats(items: list[Item]) -> Stats:
    """SPY's return over the same sessions, once per run day."""
    days: dict[dt.date, float] = {}
    for i in items:
        if i.status == "measured" and i.spy is not None:
            days.setdefault(i.day, i.spy)
    vals = list(days.values())
    return Stats(n=len(vals), measured=len(vals), mean_ret=statistics.fmean(vals) if vals else None,
                 median_ret=statistics.median(vals) if vals else None,
                 share_up=sum(v > 0 for v in vals) / len(vals) if vals else None)


def current_cohort(s: Session) -> str | None:
    latest = s.scalars(select(RunRow).where(RunRow.kind.in_(("daily", "dryrun")))
                       .order_by(RunRow.started_at.desc())).first()
    return latest.cohort_key if latest else None
