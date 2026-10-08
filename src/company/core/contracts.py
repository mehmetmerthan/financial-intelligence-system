"""Payload contracts of every message type on the board.

They live in core, not in a department, because a message is read by other departments (decision D19: departments
never import each other). Each build stage adds the contracts of the steps it builds.
"""
from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict

from .message import message_type

StepStatus = Literal["pending", "running", "done", "failed", "skipped", "late", "blocked", "budget_reached"]
RunKind = Literal["daily", "measure", "dryrun"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


@message_type("run.started")
class RunStarted(Contract):
    kind: RunKind
    target_session: dt.date
    slot: bool                   # True when this run owns the target session's once-per-day slot
    cohort_key: str
    calibration: bool = False


@message_type("run.completed")
class RunCompleted(Contract):
    status: str
    steps: dict[str, StepStatus]
    notes: list[str] = []
