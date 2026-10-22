"""Screen log store (JSON Lines behind the ScreenLogStore interface)."""
from __future__ import annotations

import datetime as dt

import pytest

from company.services.finviz.screen_log import JsonlScreenLogStore, ScreenLogEntry, ScreenLogStore


def entry(**kw) -> ScreenLogEntry:
    base = dict(timestamp=dt.datetime(2026, 10, 5, 10, tzinfo=dt.timezone.utc), capability="run_screen",
                filters=["cap_mega"], columns=[1, 65], urls=["https://finviz.com/screener/stocks?v=151&f=cap_mega&c=1,65"],
                total=12, returned_tickers=["AAPL", "MSFT"], pages=1, from_cache=False)
    return ScreenLogEntry(**{**base, **kw})


def test_append_and_read_back(tmp_path):
    store = JsonlScreenLogStore(tmp_path / "screen_log.jsonl")
    assert isinstance(store, ScreenLogStore) and list(store.iter_entries()) == []
    store.append(entry(caller="a"))
    store.append(entry(caller="b", capability="run_preset_screen", preset="top_gainers"))
    got = list(store.iter_entries())
    assert [e.caller for e in got] == ["a", "b"] and got[1].preset == "top_gainers"
    assert len((tmp_path / "screen_log.jsonl").read_text(encoding="utf-8").splitlines()) == 2


def test_invalid_line_is_reported(tmp_path):
    p = tmp_path / "screen_log.jsonl"
    p.write_text("{not json}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="screen_log.jsonl:1"):
        list(JsonlScreenLogStore(p).iter_entries())


def test_entry_rejects_unknown_fields():
    with pytest.raises(ValueError):
        entry(unexpected=1)
