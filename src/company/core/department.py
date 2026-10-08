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
from typing import TYPE_CHECKING, Any, ClassVar, Iterator

from pydantic import BaseModel
from sqlalchemy.orm import Session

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


@dataclass
class RunContext:
    run_id: str
    clock: "Clock"
    calendar: "MarketCalendar"
    db: "Database"
    board: "Board"
    config: Any = None
    services: dict[str, Any] = field(default_factory=dict)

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
