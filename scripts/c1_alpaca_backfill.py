"""Cohort c1's missing closes from Alpaca, then c1's own measurement (owner decision 2026-10-22, D48).

c1 took closes only from Finviz's Prev Close (D30), so a session without a morning run lost its close (16 and 19 October
2026; 20 October after the screener moved). Alpaca's daily bars (D47's source) fill them, before any measurement pass.

Usage (from the branch worktree):
  .venv/Scripts/python scripts/c1_alpaca_backfill.py fetch   --db DB --env ENV --out BARS.json --go
  .venv/Scripts/python scripts/c1_alpaca_backfill.py compare --db DB --bars BARS.json
  .venv/Scripts/python scripts/c1_alpaca_backfill.py apply   --db DB --bars BARS.json --main-root MAIN [--now ISO]
  .venv/Scripts/python scripts/c1_alpaca_backfill.py verify  --before DB --after DB

- fetch (network: Alpaca market data only; needs --go): daily bars, raw, SIP, of every ticker of c1's open outcomes and
  SPY, from 2026-10-13 to the last completed session; the keys are read from ENV into memory (never printed or
  written). The bars go to BARS.json, so the copy and the real database get exactly the same data. DB is read only.
- compare: Alpaca's close against every Finviz close stored in DB; differences above 0.5 % are listed.
- apply: for every close that c1's open outcomes need (every session from entry to exit, the ticker and SPY, as a
  normal daily capture would have stored) up to the last session in BARS.json and that DB does not have, the Alpaca
  close is stored: one price_captures row per session
  (source alpaca.sip.daily_bar; only the tickers Alpaca returned are recorded, so a missing bar is never marked
  ticker_missing) and a price_bars row with the close only (c1 stores closes only, D30). A run of kind `measure` records
  it. Then c1's own measurement (main's code, measure() in departments/audit/measure.py, run by main's Python on DB)
  measures every outcome whose closes are now present; a close still missing after its next session opened is lost
  (missing_data), as c1's rule says. Existing values are never changed.
- verify: every table of the two databases compared row by row: what was added, what changed (only outcomes may
  change, and only from pending).
Exit 1 on any error (owner rule: no silent errors).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import secrets
import sqlite3
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

NY = ZoneInfo("America/New_York")
SOURCE = "alpaca.sip.daily_bar"
FIRST_SESSION = dt.date(2026, 10, 13)                     # c1's first session
DIFF_LIMIT_PCT = 0.5
BENCHMARK = "SPY"


def ro(db: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def open_needs(con: sqlite3.Connection) -> list[tuple[str, dt.date, dt.date]]:
    """(ticker, entry, exit) of every pending outcome."""
    return [(r["ticker"], dt.date.fromisoformat(r["entry_session"]), dt.date.fromisoformat(r["exit_session"]))
            for r in con.execute("SELECT ticker, entry_session, exit_session FROM outcomes WHERE status = 'pending'")]


def stored_closes(con: sqlite3.Connection) -> dict[tuple[str, dt.date], float]:
    return {(r["ticker"], dt.date.fromisoformat(r["session"])): r["close"]
            for r in con.execute("SELECT ticker, session, close FROM price_bars WHERE close IS NOT NULL")}


def needed_pairs(con: sqlite3.Connection, last: dt.date, calendar) -> set[tuple[str, dt.date]]:
    """The closes c1's open outcomes need up to `last`: every session from entry to exit, of the ticker and of SPY.

    A normal daily capture stores every tracked ticker each session; measure() flags a window with a gap
    (closes_incomplete) and checks moves over 60 % only between stored closes, so the whole window is filled."""
    out = set()
    for ticker, entry, exit_ in open_needs(con):
        d = entry
        while d <= min(exit_, last):
            out |= {(ticker, d), (BENCHMARK, d)}
            d = calendar.next_trading_day(d)
    return out


# ---------------------------------------------------------------------------------------------------- fetch
def fetch(a) -> int:
    if not a.go:
        print("refused: fetch makes Alpaca requests and needs --go (the owner's go)")
        return 2
    from company.core.clock import load_calendar
    from company.core.config import read_env_file
    from company.services.prices.alpaca import AlpacaBars, PricesConfig
    from company.services.web_log import WebLog
    cfg = PricesConfig.load(ROOT / "config" / "prices.yaml")
    env: dict[str, str] = {}
    read_env_file(Path(a.env), env)                              # into memory only; never printed
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    client = AlpacaBars.from_env(cfg.alpaca, env, web_log=WebLog(out.parent / "alpaca_requests.log"))
    env.clear()
    if client is None:
        print(f"refused: {cfg.alpaca.key_id_env} and {cfg.alpaca.secret_env} are not both set in {a.env}")
        return 2
    con = ro(Path(a.db))
    tickers = sorted({t for t, _e, _x in open_needs(con)} | {BENCHMARK})
    con.close()
    last = load_calendar(ROOT).last_completed_session(dt.datetime.now(NY))
    try:
        res = client.daily_bars(tickers, FIRST_SESSION, last)
        splits, split_requests, split_errors = client.splits(tickers, FIRST_SESSION, last)
    finally:
        client.close()
    data = {"fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "source": SOURCE,
            "first": FIRST_SESSION.isoformat(), "last": last.isoformat(), "tickers": tickers,
            "requests": res.requests + split_requests, "errors": res.errors + split_errors, "failed": res.failed,
            "bars": [{"ticker": b.ticker, "session": b.session.isoformat(), "open": b.open, "high": b.high, "low": b.low,
                      "close": b.close, "volume": b.volume} for b in sorted(res.bars.values(),
                                                                         key=lambda b: (b.ticker, b.session))],
            "splits": [{"ticker": s.ticker, "kind": s.kind, "ex_date": s.ex_date.isoformat(), "new_rate": s.new_rate,
                        "old_rate": s.old_rate} for s in splits]}
    out.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    per = Counter(b["session"] for b in data["bars"])
    print(f"{len(tickers)} tickers, sessions {FIRST_SESSION}..{last}: {len(data['bars'])} bars "
          f"({dict(sorted(per.items()))}); requests {data['requests']}; splits {len(splits)}; errors {data['errors']}")
    return 1 if data["errors"] or data["failed"] else 0


def load_bars(path: str) -> tuple[dict, dict[tuple[str, dt.date], dict]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return data, {(b["ticker"], dt.date.fromisoformat(b["session"])): b for b in data["bars"]}


# ---------------------------------------------------------------------------------------------------- compare
def compare(a) -> int:
    data, bars = load_bars(a.bars)
    con = ro(Path(a.db))
    stored = stored_closes(con)
    con.close()
    both = [(t, d, c, bars[(t, d)]["close"]) for (t, d), c in sorted(stored.items()) if (t, d) in bars
            and bars[(t, d)]["close"] is not None]
    over = [(t, d, c, x, (x - c) / c * 100) for t, d, c, x in both if c and abs((x - c) / c * 100) > DIFF_LIMIT_PCT]
    no_bar = sorted((t, d) for (t, d) in stored if d >= FIRST_SESSION and (t, d) not in bars)
    print(f"Finviz closes stored from {FIRST_SESSION}: {sum(1 for (_t, d) in stored if d >= FIRST_SESSION)}; with an "
          f"Alpaca bar: {len(both)}; without: {len(no_bar)} {no_bar[:10]}")
    print(f"differences above {DIFF_LIMIT_PCT} %: {len(over)}")
    for t, d, c, x, pct in over:
        print(f"  {t:6} {d}  Finviz {c:>10.4f}  Alpaca {x:>10.4f}  {pct:+.2f} %")
    diffs = sorted(abs((x - c) / c * 100) for _t, _d, c, x in both if c)
    if diffs:
        print(f"  all {len(diffs)}: median {diffs[len(diffs) // 2]:.3f} %, largest {diffs[-1]:.3f} %")
    return 0


# ---------------------------------------------------------------------------------------------------- apply
def apply(a) -> int:
    data, bars = load_bars(a.bars)
    last = dt.date.fromisoformat(data["last"])
    db = Path(a.db)
    now = dt.datetime.fromisoformat(a.now) if a.now else dt.datetime.now(dt.timezone.utc)
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    stored = stored_closes(con)
    rows_for = {(r["ticker"], dt.date.fromisoformat(r["session"])) for r in
                con.execute("SELECT ticker, session FROM price_bars")}
    from company.core.clock import load_calendar
    need = sorted(p for p in needed_pairs(con, last, load_calendar(ROOT)) if p not in stored)
    have = [p for p in need if p in bars and bars[p]["close"] is not None]
    lacking = [p for p in need if p not in have]
    clash = [p for p in have if p in rows_for]                    # a row without a close: never overwritten
    labelled = "close_source" in {r[1] for r in con.execute("PRAGMA table_info(price_bars)")}
    if clash:
        print(f"refused: price_bars rows without a close exist for {clash[:10]}; nothing changed")
        return 1
    run_id = f"{now.astimezone(NY):%Y%m%d}-{secrets.token_hex(3)}"
    iso = now.isoformat()
    by_session: dict[dt.date, list[str]] = defaultdict(list)
    for t, d in have:
        by_session[d].append(t)
    note = (f"c1 Alpaca backfill (owner decision 2026-10-22, D48): {len(have)} closes from {SOURCE} for sessions "
            f"{', '.join(str(d) for d in sorted(by_session))}; bars fetched {data['fetched_at']}")
    try:
        con.execute("INSERT INTO runs (id, kind, trading_date, slot, calibration, started_at, ended_at, status, cohort_key,"
                    " cohort, config_snapshot, cost_usd, finviz_requests, notes) VALUES (?, 'measure', ?, 0, 0, ?, NULL,"
                    " 'running', '', '{}', ?, 0.0, 0, ?)",
                    (run_id, now.astimezone(NY).date().isoformat(), iso,
                     json.dumps({"backfill": {"source": SOURCE, "bars": str(Path(a.bars).name), "first": data["first"],
                                              "last": data["last"]}}), json.dumps([note])))
        con.execute("INSERT INTO run_steps (run_id, step, status, started_at, ended_at, note) VALUES (?, 0, 'done', NULL,"
                    " ?, 'measurement only (Alpaca backfill)')", (run_id, iso))
        for d in sorted(by_session):
            tick = sorted(by_session[d])
            cur = con.execute("INSERT INTO price_captures (run_id, session, source, requested, returned, failed_chunks,"
                              " session_state, captured_at) VALUES (?, ?, ?, ?, ?, '[]', 'alpaca_backfill', ?)",
                              (run_id, d.isoformat(), SOURCE, json.dumps(tick), json.dumps(tick), iso))
            cap = cur.lastrowid
            if labelled:                                        # schema 4: the close says where it came from
                con.executemany("INSERT INTO price_bars (ticker, session, open, high, low, close, prev_close, volume,"
                                " capture_id, close_source) VALUES (?, ?, NULL, NULL, NULL, ?, NULL, NULL, ?, ?)",
                                [(t, d.isoformat(), bars[(t, d)]["close"], cap, SOURCE) for t in tick])
            else:
                con.executemany("INSERT INTO price_bars (ticker, session, open, high, low, close, prev_close, volume,"
                                " capture_id) VALUES (?, ?, NULL, NULL, NULL, ?, NULL, NULL, ?)",
                                [(t, d.isoformat(), bars[(t, d)]["close"], cap) for t in tick])
        con.execute("INSERT INTO run_steps (run_id, step, status, started_at, ended_at, note) VALUES (?, 1, 'done', ?, ?,"
                    " ?)", (run_id, iso, iso, f"{len(have)} closes from {SOURCE}; still without a close: {len(lacking)}"))
        con.commit()
    except sqlite3.Error as e:
        con.rollback()
        print(f"ERROR storing the closes: {e}; nothing changed")
        return 1
    finally:
        con.close()
    measured = run_main_measure(Path(a.main_root), db, now)
    con = sqlite3.connect(db)
    con.execute("PRAGMA foreign_keys=ON")
    end = dt.datetime.now(dt.timezone.utc).isoformat()
    con.execute("INSERT INTO run_steps (run_id, step, status, started_at, ended_at, note) VALUES (?, 2, ?, ?, ?, ?)",
                (run_id, "done" if measured.get("ok") else "failed", iso, end, json.dumps(measured)[:500]))
    con.execute("UPDATE runs SET status = ?, ended_at = ? WHERE id = ?",
                ("completed" if measured.get("ok") else "completed_with_issues", end, run_id))
    con.commit()
    con.close()
    print(json.dumps({"run_id": run_id, "closes_added": len(have),
                      "closes_by_session": {str(d): len(v) for d, v in sorted(by_session.items())},
                      "still_without_close": [f"{t} {d}" for t, d in lacking], "measure": measured}, indent=1))
    return 0 if measured.get("ok") else 1


MEASURE = r"""
import datetime as dt, json, sys
from pathlib import Path
import yaml
from company.core.clock import load_calendar
from company.departments.audit.measure import measure
from company.services.database.engine import Database
root, db_path, now = Path(sys.argv[1]), Path(sys.argv[2]), dt.datetime.fromisoformat(sys.argv[3])
horizons = yaml.safe_load((root / "config" / "company.yaml").read_text(encoding="utf-8"))["horizons"]
db = Database.for_file(db_path)
with db.session() as s:
    counts = measure(s, load_calendar(root), now, horizons)
    s.commit()
