"""Database engine, sessions, schema version and backups.

Selected by a URL (config/company.yaml); v0 uses SQLite in data/ (decision D28). The schema version lives in
`PRAGMA user_version`. A database of an older version is brought up to date only by an additive migration listed
in MIGRATIONS (new columns; no row or column is removed); any other version is refused instead of being guessed at.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, sessionmaker

from .tables import Base

SCHEMA_VERSION = 4          # 2 (2026-10-10): rejected_note on decisions; screens' row counts. 3: pricing_case.
                            # 4 (2026-10-16, D46/D47): news texts, open-based outcomes, price sources
# version -> SQL that brings it to version + 1, additive only (new columns; the new tables come from create_all)
MIGRATIONS = {
    2: ["ALTER TABLE assessments ADD COLUMN pricing_case VARCHAR(16) NOT NULL DEFAULT ''"],
    3: ["ALTER TABLE price_bars ADD COLUMN open_source VARCHAR(32) NOT NULL DEFAULT ''",
        "ALTER TABLE price_bars ADD COLUMN close_source VARCHAR(32) NOT NULL DEFAULT ''",
        "ALTER TABLE price_bars ADD COLUMN alpaca_close FLOAT",
        "ALTER TABLE price_bars ADD COLUMN close_diff_pct FLOAT",
        "ALTER TABLE price_bars ADD COLUMN close_check VARCHAR(16) NOT NULL DEFAULT ''",
        # every close stored before schema 4 is a Finviz Prev Close (D30): label it, change no value
        "UPDATE price_bars SET close_source = 'finviz.prev_close' WHERE close IS NOT NULL"],
}
BACKUP_NAME = re.compile(r"^company-(\d{4}-\d{2}-\d{2})\.db$")


def _sqlite_pragmas(dbapi_conn, _record) -> None:
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA foreign_keys=ON")
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA busy_timeout=10000")
    cur.close()


class Database:
    def __init__(self, url: str) -> None:
        self.url = url
        self.engine: Engine = create_engine(url)
        if self.engine.dialect.name == "sqlite":
            event.listen(self.engine, "connect", _sqlite_pragmas)
        self._session = sessionmaker(self.engine, expire_on_commit=False)

    @classmethod
    def for_file(cls, path: Path) -> "Database":
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        return cls(f"sqlite:///{path.resolve().as_posix()}")

    @property
    def sqlite_path(self) -> Path | None:
        u = make_url(self.url)
        return Path(u.database) if u.get_backend_name() == "sqlite" and u.database else None

    def create_schema(self) -> None:
        """Create missing tables; migrate an older version additively; refuse any other version."""
        with self.engine.begin() as c:
            version = c.exec_driver_sql("PRAGMA user_version").scalar() if self.engine.dialect.name == "sqlite" else 0
            if version not in (0, SCHEMA_VERSION) and version not in MIGRATIONS:
                raise RuntimeError(f"{self.url}: schema version {version}, this code expects {SCHEMA_VERSION}; "
                                   "migrate the database first")
            while version in MIGRATIONS:
                for statement in MIGRATIONS[version]:
                    c.exec_driver_sql(statement)
                version += 1
                c.exec_driver_sql(f"PRAGMA user_version = {version}")
        Base.metadata.create_all(self.engine)
        if self.engine.dialect.name == "sqlite":
            with self.engine.begin() as c:
                c.exec_driver_sql(f"PRAGMA user_version = {SCHEMA_VERSION}")

    @contextmanager
    def session(self) -> Iterator[Session]:
        s = self._session()
        try:
            yield s
            s.commit()
        except BaseException:
            s.rollback()
            raise
        finally:
            s.close()

    def backup_to(self, dest: Path) -> Path:
        """Consistent copy of the SQLite file (WAL checkpoint, then the sqlite3 backup API)."""
        src_path = self.sqlite_path
        if src_path is None:
            raise RuntimeError(f"backups are implemented for SQLite only, not {self.url}")
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with self.engine.begin() as c:
            c.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")
        tmp = dest.with_suffix(dest.suffix + ".tmp")
        src, dst = sqlite3.connect(src_path), sqlite3.connect(tmp)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        os.replace(tmp, dest)
        return dest

    def dispose(self) -> None:
        self.engine.dispose()


def backup_daily(db: Database, backups_dir: Path, day: dt.date, keep: int = 14) -> tuple[Path, list[Path]]:
    """One backup per New York date (a rerun overwrites that day's file); keep the newest `keep` dates.

    Returns (backup path, removed old backups)."""
    if keep < 1:
        raise ValueError("keep must be >= 1")
    path = db.backup_to(Path(backups_dir) / f"company-{day.isoformat()}.db")
    dated = sorted((m.group(1), p) for p in Path(backups_dir).iterdir() if (m := BACKUP_NAME.match(p.name)))
    removed = [p for _, p in dated[:-keep]]
    for p in removed:
        p.unlink()
    return path, removed
