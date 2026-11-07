"""`company lab fetch --go`, `company lab study` (D56), `company lab exits` (D58), `company lab filings --go` and
`company lab earnings`, `company lab dilution` (D59), `company lab form4 --go` and `company lab insiders` (D61),
`company lab news --go`, `company lab catalysts`, `company lab replay --go` and `company lab replay-report` (D62)."""
from __future__ import annotations

import datetime as dt
import os
import re
from pathlib import Path
from typing import Any, Callable, Mapping

import yaml

from company.core.clock import NY
from company.core.config import Paths, read_env_file
from company.departments.audit.trades import TradeSettings
from company.departments.risk.rules import RiskSettings
from company.services.news.edgar import Edgar
from company.services.news.settings import NewsSettings
from company.services.prices.alpaca import AlpacaBars, PricesConfig
from company.services.web_log import WebLog

from .data import connect, fetch
from .dilution import dilution_report, run_dilution_study
from .earnings import earnings_report, run_earnings_study
from .exit_grid import check_primary, exit_report, run_exit_study
from .filings import fetch_filings
from .insiders import FIRST_QUARTER, LONG_HOLDS, fetch_form4, insider_report, long_hold_section, run_insider_study
from .catalysts import catalyst_report, run_catalyst_study
from .news import fetch_news, gap_days
from .replay import (CAP_USD, PER_DAY, THREADS, ReplaySummary, fetch_exhibits, load_replay, replay_report, run_analysts,
                     run_ceo, select_events)
from .study import report, run_study, write_trades
from .swing import (easy_to_borrow, has_table, replay_directions, run_etfs, run_small_caps, store_swing_data,
                    swing_report)

DEFAULT_START = dt.date(2024, 1, 1)
DEFAULT_HOLDOUT = dt.date(2025, 7, 1)
FILINGS_SINCE = dt.date(2023, 12, 1)    # a month before the first bars: the first sessions' releases are known
FORM4_FOLDER = ("lab", "form345")       # under data/: SEC's quarterly insider data sets as downloaded


LAB_DB = "lab.db"
QUARTER = re.compile(r"20\d\dq[1-4]")
DB_NAME = re.compile(r"lab[\w-]*\.db")      # another Lab database under data/ (`--db`, e.g. an earlier period)


def lab_db(paths: Paths, name: str = LAB_DB) -> Path:
    if not DB_NAME.fullmatch(name):
        raise ValueError(f"--db must name a Lab database file like lab-2020.db, not {name!r}")
    return paths.data_dir / name


def alpaca_client(paths: Paths, environ: Mapping[str, str] | None) -> AlpacaBars | None:
    read_env_file(paths.env_file)
    settings = PricesConfig.load(paths.root / "config" / "prices.yaml").alpaca
    return AlpacaBars.from_env(settings, environ if environ is not None else os.environ,
                               web_log=WebLog(paths.logs_dir / "web_requests.log"))


NO_ALPACA = "the Alpaca keys are not in .env (APCA_API_KEY_ID, APCA_API_SECRET_KEY); nothing was done"


def fetch_command(paths: Paths, start: dt.date | None, end: dt.date | None, environ: Mapping[str, str] | None = None,
                  client: AlpacaBars | None = None, progress: Callable[[str], None] = print,
                  db: str = LAB_DB) -> tuple[int, list[str]]:
    """Live (Alpaca only): the asset list and the daily bars and splits of the universe into data/lab.db."""
    if client is None:
        client = alpaca_client(paths, environ)
        if client is None:
            return 1, [NO_ALPACA]
    start = start or DEFAULT_START
    end = end or dt.datetime.now(NY).date() - dt.timedelta(days=1)
    conn = connect(lab_db(paths, db))
    try:
        out = fetch(conn, client, start, end, progress=progress)
    finally:
        conn.close()
        client.close()
    lines = [f"lab fetch {start}..{end} into {lab_db(paths, db)}", *out.lines()]
    return (1 if out.chunks_failed else 0), lines


