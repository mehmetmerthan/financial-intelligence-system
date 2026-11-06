"""`company lab fetch --go`, `company lab study` (D56) and `company lab exits`."""
from __future__ import annotations

import datetime as dt
import os
from pathlib import Path
from typing import Callable, Mapping

import yaml

from company.core.clock import NY
from company.core.config import Paths, read_env_file
from company.departments.audit.trades import TradeSettings
from company.services.prices.alpaca import AlpacaBars, PricesConfig
from company.services.web_log import WebLog

from .data import connect, fetch
from .exit_grid import check_primary, exit_report, run_exit_study
from .study import report, run_study, write_trades

DEFAULT_START = dt.date(2024, 1, 1)
DEFAULT_HOLDOUT = dt.date(2025, 7, 1)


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
