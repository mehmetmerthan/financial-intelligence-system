"""The insider study (after D60): how has the firm's trade done after a company's directors or officers bought its stock?

- **Data:** SEC's quarterly Insider Transactions Data Sets (the XML part of every Form 3, 4 and 5, flattened into
  tab-separated tables, `{quarter}_form345.zip`, about 8-14 MB each; SEC's page lists the older quarters under
  /files/structureddata/ and, from 2026q2, under /files/datastandardsinnovation/: the fetch tries both, in that
  order, read 2026-11-07). `company lab form4 --go` downloads them through
  services/news/edgar.py (the only module that talks to the SEC; live, SEC only) into data/lab/form345/ and stores
  their purchases in data/lab.db. A quarter is published some weeks after it ends: the latest one not yet published is
  noted, not a failure. A refusal (HTTP 403 / 429) stops the fetch, exit 1.
- **A buy** (fixed before the data was read): a Form 4 (not an amendment) with a non-derivative transaction coded P
  (a purchase), acquired, with shares and price above zero, traded at most 30 calendar days before the filing date
  and not after it, not marked as made under a Rule 10b5-1 plan, by a reporting owner who is a director or an
  officer (10 % owners and others alone are left out). Its value is shares x price, summed over the filing's purchases.
- **Known at an open:** a Form 4 counts as filed on the day it was submitted by 22:00 New York, so one dated before a
  session was public at that session's open. One dated the session itself is used from the next session
  (conservative). A buy is new on the first session after its filing date.
- **Which symbol:** by the issuer's CIK through EDGAR's ticker list (the Lab's filings, filings.py). A symbol not in
  that list (delisted or renamed) or not fetched is matched by the trading symbol in the filing; its gaps count as
  `unknown` in the gap test.
- **Setups** (study.INSIDER_SETUPS), bought at the open of the session a buy is new, as the firm trades (the pre-open
  universe, exits and costs of the other studies):
  - `ins_buy`: any buy new;
  - `ins_buy_100k`: the new buys total $100,000 or more;
  - `ins_cluster3`: a buy new, with 3 or more directors or officers whose buys were filed in the 30 calendar days
    before the session.
  A setup fires for a symbol again only after its previous trade's time exit (more than 5 sessions later), so a run of
  daily filings is one event. Controls: `baseline_open` (a fixed sample of all days) and `gap_up_open5`.
- **Coverage:** a session counts only when the 30 days before it lie inside the quarters fetched. The last quarter's
  last day is left out, because its late filings come in the next quarter's file. Outside the coverage no insider setup
  fires and the gap test counts the gap `unknown`.
- **The tests, fixed before the data was read:**
  - an insider setup is confirmed when its mean net under the primary rule is above zero both before and from the
    holdout day, and its holdout interval is above zero (an edge after costs);
  - the gap test compares gaps of 5 % or more with a buy filed in the 30 days before their open (`recent`) against
    those without (`none`). It is confirmed when recent minus none is above zero in both periods and the holdout
    interval of the difference is above zero.
  The conditions of `ins_buy` (the report's section 4) are for reading, not tests: with about 20 cells, one in 20 can
  look good by chance.
- **Added after sections 1-5 were read** (section 6, exploratory, D61): the same events held 20 and 60 sessions (time
  exits, `LONG_HOLDS`) against `baseline_open`, because insider buying is known to pay over months. Run apart from the
  main study, since a longer horizon would leave the last 60 sessions' events out of every rule. Overlapping 60-session
  trades share the market's moves across neighbouring entry days, so its day-resampled intervals are too narrow.
"""
from __future__ import annotations

import bisect
import csv
import datetime as dt
import io
import sqlite3
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator

from company.departments.audit.exits import Rule
from company.departments.audit.trades import CostSettings
from company.services.news.edgar import EdgarError

from .data import BENCHMARK, symbols_with_bars
from .dilution import contrast
from .exit_grid import bootstrap, interval, mean
from .filings import prepare as prepare_filings
from .study import INSIDER_SETUPS, Features, LabTrade, StudyResult, SymbolInsider, pct, run_study, summary

DATA_SETS = ("/files/structureddata/data/insider-transactions-data-sets/{quarter}_form345.zip",
             "/files/datastandardsinnovation/data/insider-transactions-data-sets/{quarter}_form345.zip")
FIRST_QUARTER = "2023q4"            # the 30 days before the first events (February 2024) are covered
SETUPS = INSIDER_SETUPS + ("gap_up_open5", "baseline_open")
WINDOW = 30                         # calendar days: the cluster's and the gap test's window
STALE = 30                          # calendar days: a purchase traded longer before its filing is left out
LARGE = 100_000.0
CLUSTER = 3
COOLDOWN = 5                        # sessions: the primary rule's time exit
LONG_HOLDS = (Rule("time_20", 20), Rule("time_60", 60))     # section 6 only (exploratory, added after the tests)
MONTHS = {m: i for i, m in enumerate(("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV",
                                      "DEC"), start=1)}