def firm_floor(paths: Paths) -> float:
    """The firm's price floor: the last-close bound of config/finviz_rules.yaml (D43, D57)."""
    cfg = yaml.safe_load((paths.root / "config" / "finviz_rules.yaml").read_text(encoding="utf-8")) or {}
    floor = ((cfg.get("row_bounds") or {}).get("prev_close") or {}).get("min")
    if not isinstance(floor, (int, float)) or floor <= 0:
        raise ValueError(f"config/finviz_rules.yaml has no positive row bound prev_close.min (got {floor!r})")
    return float(floor)


def study_command(paths: Paths, holdout_from: dt.date | None,
                  min_price: float | None = None) -> tuple[int, list[str]]:
    """Offline: the event studies on data/lab.db; the report and the trades go to data/reports/lab/, named by the
    day and the price floor (the firm's unless `min_price` is given)."""
    db = lab_db(paths)
    if not db.exists():
        return 1, [f"{db} does not exist: run `company lab fetch --go` first"]
    if min_price is not None and min_price <= 0:
        return 1, [f"--min-price must be above 0 (got {min_price})"]
    floor = min_price if min_price is not None else firm_floor(paths)
    settings = TradeSettings.load(paths.root / "config" / "measurement.yaml")
    rules = [r.rule() for r in settings.rules]
    holdout_from = holdout_from or DEFAULT_HOLDOUT
    conn = connect(db)
    try:
        result = run_study(conn, rules, settings.costs, min_price=floor)
    finally:
        conn.close()
    folder = paths.data_dir / "reports" / "lab"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = f"{dt.date.today().isoformat()}-floor{floor:g}"
    path = folder / f"study-{stamp}.md"
    path.write_text(report(result, rules, settings.primary_rule, holdout_from), encoding="utf-8")
    trades = folder / f"trades-{stamp}.csv"
    write_trades(trades, result.trades)
    return 0, [f"price floor ${floor:g}", f"report: {path}", f"trades: {trades} ({len(result.trades)} rows)",
               f"sessions {result.first}..{result.last}, symbols {result.counts['symbols']}, universe days "
               f"{result.counts['universe_days']}"]


def exits_command(paths: Paths, holdout_from: dt.date | None,
                  min_price: float | None = None) -> tuple[int, list[str]]:
    """Offline: the exit-rule study on data/lab.db (exit_grid.py); the report goes to data/reports/lab/exits-*.md."""
    db = lab_db(paths)
    if not db.exists():
        return 1, [f"{db} does not exist: run `company lab fetch --go` first"]
    if min_price is not None and min_price <= 0:
        return 1, [f"--min-price must be above 0 (got {min_price})"]
    floor = min_price if min_price is not None else firm_floor(paths)
    settings = TradeSettings.load(paths.root / "config" / "measurement.yaml")
    check_primary(next(r.rule() for r in settings.rules if r.name == settings.primary_rule))
    holdout_from = holdout_from or DEFAULT_HOLDOUT
    conn = connect(db)
    try:
        result = run_exit_study(conn, settings.costs, floor)
    finally:
        conn.close()
    folder = paths.data_dir / "reports" / "lab"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"exits-{dt.date.today().isoformat()}-floor{floor:g}.md"
    path.write_text(exit_report(result, holdout_from), encoding="utf-8")
    return 0, [f"price floor ${floor:g}", f"report: {path}", f"trades {len(result.trades)} (not written: too many)",
               f"sessions {result.first}..{result.last}, symbols {result.counts['symbols']}, universe days "
               f"{result.counts['open_universe_days']}"]


def sec_client(paths: Paths, environ: Mapping[str, str] | None) -> Edgar:
    read_env_file(paths.env_file)
    news = NewsSettings.load(paths.root / "config" / "news.yaml")
    return Edgar.from_env(news.sec, environ if environ is not None else os.environ,
                          paths.data_dir / Path(news.paths.edgar_cache).name,
                          WebLog(paths.logs_dir / Path(news.paths.web_log).name))


