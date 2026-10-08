"""The message board: persists every message and delivers it to subscribers, in-process and synchronously.

The runtime decides which step runs next (its ordered step table); the board only stores, validates and delivers.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.orm import Session

from company.services.database.tables import MessageRow

from .department import Department
from .message import Message, payload_model

if TYPE_CHECKING:
    from company.services.database.engine import Database

    from .department import RunContext

SYSTEM_AUTHORS = frozenset({"runtime"})


class Board:
    def __init__(self, db: "Database") -> None:
        self.db = db
        self._departments: dict[str, Department] = {}

    def register(self, dept: Department) -> None:
        if dept.name in self._departments or dept.name in SYSTEM_AUTHORS:
            raise ValueError(f"department {dept.name!r} is registered twice or uses a reserved name")
        for t in (*dept.subscribes_to, *dept.publishes):
            payload_model(t)                       # unknown message types fail at startup, not mid-run
        self._departments[dept.name] = dept

    @property
    def departments(self) -> dict[str, Department]:
        return dict(self._departments)

    def subscribers(self, message_type: str) -> list[Department]:
        return [d for d in self._departments.values() if message_type in d.subscribes_to]

    def publish(self, session: Session, message: Message) -> Message:
        """Validate and add `message` to the caller's transaction (committed together with its domain rows)."""
        payload_model(message.type).model_validate(message.payload)
        dept = self._departments.get(message.author)
        if dept is None and message.author not in SYSTEM_AUTHORS:
            raise ValueError(f"unknown author {message.author!r} for {message.type}")
        if dept is not None and message.type not in dept.publishes:
            raise ValueError(f"department {dept.name!r} does not publish {message.type!r}")
        session.add(MessageRow(id=message.id, run_id=message.run_id, type=message.type, author=message.author,
                               subject=message.subject, payload=message.payload, created_at=message.created_at))
        session.flush()                            # a duplicate (run, type, subject) fails here, inside the transaction
        return message

    def messages(self, run_id: str, message_type: str | None = None) -> list[Message]:
        with self.db.session() as s:
            q = select(MessageRow).where(MessageRow.run_id == run_id)
            if message_type:
                q = q.where(MessageRow.type == message_type)
            return [_to_message(r) for r in s.scalars(q.order_by(MessageRow.seq))]

    def latest(self, run_id: str, message_type: str) -> Message | None:
        found = self.messages(run_id, message_type)
        return found[-1] if found else None

    def deliver(self, message: Message, ctx: "RunContext") -> int:
        """Hand `message` to every subscriber in registration order; returns how many handled it."""
        subs = self.subscribers(message.type)
        for dept in subs:
            dept.handle(message, ctx)
        return len(subs)


def _to_message(r: MessageRow) -> Message:
    return Message(id=r.id, type=r.type, author=r.author, run_id=r.run_id, subject=r.subject, payload=r.payload,
                   created_at=r.created_at)
