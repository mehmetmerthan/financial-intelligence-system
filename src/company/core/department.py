"""Department interface and the run context handed to every handler (docs/01-architecture.md §6.2).

A department declares the message types it subscribes to and publishes. It never imports another department; it
reads messages from the board and publishes its own through `RunContext.transaction()`, which writes the message and
the department's domain rows in one database transaction.
"""
from __future__ import annotations

import datetime as dt
from abc import ABC, abstractmethod
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, ClassVar, Iterator, Optional

from pydantic import BaseModel
from sqlalchemy.orm import Session

from company.services.database.repositories import Runs

from .message import Message

if TYPE_CHECKING:
    from company.services.database.engine import Database
    from company.services.finviz.normalize import MarketCalendar

    from .board import Board
    from .clock import Clock


class Department(ABC):
    name: ClassVar[str]
    subscribes_to: ClassVar[tuple[str, ...]]
    publishes: ClassVar[tuple[str, ...]]

    @abstractmethod
    def handle(self, message: Message, ctx: "RunContext") -> None:
        """React to one message; publish results with ctx.transaction(). Raise on failure (never swallow)."""


@dataclass
class Transaction:
    session: Session
    ctx: "RunContext"
    author: str

    def publish(self, payload: BaseModel, subject: str = "") -> Message:
        msg = Message.new(payload, author=self.author, run_id=self.ctx.run_id, created_at=self.ctx.clock.now(),
                          subject=subject)
        return self.ctx.board.publish(self.session, msg)


@dataclass(frozen=True)
class RunPlan:
    """Fixed for one run: the target session, its cutoffs and deadlines, and the budget hold-backs (D36, D37)."""
    target_session: dt.date
    open_at: dt.datetime                   # regular-session open of the target session
    analyst_cutoff: dt.datetime            # steps 3-4: no call starts at or after this
    decision_cutoff: dt.datetime           # step 5: no call starts at or after this; steps 3-4 end by it
    max_candidates: int
    calibration: bool = False
    ceo_hold_back_usd: float = 0.0         # the CEO's worst case, kept free from step 3 on
    analyst_reserve_usd: float = 0.0       # one analyst call's worst case (screener step budget)
    finviz_cap: int = 50                   # page loads per run
    task_note: str = ""                    # one extra line for every agent's task message (a rehearsal)
    deadline_override: Optional[dt.datetime] = None    # a rehearsal ignores the cutoffs: the CEO's deadline too

    @property
    def ceo_deadline(self) -> dt.datetime:
        return self.deadline_override or self.open_at - dt.timedelta(seconds=60)


@dataclass
class RunContext:
    run_id: str
    clock: "Clock"
    calendar: "MarketCalendar"
    db: "Database"
    board: "Board"
    config: Any = None
    services: dict[str, Any] = field(default_factory=dict)
    plan: RunPlan | None = None

    def now(self) -> dt.datetime:
        return self.clock.now()

    def service(self, name: str) -> Any:
        try:
            return self.services[name]
        except KeyError:
            raise KeyError(f"service {name!r} is not configured for this run") from None

    @contextmanager
    def transaction(self, author: str) -> Iterator[Transaction]:
        with self.db.session() as s:
            yield Transaction(s, self, author)

    # ------------------------------------------------------------------ Finviz page loads of this run
    def finviz_used(self) -> int:
        with self.db.session() as s:
            return Runs.get(s, self.run_id).finviz_requests

    def finviz_call(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """Call the Finviz gateway and add the page loads it made (retries and failures included) to the run.

        Counted from the gateway's daily counter, so a failed request is counted too."""
        fetcher = self.service("finviz").fetcher
        before = fetcher.status()["requests_today"]
        try:
            return fn(*args, **kwargs)
        finally:
            used = max(0, fetcher.status()["requests_today"] - before)
            if used:
                with self.db.session() as s:
                    Runs.get(s, self.run_id).finviz_requests += used

    def finviz_left(self) -> int:
        cap = self.plan.finviz_cap if self.plan else 0
        return cap - self.finviz_used()