def filings_command(paths: Paths, since: dt.date | None = None, environ: Mapping[str, str] | None = None,
                    edgar: Edgar | None = None, progress: Callable[[str], None] = print) -> tuple[int, list[str]]:
    """Live (SEC EDGAR only): the filings of every symbol with bars into data/lab.db (filings.py); resumable."""
    db = lab_db(paths)
    if not db.exists():
        return 1, [f"{db} does not exist: run `company lab fetch --go` first"]
    if edgar is None:
        edgar = sec_client(paths, environ)
    if not edgar.enabled:
        edgar.close()
        return 1, ["SEC EDGAR is off: the contact address is not in .env (SEC_CONTACT_EMAIL); nothing was done"]
    since = since or FILINGS_SINCE
    conn = connect(db)
    try:
        out = fetch_filings(conn, edgar, since, progress=progress)
    finally:
        conn.close()
        edgar.close()
    lines = [f"lab filings since {since} into {db}", *out.lines()]
    return (1 if out.failed or out.refused else 0), lines


def earnings_command(paths: Paths, holdout_from: dt.date | None,
                     min_price: float | None = None) -> tuple[int, list[str]]:
    """Offline: the earnings study on data/lab.db (earnings.py); the report goes to data/reports/lab/earnings-*.md."""
    db = lab_db(paths)
    if not db.exists():
        return 1, [f"{db} does not exist: run `company lab fetch --go` first"]
    if min_price is not None and min_price <= 0:
        return 1, [f"--min-price must be above 0 (got {min_price})"]
    floor = min_price if min_price is not None else firm_floor(paths)
    settings = TradeSettings.load(paths.root / "config" / "measurement.yaml")
    rules = [r.rule() for r in settings.rules]
    holdout_from = holdout_from or DEFAULT_HOLDOUT
    conn = connect(db)
    try:
        result, coverage = run_earnings_study(conn, rules, settings.costs, floor, FILINGS_SINCE)
    except ValueError as e:
        return 1, [str(e)]
    finally:
        conn.close()
    folder = paths.data_dir / "reports" / "lab"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"earnings-{dt.date.today().isoformat()}-floor{floor:g}.md"
    path.write_text(earnings_report(result, coverage, rules, settings.primary_rule, holdout_from, FILINGS_SINCE),
                    encoding="utf-8")
    return 0, [f"price floor ${floor:g}", f"report: {path}",
               f"releases {coverage['releases']}, symbols listed {coverage['symbols_listed']}, not listed "
               f"{coverage['symbols_not_listed']}; trades {len(result.trades)}"]


def dilution_command(paths: Paths, holdout_from: dt.date | None,
                     min_price: float | None = None) -> tuple[int, list[str]]:
    """Offline: the Risk veto's study on data/lab.db (dilution.py); the report goes to data/reports/lab/dilution-*.md."""
    db = lab_db(paths)
    if not db.exists():
        return 1, [f"{db} does not exist: run `company lab fetch --go` first"]
    if min_price is not None and min_price <= 0:
        return 1, [f"--min-price must be above 0 (got {min_price})"]
    floor = min_price if min_price is not None else firm_floor(paths)
    settings = TradeSettings.load(paths.root / "config" / "measurement.yaml")
    risk = RiskSettings.load(paths.root / "config" / "risk.yaml")
    rules = [r.rule() for r in settings.rules if r.name == settings.primary_rule]
    holdout_from = holdout_from or DEFAULT_HOLDOUT
    conn = connect(db)
    try:
        result = run_dilution_study(conn, rules, settings.costs, floor, risk, FILINGS_SINCE)
    except ValueError as e:
        return 1, [str(e)]
    finally:
        conn.close()
    folder = paths.data_dir / "reports" / "lab"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"dilution-{dt.date.today().isoformat()}-floor{floor:g}.md"
    path.write_text(dilution_report(result, risk, settings.primary_rule, holdout_from, FILINGS_SINCE),
                    encoding="utf-8")
    cov = result.coverage
    return 0, [f"price floor ${floor:g}", f"report: {path}",
               "events: " + ", ".join(f"{g} {cov[f'events:{g}']}" for g in ("veto", "warn", "clean", "unknown"))
               + f"; trades {len(result.study.trades)}"]