db.dispose()
print(json.dumps({"ok": True, "counts": counts, "horizons": horizons}))
"""


def run_main_measure(main_root: Path, db: Path, now: dt.datetime) -> dict:
    """c1's own measurement: main's code, in main's Python (c1's rules, its schema)."""
    py = main_root / ".venv" / "Scripts" / "python.exe"
    out = subprocess.run([str(py), "-c", MEASURE, str(main_root), str(db), now.isoformat()], capture_output=True,
                         text=True, cwd=main_root, timeout=600)
    if out.returncode != 0:
        return {"ok": False, "error": out.stderr.strip().splitlines()[-1][:300] if out.stderr.strip() else "no output"}
    return json.loads(out.stdout.strip().splitlines()[-1])


# ---------------------------------------------------------------------------------------------------- verify
def table_rows(con: sqlite3.Connection, table: str) -> dict:
    info = list(con.execute(f"PRAGMA table_info({table})"))
    cols = [r[1] for r in info]
    pk = [r[1] for r in sorted(info, key=lambda r: r[5]) if r[5]] or cols          # the primary key, else the row
    return {tuple(r[cols.index(k)] for k in pk): dict(zip(cols, r)) for r in con.execute(f"SELECT * FROM {table}")}


def recomputes(con: sqlite3.Connection, o: dict) -> bool:
    """A measured outcome agrees with the stored closes: entry, exit, return, SPY's return and excess."""
    def close(ticker: str, session: str):
        r = con.execute("SELECT close FROM price_bars WHERE ticker = ? AND session = ? AND close IS NOT NULL",
                        (ticker, session)).fetchone()
        return r[0] if r else None
    e, x = close(o["ticker"], o["entry_session"]), close(o["ticker"], o["exit_session"])
    se, sx = close(BENCHMARK, o["entry_session"]), close(BENCHMARK, o["exit_session"])
    if None in (e, x, se, sx, o["ret"], o["spy_return"], o["excess"]):
        return False
    ret, spy = x / e - 1, sx / se - 1
    return all(abs(got - want) < 1e-9 for got, want in ((o["entry_price"], e), (o["exit_price"], x), (o["ret"], ret),
                                                         (o["spy_return"], spy), (o["excess"], ret - spy)))


