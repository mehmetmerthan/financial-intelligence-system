"""`company lab fetch --go`, `company lab study` (D56), `company lab exits` (D58), `company lab filings --go` and
`company lab earnings`, `company lab dilution` (D59), `company lab form4 --go` and `company lab insiders`."""
from __future__ import annotations

import datetime as dt
import os
from pathlib import Path
from typing import Callable, Mapping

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
from .insiders import LONG_HOLDS, fetch_form4, insider_report, long_hold_section, run_insider_study
from .study import report, run_study, write_trades

DEFAULT_START = dt.date(2024, 1, 1)
DEFAULT_HOLDOUT = dt.date(2025, 7, 1)
FILINGS_SINCE = dt.date(2023, 12, 1)    # a month before the first bars: the first sessions' releases are known
FORM4_FOLDER = ("lab", "form345")       # under data/: SEC's quarterly insider data sets as downloaded


def lab_db(paths: Paths) -> Path:
    return paths.data_dir / "lab.db"


def fetch_command(paths: Paths, start: dt.date | None, end: dt.date | None, environ: Mapping[str, str] | None = None,
                  client: AlpacaBars | None = None, progress: Callable[[str], None] = print) -> tuple[int, list[str]]:
    """Live (Alpaca only): the asset list and the daily bars and splits of the universe into data/lab.db."""
    if client is None:
        read_env_file(paths.env_file)
        settings = PricesConfig.load(paths.root / "config" / "prices.yaml").alpaca
        client = AlpacaBars.from_env(settings, environ if environ is not None else os.environ,
                                     web_log=WebLog(paths.logs_dir / "web_requests.log"))
        if client is None:
            return 1, ["the Alpaca keys are not in .env (APCA_API_KEY_ID, APCA_API_SECRET_KEY); nothing was done"]
    start = start or DEFAULT_START
    end = end or dt.datetime.now(NY).date() - dt.timedelta(days=1)
    conn = connect(lab_db(paths))
    try:
        out = fetch(conn, client, start, end, progress=progress)
    finally:
        conn.close()
        client.close()
    lines = [f"lab fetch {start}..{end} into {lab_db(paths)}", *out.lines()]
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
                  today: dt.date | None = None, progress: Callable[[str], None] = print) -> tuple[int, list[str]]:
    """Live (SEC only): the quarterly insider data sets into data/lab/form345/ and their purchases into data/lab.db
    (insiders.py); resumable."""
    db = lab_db(paths)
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
        out = fetch_form4(conn, edgar, folder, today or dt.datetime.now(NY).date(), progress=progress)
    finally:
        conn.close()
        edgar.close()
    lines = [f"lab form4 into {folder} and {db}", *out.lines()]
    return (1 if out.failed or out.refused else 0), lines


def insiders_command(paths: Paths, holdout_from: dt.date | None,
                     min_price: float | None = None) -> tuple[int, list[str]]:
    """Offline: the insider study on data/lab.db (insiders.py); the report goes to data/reports/lab/insiders-*.md."""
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
        result = run_insider_study(conn, rules, settings.costs, floor, FILINGS_SINCE)
        long = run_insider_study(conn, list(LONG_HOLDS), settings.costs, floor, FILINGS_SINCE)
    except ValueError as e:
        return 1, [str(e)]
    finally:
        conn.close()
    folder = paths.data_dir / "reports" / "lab"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"insiders-{dt.date.today().isoformat()}-floor{floor:g}.md"
    text = insider_report(result, rules, settings.primary_rule, holdout_from)
    path.write_text(text + "\n".join(long_hold_section(long, holdout_from)), encoding="utf-8")
    c = result.study.counts
    return 0, [f"price floor ${floor:g}", f"report: {path}",
               f"covered {result.cover[0]}..{result.cover[1]}; buys {result.coverage['buys']}; trades: "
               + ", ".join(f"{s} {c[f'{s}:traded']}" for s in ("ins_buy", "ins_buy_100k", "ins_cluster3"))]