def form4_command(paths: Paths, environ: Mapping[str, str] | None = None, edgar: Edgar | None = None,
                  today: dt.date | None = None, progress: Callable[[str], None] = print, db_name: str = LAB_DB,
                  first_quarter: str = FIRST_QUARTER) -> tuple[int, list[str]]:
    """Live (SEC only): the quarterly insider data sets into data/lab/form345/ and their purchases into data/lab.db
    (insiders.py); resumable."""
    if not QUARTER.fullmatch(first_quarter):
        return 1, [f"--first-quarter must look like 2019q4 (got {first_quarter!r})"]
    db = lab_db(paths, db_name)
    if not db.exists():
        return 1, [f"{db} does not exist: run `company lab fetch --go` first"]
    if edgar is None:
        edgar = sec_client(paths, environ)
    if not edgar.enabled:
        edgar.close()
        return 1, ["SEC EDGAR is off: the contact address is not in .env (SEC_CONTACT_EMAIL); nothing was done"]
    folder = paths.data_dir.joinpath(*FORM4_FOLDER)
    conn = connect(db)
    try:
        out = fetch_form4(conn, edgar, folder, today or dt.datetime.now(NY).date(), first=first_quarter,
                          progress=progress)
    finally:
        conn.close()
        edgar.close()
    lines = [f"lab form4 into {folder} and {db}", *out.lines()]
    return (1 if out.failed or out.refused else 0), lines


def insiders_command(paths: Paths, holdout_from: dt.date | None,
                     min_price: float | None = None, db_name: str = LAB_DB) -> tuple[int, list[str]]:
    """Offline: the insider study on data/lab.db (insiders.py); the report goes to data/reports/lab/insiders-*.md.
    With another Lab database (`db_name`), the symbols' CIKs come from data/lab.db when that database has none."""
    db = lab_db(paths, db_name)
    if not db.exists():
        return 1, [f"{db} does not exist: run `company lab fetch --go` first"]
    if min_price is not None and min_price <= 0:
        return 1, [f"--min-price must be above 0 (got {min_price})"]
    floor = min_price if min_price is not None else firm_floor(paths)
    settings = TradeSettings.load(paths.root / "config" / "measurement.yaml")
    rules = [r.rule() for r in settings.rules]
    holdout_from = holdout_from or DEFAULT_HOLDOUT
    conn = connect(db)
    ciks = None
    if db_name != LAB_DB and lab_db(paths).exists():
        main = connect(lab_db(paths))
        try:
            ciks = {s: c for s, c in main.execute("SELECT symbol, cik FROM filings_fetched WHERE since = ?",
                                                  (FILINGS_SINCE.isoformat(),))}
        finally:
            main.close()
    try:
        result = run_insider_study(conn, rules, settings.costs, floor, FILINGS_SINCE, ciks)
        long = run_insider_study(conn, list(LONG_HOLDS), settings.costs, floor, FILINGS_SINCE, ciks)
    except ValueError as e:
        return 1, [str(e)]
    finally:
        conn.close()
    folder = paths.data_dir / "reports" / "lab"
    folder.mkdir(parents=True, exist_ok=True)
    stem = "" if db_name == LAB_DB else f"{Path(db_name).stem}-"
    path = folder / f"insiders-{stem}{dt.date.today().isoformat()}-floor{floor:g}.md"
    text = insider_report(result, rules, settings.primary_rule, holdout_from)
    path.write_text(text + "\n".join(long_hold_section(long, holdout_from)), encoding="utf-8")
    c = result.study.counts
    return 0, [f"price floor ${floor:g}", f"report: {path}",
               f"covered {result.cover[0]}..{result.cover[1]}; buys {result.coverage['buys']}; trades: "
               + ", ".join(f"{s} {c[f'{s}:traded']}" for s in ("ins_buy", "ins_buy_100k", "ins_cluster3"))]


