"""Cost formula, reservations, budget windows and the guard (decision D36)."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

from company.core.clock import NY, UTC
from company.llm.budget import BudgetExceeded, BudgetGuard, day_window, full_day_worst_case, month_window
from company.llm.pricing import Price, PricingError, PriceTable, cost_usd, estimate_tokens, worst_case_usd
from company.llm.providers.base import Usage
from company.llm.settings import LLMSettings
from company.services.database.tables import LlmCallRow
from company.services.finviz.catalog import find_root

from .conftest import T0

FABLE = Price(10.0, 50.0, 12.5, 0.25)


def test_cost_counts_each_token_kind_once():
    u = Usage(input_tokens=1000, output_tokens=4000, cache_write_tokens=2000, cache_read_tokens=3000,
              thinking_tokens=3500)                        # thinking is inside output_tokens: not added again
    assert cost_usd(FABLE, u) == pytest.approx((1000 * 10 + 2000 * 12.5 + 3000 * 0.25 + 4000 * 50) / 1e6)


def test_reservation_prices_input_at_the_dearer_rate_plus_full_max_tokens():
    assert worst_case_usd(FABLE, 1000, 16000) == pytest.approx((1000 * 12.5 + 16000 * 50) / 1e6)


def test_tiered_models_raise_above_their_tier_and_unknown_models_are_refused():
    haiku = Price(0.10, 0.50, 0.125, 0.01, max_input_tokens=100_000)
    assert cost_usd(haiku, Usage(input_tokens=100_000)) == pytest.approx(0.01)
    with pytest.raises(PricingError, match="exceed the priced tier"):
        cost_usd(haiku, Usage(input_tokens=90_000, cache_read_tokens=20_000))
    with pytest.raises(PricingError, match="no price"):
        PriceTable({}).get("claude-unknown")
    assert PriceTable({}).get("fake") == Price(0, 0, 0, 0)


def test_config_holds_the_verified_prices_incl_cache_rates():
    s = LLMSettings.load(find_root() / "config" / "llm.yaml")
    t = s.price_table()
    assert t.get("claude-fable-5-1") == Price(10, 50, 12.5, 0.25)
    assert t.get("claude-opus-5-5") == Price(4, 20, 5.0, 0.20)
    assert t.get("claude-sonnet-5-5") == Price(2, 10, 2.5, 0.10)
    assert t.get("claude-haiku-5-5") == Price(0.10, 0.50, 0.125, 0.01, 100_000)
    assert s.profiles["fast"].model == "claude-haiku-5-5"
    assert s.spec("ceo", "deep", max_tokens=24000).max_tokens == 24000
    assert s.spec("ceo", "deep", max_tokens=24000, calibration=True).max_tokens == 32000
    assert s.budget.daily_fuse_usd > 0 and not hasattr(s.budget, "billing_cycle_day")   # D36: a New York day
    assert s.budget.monthly_cap_usd == 100.0                       # the owner's budget (2026-11-04, D51)


def test_settings_reject_broken_references(tmp_path):
    raw = (find_root() / "config" / "llm.yaml").read_text(encoding="utf-8")
    p = Path(tmp_path / "llm.yaml")
    p.write_text(raw.replace("provider: anthropic, model: claude-opus-5-5", "provider: other, model: claude-opus-5-5"),
                 encoding="utf-8")
    with pytest.raises(ValueError, match="unknown provider"):
        LLMSettings.load(p)


def test_daily_window_is_the_new_york_day():
    s, e = day_window(dt.datetime(2026, 10, 6, 2, 0, tzinfo=UTC))        # 22:00 New York, Oct 5
    assert s == dt.datetime(2026, 10, 5, 0, 0, tzinfo=NY) and e == dt.datetime(2026, 10, 6, 0, 0, tzinfo=NY)


def test_monthly_window_is_the_new_york_calendar_month():
    s, e = month_window(dt.datetime(2026, 12, 1, 3, 0, tzinfo=UTC))        # 22:00 New York, Nov 30
    assert s == dt.datetime(2026, 11, 1, 0, 0, tzinfo=NY) and e == dt.datetime(2026, 12, 1, 0, 0, tzinfo=NY)
    s, e = month_window(dt.datetime(2026, 12, 31, 12, 0, tzinfo=NY))
    assert s == dt.datetime(2026, 12, 1, 0, 0, tzinfo=NY) and e == dt.datetime(2027, 1, 1, 0, 0, tzinfo=NY)


def _row(**kw):
    base = dict(agent="a", provider="fake", model="m", max_tokens=1, timeout_s=1.0, started_at=T0)
    return LlmCallRow(**{**base, **kw})


def test_the_fuse_counts_settled_cost_and_open_reservations_of_today(db):
    with db.session() as s:
        s.add(_row(reserved_usd=0.9, cost_usd=0.30, cost_status="settled", run_id=None))
        s.add(_row(reserved_usd=0.8, cost_usd=None, cost_status="reserved"))       # a crash mid-call
        s.add(_row(reserved_usd=5.0, cost_usd=5.0, started_at=T0 - dt.timedelta(days=2)))   # another day
    g = BudgetGuard(db, 4.0)
    assert g.remaining(T0) == pytest.approx(4.0 - 1.1)
    g.check(1.0, T0, hold_back_usd=1.5)
    with pytest.raises(BudgetExceeded, match="daily fuse"):
        g.check(1.5, T0, hold_back_usd=1.5)


def test_the_monthly_cap_counts_this_month_and_limits_every_call(db):
    with db.session() as s:
        s.add(_row(cost_usd=90.0, started_at=T0 - dt.timedelta(days=4)))           # 2026-10-01, this month
        s.add(_row(cost_usd=50.0, started_at=T0 - dt.timedelta(days=10)))          # September: not counted
        s.add(_row(reserved_usd=0.5, cost_usd=None, started_at=T0))                # an open call today
    g = BudgetGuard(db, 60.0, monthly_cap_usd=100.0)
    assert g.month_left(T0) == pytest.approx(9.5) and g.day_left(T0) == pytest.approx(59.5)
    assert g.remaining(T0) == pytest.approx(9.5)                                   # the smaller of the two
    g.check(4.0, T0, hold_back_usd=5.0)
    with pytest.raises(BudgetExceeded, match="monthly cap: .* left this month") as e:
        g.check(5.0, T0, hold_back_usd=5.0)
    assert e.value.limit == "monthly cap"
    assert BudgetGuard(db, 60.0).month_left(T0) is None and BudgetGuard(db, 60.0).remaining(T0) == pytest.approx(59.5)


def test_the_limits_count_the_calls_of_the_shared_database(db, tmp_path):
    """The same API key pays the rehearsals (data/dryrun.db) and the daily runs (data/company.db): both count."""
    from company.services.database.engine import Database
    other = Database.for_file(tmp_path / "dryrun.db")
    other.create_schema()
    with other.session() as s:
        s.add(_row(cost_usd=40.0, started_at=T0 - dt.timedelta(days=1)))           # a rehearsal this month
        s.add(_row(reserved_usd=2.0, cost_usd=None, started_at=T0))                # one open today
    other.dispose()
    with db.session() as s:
        s.add(_row(cost_usd=50.0, started_at=T0 - dt.timedelta(days=2)))
    g = BudgetGuard(db, 60.0, monthly_cap_usd=100.0, shared=[tmp_path / "dryrun.db"])
    assert g.month_left(T0) == pytest.approx(8.0) and g.day_left(T0) == pytest.approx(58.0)
    with pytest.raises(BudgetExceeded, match="monthly cap"):
        g.check(9.0, T0)
    assert g.spend(T0)["month"] == pytest.approx(92.0)
    missing = BudgetGuard(db, 60.0, monthly_cap_usd=100.0, shared=[tmp_path / "none.db"])
    assert missing.month_left(T0) == pytest.approx(50.0) and not (tmp_path / "none.db").exists()


def test_spend_is_shown_for_today_the_month_30_days_and_since_start(db):
    with db.session() as s:
        s.add(_row(cost_usd=1.0, started_at=T0))
        s.add(_row(cost_usd=2.0, started_at=T0 - dt.timedelta(days=10)))
        s.add(_row(cost_usd=4.0, started_at=T0 - dt.timedelta(days=40)))
    sp = BudgetGuard(db, 45.0).spend(T0)
    assert (sp["today"], sp["month"], sp["last_30_days"], sp["since_start"]) == (1.0, 1.0, 3.0, 7.0)


def test_full_day_worst_case_counts_the_tool_loop_repairs_and_every_candidate():
    assert full_day_worst_case(0.4, 1.0, 2.0, max_candidates=15, tool_step_limit=12) == pytest.approx(
        0.4 * 13 + 2 * 1.0 * 15 + 2 * 2.0)


def test_the_proposed_fuse_covers_the_calibration_day_and_a_15_candidate_day():
    s = LLMSettings.load(find_root() / "config" / "llm.yaml")
    prices = s.price_table()

    def worst(agent, profile, chars, calibration, max_tokens=None):
        spec = s.spec(agent, profile, max_tokens=max_tokens, calibration=calibration)
        return worst_case_usd(prices.get(spec.model), estimate_tokens(chars, s.chars_per_token), spec.max_tokens)

    for calibration, n in ((True, 5), (False, 15)):
        day = full_day_worst_case(worst("screener_specialist", "strong", 40_000, calibration),
                                  worst("news_analyst", "deep", 25_000, calibration),
                                  worst("ceo", "deep", 40_000, calibration, max_tokens=24000), n, 12)
        assert day < s.budget.daily_fuse_usd, (calibration, n, day)
