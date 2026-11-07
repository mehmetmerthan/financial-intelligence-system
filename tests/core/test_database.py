"""SQLite storage: aware timestamps, the once-per-day slot, schema version, backups per New York date."""
from __future__ import annotations

import datetime as dt
import sqlite3

import pytest
from sqlalchemy.exc import IntegrityError, StatementError

from company.core.clock import NY, UTC
from company.services.database.engine import SCHEMA_VERSION, Database, backup_daily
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


V4_COLUMNS = ("open_source", "close_source", "alpaca_close", "close_diff_pct", "close_check")
V4_TABLES = ("news_items", "news_articles", "open_outcomes", "corporate_actions")


def _shape_as_version_5(c) -> None:
    """Undo schema 6 on a fresh database: the trade outcomes table (D51)."""
    c.execute("DROP TABLE trade_outcomes")


def _shape_as_version_4(c) -> None:
    """Undo schemas 6 and 5 on a fresh database: the trade outcomes and the candidate rule's column."""
    _shape_as_version_5(c)
    c.execute("ALTER TABLE candidates DROP COLUMN added_by_code")


def _shape_as_version_3(c) -> None:
    """Undo schemas 5 and 4 on a fresh database: the price_bars columns and the tables schema 4 added."""
    _shape_as_version_4(c)
    for col in V4_COLUMNS:
        c.execute(f"ALTER TABLE price_bars DROP COLUMN {col}")
    for table in V4_TABLES:
        c.execute(f"DROP TABLE {table}")


def test_a_version_2_database_gains_the_pricing_case_column_and_keeps_its_rows(tmp_path):
    path = tmp_path / "v2.db"
    d = Database.for_file(path)
    d.create_schema()
    d.dispose()
    with sqlite3.connect(path) as c:                                   # shape it like a version-2 database
        _shape_as_version_3(c)
        c.execute("ALTER TABLE assessments DROP COLUMN pricing_case")
        c.execute("INSERT INTO blobs (sha256, text) VALUES ('h', '{}')")
        c.execute("PRAGMA user_version = 2")
        c.execute("PRAGMA foreign_keys = OFF")
        c.execute("INSERT INTO assessments (run_id, candidate_id, ticker, direction, confidence, expected_move, "
                  "news_verdict, catalyst, evidence, red_flags, thesis_breakers, summary, input_blob, llm_call_id, "
                  "assessed_at) VALUES ('r', 1, 'KOSS', 'up', 3, 'small', 'genuine', 'c', '[]', '[]', '[]', 's', 'h', "
                  "1, '2026-10-10T12:00:00+00:00')")
    d = Database.for_file(path)
    d.create_schema()
    d.dispose()
    with sqlite3.connect(path) as c:
        assert c.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION == 7
        assert c.execute("SELECT ticker, pricing_case FROM assessments").fetchall() == [("KOSS", "")]


def test_a_version_3_database_gains_the_news_and_price_source_parts_and_keeps_every_row(tmp_path):
    """Schema 4 (D46, D47) is additive: the cohort-c1 database keeps every row and value; its closes are labelled by
    their capture (Finviz Prev Close, or Alpaca for the c1 backfill, D48); the new tables start empty; the file is backed
    up before the migration."""
    path = tmp_path / "v3.db"
    d = Database.for_file(path)
    d.create_schema()
    d.dispose()
    with sqlite3.connect(path) as c:
        _shape_as_version_3(c)
        c.execute("PRAGMA foreign_keys = OFF")
        c.execute("INSERT INTO price_captures (id, run_id, session, source, requested, returned, failed_chunks, "
                  "session_state, captured_at) VALUES (1, NULL, '2026-10-14', 'finviz.prev_close', '[\"OPK\"]', "
                  "'[\"OPK\"]', '[]', 'premarket', '2026-10-15T12:25:27.000000+00:00')")
        c.execute("INSERT INTO price_bars (ticker, session, close, capture_id) VALUES ('OPK', '2026-10-14', 1.37, 1)")
        c.execute("INSERT INTO price_captures (id, run_id, session, source, requested, returned, failed_chunks, "
                  "session_state, captured_at) VALUES (2, NULL, '2026-10-16', 'alpaca.sip.daily_bar', '[\"OPK\"]', "
                  "'[\"OPK\"]', '[]', 'alpaca_backfill', '2026-10-22T21:20:00.000000+00:00')")
        c.execute("INSERT INTO price_bars (ticker, session, close, capture_id) VALUES ('OPK', '2026-10-16', 1.41, 2)")
        c.execute("PRAGMA user_version = 3")
    d = Database.for_file(path)
    d.create_schema()
    d.dispose()
    with sqlite3.connect(path) as c:
        assert c.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        assert c.execute("SELECT ticker, session, close, open, close_source, open_source, alpaca_close, close_check "
                         "FROM price_bars ORDER BY session").fetchall() == [
            ("OPK", "2026-10-14", 1.37, None, "finviz.prev_close", "", None, ""),
            ("OPK", "2026-10-16", 1.41, None, "alpaca.sip.daily_bar", "", None, "")]
    backups = list((tmp_path / "backups").glob(f"v3-before-schema-{SCHEMA_VERSION}-*.db"))
    assert len(backups) == 1
    with sqlite3.connect(backups[0]) as c:                                 # the file as it was before the migration
        assert c.execute("PRAGMA user_version").fetchone()[0] == 3
        assert c.execute("SELECT COUNT(*) FROM price_bars").fetchone()[0] == 2
    with sqlite3.connect(path) as c:
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert set(V4_TABLES) <= tables
        assert all(c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] == 0 for t in V4_TABLES)