def news_command(paths: Paths, since: dt.date | None = None, environ: Mapping[str, str] | None = None,
                 client: Any = None, progress: Callable[[str], None] = print,
                 db_name: str = LAB_DB) -> tuple[int, list[str]]:
    """Live (Alpaca only): the news of every gap session's stocks into data/lab.db (news.py, D62); resumable."""
    db = lab_db(paths, db_name)
    if not db.exists():
        return 1, [f"{db} does not exist: run `company lab fetch --go` first"]
    settings = TradeSettings.load(paths.root / "config" / "measurement.yaml")
    rule = next(r.rule() for r in settings.rules if r.name == settings.primary_rule)
    conn = connect(db)
    try:
        days = gap_days(conn, rule, settings.costs, firm_floor(paths))
        if client is None:
            client = alpaca_client(paths, environ)
            if client is None:
                return 1, [NO_ALPACA]
        out = fetch_news(conn, client, days, since, progress=progress)
    finally:
        conn.close()
        if client is not None:
            client.close()
    return (1 if out.failed else 0), [f"lab news into {db}", *out.lines()]


def catalysts_command(paths: Paths, holdout_from: dt.date | None,
                      min_price: float | None = None, db_name: str = LAB_DB) -> tuple[int, list[str]]:
    """Offline: the catalyst study on data/lab.db (catalysts.py); the report goes to data/reports/lab/catalysts-*.md."""
    db = lab_db(paths, db_name)
    if not db.exists():
        return 1, [f"{db} does not exist: run `company lab fetch --go` first"]
    if min_price is not None and min_price <= 0:
        return 1, [f"--min-price must be above 0 (got {min_price})"]
    floor = min_price if min_price is not None else firm_floor(paths)
    settings = TradeSettings.load(paths.root / "config" / "measurement.yaml")
    rules = [r.rule() for r in settings.rules]
    holdout_from = holdout_from or DEFAULT_HOLDOUT
    conn = connect(db)
    try:
        result = run_catalyst_study(conn, rules, settings.costs, floor)
    except ValueError as e:
        return 1, [str(e)]
    finally:
        conn.close()
    folder = paths.data_dir / "reports" / "lab"
    folder.mkdir(parents=True, exist_ok=True)
    stem = "" if db_name == LAB_DB else f"{Path(db_name).stem}-"
    path = folder / f"catalysts-{stem}{dt.date.today().isoformat()}-floor{floor:g}.md"
    path.write_text(catalyst_report(result, rules, settings.primary_rule, holdout_from), encoding="utf-8")
    cov = result.coverage
    return 0, [f"price floor ${floor:g}", f"report: {path}",
               "gaps: " + ", ".join(f"{g} {cov[f'gaps:{g}']}" for g in ("fresh", "stale", "none", "unknown"))]


class _NoNews:
    """The replay builds no news reader (no browser): the agents get the Lab's inputs."""
    edgar = None

    def close(self) -> None:
        pass


REPLAY_FOLDER = ("lab", "replay")      # under data/: the replay's own company database (its LLM ledger)


def replay_company(paths: Paths, cap_usd: float, provider: Any = None) -> Any:
    """A company built only for its agents and LLM gateway, on its own database, with `cap_usd` as its daily fuse and
    monthly cap (the production cap is not touched: the daily runs' guard never reads this database)."""
    from company.app import Company
    company = Company.build(paths.root, data_dir=paths.data_dir.joinpath(*REPLAY_FOLDER), news=_NoNews(),
                            departments=[], finviz=False, bars=False, provider=provider,
                            env_file=paths.env_file if provider is None else False)
    budget = company.settings.budget.model_copy(update={"daily_fuse_usd": cap_usd, "monthly_cap_usd": cap_usd})
    company.settings = company.settings.model_copy(update={"budget": budget})
    return company


