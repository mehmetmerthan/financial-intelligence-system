"""Company configuration: repository root, YAML under config/, the .env reader and the data paths.

Paths in config files are relative to the repository root. Tests pass `data_dir` to send every written file
(database, backups, reports, lock, logs) into one folder, the same seam the Finviz gateway uses.
"""
from __future__ import annotations

import datetime as dt
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, MutableMapping, Optional

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from company.services.finviz.catalog import find_root


def repo_root() -> Path:
    return find_root()


def load_yaml(path: Path) -> dict:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: expected a mapping at the top level")
    return raw


def read_env_file(path: Path, environ: MutableMapping[str, str] | None = None) -> list[str]:
    """Load KEY=VALUE lines from a .env file into the environment; returns the keys it set.

    UTF-8 with or without BOM, `#` comments, optional `export ` prefix and quotes. Empty values are skipped, and a
    variable that is already set is never overridden. A malformed line raises (no silent errors).
    """
    env = os.environ if environ is None else environ
    p = Path(path)
    if not p.exists():
        return []
    loaded = []
    for n, line in enumerate(p.read_text(encoding="utf-8-sig").splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("export "):
            s = s[len("export "):].lstrip()
        key, sep, value = s.partition("=")
        key, value = key.strip(), value.strip()
        if not sep or not key.isidentifier():
            raise ValueError(f"{p}:{n}: expected KEY=VALUE")
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if not value or key in env:
            continue
        env[key] = value
        loaded.append(key)
    return loaded


@dataclass(frozen=True)
class Paths:
    """Where the company writes. `dryrun` runs get their own database and report folder (never measurement data)."""
    root: Path
    data_dir: Path
    logs_dir: Path
    dryrun: bool = False

    @classmethod
    def default(cls, root: Path | None = None, data_dir: Path | None = None, dryrun: bool = False) -> "Paths":
        root = Path(root) if root else repo_root()
        if data_dir:
            return cls(root, Path(data_dir), Path(data_dir) / "logs", dryrun)
        return cls(root, root / "data", root / "logs", dryrun)

    @property
    def db_file(self) -> Path:
        return self.data_dir / ("dryrun.db" if self.dryrun else "company.db")

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def reports_dir(self) -> Path:
        return self.data_dir / "reports" / "dryrun" if self.dryrun else self.data_dir / "reports"

    @property
    def lock_file(self) -> Path:
        return self.data_dir / "company.lock"

    @property
    def env_file(self) -> Path:
        return self.root / ".env"


# ----------------------------------------------------------------------------- config/company.yaml and mandate.yaml
class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RunTimes(_Strict):
    start: dt.time
    analyst_cutoff: dt.time
    decision_cutoff: dt.time

    @model_validator(mode="after")
    def _ordered(self) -> "RunTimes":
        if not self.start < self.analyst_cutoff <= self.decision_cutoff < dt.time(9, 30):
            raise ValueError("run times must satisfy start < analyst_cutoff <= decision_cutoff < 09:30")
        return self


class StepConfig(_Strict):
    id: int
    name: str
    department: str
    trigger: str
    emits: str
    gate: Optional[Literal["analyst_cutoff", "decision_cutoff"]] = None
    llm: bool = False                       # the step calls an LLM (stopped together when credit or budget ends)


class ScreenLimits(_Strict):
    max_screens: int = Field(ge=1)
    max_pages: int = Field(ge=1, le=10)
    max_columns: int = Field(ge=1)


class MemoryConfig(_Strict):
    ticker_history: bool
    track_record: bool
    screen_performance: bool
    history_items: int = Field(ge=0)


class BootstrapConfig(_Strict):
    resamples: int = Field(ge=100)
    level: float = Field(gt=0, lt=1)
    seed: int


class BackupConfig(_Strict):
    keep: int = Field(ge=1)


class CompanyConfig(_Strict):
    departments: list[str]
    run: RunTimes
    steps: list[StepConfig]
    max_candidates: int = Field(ge=1)
    calibration_max_candidates: int = Field(ge=1)
    baseline_size: int = Field(ge=1)
    horizons: list[int]
    primary_horizon: int
    screens: ScreenLimits
    tool_step_limit: int = Field(ge=1)
    finviz_requests_per_run_cap: int = Field(ge=1)
    memory: MemoryConfig
    bootstrap: BootstrapConfig
    backups: BackupConfig
    database_url: Optional[str] = None

    @model_validator(mode="after")
    def _consistent(self) -> "CompanyConfig":
        ids = [s.id for s in self.steps]
        if len(set(ids)) != len(ids):
            raise ValueError("step ids must be unique")
        unknown = sorted({s.department for s in self.steps} - set(self.departments))
        if unknown:
            raise ValueError(f"steps use departments that are not enabled: {unknown}")
        if self.primary_horizon not in self.horizons:
            raise ValueError("primary_horizon must be one of the horizons")
        return self

    @classmethod
    def load(cls, path: Path) -> "CompanyConfig":
        return cls.model_validate(load_yaml(path))


class TradePlan(_Strict):
    """How every prediction is measured (D51): from the entry session's open to a stop, a target or the horizon's
    close; config/measurement.yaml's primary rule must say the same (checked when the company is built)."""
    stop_pct: float | None = Field(default=None, gt=0, lt=100)
    target_pct: float | None = Field(default=None, gt=0)


class Mandate(_Strict):
    """What the firm looks for (owner decision 2026-10-10, 0002 D42): the prompts hold only how each agent works and the
    firm's fixed principles; the universe is enforced on every screen by config/finviz_rules.yaml."""
    goal: str
    universe: str
    risk_profile: Literal["high", "medium", "low"]
    horizon_sessions: int
    trade_plan: TradePlan | None = None
    long_only: bool
    notes: list[str]

    @classmethod
    def load(cls, path: Path) -> "Mandate":
        return cls.model_validate(load_yaml(path))

    def text(self) -> str:
        """The mandate as it appears in every agent's system prompt."""
        lines = [f"Goal: {self.goal}", f"Universe: {self.universe}", f"Risk profile: {self.risk_profile}.",
                 f"Horizon: {self.horizon_sessions} trading sessions."]
        if self.trade_plan is not None:
            lines.append(self.trade_plan_text())
        lines.append("Long only." if self.long_only else "Long and short.")
        return "\n".join(lines + [f"- {n}" for n in self.notes])

    def trade_plan_text(self) -> str:
        p, h = self.trade_plan, self.horizon_sessions
        exits = [f"at a {p.stop_pct:g} % loss" if p.stop_pct else "", f"at a {p.target_pct:g} % gain" if p.target_pct
                 else ""]
        exits = [e for e in exits if e]
        sell = (f"sell {' or '.join(exits)} from that open, whichever comes first, otherwise at the close {h} sessions "
                "after the entry session" if exits else f"sell at the close {h} sessions after the entry session")
        return ("Trade plan: buy at the open of the first regular session after the decision; " + sell +
                ". Results are measured after trading costs.")
