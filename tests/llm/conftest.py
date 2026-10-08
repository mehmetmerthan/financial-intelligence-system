"""Offline LLM gateway fixtures: a temporary database, a fake clock and the fake provider."""
from __future__ import annotations

import datetime as dt

import pytest

from company.core.clock import NY, FakeClock
from company.llm.budget import BudgetGuard, Caps
from company.llm.gateway import CallSpec, LLMGateway
from company.llm.pricing import Price, PriceTable
from company.llm.providers.fake import FakeProvider
from company.services.database.engine import Database

T0 = dt.datetime(2026, 10, 5, 8, 5, tzinfo=NY)
OPUS = Price(4.0, 20.0, 5.0, 0.20)
SPEC = CallSpec(agent="news_analyst", provider="anthropic", model="claude-opus-5-5", effort="medium",
                max_tokens=1000, timeout_s=600, prompt_version="news_analyst.v1", prompt_hash="abc")


@pytest.fixture
def db(tmp_path):
    d = Database.for_file(tmp_path / "company.db")
    d.create_schema()
    yield d
    d.dispose()


@pytest.fixture
def clock():
    return FakeClock(T0)


@pytest.fixture
def make_gateway(db, clock):
    def make(scripts=None, daily=4.0, cycle=95.0, billing_day=5):
        fake = FakeProvider(scripts)
        gw = LLMGateway(providers={"anthropic": fake}, prices=PriceTable({"claude-opus-5-5": OPUS}),
                        budget=BudgetGuard(db, Caps(daily, cycle, billing_day)), db=db, clock=clock,
                        sleep=clock.sleep)
        gw.fake = fake
        return gw
    return make
