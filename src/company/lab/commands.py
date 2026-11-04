"""`company lab fetch --go` and `company lab study` (D56)."""
from __future__ import annotations

import datetime as dt
import os
from pathlib import Path
from typing import Callable, Mapping

from company.core.clock import NY
from company.core.config import Paths, read_env_file
from company.departments.audit.trades import TradeSettings
from company.services.prices.alpaca import AlpacaBars, PricesConfig
from company.services.web_log import WebLog

from .data import connect, fetch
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


def study_command(paths: Paths, holdout_from: dt.date | None) -> tuple[int, list[str]]:
    """Offline: the event studies on data/lab.db; the report and the trades go to data/reports/lab/."""
    db = lab_db(paths)
    if not db.exists():
        return 1, [f"{db} does not exist: run `company lab fetch --go` first"]
    settings = TradeSettings.load(paths.root / "config" / "measurement.yaml")
    rules = [r.rule() for r in settings.rules]
    holdout_from = holdout_from or DEFAULT_HOLDOUT
    conn = connect(db)
    try:
        result = run_study(conn, rules, settings.costs)
    finally:
        conn.close()
    folder = paths.data_dir / "reports" / "lab"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = dt.date.today().isoformat()
    path = folder / f"study-{stamp}.md"
    path.write_text(report(result, rules, settings.primary_rule, holdout_from), encoding="utf-8")
    trades = folder / f"trades-{stamp}.csv"
    write_trades(trades, result.trades)
    return 0, [f"report: {path}", f"trades: {trades} ({len(result.trades)} rows)",
               f"sessions {result.first}..{result.last}, symbols {result.counts['symbols']}, universe days "
               f"{result.counts['universe_days']}"]
