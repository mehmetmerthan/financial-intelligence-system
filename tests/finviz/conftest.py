"""Shared helpers for the gateway tests. Offline by default: pages come from the masked fixtures in
fixtures/finviz/ through a fake transport; every file the gateway writes goes to tmp_path."""
from __future__ import annotations

import json

import pytest

from company.services.finviz import FinvizGateway
from company.services.finviz.catalog import Catalog
from company.services.finviz.fetcher import mock_transport

from tests.support.finviz_site import (ALL_COLUMNS, ALL_COLUMNS_ORDER, FIX, MANIFEST, NY, QUOTE_FIXTURES,  # noqa: F401
                                       RAW_MSFT, ROOT, Clock, FixtureSite, captured, entry, html, subset_page)


@pytest.fixture
def catalog() -> Catalog:
    return Catalog(ROOT)


@pytest.fixture
def site() -> FixtureSite:
    return FixtureSite()


@pytest.fixture
def make_gateway(tmp_path, site):
    """make_gateway(at=<capture datetime>, rules=[...]) -> offline FinvizGateway writing only to tmp_path.

    The gateway tests check mechanics, so they run without screen rules unless a test passes `rules`; the firm's
    universe (config/finviz_rules.yaml) is tested in test_universe_rules.py."""
    def make(at: dt.datetime | None = None, rules: list[str] | None = None, responder=None) -> FinvizGateway:
        clock = Clock(at or captured(QUOTE_FIXTURES["MSFT"][0]))
        rules_path = tmp_path / "rules.yaml"
        rules_path.write_text("required_filters: " + json.dumps(rules or []) + "\n", encoding="utf-8")
        gw = FinvizGateway(ROOT, data_dir=tmp_path / "data", rules_path=rules_path,
                           transport=mock_transport(responder or site), clock=clock, sleep=clock.sleep)
        gw.test_clock = clock
        return gw
    return make