def test_a_version_4_database_gains_the_candidate_rule_column(tmp_path):
    """Schema 5 (2026-10-26): candidates.added_by_code, false for every existing candidate."""
    path = tmp_path / "v4.db"
    d = Database.for_file(path)
    d.create_schema()
    d.dispose()
    with sqlite3.connect(path) as c:
        _shape_as_version_4(c)
        c.execute("PRAGMA foreign_keys = OFF")
        c.execute("INSERT INTO candidates (run_id, ticker, reason, screen_id, status) VALUES ('r', 'ITG', 'r', 1, "
                  "'assessed')")
        c.execute("PRAGMA user_version = 4")
    d = Database.for_file(path)
    d.create_schema()
    d.dispose()
    with sqlite3.connect(path) as c:
        assert c.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        assert c.execute("SELECT ticker, added_by_code FROM candidates").fetchall() == [("ITG", 0)]


def test_a_version_5_database_gains_the_trade_outcomes_table_after_a_backup(tmp_path):
    """Schema 6 (2026-11-04, D51): a new, empty table; every row stays; the file is backed up first."""
    path = tmp_path / "v5.db"
    d = Database.for_file(path)
    d.create_schema()
    d.dispose()
    with sqlite3.connect(path) as c:
        _shape_as_version_5(c)
        c.execute("PRAGMA foreign_keys = OFF")
        c.execute("INSERT INTO candidates (run_id, ticker, reason, screen_id, status, added_by_code) VALUES "
                  "('r', 'ITG', 'r', 1, 'assessed', 1)")
        c.execute("PRAGMA user_version = 5")
    d = Database.for_file(path)
    d.create_schema()
    d.dispose()
    with sqlite3.connect(path) as c:
        assert c.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION == 7
        assert c.execute("SELECT ticker, added_by_code FROM candidates").fetchall() == [("ITG", 1)]
        assert c.execute("SELECT COUNT(*) FROM trade_outcomes").fetchone()[0] == 0
    (backup,) = (tmp_path / "backups").glob(f"v5-before-schema-{SCHEMA_VERSION}-*.db")
    with sqlite3.connect(backup) as c:
        assert c.execute("PRAGMA user_version").fetchone()[0] == 5


def test_version_1_is_still_refused(tmp_path):
    path = tmp_path / "v1.db"
    with sqlite3.connect(path) as c:
        c.execute("PRAGMA user_version = 1")
    d = Database.for_file(path)
    with pytest.raises(RuntimeError, match=f"schema version 1, this code expects {SCHEMA_VERSION}"):
        d.create_schema()
    d.dispose()


def test_parallel_writers_store_a_blob_once_without_colliding(tmp_path):
    """D62: the Lab's replay calls the gateway from several threads; the same request head is stored once."""
    import concurrent.futures as cf

    from company.services.database.engine import Database
    from company.services.database.repositories import Blobs
    db = Database.for_file(tmp_path / "x.db")
    db.create_schema()

    def one(i):
        with db.session() as s:
            h = Blobs.put(s, "the same request head")
            Blobs.put(s, f"message {i}")
            s.commit()
            return h

    with cf.ThreadPoolExecutor(8) as pool:
        hashes = set(pool.map(one, range(64)))
    with db.session() as s:
        assert len(hashes) == 1 and Blobs.get(s, hashes.pop()) == "the same request head"
    db.engine.dispose()


def test_a_version_6_database_gains_the_insider_book_table_after_a_backup(tmp_path):
    """Schema 7 (2026-11-07, D63): the insider book's table, new and empty; the file is backed up first."""
    path = tmp_path / "v6.db"
    d = Database.for_file(path)
    d.create_schema()
    d.dispose()
    with sqlite3.connect(path) as c:
        c.execute("DROP TABLE insider_signals")
        c.execute("PRAGMA user_version = 6")
    d = Database.for_file(path)
    d.create_schema()
    d.dispose()
    with sqlite3.connect(path) as c:
        assert c.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION == 7
        assert c.execute("SELECT COUNT(*) FROM insider_signals").fetchone()[0] == 0
    assert len(list((tmp_path / "backups").glob("v6-before-schema-7-*.db"))) == 1
