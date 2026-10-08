"""Messages on the board: typed, persisted records (docs/01-architecture.md §6.2).

Every message type has one registered payload model (core/contracts.py). A message stores its payload as JSON and
validates it against that model when it is created and when it is read back.
"""
from __future__ import annotations

import uuid
from typing import Any, Callable, TypeVar

from pydantic import AwareDatetime, BaseModel, ConfigDict

P = TypeVar("P", bound=BaseModel)
_TYPES: dict[str, type[BaseModel]] = {}


def message_type(name: str) -> Callable[[type[P]], type[P]]:
    """Class decorator: register `cls` as the payload model of message type `name`."""
    def register(cls: type[P]) -> type[P]:
        if name in _TYPES and _TYPES[name] is not cls:
            raise ValueError(f"message type {name!r} is registered twice")
        _TYPES[name] = cls
        cls.message_type = name  # type: ignore[attr-defined]
        return cls
    return register


def payload_model(name: str) -> type[BaseModel]:
    try:
        return _TYPES[name]
    except KeyError:
        raise ValueError(f"unknown message type {name!r}; registered: {sorted(_TYPES)}") from None


def message_type_of(payload: BaseModel) -> str:
    name = getattr(type(payload), "message_type", None)
    if name is None or _TYPES.get(name) is not type(payload):
        raise ValueError(f"{type(payload).__name__} is not a registered message payload")
    return name


def registered_types() -> dict[str, type[BaseModel]]:
    return dict(_TYPES)


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    type: str
    author: str
    run_id: str
    subject: str = ""            # unique per (run, type, subject); e.g. the ticker of an assessment
    payload: dict[str, Any]
    created_at: AwareDatetime

    @classmethod
    def new(cls, payload: BaseModel, *, author: str, run_id: str, created_at, subject: str = "") -> "Message":
        name = message_type_of(payload)
        return cls(id=uuid.uuid4().hex, type=name, author=author, run_id=run_id, subject=subject,
                   payload=payload.model_dump(mode="json"), created_at=created_at)

    def parsed(self) -> BaseModel:
        return payload_model(self.type).model_validate(self.payload)
