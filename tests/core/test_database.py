"""SQLite storage: aware timestamps, the once-per-day slot, schema version, backups per New York date."""
from __future__ import annotations

import datetime as dt
import sqlite3

import pytest
from sqlalchemy.exc import IntegrityError, StatementError

from company.core.clock import NY, UTC
from company.services.database.engine import Database, backup_daily
from company.services.database.repositories import Blobs, Runs
from company.services.database.tables import RunRow

T0 = dt.datetime(2026, 10, 5, 8, 5, tzinfo=NY)


@pytest.fixture
def db(tmp_path):
    d = Database.for_file(tmp_path / "company.db")
    d.create_schema()
    yield d
    d.dispose()


def make_run(s, run_id, slot=True, day=dt.date(2026, 10, 5)):
    return Runs.create(s, id=run_id, kind="daily", trading_date=day, slot=slot, started_at=T0)


def test_timestamps_round_trip_as_aware_utc(db):
    with db.session() as s:
        make_run(s, "r1")
    with db.session() as s:
        got = Runs.get(s, "r1").started_at
    assert got == T0 and got.tzinfo is not None and got.utcoffset() == dt.timedelta(0)


def test_naive_timestamps_are_rejected(db):
    with pytest.raises(StatementError, match="timezone-aware"):
        with db.session() as s:
            Runs.create(s, id="r1", kind="daily", trading_date=None, slot=False, started_at=dt.datetime(2026, 10, 5))


def test_only_one_run_owns_a_trading_day(db):
    with db.session() as s:
        make_run(s, "r1")
        make_run(s, "m1", slot=False)                     # measurement runs never claim the slot
    with pytest.raises(IntegrityError):
        with db.session() as s:
            make_run(s, "r2")
    with db.session() as s:
        assert Runs.slot_holder(s, dt.date(2026, 10, 5)).id == "r1"
        assert s.get(RunRow, "r2") is None                # the failed transaction left nothing behind


def test_steps_record_times(db):
    with db.session() as s:
        make_run(s, "r1")
        Runs.set_step(s, "r1", 3, "running", T0)
        row = Runs.set_step(s, "r1", 3, "late", T0 + dt.timedelta(minutes=5), note="analyst_cutoff passed")
        assert (row.started_at, row.ended_at, row.note) == (T0, T0 + dt.timedelta(minutes=5), "analyst_cutoff passed")
        assert set(Runs.steps(s, "r1")) == {3}


def test_blobs_are_content_addressed(db):
    with db.session() as s:
        h1, h2 = Blobs.put(s, "system prompt"), Blobs.put(s, "system prompt")
        assert h1 == h2 and Blobs.get(s, h1) == "system prompt"
        with pytest.raises(KeyError):
            Blobs.get(s, "0" * 64)


def test_other_schema_versions_are_refused(tmp_path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as c:
        c.execute("PRAGMA user_version = 99")
    d = Database.for_file(path)
    with pytest.raises(RuntimeError, match="schema version 99"):
        d.create_schema()
    d.dispose()


def test_backup_per_new_york_date_keeps_the_newest(db, tmp_path):
    with db.session() as s:
        make_run(s, "r1")
    backups = tmp_path / "backups"
    first = dt.date(2026, 10, 1)
    for i in range(16):
        backup_daily(db, backups, first + dt.timedelta(days=i), keep=14)
    path, removed = backup_daily(db, backups, first + dt.timedelta(days=15), keep=14)   # same day again: overwritten
    names = sorted(p.name for p in backups.iterdir())
    assert len(names) == 14 and names[0] == "company-2026-10-03.db" and names[-1] == "company-2026-10-16.db"
    assert removed == []
    with sqlite3.connect(path) as c:
        assert c.execute("select id from runs").fetchall() == [("r1",)]