SCHEMA = (
    "CREATE TABLE IF NOT EXISTS insider_filings (accession TEXT PRIMARY KEY, quarter TEXT, filed TEXT, "
    "issuer_cik INTEGER, issuer_symbol TEXT, plan INTEGER)",
    "CREATE TABLE IF NOT EXISTS insider_purchases (accession TEXT, sk TEXT, trans_date TEXT, shares REAL, price REAL, "
    "PRIMARY KEY (accession, sk))",
    "CREATE TABLE IF NOT EXISTS insider_owners (accession TEXT, owner_cik INTEGER, director INTEGER, officer INTEGER, "
    "ten_pct INTEGER, title TEXT, PRIMARY KEY (accession, owner_cik))",
    "CREATE TABLE IF NOT EXISTS insider_quarters (quarter TEXT PRIMARY KEY, form4 INTEGER, filings INTEGER, "
    "purchases INTEGER, malformed INTEGER, done_at TEXT)",
)


def prepare(conn: sqlite3.Connection) -> None:
    for statement in SCHEMA:
        conn.execute(statement)


# ----------------------------------------------------------------------------- quarters
def quarter_of(day: dt.date) -> str:
    return f"{day.year}q{(day.month - 1) // 3 + 1}"


def next_quarter(q: str) -> str:
    year, n = int(q[:4]), int(q[5])
    return f"{year + n // 4}q{n % 4 + 1}"


def quarter_start(q: str) -> dt.date:
    return dt.date(int(q[:4]), 3 * (int(q[5]) - 1) + 1, 1)


def quarter_end(q: str) -> dt.date:
    return quarter_start(next_quarter(q)) - dt.timedelta(days=1)


def quarters(first: str, today: dt.date) -> list[str]:
    """The complete quarters from `first` up to the one before `today`'s."""
    out, q, current = [], first, quarter_of(today)
    while q < current:
        out.append(q)
        q = next_quarter(q)
    return out


def covered(done: list[str]) -> tuple[dt.date, dt.date] | None:
    """(first day, last day) of the quarters fetched without a gap from the first one, the last quarter's last day left
    out (its late filings come in the next quarter's file)."""
    if not done:
        return None
    have, q = set(done), min(done)
    while next_quarter(q) in have:
        q = next_quarter(q)
    return quarter_start(min(done)), quarter_end(q) - dt.timedelta(days=1)


# ----------------------------------------------------------------------------- parsing a data set
def sec_date(value: str) -> dt.date | None:
    """'31-JAN-2024' -> 2024-01-31; None when empty or malformed."""
    try:
        d, m, y = value.strip().split("-")
        return dt.date(int(y), MONTHS[m.upper()], int(d))
    except (ValueError, KeyError):
        return None


def number(value: str) -> float | None:
    try:
        return float(value) if value.strip() else None
    except ValueError:
        return None


def table(z: zipfile.ZipFile, name: str, counts: Counter) -> Iterator[dict[str, str]]:
    """The rows of one tab-separated table; a row with another number of fields than the header is counted, not
    read."""
    with z.open(name) as f:
        reader = csv.reader(io.TextIOWrapper(f, encoding="utf-8", errors="replace", newline=""), delimiter="\t",
                            quoting=csv.QUOTE_NONE)
        head = next(reader, None)
        if head is None:
            counts[f"empty:{name}"] += 1
            return
        for row in reader:
            if len(row) != len(head):
                counts[f"malformed:{name}"] += 1
                continue
            yield dict(zip(head, row))


@dataclass
class ParsedQuarter:
    quarter: str
    filings: list[tuple] = field(default_factory=list)
    purchases: list[tuple] = field(default_factory=list)
    owners: list[tuple] = field(default_factory=list)
    counts: Counter = field(default_factory=Counter)


