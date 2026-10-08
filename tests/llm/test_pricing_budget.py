"""Cost formula, reservations, budget windows and the guard (decision D36)."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

from company.core.clock import NY, UTC
from company.llm.budget import BudgetExceeded, BudgetGuard, Caps, cycle_window, day_window
from company.llm.pricing import Price, PricingError, PriceTable, cost_usd, worst_case_usd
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
    assert s.budget.billing_cycle_day is None                 # owner fills it in (Q1)
    assert s.spec("ceo", "deep", max_tokens=24000).max_tokens == 24000
    assert s.spec("ceo", "deep", max_tokens=24000, calibration=True).max_tokens == 32000
    assert s.daily_cap(calibration=True) == 10.0 and s.daily_cap() == 4.0


def test_settings_reject_broken_references(tmp_path):
    raw = (find_root() / "config" / "llm.yaml").read_text(encoding="utf-8")
    p = Path(tmp_path / "llm.yaml")
    p.write_text(raw.replace("provider: anthropic, model: claude-opus-5-5", "provider: other, model: claude-opus-5-5"),
                 encoding="utf-8")
    with pytest.raises(ValueError, match="unknown provider"):
        LLMSettings.load(p)


@pytest.mark.parametrize("now,day,start,end", [
    ("2026-10-14T12:00", 15, "2026-09-15", "2026-10-15"),
    ("2026-10-15T00:00", 15, "2026-10-15", "2026-11-15"),
    ("2026-02-15T12:00", 31, "2026-01-31", "2026-02-28"),     # clamped to the month end
    ("2026-02-28T00:00", 31, "2026-02-28", "2026-03-31"),
    ("2026-12-20T00:00", 1, "2026-12-01", "2027-01-01"),
])
def test_billing_cycle_window(now, day, start, end):
    s, e = cycle_window(dt.datetime.fromisoformat(now).replace(tzinfo=UTC), day)
    assert (s.date().isoformat(), e.date().isoformat()) == (start, end)
    assert s.tzinfo is not None


def test_daily_window_is_the_new_york_day():
    s, e = day_window(dt.datetime(2026, 10, 6, 2, 0, tzinfo=UTC))        # 22:00 New York, Oct 5
    assert s == dt.datetime(2026, 10, 5, 0, 0, tzinfo=NY) and e == dt.datetime(2026, 10, 6, 0, 0, tzinfo=NY)


def _row(**kw):
    base = dict(agent="a", provider="fake", model="m", max_tokens=1, timeout_s=1.0, started_at=T0)
    return LlmCallRow(**{**base, **kw})


def test_guard_counts_settled_cost_and_open_reservations(db):
    with db.session() as s:
        s.add(_row(reserved_usd=0.9, cost_usd=0.30, cost_status="settled"))
        s.add(_row(reserved_usd=0.8, cost_usd=None, cost_status="reserved"))       # a crash mid-call
        s.add(_row(reserved_usd=5.0, cost_usd=5.0, started_at=T0 - dt.timedelta(days=2)))   # Oct 3: previous cycle
    g = BudgetGuard(db, Caps(4.0, 95.0, 5))
    daily, cycle = g.remaining(T0)
    assert daily == pytest.approx(4.0 - 1.1) and cycle == pytest.approx(95.0 - 1.1)   # cycle started 2026-10-05
    g.check(1.0, T0, hold_back_usd=1.5)
    with pytest.raises(BudgetExceeded, match="daily cap"):
        g.check(1.5, T0, hold_back_usd=1.5)
    with pytest.raises(BudgetExceeded, match="billing-cycle"):
        BudgetGuard(db, Caps(100.0, 2.0, 5)).check(1.0, T0)


def test_without_a_billing_day_the_cycle_is_a_conservative_31_day_window():
    now = dt.datetime(2026, 10, 5, 12, 0, tzinfo=UTC)
    s, e = cycle_window(now, None)
    assert s == now - dt.timedelta(days=31) and e > now
