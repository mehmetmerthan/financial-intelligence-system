"""Screen log: every executed screen (run_screen, run_preset_screen) is recorded so later work can learn which
screens produced good predictions. JSON Lines now (data/screen_log.jsonl); the ScreenLogStore interface lets a
database replace it later.
"""
from __future__ import annotations

import abc
import datetime as dt
import json
from pathlib import Path
from typing import Iterator, Optional

import filelock
from pydantic import BaseModel, ConfigDict


class ScreenLogEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    timestamp: dt.datetime
    caller: Optional[str] = None
    capability: str                      # run_screen | run_preset_screen
    preset: Optional[str] = None
    filters: list[str] = []              # caller's filters (mandatory ones listed separately)
    signal: Optional[str] = None
    sort: Optional[str] = None
    descending: bool = False
    view: str = "151"
    columns: list[int] = []
    mandatory_filters_applied: list[str] = []
    urls: list[str] = []                 # one per page actually loaded or served from cache
    total: int
    returned_tickers: list[str] = []
    pages: int                           # pages returned
    from_cache: bool


class ScreenLogStore(abc.ABC):
    @abc.abstractmethod
    def append(self, entry: ScreenLogEntry) -> None: ...

    @abc.abstractmethod
    def iter_entries(self) -> Iterator[ScreenLogEntry]: ...


class JsonlScreenLogStore(ScreenLogStore):
    """One JSON object per line; appends are serialised with a file lock (CLI and MCP server may run together)."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = filelock.FileLock(str(self.path) + ".lock", timeout=60)

    def append(self, entry: ScreenLogEntry) -> None:
        with self._lock, self.path.open("a", encoding="utf-8") as fh:
            fh.write(entry.model_dump_json() + "\n")

    def iter_entries(self) -> Iterator[ScreenLogEntry]:
        if not self.path.exists():
            return
        with self.path.open(encoding="utf-8") as fh:
            for n, line in enumerate(fh, 1):
                if line.strip():
                    try:
                        yield ScreenLogEntry.model_validate_json(line)
                    except ValueError as e:
                        raise ValueError(f"{self.path}:{n}: invalid screen log line: {e}") from None