def verify(a) -> int:
    b, x = ro(Path(a.before)), ro(Path(a.after))
    tables = [r[0] for r in b.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    problems, report = [], {}
    for t in tables:
        rb, rx = table_rows(b, t), table_rows(x, t)
        removed = [k for k in rb if k not in rx]
        changed = [k for k in rb if k in rx and rb[k] != rx[k]]
        added = [k for k in rx if k not in rb]
        report[t] = {"added": len(added), "changed": len(changed), "removed": len(removed)}
        if removed:
            problems.append(f"{t}: {len(removed)} rows removed")
        if changed and t not in ("outcomes",):
            problems.append(f"{t}: {len(changed)} existing rows changed")
        if t == "outcomes":
            bad = [k for k in changed if rb[k]["status"] != "pending"]
            fields = {f for k in changed for f in rb[k] if rb[k][f] != rx[k][f]}
            if bad:
                problems.append(f"outcomes: {len(bad)} final outcomes changed")
            if fields - {"status", "flags", "entry_price", "exit_price", "ret", "spy_return", "excess", "measured_at"}:
                problems.append(f"outcomes: unexpected fields changed {sorted(fields)}")
            report[t]["now"] = dict(Counter(rx[k]["status"] for k in changed))
            report[t]["flags"] = dict(Counter(rx[k]["flags"] for k in changed))
            wrong = [k for k in changed if rx[k]["status"] == "measured" and not recomputes(x, rx[k])]
            if wrong:
                problems.append(f"outcomes: {len(wrong)} measured values differ from the stored closes {wrong[:5]}")
        if t == "price_bars" and added:
            caps = {r["id"] for r in x.execute(f"SELECT id FROM price_captures WHERE source = '{SOURCE}'")}
            alien = [k for k in added if rx[k]["capture_id"] not in caps]
            if alien:
                problems.append(f"price_bars: {len(alien)} added rows not from an Alpaca capture")
            report[t]["fields_set"] = sorted({f for k in added for f, v in rx[k].items() if v is not None} -
                                             {"id", "ticker", "session", "capture_id"})
    b.close()
    x.close()
    print(json.dumps({"tables": {t: v for t, v in report.items() if any(v.get(n) for n in ("added", "changed",
                                                                                           "removed"))},
                      "problems": problems}, indent=1))
    return 1 if problems else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--db", required=True)
    f.add_argument("--env", required=True)
    f.add_argument("--out", required=True)
    f.add_argument("--go", action="store_true")
    c = sub.add_parser("compare")
    c.add_argument("--db", required=True)
    c.add_argument("--bars", required=True)
    p = sub.add_parser("apply")
    p.add_argument("--db", required=True)
    p.add_argument("--bars", required=True)
    p.add_argument("--main-root", required=True)
    p.add_argument("--now")
    v = sub.add_parser("verify")
    v.add_argument("--before", required=True)
    v.add_argument("--after", required=True)
    a = ap.parse_args()
    return {"fetch": fetch, "compare": compare, "apply": apply, "verify": verify}[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())
