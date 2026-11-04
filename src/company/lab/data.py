"""The Lab's data (D56): the universe from Alpaca's asset list (active and delisted symbols), raw daily bars and splits
in data/lab.db (plain sqlite3: bulk writes). The fetch is resumable: a chunk of symbols is marked done only when every
request of it answered; a rerun skips done chunks and repeats the rest.

Universe (rules of thumb, stated in the report): US equities on NYSE, NASDAQ, NYSE American or OTC, plain symbols of
1-5 letters, and no fund, trust, warrant, right, unit, note, preferred or SPAC (by name). OTC is in because the asset
list gives each symbol's current exchange: a stock delisted from NASDAQ is listed as OTC (16,267 of 19,133 inactive
symbols on 2026-11-05, among them former NASDAQ names), and leaving them out would be survivorship bias. The SIP feed
has exchange trades only, so a pink-sheet-only name adds few bars, and the study's daily price and volume limits apply
to every name.
"""
from __future__ import annotations

import datetime as dt
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

EXCHANGES = frozenset({"NYSE", "NASDAQ", "AMEX", "OTC"})
SYMBOL = re.compile(r"[A-Z]{1,5}")
EXCLUDED_NAME = re.compile(r"\b(ETFs?|ETNs?|Funds?|Trust|Warrants?|Rights?|Units?|Acquisition|Notes?|Preferred|"
                           r"Debentures?|Depositary Preferred)\b", re.I)
BENCHMARK = "SPY"
CHUNK = 200                          # symbols per stored chunk (the client splits them into its own requests)

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS assets (symbol TEXT, status TEXT, name TEXT, exchange TEXT, asset_class TEXT, "
    "tradable INTEGER, eligible INTEGER, PRIMARY KEY (symbol, status))",
    "CREATE TABLE IF NOT EXISTS bars (symbol TEXT, day TEXT, o REAL, h REAL, l REAL, c REAL, v REAL, "
    "PRIMARY KEY (symbol, day)) WITHOUT ROWID",
    "CREATE TABLE IF NOT EXISTS splits (symbol TEXT, ex_date TEXT, kind TEXT, old_rate REAL, new_rate REAL, "
    "PRIMARY KEY (symbol, ex_date, kind))",
    "CREATE TABLE IF NOT EXISTS fetched (symbol TEXT, start TEXT, end TEXT, bars INTEGER, done_at TEXT, "
    "PRIMARY KEY (symbol, start, end))",
    "CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)",
)


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.execute("PRAGMA journal_mode=WAL")
    for statement in SCHEMA:
        conn.execute(statement)
    return conn


def eligible(asset: Any) -> bool:
    return (asset.asset_class == "us_equity" and asset.exchange in EXCHANGES and bool(SYMBOL.fullmatch(asset.symbol))
            and not EXCLUDED_NAME.search(asset.name or ""))


@dataclass
class FetchSummary:
    assets: dict[str, int] = field(default_factory=dict)       # status -> count
    eligible: int = 0
    symbols_done: int = 0
    symbols_skipped: int = 0                  # fetched by an earlier run for the same start..end
    chunks_failed: int = 0
    bars: int = 0
    splits: int = 0
    requests: int = 0
    errors: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        return [f"assets: {self.assets}; eligible symbols {self.eligible}",
                f"symbols: {self.symbols_done} fetched, {self.symbols_skipped} already done; {self.chunks_failed} "
                f"chunks failed (fetched again by the next run)",
                f"stored: {self.bars} bars, {self.splits} splits; Alpaca requests {self.requests}",
                *[f"error: {e}" for e in self.errors[:20]]]


def fetch(conn: sqlite3.Connection, client: Any, start: dt.date, end: dt.date,
          progress: Callable[[str], None] = lambda _: None) -> FetchSummary:
    """Assets (2 requests), then raw daily bars and splits of every eligible symbol and SPY for start..end."""
    out = FetchSummary()
    universe: set[str] = set()
    for status in ("active", "inactive"):
        assets, used = client.assets(status)
        out.requests += used
        out.assets[status] = len(assets)
        conn.executemany("INSERT OR REPLACE INTO assets VALUES (?, ?, ?, ?, ?, ?, ?)",
                         [(a.symbol, status, a.name, a.exchange, a.asset_class, int(a.tradable), int(eligible(a)))
                          for a in assets])
        universe |= {a.symbol for a in assets if eligible(a)}
    conn.execute("INSERT OR REPLACE INTO meta VALUES ('assets_at', ?)", (dt.datetime.now(dt.timezone.utc).isoformat(),))
    conn.commit()
    out.eligible = len(universe)
    symbols = sorted(universe | {BENCHMARK})
    done = {r[0] for r in conn.execute("SELECT symbol FROM fetched WHERE start = ? AND end = ?",
                                       (start.isoformat(), end.isoformat()))}
    todo = [s for s in symbols if s not in done]
    out.symbols_skipped = len(symbols) - len(todo)
    chunks = [todo[i:i + CHUNK] for i in range(0, len(todo), CHUNK)]
    for n, chunk in enumerate(chunks, 1):
        got = client.daily_bars(chunk, start, end)
        splits, used, split_errors = client.splits(chunk, start, end)
        out.requests += got.requests + used
        rows = [(b.ticker, b.session.isoformat(), b.open, b.high, b.low, b.close, b.volume)
                for b in got.bars.values()]
        conn.executemany("INSERT OR REPLACE INTO bars VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        conn.executemany("INSERT OR REPLACE INTO splits VALUES (?, ?, ?, ?, ?)",
                         [(s.ticker, s.ex_date.isoformat(), s.kind, s.old_rate, s.new_rate) for s in splits])
        out.bars += len(rows)
        out.splits += len(splits)
        errors = got.errors + split_errors
        if errors:
            out.chunks_failed += 1
            out.errors += [f"chunk {chunk[0]}-{chunk[-1]}: {e}" for e in errors]
        else:
            per = {s: 0 for s in chunk}
            for r in rows:
                per[r[0]] = per.get(r[0], 0) + 1
            stamp = dt.datetime.now(dt.timezone.utc).isoformat()
            conn.executemany("INSERT OR REPLACE INTO fetched VALUES (?, ?, ?, ?, ?)",
                             [(s, start.isoformat(), end.isoformat(), per[s], stamp) for s in chunk])
            out.symbols_done += len(chunk)
        conn.commit()
        progress(f"chunk {n}/{len(chunks)} ({chunk[0]}-{chunk[-1]}): {len(rows)} bars, {len(splits)} splits"
                 + (f", {len(errors)} errors" if errors else ""))
    return out


def symbols_with_bars(conn: sqlite3.Connection) -> list[str]:
    return [r[0] for r in conn.execute("SELECT DISTINCT symbol FROM bars ORDER BY symbol")]


def bars_of(conn: sqlite3.Connection, symbol: str) -> list[tuple[str, float, float, float, float, float]]:
    return conn.execute("SELECT day, o, h, l, c, v FROM bars WHERE symbol = ? ORDER BY day", (symbol,)).fetchall()


def splits_by_symbol(conn: sqlite3.Connection) -> dict[str, list[dt.date]]:
    out: dict[str, list[dt.date]] = {}
    for symbol, ex in conn.execute("SELECT symbol, ex_date FROM splits"):
        out.setdefault(symbol, []).append(dt.date.fromisoformat(ex))
    return out
