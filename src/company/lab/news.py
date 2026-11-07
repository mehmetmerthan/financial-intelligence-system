"""The Lab's news headlines (D62): Alpaca's news items tagged with the gap stocks of each session, from the 7 days
before that session's open, for the catalyst study (catalysts.py) and the analyst replay (replay.py).

- **Which sessions and symbols:** every gap of 5 % or more at the open in the pre-open universe (study.py's
  `gap_up_open5`, the firm's trade, D58), at the firm's price floor.
- **The window:** the 7 calendar days before the session's 09:30 New York open, the analyst's "recent news" (prompt
  v5); the catalyst study narrows it to what came after the previous session's close.
- **What is kept:** each item once (its id) with its headline, creation and update time, source, author, summary,
  content and URL, and every symbol it is tagged with. Alpaca's content is a short summary or empty (D53).
- **Resumable:** a session is marked done when its items are stored; a rerun skips it. A failed chunk leaves the
  session not done (retried by the next run) and is named in the summary, exit 1.
- Live, Alpaca's market-data host only (services/prices/alpaca.py, the only module that talks to Alpaca).
"""
from __future__ import annotations

import datetime as dt
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable

from company.core.clock import NY
from company.departments.audit.exits import Rule
from company.departments.audit.trades import CostSettings

from .study import run_study

WINDOW_DAYS = 7
OPEN = dt.time(9, 30)
SCHEMA = (
    "CREATE TABLE IF NOT EXISTS news_items (id INTEGER PRIMARY KEY, created_at TEXT, updated_at TEXT, headline TEXT, "
    "summary TEXT, content TEXT, source TEXT, author TEXT, url TEXT)",
    "CREATE TABLE IF NOT EXISTS news_symbols (id INTEGER, symbol TEXT, PRIMARY KEY (id, symbol))",
    "CREATE INDEX IF NOT EXISTS news_symbols_symbol ON news_symbols (symbol)",
    "CREATE TABLE IF NOT EXISTS news_days (day TEXT PRIMARY KEY, symbols INTEGER, items INTEGER, requests INTEGER, "
    "done_at TEXT)",
)


def prepare(conn: sqlite3.Connection) -> None:
    for statement in SCHEMA:
        conn.execute(statement)


def open_at(day: dt.date) -> dt.datetime:
    return dt.datetime.combine(day, OPEN, tzinfo=NY)


def gap_days(conn: Any, rule: Rule, costs: CostSettings, min_price: float) -> dict[dt.date, set[str]]:
    """Session -> the symbols that opened 5 % or more up in the pre-open universe (traded or not)."""
    study = run_study(conn, [rule], costs, min_price=min_price, setups=("gap_up_open5",))
    out: dict[dt.date, set[str]] = defaultdict(set)
    for t in study.trades:
        out[t.signal].add(t.symbol)
    return out


@dataclass
class NewsSummary:
    days: int = 0
    skipped: int = 0
    fetched: int = 0
    failed: int = 0
    items: int = 0
    requests: int = 0
    errors: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        return [f"sessions with gaps {self.days}: {self.fetched} fetched, {self.skipped} already done, {self.failed} "
                "failed (retried by the next run)",
                f"news items stored {self.items}; Alpaca requests {self.requests}",
                *[f"error: {e}" for e in self.errors[:20]]]


def fetch_news(conn: sqlite3.Connection, client: Any, days: dict[dt.date, set[str]], since: dt.date | None = None,
               progress: Callable[[str], None] = lambda _: None) -> NewsSummary:
    prepare(conn)
    out = NewsSummary()
    wanted = sorted(d for d in days if since is None or d >= since)
    out.days = len(wanted)
    done = {r[0] for r in conn.execute("SELECT day FROM news_days")}
    for n, day in enumerate(wanted, start=1):
        if n % 50 == 0:
            progress(f"{n}/{len(wanted)} sessions; {out.requests} requests; {out.items} items")
        if day.isoformat() in done:
            out.skipped += 1
            continue
        end = open_at(day)
        items, used, errors = client.news(days[day], end - dt.timedelta(days=WINDOW_DAYS), end)
        out.requests += used
        conn.executemany("INSERT OR REPLACE INTO news_items VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         [(i.id, i.created_at.isoformat(), i.updated_at.isoformat() if i.updated_at else None,
                           i.headline, i.summary, i.content, i.source, i.author, i.url) for i in items])
        conn.executemany("INSERT OR IGNORE INTO news_symbols VALUES (?, ?)",
                         [(i.id, s) for i in items for s in i.symbols])
        if errors:
            out.failed += 1
            out.errors += [f"{day}: {e}" for e in errors]
            conn.commit()
            continue
        conn.execute("INSERT OR REPLACE INTO news_days VALUES (?, ?, ?, ?, ?)",
                     (day.isoformat(), len(days[day]), len(items), used,
                      dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")))
        conn.commit()
        out.fetched += 1
        out.items += len(items)
    return out


@dataclass(frozen=True)
class Headline:
    id: int
    created_at: dt.datetime
    headline: str
    source: str
    summary: str
    content: str
    url: str
    symbols: tuple[str, ...]


def load_headlines(conn: Any) -> tuple[dict[str, list[Headline]], set[dt.date]]:
    """Symbol -> its news items, oldest first; and the sessions whose news was fetched (done)."""
    prepare(conn)
    tags: dict[int, list[str]] = defaultdict(list)
    for i, s in conn.execute("SELECT id, symbol FROM news_symbols"):
        tags[i].append(s)
    out: dict[str, list[Headline]] = defaultdict(list)
    for i, created, headline, source, summary, content, url in conn.execute(
            "SELECT id, created_at, headline, source, summary, content, url FROM news_items"):
        h = Headline(i, dt.datetime.fromisoformat(created), headline or "", source or "", summary or "",
                     content or "", url or "", tuple(sorted(tags.get(i, []))))
        for s in h.symbols:
            out[s].append(h)
    for s in out:
        out[s].sort(key=lambda h: (h.created_at, h.id))
    done = {dt.date.fromisoformat(r[0]) for r in conn.execute("SELECT day FROM news_days")}
    return out, done
