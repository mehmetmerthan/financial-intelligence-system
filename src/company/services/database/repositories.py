"""Repositories: the only place that builds queries on the tables. Every method works in the caller's session,
so a department can write its rows and publish its message in one transaction."""
from __future__ import annotations

import datetime as dt
import hashlib
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from .tables import BlobRow, RunRow, RunStepRow

TERMINAL_STEP_STATUSES = frozenset({"done", "failed", "skipped", "late", "blocked", "budget_reached"})


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class Blobs:
    @staticmethod
    def put(s: Session, text: str) -> str:
        """Store `text` once under its hash. The insert ignores a row another writer stored meanwhile (the same
        content, since the key is its hash), so parallel callers (the Lab's replay, D62) never collide."""
        h = sha256_text(text)
        if s.get(BlobRow, h) is None:
            name = s.get_bind().dialect.name
            if name in ("sqlite", "postgresql"):
                insert = (sqlite if name == "sqlite" else postgresql).insert
                s.execute(insert(BlobRow).values(sha256=h, text=text).on_conflict_do_nothing(index_elements=["sha256"]))
            else:
                s.add(BlobRow(sha256=h, text=text))
                s.flush()
        return h

    @staticmethod
    def get(s: Session, sha256: str) -> str:
        row = s.get(BlobRow, sha256)
        if row is None:
            raise KeyError(f"blob {sha256} not found")
        return row.text


class Runs:
    @staticmethod
    def create(s: Session, *, id: str, kind: str, trading_date: dt.date | None, slot: bool, started_at: dt.datetime,
               status: str = "running", calibration: bool = False, cohort_key: str = "",
               cohort: dict[str, Any] | None = None, config_snapshot: dict[str, Any] | None = None) -> RunRow:
        row = RunRow(id=id, kind=kind, trading_date=trading_date, slot=slot, calibration=calibration,
                     started_at=started_at, status=status, cohort_key=cohort_key, cohort=cohort or {},
                     config_snapshot=config_snapshot or {}, notes=[])
        s.add(row)
        s.flush()                       # the partial unique index on (trading_date WHERE slot) fails here
        return row

    @staticmethod
    def get(s: Session, run_id: str) -> RunRow:
        row = s.get(RunRow, run_id)
        if row is None:
            raise KeyError(f"run {run_id} not found")
        return row

    @staticmethod
    def slot_holder(s: Session, trading_date: dt.date) -> RunRow | None:
        return s.scalars(select(RunRow).where(RunRow.trading_date == trading_date, RunRow.slot.is_(True))).first()

    @staticmethod
    def recent(s: Session, limit: int = 10) -> list[RunRow]:
        return list(s.scalars(select(RunRow).order_by(RunRow.started_at.desc()).limit(limit)))

    @staticmethod
    def add_note(s: Session, run_id: str, note: str) -> None:
        row = Runs.get(s, run_id)
        row.notes = [*row.notes, note]

    @staticmethod
    def set_step(s: Session, run_id: str, step: int, status: str, at: dt.datetime, note: str = "") -> RunStepRow:
        row = s.scalars(select(RunStepRow).where(RunStepRow.run_id == run_id, RunStepRow.step == step)).first()
        if row is None:
            row = RunStepRow(run_id=run_id, step=step, status=status, note=note)
            s.add(row)
        row.status = status
        if note:
            row.note = note
        if status == "running":
            row.started_at, row.ended_at = at, None
        elif status in TERMINAL_STEP_STATUSES:
            row.ended_at = at
        s.flush()
        return row

    @staticmethod
    def steps(s: Session, run_id: str) -> dict[int, RunStepRow]:
        return {r.step: r for r in s.scalars(select(RunStepRow).where(RunStepRow.run_id == run_id))}


def cohort_labels(s: Session) -> dict[str, str]:
    """Cohort key -> c1, c2, ... in order of first appearance among daily runs (decision D35; dry runs live in their
    own database, where their runs count)."""
    keys = s.scalars(select(RunRow.cohort_key).where(RunRow.kind.in_(("daily", "dryrun")), RunRow.cohort_key != "")
                     .order_by(RunRow.started_at))
    labels: dict[str, str] = {}
    for k in keys:
        labels.setdefault(k, f"c{len(labels) + 1}")
    return labels