def parse_quarter(data: bytes, quarter: str) -> ParsedQuarter:
    """The Form 4 filings with a purchase (code P, acquired), their purchases and their reporting owners. The study
    applies the buy's other rules; everything a P row needs to be judged is kept."""
    out = ParsedQuarter(quarter)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        subs: dict[str, tuple] = {}
        for r in table(z, "SUBMISSION.tsv", out.counts):
            if r["DOCUMENT_TYPE"] != "4":
                continue
            out.counts["form4"] += 1
            filed = sec_date(r["FILING_DATE"])
            cik = number(r["ISSUERCIK"])
            if filed is None or cik is None:
                out.counts["form4_unreadable"] += 1
                continue
            subs[r["ACCESSION_NUMBER"]] = (filed.isoformat(), int(cik), r["ISSUERTRADINGSYMBOL"].strip().upper(),
                                           int(r.get("AFF10B5ONE", "").strip().lower() in ("1", "true")))
        for r in table(z, "NONDERIV_TRANS.tsv", out.counts):
            acc = r["ACCESSION_NUMBER"]
            if acc not in subs or r["TRANS_CODE"] != "P" or r["TRANS_ACQUIRED_DISP_CD"] != "A":
                continue
            day = sec_date(r["TRANS_DATE"])
            out.purchases.append((acc, r["NONDERIV_TRANS_SK"], day.isoformat() if day else None,
                                  number(r["TRANS_SHARES"]), number(r["TRANS_PRICEPERSHARE"])))
        with_purchase = {p[0] for p in out.purchases}
        for r in table(z, "REPORTINGOWNER.tsv", out.counts):
            acc = r["ACCESSION_NUMBER"]
            if acc not in with_purchase:
                continue
            roles = {x.strip() for x in r["RPTOWNER_RELATIONSHIP"].split(",")}
            owner = number(r["RPTOWNERCIK"])
            out.owners.append((acc, int(owner) if owner is not None else None, int("Director" in roles),
                               int("Officer" in roles), int("TenPercentOwner" in roles), r["RPTOWNER_TITLE"].strip()))
    out.filings = [(acc, quarter, *subs[acc]) for acc in sorted(with_purchase)]
    return out


