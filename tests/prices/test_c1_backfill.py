"""scripts/c1_alpaca_backfill.py (D48), offline: the go gate, the closes a pending outcome needs, and the verify step."""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import sqlite3

from tests.support.finviz_site import ROOT

D = dt.date.fromisoformat
_spec = importlib.util.spec_from_file_location("c1_alpaca_backfill", ROOT / "scripts" / "c1_alpaca_backfill.py")
backfill = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(backfill)


def make_db(path, outcome_status="pending"):
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE price_captures (id INTEGER PRIMARY KEY, session TEXT, source TEXT);
        CREATE TABLE price_bars (id INTEGER PRIMARY KEY, ticker TEXT, session TEXT, close REAL, capture_id INTEGER);
        CREATE TABLE outcomes (id INTEGER PRIMARY KEY, ticker TEXT, entry_session TEXT, exit_session TEXT,
            entry_price REAL, exit_price REAL, ret REAL, spy_return REAL, excess REAL, status TEXT, flags TEXT,
            measured_at TEXT);
        INSERT INTO price_captures VALUES (1, '2026-10-15', 'finviz.screener.prev_close');
        INSERT INTO price_bars VALUES (1, 'OPK', '2026-10-15', 1.74, 1), (2, 'SPY', '2026-10-15', 773.5, 1);
    """)
    con.execute("INSERT INTO outcomes VALUES (1, 'OPK', '2026-10-15', '2026-10-16', NULL, NULL, NULL, NULL, NULL, ?,"
                " '[]', NULL)", (outcome_status,))
    con.commit()
    return con


def backfilled(path, ret_error=0.0):
    """make_db plus what apply adds: the 16 October closes from an Alpaca capture and the measured outcome."""
    con = make_db(path)
    con.execute("INSERT INTO price_captures VALUES (2, '2026-10-16', ?)", (backfill.SOURCE,))
    con.executemany("INSERT INTO price_bars VALUES (?, ?, '2026-10-16', ?, 2)", [(3, "OPK", 1.80), (4, "SPY", 780.0)])
    ret, spy = 1.80 / 1.74 - 1, 780.0 / 773.5 - 1
    con.execute("UPDATE outcomes SET entry_price = 1.74, exit_price = 1.80, ret = ?, spy_return = ?, excess = ?,"
                " status = 'measured', measured_at = 'x' WHERE id = 1", (ret + ret_error, spy, ret - spy))
    con.commit()
    return con


def run_verify(tmp_path, capsys, after):
    make_db(tmp_path / "before.db").close()
    after.close()
    code = backfill.verify(argparse.Namespace(before=str(tmp_path / "before.db"), after=str(tmp_path / "after.db")))
    return code, json.loads(capsys.readouterr().out)


def test_fetch_needs_the_owners_go(capsys):
    a = argparse.Namespace(go=False, db="unused.db", env="unused.env", out="unused.json")
    assert backfill.fetch(a) == 2
    assert "needs --go" in capsys.readouterr().out


def test_needed_pairs_cover_the_whole_window_of_pending_outcomes_up_to_the_last_session(tmp_path):
    from company.core.clock import load_calendar
    con = make_db(tmp_path / "c.db")
    con.execute("INSERT INTO outcomes VALUES (2, 'BMEA', '2026-10-15', '2026-10-21', NULL, NULL, NULL, NULL, NULL,"
                " 'pending', '[]', NULL)")
    con.execute("INSERT INTO outcomes VALUES (3, 'GOGO', '2026-10-13', '2026-10-14', 2.1, 2.2, 0.05, 0.0, 0.05,"
                " 'measured', '[]', 'x')")
    con.row_factory = sqlite3.Row
    pairs = backfill.needed_pairs(con, D("2026-10-20"), load_calendar(ROOT))
    window = [D("2026-10-15"), D("2026-10-16"), D("2026-10-19"), D("2026-10-20")]     # the weekend is skipped
    assert pairs == {(t, d) for t in ("BMEA", "SPY") for d in window} | {("OPK", D("2026-10-15")),
                                                                         ("OPK", D("2026-10-16"))}


def test_verify_accepts_a_clean_backfill(tmp_path, capsys):
    code, out = run_verify(tmp_path, capsys, backfilled(tmp_path / "after.db"))
    assert code == 0 and out["problems"] == []
    assert out["tables"]["price_bars"]["added"] == 2 and out["tables"]["price_bars"]["fields_set"] == ["close"]
    assert out["tables"]["outcomes"]["now"] == {"measured": 1}


def test_verify_refuses_a_changed_close_and_a_wrong_measured_value(tmp_path, capsys):
    con = backfilled(tmp_path / "after.db", ret_error=0.01)
    con.execute("UPDATE price_bars SET close = 1.75 WHERE id = 1")
    con.commit()
    code, out = run_verify(tmp_path, capsys, con)
    assert code == 1
    assert "price_bars: 1 existing rows changed" in out["problems"]
    assert any(p.startswith("outcomes: 1 measured values differ") for p in out["problems"])


def test_verify_refuses_a_changed_final_outcome(tmp_path, capsys):
    make_db(tmp_path / "before.db", outcome_status="missing_data").close()
    con = make_db(tmp_path / "after.db", outcome_status="missing_data")
    con.execute("UPDATE outcomes SET status = 'measured' WHERE id = 1")
    con.commit()
    con.close()
    code = backfill.verify(argparse.Namespace(before=str(tmp_path / "before.db"), after=str(tmp_path / "after.db")))
    assert code == 1 and "outcomes: 1 final outcomes changed" in json.loads(capsys.readouterr().out)["problems"]
