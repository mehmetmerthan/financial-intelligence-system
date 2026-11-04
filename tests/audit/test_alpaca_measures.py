"""Alpaca in steps 1-2 (D47, D51), offline: opens with their source, closes filled for Finviz gaps, the cross-check, a
close lost only when Alpaca answered without it (never by time alone), settled sessions only, the session's range and
volume, the open-based measures and the split rules."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from company.departments.audit.bars import capture_alpaca
from company.departments.audit.measure import Backfill, bar_needs, measure, measure_open
from company.services.database.tables import OpenOutcomeRow, OutcomeRow, PriceBarRow
from tests.audit.test_measure import CAL, D, H, closes, db, ny, outcome, prediction  # noqa: F401 (db is a fixture)
from tests.support.alpaca import FakeAlpaca, alpaca_client

GRACE = Backfill()


def bars(rows):
    """{session: {ticker: (open, close)}} -> FakeAlpaca bars."""
    return {(t, D(d)): oc for d, by in rows.items() for t, oc in by.items()}


def open_outcome(s, subject_type, horizon, ticker="KOSS"):
    return s.scalars(select(OpenOutcomeRow).where(OpenOutcomeRow.subject_type == subject_type,
                                                  OpenOutcomeRow.horizon == horizon,
                                                  OpenOutcomeRow.ticker == ticker)).one()


def bar(s, ticker, session):
    return s.scalars(select(PriceBarRow).where(PriceBarRow.ticker == ticker, PriceBarRow.session == D(session))).one()


def test_opens_are_stored_and_finviz_closes_cross_checked(db):
    fake = FakeAlpaca(bars({"2026-10-05": {"KOSS": (3.80, 4.03), "SPY": (699.0, 700.0)}}))
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-10-05T08:30"))
        closes(s, {"2026-10-05": {"KOSS": 4.00, "SPY": 700.0}})
        out = capture_alpaca(s, CAL, ny("2026-10-06T08:00"), H, alpaca_client(fake, ny("2026-10-06T08:00")), 0.5)
        k, spy = bar(s, "KOSS", "2026-10-05"), bar(s, "SPY", "2026-10-05")
        assert (k.open, k.open_source, k.close, k.close_source) == (3.80, "alpaca.sip.daily_bar", 4.00, "")
        assert k.alpaca_close == 4.03 and k.close_diff_pct == pytest.approx(0.75) and k.close_check == "differs"
        assert spy.close_check == "ok" and spy.close_diff_pct == pytest.approx(0.0)
    assert out.status == "done" and out.opens_stored == 2 and out.closes_checked == 2 and out.closes_filled == []
    assert out.closes_differ == ["KOSS 2026-10-05 finviz 4 alpaca 4.03 (+0.75 %)"]
    # the baseline's second ticker has no bar; nor has Friday, the session before entry (the cost's dollar volume)
    assert out.missing == ["KOSS 2026-10-02", "SPY 2026-10-02", "ZZZ 2026-10-02", "ZZZ 2026-10-05"]


def test_a_close_finviz_missed_is_filled_and_measured(db):
    fake = FakeAlpaca(bars({"2026-10-05": {"KOSS": (3.8, 4.0), "SPY": (699.0, 700.0)},
                            "2026-10-06": {"KOSS": (4.1, 4.4), "SPY": (701.0, 707.0)}}))
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-10-05T08:30"))
        closes(s, {"2026-10-05": {"KOSS": 4.00, "SPY": 700.0}})       # Tuesday morning's Finviz run never happened
        now = ny("2026-10-07T12:00")                                   # Wednesday, after the open
        out = capture_alpaca(s, CAL, now, H, alpaca_client(fake, now), 0.5)
        assert "KOSS 2026-10-06" in out.closes_filled and "SPY 2026-10-06" in out.closes_filled
        assert bar(s, "KOSS", "2026-10-06").close_source == "alpaca.sip.daily_bar"
        measure(s, CAL, now, H, GRACE)
        o = outcome(s, "prediction", 1)
        assert o.status == "measured" and o.ret == pytest.approx(0.10) and o.excess == pytest.approx(0.09)


def test_without_alpaca_the_v0_rule_still_loses_the_close(db):
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-10-05T08:30"))
        closes(s, {"2026-10-05": {"KOSS": 4.00, "SPY": 700.0}})
        measure(s, CAL, ny("2026-10-07T12:00"), H)                     # no backfill: Tuesday's close is lost
        assert outcome(s, "prediction", 1).status == "missing_data"


def test_a_close_is_lost_only_when_alpaca_answered_without_it_never_by_time_alone(db):
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-10-05T08:30"))
        closes(s, {"2026-10-05": {"KOSS": 4.00, "SPY": 700.0}})
        # Alpaca not reachable (an outage, no keys yet): Tuesday's close stays pending, however long it takes (D51) ...
        measure(s, CAL, ny("2026-10-07T12:00"), H, GRACE)
        assert outcome(s, "prediction", 1).status == "pending"
        measure(s, CAL, ny("2026-10-30T12:00"), H, GRACE)
        assert outcome(s, "prediction", 1).status == "pending"
        # ... and is lost once Alpaca answers without the bar
        now = ny("2026-10-30T12:00")
        fake = FakeAlpaca(bars({"2026-10-06": {"SPY": (701.0, 707.0)}}))
        capture_alpaca(s, CAL, now, H, alpaca_client(fake, now), 0.5)
        measure(s, CAL, now, H, GRACE)
        assert outcome(s, "prediction", 1).status == "missing_data"


def test_an_alpaca_failure_keeps_every_value_pending(db):
    fake = FakeAlpaca(bars({"2026-10-06": {"KOSS": (4.1, 4.4), "SPY": (701.0, 707.0)}}), fail_symbols={"KOSS"})
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-10-05T08:30"))
        closes(s, {"2026-10-05": {"KOSS": 4.00, "SPY": 700.0}})
        now = ny("2026-10-30T12:00")
        out = capture_alpaca(s, CAL, now, H, alpaca_client(fake, now, retries=0), 0.5)
        assert out.status == "failed"
        measure(s, CAL, now, H, GRACE)
        statuses = {o.status for o in s.scalars(select(OutcomeRow).where(OutcomeRow.subject_type == "prediction"))}
        assert statuses == {"pending"}


def test_alpaca_is_asked_only_for_settled_sessions(db):
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-10-05T08:30"))
        afternoon = bar_needs(s, CAL, ny("2026-10-06T16:30"), H)        # Tuesday has closed but not settled
        evening = bar_needs(s, CAL, ny("2026-10-06T20:00"), H)
    assert max(afternoon["KOSS"]) == D("2026-10-05") and max(evening["KOSS"]) == D("2026-10-06")


def test_the_range_and_volume_come_from_alpaca(db):
    fake = FakeAlpaca(bars({"2026-10-05": {"KOSS": (3.8, 4.3, 3.7, 4.0, 250_000), "SPY": (699.0, 700.0)}}))
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-10-05T08:30"))
        closes(s, {"2026-10-05": {"KOSS": 4.00, "SPY": 700.0}})          # the Finviz close stays
        now = ny("2026-10-06T08:00")
        capture_alpaca(s, CAL, now, H, alpaca_client(fake, now), 0.5)
        k = bar(s, "KOSS", "2026-10-05")
        assert (k.open, k.high, k.low, k.close, k.volume, k.close_source) == (3.8, 4.3, 3.7, 4.0, 250_000, "")


def test_c1_subjects_need_no_bars_once_their_close_outcomes_are_final(db):
    from company.services.database.tables import RunRow
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-10-05T08:30"))
        s.get(RunRow, "r1").cohort_key = "55154a9d7325192f"
        now = ny("2026-10-30T12:00")
        assert "KOSS" in bar_needs(s, CAL, now, H)
        measure(s, CAL, now, H)                                       # the v0 rule: every outcome final
        assert "KOSS" not in bar_needs(s, CAL, now, H)


def test_alpaca_answering_without_the_bar_makes_it_lost_at_once(db):
    fake = FakeAlpaca(bars({"2026-10-05": {"KOSS": (3.8, 4.0), "SPY": (699.0, 700.0)},
                            "2026-10-06": {"SPY": (701.0, 707.0)}}))   # no KOSS bar for Tuesday (halted)
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-10-05T08:30"))
        closes(s, {"2026-10-05": {"KOSS": 4.00, "SPY": 700.0}})
        now = ny("2026-10-07T12:00")
        capture_alpaca(s, CAL, now, H, alpaca_client(fake, now), 0.5)
        measure(s, CAL, now, H, GRACE)
        assert outcome(s, "prediction", 1).status == "missing_data"


def test_open_based_measures_decompose_into_day_one_and_close_to_close(db):
    fake = FakeAlpaca(bars({"2026-10-05": {"KOSS": (3.80, 4.00), "SPY": (698.0, 700.0)},
                            "2026-10-06": {"KOSS": (4.10, 4.40), "SPY": (701.0, 707.0)}}))
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-10-05T08:30"))
        closes(s, {"2026-10-05": {"KOSS": 4.00, "SPY": 700.0}, "2026-10-06": {"KOSS": 4.40, "SPY": 707.0}})
        now = ny("2026-10-07T08:00")
        capture_alpaca(s, CAL, now, H, alpaca_client(fake, now), 0.5)
        measure(s, CAL, now, H, GRACE)
        counts = measure_open(s, CAL, now, H, GRACE)
        day1, h1 = open_outcome(s, "prediction", 0), open_outcome(s, "prediction", 1)
        cc1 = outcome(s, "prediction", 1)
        assert (day1.entry_session, day1.exit_session, day1.status) == (D("2026-10-05"), D("2026-10-05"), "measured")
        assert day1.ret == pytest.approx(4.00 / 3.80 - 1) and day1.spy_return == pytest.approx(700 / 698 - 1)
        assert h1.exit_session == cc1.exit_session and h1.ret == pytest.approx(4.40 / 3.80 - 1)
        assert 1 + h1.ret == pytest.approx((1 + day1.ret) * (1 + cc1.ret))
        assert h1.excess == pytest.approx(h1.ret - (707.0 / 698.0 - 1))
        assert open_outcome(s, "prediction", 3).status == "pending"
        assert counts["measured"] >= 6                                  # day 1 and horizon 1 for all three groups


def test_cohort_c1_gets_no_open_based_outcomes(db):
    """Owner decision 2026-10-26 (D49): open-based measures start with the next cohort; c1 keeps close-to-close."""
    from company.services.database.tables import RunRow
    fake = FakeAlpaca(bars({"2026-10-05": {"KOSS": (3.80, 4.00), "SPY": (698.0, 700.0)},
                            "2026-10-06": {"KOSS": (4.10, 4.40), "SPY": (701.0, 707.0)}}))
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-10-05T08:30"))
        s.get(RunRow, "r1").cohort_key = "55154a9d7325192f"
        closes(s, {"2026-10-05": {"KOSS": 4.00, "SPY": 700.0}, "2026-10-06": {"KOSS": 4.40, "SPY": 707.0}})
        now = ny("2026-10-07T08:00")
        capture_alpaca(s, CAL, now, H, alpaca_client(fake, now), 0.5)
        measure(s, CAL, now, H, GRACE)
        counts = measure_open(s, CAL, now, H, GRACE)
        assert s.scalars(select(OpenOutcomeRow)).first() is None and sum(counts.values()) == 0
        assert outcome(s, "prediction", 1).status == "measured"


def test_a_split_inside_the_window_is_flagged_and_the_open_measure_adjusted(db):
    rows = {"2026-10-05": {"KOSS": (3.8, 4.0), "SPY": (698.0, 700.0)},
            "2026-10-06": {"KOSS": (4.0, 4.1), "SPY": (700.0, 701.0)},
            "2026-10-07": {"KOSS": (41.0, 42.0), "SPY": (701.0, 702.0)},    # 1-for-10 reverse split, ex 10-07
            "2026-10-08": {"KOSS": (42.0, 43.0), "SPY": (702.0, 703.0)}}
    fake = FakeAlpaca(bars(rows), splits=[("KOSS", "reverse_split", D("2026-10-07"), 1.0, 10.0)])
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-10-05T08:30"))
        closes(s, {d: {t: oc[1] for t, oc in by.items()} for d, by in rows.items()})
        now = ny("2026-10-09T08:00")
        out = capture_alpaca(s, CAL, now, H, alpaca_client(fake, now), 0.5)
        assert out.splits == ["KOSS ex 2026-10-07 1:10"]
        measure(s, CAL, now, H, GRACE)
        measure_open(s, CAL, now, H, GRACE)
        cc3 = outcome(s, "prediction", 3)
        assert "split_in_window" in cc3.flags and cc3.ret == pytest.approx(43.0 / 4.0 - 1)   # not adjusted
        o3 = open_outcome(s, "prediction", 3)
        assert "split_adjusted" in o3.flags and o3.ret == pytest.approx(43.0 * 0.1 / 3.8 - 1)
        assert "split_in_window" not in outcome(s, "prediction", 1).flags       # exit before the ex-date


def test_existing_final_outcomes_are_never_reopened_by_alpaca(db):
    fake = FakeAlpaca(bars({"2026-10-06": {"KOSS": (4.1, 4.4), "SPY": (701.0, 707.0)}}))
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-10-05T08:30"))
        measure(s, CAL, ny("2026-10-06T09:31"), H)                     # v0 rule: Monday's close lost, final
        before = {(o.horizon, o.status) for o in s.scalars(select(OutcomeRow).where(
            OutcomeRow.subject_type == "prediction"))}
        now = ny("2026-10-07T08:00")
        capture_alpaca(s, CAL, now, H, alpaca_client(fake, now), 0.5)
        measure(s, CAL, now, H, GRACE)
        after = {(o.horizon, o.status) for o in s.scalars(select(OutcomeRow).where(
            OutcomeRow.subject_type == "prediction"))}
        assert before == after == {(1, "missing_data"), (3, "missing_data"), (5, "missing_data"), (10, "missing_data")}