def store(conn: sqlite3.Connection, parsed: ParsedQuarter) -> None:
    prepare(conn)
    conn.executemany("INSERT OR REPLACE INTO insider_filings VALUES (?, ?, ?, ?, ?, ?)", parsed.filings)
    conn.executemany("INSERT OR REPLACE INTO insider_purchases VALUES (?, ?, ?, ?, ?)", parsed.purchases)
    conn.executemany("INSERT OR REPLACE INTO insider_owners VALUES (?, ?, ?, ?, ?, ?)", parsed.owners)
    malformed = sum(v for k, v in parsed.counts.items() if k.startswith("malformed:"))
    conn.execute("INSERT OR REPLACE INTO insider_quarters VALUES (?, ?, ?, ?, ?, ?)",
                 (parsed.quarter, parsed.counts["form4"], len(parsed.filings), len(parsed.purchases), malformed,
                  dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")))
    conn.commit()


# ----------------------------------------------------------------------------- the fetch
@dataclass
class Form4Summary:
    quarters: int = 0
    skipped: int = 0                      # stored by an earlier run
    downloaded: int = 0
    parsed: int = 0
    failed: int = 0
    requests: int = 0
    filings: int = 0
    purchases: int = 0
    malformed: int = 0
    unpublished: str = ""
    refused: str = ""
    errors: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        return [f"quarters {self.quarters}: {self.parsed} stored ({self.downloaded} downloaded), {self.skipped} "
                f"already stored, {self.failed} failed (retried by the next run)",
                f"Form 4 filings with a purchase {self.filings}, purchases {self.purchases}, malformed rows "
                f"{self.malformed}; SEC requests {self.requests}",
                *([f"{self.unpublished}: not published yet (HTTP 404); the next run tries again"]
                  if self.unpublished else []),
                *([f"stopped: SEC refused ({self.refused})"] if self.refused else []),
                *[f"error: {e}" for e in self.errors[:20]]]


def fetch_form4(conn: sqlite3.Connection, edgar: Any, folder: Path, today: dt.date, first: str = FIRST_QUARTER,
                progress: Callable[[str], None] = lambda _: None) -> Form4Summary:
    """Every complete quarter's data set from `first`: downloaded once into `folder`, parsed into the Lab's tables;
    resumable (a stored quarter is skipped, a downloaded one is parsed from its file)."""
    prepare(conn)
    out = Form4Summary()
    wanted = quarters(first, today)
    out.quarters = len(wanted)
    done = {q for (q,) in conn.execute("SELECT quarter FROM insider_quarters")}
    folder.mkdir(parents=True, exist_ok=True)
    for q in wanted:
        if q in done:
            out.skipped += 1
            continue
        path = folder / f"{q}_form345.zip"
        if not path.exists():
            data, error = None, None
            for where in DATA_SETS:
                try:
                    out.requests += 1
                    data = edgar.download(where.format(quarter=q))
                    break
                except EdgarError as e:
                    error = e
                    if edgar.refused or e.status != 404:
                        break
            if edgar.refused:
                out.refused = edgar.refused
                break
            if data is None:
                if error is not None and error.status == 404 and q == wanted[-1]:
                    out.unpublished = q
                    continue
                out.failed += 1
                out.errors.append(f"{q}: {error}" + (" (in neither folder)" if error is not None and
                                                     error.status == 404 else ""))
                continue
            part = path.with_suffix(".part")
            part.write_bytes(data)
            part.replace(path)
            out.downloaded += 1
            progress(f"{q}: downloaded {len(data) / 1e6:.1f} MB")
        try:
            parsed = parse_quarter(path.read_bytes(), q)
        except (zipfile.BadZipFile, KeyError) as e:
            out.failed += 1
            out.errors.append(f"{q}: unreadable data set {path.name} ({type(e).__name__}: {e}); moved to .bad, the "
                              "next run downloads it again")
            path.replace(path.with_suffix(".bad"))
            continue
        store(conn, parsed)
        out.parsed += 1
        out.filings += len(parsed.filings)
        out.purchases += len(parsed.purchases)
        out.malformed += sum(v for k, v in parsed.counts.items() if k.startswith("malformed:"))
    return out


# ----------------------------------------------------------------------------- the study
@dataclass(frozen=True)
class Buy:
    filed: dt.date
    value: float
    buyers: frozenset                     # the directors' and officers' CIKs
    officer: bool                         # an officer among them


@dataclass(frozen=True)
class EventInfo:
    value: float                          # the buys new on the session
    buyers30: int                         # directors and officers with buys filed in the 30 days before it
    officer: bool                         # an officer among the new buyers


def load_buys(conn: Any, counts: Counter) -> tuple[dict[int, list[Buy]], dict[str, list[Buy]]]:
    """The buys (the module's rules), by the issuer's CIK and by the trading symbol in the filing."""
    owners: dict[str, list[tuple]] = defaultdict(list)
    for acc, cik, director, officer in conn.execute(
            "SELECT accession, owner_cik, director, officer FROM insider_owners"):
        owners[acc].append((cik, director, officer))
    purchases: dict[str, list[tuple]] = defaultdict(list)
    for acc, day, shares, price in conn.execute("SELECT accession, trans_date, shares, price FROM insider_purchases"):
        purchases[acc].append((day, shares, price))
    by_cik: dict[int, list[Buy]] = defaultdict(list)
    by_symbol: dict[str, list[Buy]] = defaultdict(list)
    for acc, filed, cik, symbol, plan in conn.execute(
            "SELECT accession, filed, issuer_cik, issuer_symbol, plan FROM insider_filings"):
        counts["filings_with_a_purchase"] += 1
        if plan:
            counts["left_out:10b5-1_plan"] += 1
            continue
        insiders = [o for o in owners.get(acc, []) if o[0] is not None and (o[1] or o[2])]
        if not insiders:
            counts["left_out:no_director_or_officer"] += 1
            continue
        day = dt.date.fromisoformat(filed)
        value = 0.0
        for trans, shares, price in purchases.get(acc, []):
            if not shares or not price or shares <= 0 or price <= 0 or not trans:
                counts["purchases_left_out:no_shares_or_price"] += 1
                continue
            traded = dt.date.fromisoformat(trans)
            if not day - dt.timedelta(days=STALE) <= traded <= day:
                counts["purchases_left_out:stale_or_after_filing"] += 1
                continue
            value += shares * price
        if value <= 0:
            counts["left_out:no_purchase_kept"] += 1
            continue
        buy = Buy(day, value, frozenset(o[0] for o in insiders), any(o[2] for o in insiders))
        counts["buys"] += 1
        by_cik[cik].append(buy)
        if symbol:
            by_symbol[symbol].append(buy)
    return by_cik, by_symbol


@dataclass
class SymbolBuys:
    known: bool
    filed: list[dt.date]                  # sorted
    events: dict[dt.date, frozenset]
    info: dict[dt.date, EventInfo]


def in_coverage(day: dt.date, cover: tuple[dt.date, dt.date]) -> bool:
    return day - dt.timedelta(days=WINDOW) >= cover[0] and day - dt.timedelta(days=1) <= cover[1]


def events_for(buys: list[Buy], known: bool, sessions: list[dt.date], cover: tuple[dt.date, dt.date],
               counts: Counter) -> SymbolBuys:
    buys = sorted(buys, key=lambda b: b.filed)
    filed = [b.filed for b in buys]
    new: dict[int, list[Buy]] = defaultdict(list)
    for b in buys:
        k = bisect.bisect_right(sessions, b.filed)
        if k < len(sessions):
            new[k].append(b)
    out = SymbolBuys(known, filed, {}, {})
    last = {s: -COOLDOWN - 1 for s in INSIDER_SETUPS}
    for k in sorted(new):
        day = sessions[k]
        if not in_coverage(day, cover):
            counts["buy_sessions:outside_coverage"] += 1
            continue
        fresh = new[k]
        lo = bisect.bisect_left(filed, day - dt.timedelta(days=WINDOW))
        hi = bisect.bisect_left(filed, day)
        buyers30 = frozenset().union(*(b.buyers for b in buys[lo:hi]))
        value = sum(b.value for b in fresh)
        hit = {"ins_buy"} | ({"ins_buy_100k"} if value >= LARGE else set()) | (
            {"ins_cluster3"} if len(buyers30) >= CLUSTER else set())
        fired = frozenset(s for s in hit if k - last[s] > COOLDOWN)
        counts["buy_sessions"] += 1
        counts["buy_sessions:cooldown"] += len(hit - fired)
        for s in fired:
            last[s] = k
        if fired:
            out.events[day] = fired
            out.info[day] = EventInfo(value, len(buyers30), any(b.officer for b in fresh))
    return out


def recent_group(buys: SymbolBuys | None, day: dt.date, cover: tuple[dt.date, dt.date]) -> str:
    """The gap test's group at `day`'s open: a buy filed in the 30 days before (`recent`), none, or `unknown`."""
    if buys is None or not buys.known or not in_coverage(day, cover):
        return "unknown"
    lo = bisect.bisect_left(buys.filed, day - dt.timedelta(days=WINDOW))
    return "recent" if lo < len(buys.filed) and buys.filed[lo] < day else "none"


@dataclass
class InsiderResult:
    study: StudyResult
    cover: tuple[dt.date, dt.date]
    quarters: list[str]
    info: dict = field(default_factory=dict)          # (symbol, signal) -> EventInfo
    groups: dict = field(default_factory=dict)        # (symbol, signal) of a gap -> recent | none | unknown
    coverage: Counter = field(default_factory=Counter)


def run_insider_study(conn: Any, rules: list[Rule], costs: CostSettings, min_price: float,
                      since: dt.date, ciks: dict[str, int | None] | None = None) -> InsiderResult:
    """`ciks`: symbol -> CIK when the database has no filings of its own (another period's Lab database)."""
    prepare(conn)
    prepare_filings(conn)
    done = [q for (q,) in conn.execute("SELECT quarter FROM insider_quarters ORDER BY quarter")]
    cover = covered(done)
    if cover is None:
        raise ValueError("data/lab.db has no insider data sets yet: run `company lab form4 --go` first")
    fetched = {s: cik for s, cik in conn.execute("SELECT symbol, cik FROM filings_fetched WHERE since = ?",
                                                 (since.isoformat(),))} or dict(ciks or {})
    if not fetched:
        raise ValueError("data/lab.db has no SEC filings yet (the symbols' CIKs): run `company lab filings --go` first")
    sessions = sorted(dt.date.fromisoformat(r[0]) for r in conn.execute(
        "SELECT day FROM bars WHERE symbol = ? AND o IS NOT NULL AND c IS NOT NULL", (BENCHMARK,)))
    coverage: Counter = Counter()
    by_cik, by_symbol = load_buys(conn, coverage)
    per_symbol: dict[str, SymbolBuys] = {}
    for symbol in symbols_with_bars(conn):
        if symbol == BENCHMARK:
            continue
        cik = fetched.get(symbol)
        if cik is not None:
            coverage["symbols_by_cik"] += 1
            buys = by_cik.get(cik, [])
        else:
            coverage["symbols_by_ticker"] += 1
            buys = by_symbol.get(symbol, [])
            coverage["symbols_by_ticker_with_buys"] += bool(buys)
        per_symbol[symbol] = events_for(buys, cik is not None, sessions, cover, coverage)
    insiders = {s: SymbolInsider(b.known, b.events) for s, b in per_symbol.items()}
    study = run_study(conn, rules, costs, min_price=min_price, setups=SETUPS, insiders=insiders)
    out = InsiderResult(study=study, cover=cover, quarters=done, coverage=coverage)
    for t in study.trades:
        key = (t.symbol, t.signal)
        if t.setup in INSIDER_SETUPS:
            out.info[key] = per_symbol[t.symbol].info[t.signal]
        elif t.setup == "gap_up_open5" and key not in out.groups:
            out.groups[key] = recent_group(per_symbol.get(t.symbol), t.signal, cover)
            coverage[f"gaps:{out.groups[key]}"] += 1
    return out


# ----------------------------------------------------------------------------- the verdicts
def setup_verdict(trades: list[LabTrade], holdout_from: dt.date) -> dict[str, Any]:
    before = [t.net for t in trades if t.entry < holdout_from]
    after = [(t.entry, t.net) for t in trades if t.entry >= holdout_from]
    lo, hi = bootstrap(after)
    mb, mh = mean(before), mean([x for _, x in after])
    return {"before": mb, "holdout": mh, "low": lo, "high": hi, "confirmed": mb > 0 and mh > 0 and lo > 0}


def gap_verdict(result: InsiderResult, primary: str, holdout_from: dt.date) -> dict[str, Any]:
    trades = [t for t in result.study.trades if t.setup == "gap_up_open5" and t.rule == primary]
    out: dict[str, Any] = {}
    for period, keep in (("before", lambda t: t.entry < holdout_from), ("holdout", lambda t: t.entry >= holdout_from)):
        items = [(t.entry, result.groups.get((t.symbol, t.signal), "unknown"), t.net) for t in trades if keep(t)]
        out[period] = {"recent": sum(x[1] == "recent" for x in items), "none": sum(x[1] == "none" for x in items),
                       "diff": contrast(items, {"recent"}, {"none"})}
    b, h = out["before"]["diff"], out["holdout"]["diff"]
    out["confirmed"] = b[0] > 0 and h[0] > 0 and h[1] > 0
    return out


# ----------------------------------------------------------------------------- the report
Cell = Callable[[EventInfo, Features, LabTrade], bool]
CONDITIONS: dict[str, list[tuple[str, Cell]]] = {
    "value of the new buys": [
        ("under $50,000", lambda i, f, t: i.value < 50_000),
        ("$50,000-250,000", lambda i, f, t: 50_000 <= i.value < 250_000),
        ("$250,000 or more", lambda i, f, t: i.value >= 250_000)],
    "buyers in the 30 days before": [
        ("1", lambda i, f, t: i.buyers30 <= 1), ("2", lambda i, f, t: i.buyers30 == 2),
        ("3 or more", lambda i, f, t: i.buyers30 >= 3)],
    "an officer among the new buyers": [
        ("yes", lambda i, f, t: i.officer), ("no (directors only)", lambda i, f, t: not i.officer)],
    "20 sessions before": [
        ("down 15 % or more", lambda i, f, t: f.prior is not None and f.prior <= -0.15),
        ("between", lambda i, f, t: f.prior is not None and -0.15 < f.prior < 0.15),
        ("up 15 % or more", lambda i, f, t: f.prior is not None and f.prior >= 0.15)],
    "market (SPY vs its 50-session average)": [
        ("above", lambda i, f, t: f.spy_up is True), ("below", lambda i, f, t: f.spy_up is False)],
    "entry price": [
        ("under $10", lambda i, f, t: t.entry_open < 10), ("$10-20", lambda i, f, t: 10 <= t.entry_open < 20),
        ("$20 or more", lambda i, f, t: t.entry_open >= 20)],
    "the open against the previous close": [
        ("down 2 % or more", lambda i, f, t: f.gap <= -0.02), ("within 2 %", lambda i, f, t: abs(f.gap) < 0.02),
        ("up 2 % or more", lambda i, f, t: f.gap >= 0.02)],
}
GAP_GROUPS = ("recent", "none", "unknown")


def insider_report(result: InsiderResult, rules: list[Rule], primary: str, holdout_from: dt.date) -> str:
    study, cov = result.study, result.coverage
    before = lambda t: t.entry < holdout_from                      # noqa: E731
    after = lambda t: t.entry >= holdout_from                      # noqa: E731
    periods = (("all", lambda t: True), (f"before {holdout_from}", before),
               (f"from {holdout_from} (holdout)", after))
    by: dict[tuple[str, str], list[LabTrade]] = defaultdict(list)
    for t in study.trades:
        by[(t.setup, t.rule)].append(t)
    c = study.counts
    lines = [f"# Lab: the firm's trade after insiders bought ({dt.date.today()})", "",
             f"Data: Alpaca daily bars (raw, SIP), {study.first} to {study.last}, {c['symbols']} symbols with bars "
             f"(D56); SEC's insider data sets {result.quarters[0]} to {result.quarters[-1]} (Forms 3, 4, 5), covering "
             f"filings {result.cover[0]} to {result.cover[1]}: sessions after {result.cover[1] + dt.timedelta(days=1)} "
             "have no insider events and their gaps are `unknown`.",
             f"Buys: {cov['buys']} of {cov['filings_with_a_purchase']} Form 4 filings with a purchase; left out "
             f"{cov['left_out:10b5-1_plan']} under a 10b5-1 plan, {cov['left_out:no_director_or_officer']} without a "
             f"director or officer among the owners, {cov['left_out:no_purchase_kept']} with no purchase kept "
             f"(purchases left out: {cov['purchases_left_out:stale_or_after_filing']} traded more than {STALE} days "
             f"before the filing or after it, {cov['purchases_left_out:no_shares_or_price']} without shares or price).",
             f"Symbols: {cov['symbols_by_cik']} matched by the issuer's CIK (EDGAR's ticker list), "
             f"{cov['symbols_by_ticker']} by the filing's trading symbol (not in that list: delisted, renamed or not "
             f"fetched; {cov['symbols_by_ticker_with_buys']} of them with buys). Sessions with a new buy: "
             f"{cov['buy_sessions']}, {cov['buy_sessions:outside_coverage']} more outside the coverage; setup hits "
             f"skipped inside a previous trade's 5 sessions: {cov['buy_sessions:cooldown']}.",
             f"Universe per day, from what was known before its open: previous close >= ${study.min_price:g}, "
             "20-session average volume >= 200,000, 20-session average dollar volume <= $100 million. Entry at the "
             "open of the first session after the Form 4's filing date; exits and costs as in config/measurement.yaml "
             "(assumed costs); returns net of costs. The definitions, setups and tests were fixed before the data "
             "was read.", "",
             "Counts per setup: " + "; ".join(
                 f"{s}: traded {c[f'{s}:traded']}, split excluded {c[f'{s}:split_excluded']}, no entry "
                 f"{c[f'{s}:no_entry']}, too recent {c[f'{s}:incomplete']}" for s in SETUPS), ""]

    lines += [f"## 1. The setups under the primary rule ({primary})", "",
              "| Setup | Period | Trades | Days | Mean net | 95 % interval | Median | Win rate | vs SPY | Avg cost | "
              "Stop / target / time / last close |", "|" + "---|" * 11]
    for s in SETUPS:
        for label, keep in periods:
            m = summary([t for t in by[(s, primary)] if keep(t)])
            if not m["n"]:
                continue
            e = m["exits"]
            lines.append(f"| {s} | {label} | {m['n']} | {m['days']} | {pct(m['mean'])} | {interval(m['low'], m['high'])}"
                         f" | {pct(m['median'])} | {m['win'] * 100:.0f} % | {pct(m['excess'])} | {pct(m['cost'])} | "
                         f"{e['stop'] * 100:.0f} / {e['target'] * 100:.0f} / {e['time'] * 100:.0f} / "
                         f"{e['last_close'] * 100:.0f} % |")
    lines.append("")

    lines += ["## 2. Against a random day and under the other rules", "",
              "Setup minus `baseline_open` under the primary rule (both from the same resampled days):", "",
              "| Setup | Period | Difference | 95 % interval |", "|---|---|---|---|"]
    for s in INSIDER_SETUPS:
        for label, keep in periods[1:]:
            items = [(t.entry, "setup", t.net) for t in by[(s, primary)] if keep(t)] + [
                (t.entry, "base", t.net) for t in by[("baseline_open", primary)] if keep(t)]
            d = contrast(items, {"setup"}, {"base"})
            lines.append(f"| {s} | {label} | {pct(d[0])} | {interval(d[1], d[2])} |")
    lines += ["", "Mean net per trade under every rule:", "",
              f"| Setup | Rule | All | Before {holdout_from} | Holdout | Holdout 95 % interval |", "|" + "---|" * 6]
    for s in SETUPS:
        for r in rules:
            trades = by[(s, r.name)]
            if not trades:
                continue
            lo, hi = bootstrap([(t.entry, t.net) for t in trades if after(t)])
            lines.append(f"| {s} | {r.name}{' (primary)' if r.name == primary else ''} | "
                         f"{pct(mean([t.net for t in trades]))} | {pct(mean([t.net for t in trades if before(t)]))} | "
                         f"{pct(mean([t.net for t in trades if after(t)]))} | {interval(lo, hi)} |")
    lines.append("")

    v = gap_verdict(result, primary, holdout_from)
    lines += ["## 3. The gap test: gaps of 5 % or more with a buy filed in the 30 days before their open", "",
              "| Group | Period | Trades | Days | Mean net | 95 % interval | Win rate |", "|" + "---|" * 7]
    for g in GAP_GROUPS:
        for label, keep in periods:
            m = summary([t for t in by[("gap_up_open5", primary)]
                         if result.groups.get((t.symbol, t.signal), "unknown") == g and keep(t)])
            if m["n"]:
                lines.append(f"| {g} | {label} | {m['n']} | {m['days']} | {pct(m['mean'])} | "
                             f"{interval(m['low'], m['high'])} | {m['win'] * 100:.0f} % |")
    lines += ["", "| Period | Recent | None | Recent minus none | 95 % interval |", "|---|---|---|---|---|"]
    for period, label in (("before", f"before {holdout_from}"), ("holdout", f"from {holdout_from} (holdout)")):
        p = v[period]
        lines.append(f"| {label} | {p['recent']} | {p['none']} | {pct(p['diff'][0])} | "
                     f"{interval(p['diff'][1], p['diff'][2])} |")
    lines.append("")

    promising = []
    lines += ["## 4. ins_buy by condition (primary rule; for reading, not tests)", "",
              f"| Condition | Value | Trades | Mean net, all | Before {holdout_from} | Holdout | Holdout 95 % interval | "
              "Win rate |", "|" + "---|" * 8]
    trades = by[("ins_buy", primary)]
    for name, cells in CONDITIONS.items():
        for value, test in cells:
            sel = [t for t in trades if test(result.info[(t.symbol, t.signal)],
                                             study.features[(t.symbol, t.signal)], t)]
            if not sel:
                continue
            ins = [t.net for t in sel if before(t)]
            out = [(t.entry, t.net) for t in sel if after(t)]
            lo, hi = bootstrap(out)
            mi, mo = mean(ins), mean([x for _, x in out])
            lines.append(f"| {name} | {value} | {len(sel)} | {pct(mean([t.net for t in sel]))} | {pct(mi)} | "
                         f"{pct(mo)} | {interval(lo, hi)} | {sum(t.net > 0 for t in sel) / len(sel) * 100:.0f} % |")
            if mi > 0 and mo > 0:
                promising.append(f"{name}: {value} ({len(sel)} trades; before {pct(mi)}, holdout {pct(mo)}, "
                                 f"interval {interval(lo, hi)})")
    lines.append("")

    confirmed = [s for s in INSIDER_SETUPS if setup_verdict(by[(s, primary)], holdout_from)["confirmed"]]
    lines += ["## 5. What holds up", "",
              "Insider setups confirmed (above zero before and on the holdout, holdout interval above zero): "
              + (", ".join(confirmed) if confirmed else "none") + ".",
              "The gap test (recent minus none above zero in both periods, holdout interval above zero): "
              + ("confirmed" if v["confirmed"] else "not confirmed") + ".",
              "Conditions of ins_buy above zero in both periods (worth watching, not a rule): "
              + ("; ".join(promising) if promising else "none") + ".", "",
              "Read with care: the costs are assumptions; a stop fills at its price; a Form 4 dated the session itself "
              "is used only from the next session, so some buys enter a day late; insider buying is known to pay over "
              "months, and these trades last at most 10 sessions.", ""]
    return "\n".join(lines)


def long_hold_section(result: InsiderResult, holdout_from: dt.date) -> list[str]:
    """Section 6 (exploratory, added after sections 1-5 were read, D61): `result` from the LONG_HOLDS rules."""
    by: dict[tuple[str, str], list[LabTrade]] = defaultdict(list)
    for t in result.study.trades:
        by[(t.setup, t.rule)].append(t)
    lines = ["## 6. Exploratory, added after sections 1-5 were read: held 20 and 60 sessions", "",
             "Time exits only, entry and costs as above; the difference to `baseline_open` from the same resampled "
             "days. Not a test: chosen after the results were seen, and overlapping trades share the market's moves, "
             "so the intervals are too narrow.", "",
             "The last column resamples whole calendar months of entries instead of days, the fairer interval for "
             "overlapping 60-session trades (the out-of-sample test of D62).", "",
             "| Setup | Rule | Period | Trades | Mean net | Minus baseline_open | 95 % interval | 95 % interval, months |",
             "|" + "---|" * 8]
    for s in INSIDER_SETUPS:
        for r in LONG_HOLDS:
            for label, keep in (("all", lambda t: True), (f"before {holdout_from}", lambda t: t.entry < holdout_from),
                                (f"from {holdout_from} (holdout)", lambda t: t.entry >= holdout_from)):
                sel = [t for t in by[(s, r.name)] if keep(t)]
                if not sel:
                    continue
                items = [(t.entry, "setup", t.net) for t in sel] + [
                    (t.entry, "base", t.net) for t in by[("baseline_open", r.name)] if keep(t)]
                d = contrast(items, {"setup"}, {"base"})
                m = contrast([((day.year, day.month), g, x) for day, g, x in items], {"setup"}, {"base"})
                lines.append(f"| {s} | {r.name} | {label} | {len(sel)} | {pct(mean([t.net for t in sel]))} | "
                             f"{pct(d[0])} | {interval(d[1], d[2])} | {interval(m[1], m[2])} |")
    return lines + [""]