def replay_spend(company: Any) -> dict[str, float]:
    import sqlite3
    path = company.db.sqlite_path
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return {a: float(c or 0) for a, c in conn.execute("SELECT agent, SUM(cost_usd) FROM llm_calls GROUP BY agent")}
    finally:
        conn.close()


def replay_command(paths: Paths, per_day: int = PER_DAY, cap_usd: float = CAP_USD, threads: int = THREADS,
                   environ: Mapping[str, str] | None = None, edgar: Any = None, provider: Any = None,
                   progress: Callable[[str], None] = print) -> tuple[int, list[str]]:
    """Live (SEC EDGAR, Anthropic): the analyst and the CEO replayed on the window's gaps (replay.py, D62); resumable;
    the report goes to data/reports/lab/replay-*.md."""
    db = lab_db(paths)
    if not db.exists():
        return 1, [f"{db} does not exist: run `company lab fetch --go` first"]
    settings = TradeSettings.load(paths.root / "config" / "measurement.yaml")
    rules = [r.rule() for r in settings.rules]
    primary = next(r for r in rules if r.name == settings.primary_rule)
    floor = firm_floor(paths)
    conn = connect(db)
    company = None
    try:
        gaps = run_study(conn, [primary], settings.costs, min_price=floor, setups=("gap_up_open5",))
        events = select_events(gaps.trades, per_day=per_day)
        edgar = edgar or sec_client(paths, environ)
        try:
            ex = fetch_exhibits(conn, edgar, events) if edgar.enabled else None
        finally:
            edgar.close()
        if ex is not None and ex.refused:
            return 1, [f"SEC refused ({ex.refused}); nothing was replayed"]
        progress(f"events {len(events)}; press releases: {ex.stored if ex else 0} stored, "
                 f"{ex.without_exhibit if ex else 0} without EX-99, {ex.failed if ex else 0} failed")
        company = replay_company(paths, cap_usd, provider)
        gateway = company.llm_gateway(False)
        agents = company.agents(company.specs(False), gateway)
        mandate = company.mandate.text()
        out: ReplaySummary = run_analysts(conn, agents["news_analyst"], mandate, events, threads, progress)
        if not out.budget_stop:
            run_ceo(conn, agents["ceo"], mandate, sorted({d for d, _ in events}), out, threads)
        spend = replay_spend(company)
        result = load_replay(conn, rules, settings.costs, floor, settings.primary_rule)
    finally:
        conn.close()
        if company is not None:
            company.db.engine.dispose()
    folder = paths.data_dir / "reports" / "lab"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"replay-{dt.date.today().isoformat()}.md"
    path.write_text(replay_report(result, rules, settings.primary_rule, spend), encoding="utf-8")
    lines = [f"report: {path}",
             f"events {out.events}: {out.assessed} assessed now, {out.skipped} done before, {out.failed} failed, "
             f"{out.no_input} without input; CEO sessions {out.days}: {out.decided} decided, {out.picks} picks",
             f"spend (the replay's ledger): " + ", ".join(f"{a} ${c:.2f}" for a, c in sorted(spend.items())),
             *(["stopped: the replay's cap was reached"] if out.budget_stop else []),
             *(f"error: {e}" for e in out.errors[:20])]
    return (1 if out.failed or out.budget_stop or (ex is not None and ex.failed) else 0), lines


