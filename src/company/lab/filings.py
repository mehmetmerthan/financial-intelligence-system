"""The Lab's SEC filings (the earnings study, after D58): the filings of every symbol with bars in data/lab.db, from
EDGAR's submissions JSON through `services/news/edgar.py` (the only module that talks to the SEC; live, SEC only).

- **Which symbols:** EDGAR's ticker list holds today's tickers only. A symbol that is not in it (delisted or renamed) is
  recorded as not listed, with no filings, and the study counts its events apart (survivorship, issue v).
- **What is kept:** 8-K (with item numbers and the acceptance time), 10-Q, 10-K, S-1, S-3, F-1, F-3 and 424B forms
  (and their amendments) filed on or after `since`. The 8-K item 2.02 dates the earnings releases, the 10-Q / 10-K tell
  a US filer, and the offering forms are kept for a later dilution study (the Risk veto's evidence, D55).
- **Resumable:** a symbol is marked done when its filings are stored. A rerun skips done symbols and retries the
  failed ones. Symbols sharing a CIK (share classes) are fetched once.
- **A refusal stops the fetch:** HTTP 403 or 429 ends the run, exit 1 (the EDGAR rule of 2026-10-27).
"""
from __future__ import annotations

import datetime as dt
import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any, Callable

from company.services.news.edgar import EdgarError

from .data import BENCHMARK, symbols_with_bars

KEEP = re.compile(r"(8-K|10-Q|10-K|S-1|S-3|F-1|F-3|424B[1-8])(/A)?")
SCHEMA = (
    "CREATE TABLE IF NOT EXISTS filings (symbol TEXT, cik INTEGER, accession TEXT, form TEXT, filed TEXT, "
    "report_date TEXT, accepted TEXT, items TEXT, PRIMARY KEY (symbol, accession))",
    "CREATE TABLE IF NOT EXISTS filings_fetched (symbol TEXT, since TEXT, cik INTEGER, filings INTEGER, done_at TEXT, "
    "note TEXT, PRIMARY KEY (symbol, since))",
)
COMMIT_EVERY = 50
PROGRESS_EVERY = 250
NOT_LISTED = "not in EDGAR's current ticker list"


def prepare(conn: sqlite3.Connection) -> None:
    for statement in SCHEMA:
        conn.execute(statement)


@dataclass
class FilingsSummary:
    symbols: int = 0
    skipped: int = 0                      # done by an earlier run
    fetched: int = 0
    shared: int = 0                       # a CIK already fetched for another symbol (a share class)
    not_listed: int = 0
    failed: int = 0
    filings: int = 0
    requests: int = 0
    refused: str = ""
    errors: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        return [f"symbols with bars {self.symbols}: {self.fetched} fetched, {self.shared} sharing a fetched CIK, "
                f"{self.not_listed} not in EDGAR's ticker list, {self.skipped} already done, {self.failed} failed "
                f"(retried by the next run)",
                f"stored {self.filings} filings; SEC requests {self.requests}",
                *([f"stopped: SEC refused ({self.refused})"] if self.refused else []),
                *[f"error: {e}" for e in self.errors[:20]]]


def fetch_filings(conn: sqlite3.Connection, edgar: Any, since: dt.date,
                  progress: Callable[[str], None] = lambda _: None) -> FilingsSummary:
    prepare(conn)
    out = FilingsSummary()
    symbols = [s for s in symbols_with_bars(conn) if s != BENCHMARK]
    out.symbols = len(symbols)
    done = {r[0] for r in conn.execute("SELECT symbol FROM filings_fetched WHERE since = ?", (since.isoformat(),))}
    first_of: dict[int, str] = {r[1]: r[0] for r in conn.execute(
        "SELECT symbol, cik FROM filings_fetched WHERE since = ? AND cik IS NOT NULL", (since.isoformat(),))}
    tickers, used = edgar.ticker_map()
    out.requests += used
    now = lambda: dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")     # noqa: E731
    for n, symbol in enumerate(symbols, start=1):
        if n % PROGRESS_EVERY == 0:
            progress(f"{n}/{len(symbols)} symbols; {out.requests} requests; {out.failed} failed")
        if symbol in done:
            out.skipped += 1
            continue
        hit = tickers.get(symbol)
        if hit is None:
            conn.execute("INSERT OR REPLACE INTO filings_fetched VALUES (?, ?, NULL, 0, ?, ?)",
                         (symbol, since.isoformat(), now(), NOT_LISTED))
            out.not_listed += 1
            continue
        cik = hit[0]
        if cik in first_of:
            conn.execute("INSERT OR REPLACE INTO filings SELECT ?, cik, accession, form, filed, report_date, accepted, "
                         "items FROM filings WHERE symbol = ?", (symbol, first_of[cik]))
            count = conn.execute("SELECT COUNT(*) FROM filings WHERE symbol = ?", (symbol,)).fetchone()[0]
            conn.execute("INSERT OR REPLACE INTO filings_fetched VALUES (?, ?, ?, ?, ?, ?)",
                         (symbol, since.isoformat(), cik, count, now(), f"shares CIK {cik} with {first_of[cik]}"))
            out.shared += 1
            continue
        try:
            rows, used = edgar.history(cik, since)
            out.requests += used
        except EdgarError as e:
            out.failed += 1
            out.errors.append(f"{symbol} (CIK {cik}): {e}")
            if edgar.refused:
                out.refused = edgar.refused
                break
            continue
        keep = [f for f in rows if KEEP.fullmatch(f.form)]
        conn.executemany("INSERT OR REPLACE INTO filings VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                         [(symbol, cik, f.accession, f.form, f.filed.isoformat(),
                           f.report_date.isoformat() if f.report_date else None,
                           f.accepted.isoformat() if f.accepted else None, ",".join(f.items)) for f in keep])
        conn.execute("INSERT OR REPLACE INTO filings_fetched VALUES (?, ?, ?, ?, ?, ?)",
                     (symbol, since.isoformat(), cik, len(keep), now(), ""))
        first_of[cik] = symbol
        out.fetched += 1
        out.filings += len(keep)
        if out.fetched % COMMIT_EVERY == 0:
            conn.commit()
    conn.commit()
    return out