def replay_report_command(paths: Paths) -> tuple[int, list[str]]:
    """Offline: the replay's report again from data/lab.db and the replay's ledger."""
    db = lab_db(paths)
    if not db.exists():
        return 1, [f"{db} does not exist: run `company lab fetch --go` first"]
    settings = TradeSettings.load(paths.root / "config" / "measurement.yaml")
    rules = [r.rule() for r in settings.rules]
    conn = connect(db)
    try:
        result = load_replay(conn, rules, settings.costs, firm_floor(paths), settings.primary_rule)
    finally:
        conn.close()
    ledger = paths.data_dir.joinpath(*REPLAY_FOLDER) / "company.db"
    spend: dict[str, float] = {}
    if ledger.exists():
        import sqlite3
        c = sqlite3.connect(f"file:{ledger.as_posix()}?mode=ro", uri=True)
        try:
            spend = {a: float(x or 0) for a, x in c.execute("SELECT agent, SUM(cost_usd) FROM llm_calls GROUP BY agent")}
        finally:
            c.close()
    folder = paths.data_dir / "reports" / "lab"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"replay-{dt.date.today().isoformat()}.md"
    path.write_text(replay_report(result, rules, settings.primary_rule, spend), encoding="utf-8")
    return 0, [f"report: {path}"]


EARLY_DB = "lab-2020.db"                 # the short-term strategies' first period, 2020-2023 (D62, D65)


def swing_data_command(paths: Paths, environ: Mapping[str, str] | None = None,
                       client: Any = None) -> tuple[int, list[str]]:
    """Live (Alpaca only, D65): today's asset list with its lending flags and SPY's, QQQ's and IWM's daily bars since
    2019 into data/lab.db (swing.py)."""
    db = lab_db(paths)
    if not db.exists():
        return 1, [f"{db} does not exist: run `company lab fetch --go` first"]
    if client is None:
        client = alpaca_client(paths, environ)
        if client is None:
            return 1, [NO_ALPACA]
    end = dt.datetime.now(NY).date() - dt.timedelta(days=1)
    conn = connect(db)
    try:
        lines, requests, errors = store_swing_data(conn, client, end)
    finally:
        conn.close()
        client.close()
    return (1 if errors else 0), [f"lab swing-data into {db}", *lines, f"Alpaca requests {requests}",
                                  *(f"error: {e}" for e in errors[:20])]


def swing_command(paths: Paths, holdout_from: dt.date | None = None,
                  min_price: float | None = None) -> tuple[int, list[str]]:
    """Offline (D65): the short-term strategies on data/lab-2020.db (2020-2023) and data/lab.db (2024 onwards); the
    report goes to data/reports/lab/swing-<date>-floor<price>.md. Exit 0 also when no strategy passes."""
    late_db, early_db = lab_db(paths), lab_db(paths, EARLY_DB)
    for db in (late_db, early_db):
        if not db.exists():
            return 1, [f"{db} does not exist: run `company lab fetch --go` (with `--db {db.name}`) first"]
    if min_price is not None and min_price <= 0:
        return 1, [f"--min-price must be above 0 (got {min_price})"]
    floor = min_price if min_price is not None else firm_floor(paths)
    costs = TradeSettings.load(paths.root / "config" / "measurement.yaml").costs
    holdout_from = holdout_from or DEFAULT_HOLDOUT
    conn = connect(early_db)
    try:
        early = run_small_caps(conn, costs, floor)
    finally:
        conn.close()
    conn = connect(late_db)
    try:
        late = run_small_caps(conn, costs, floor)
        etf = run_etfs(conn, costs) if has_table(conn, "etf_bars") else None
        etb = easy_to_borrow(conn)
        replay = replay_directions(conn)
    finally:
        conn.close()
    text, verdicts = swing_report(early, late, etf, holdout_from, floor, etb, replay)
    folder = paths.data_dir / "reports" / "lab"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"swing-{dt.date.today().isoformat()}-floor{floor:g}.md"
    path.write_text(text, encoding="utf-8")
    lines = [f"price floor ${floor:g}", f"report: {path}"]
    if etf is None:
        lines.append("the ETF strategy was not run: no etf_bars (run `company lab swing-data --go`)")
    lines += [f"{v.strategy}: {'PASSED' if v.passed else 'not passed'} (2020-2023 mean "
              f"{v.a.get('mean', float('nan')) * 100:+.2f} %, 2024 onwards {v.b.get('mean', float('nan')) * 100:+.2f} %, "
              f"years above 0: {v.positive_years})" for v in verdicts]
    return 0, lines
