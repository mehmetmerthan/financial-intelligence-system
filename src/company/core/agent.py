"""Agents: config + prompt + output schema, no LLM code of their own (docs/01-architecture.md §6.3).

An agent loads its YAML config and versioned prompt file, builds the system text (prompt + mandate + any stable
reference text), and runs one structured call through the LLM gateway with the inputs its department prepared.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict, Field

from company.llm.gateway import CallSpec, LLMGateway, StructuredOutcome, ToolExecutor, Validator
from company.llm.providers.base import ToolSpec

from .config import load_yaml
from .contracts import OUTPUT_SCHEMAS

PROMPTS_DIR = Path("prompts")
DEPARTMENTS_DIR = Path("src") / "company" / "departments"


class AgentConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    department: str
    role: str
    model_profile: str
    prompt: str                                    # relative to prompts/, e.g. research/news_analyst.v1.md
    inputs: list[str] = []                         # capabilities prepared by code (stored as the input snapshot)
    input_limits: dict[str, int] = {}
    tools: list[str] = []                          # capabilities the agent may call itself
    output_schema: str
    effort: Optional[Literal["low", "medium", "high", "xhigh", "max"]] = None   # overrides the profile
    max_tokens: Optional[int] = Field(default=None, gt=0)                       # overrides the profile

    @classmethod
    def load(cls, path: Path) -> "AgentConfig":
        return cls.model_validate(load_yaml(path))

    @property
    def output_model(self) -> type[BaseModel]:
        try:
            return OUTPUT_SCHEMAS[self.output_schema]
        except KeyError:
            raise ValueError(f"agent {self.name}: unknown output schema {self.output_schema!r}") from None


@dataclass(frozen=True)
class Prompt:
    version: str                                   # file stem, e.g. news_analyst.v1
    text: str
    sha256: str

    @classmethod
    def load(cls, root: Path, rel: str) -> "Prompt":
        path = Path(root) / PROMPTS_DIR / rel
        text = path.read_text(encoding="utf-8")
        if not path.stem.rsplit(".", 1)[-1].startswith("v"):
            raise ValueError(f"{path}: prompt file names carry their version (<agent>.v<N>.md)")
        return cls(version=path.stem, text=text, sha256=hashlib.sha256(text.encode("utf-8")).hexdigest())


def agent_config_path(root: Path, department: str, name: str) -> Path:
    return Path(root) / DEPARTMENTS_DIR / department / "agents" / f"{name}.yaml"


@dataclass
class Agent:
    config: AgentConfig
    prompt: Prompt
    spec: CallSpec                                 # frozen for the run (the run's config snapshot)
    gateway: LLMGateway
    references: list[tuple[str, str]] = field(default_factory=list)   # (title, text) appended to the system prompt

    def system_text(self, mandate: str) -> str:
        parts = [self.prompt.text.rstrip(), "## Mandate (from the board)\n\n" + mandate.strip()]
        parts += [f"## {title}\n\n{text.strip()}" for title, text in self.references]
        return "\n\n".join(parts) + "\n"

    def run(self, user: str, *, mandate: str, validators: Sequence[Validator] = (), tools: Sequence[ToolSpec] = (),
            execute_tools: ToolExecutor | None = None, step_limit: int = 1, step_budget_usd: float | None = None,
            run_id: str | None = None, subject: str = "", cutoff: dt.datetime | None = None,
            deadline: dt.datetime | None = None, hold_back_usd: float = 0.0) -> StructuredOutcome:
        return self.gateway.structured(
            self.spec, system=self.system_text(mandate), user=user, output_model=self.config.output_model,
            validators=validators, tools=tools, execute_tools=execute_tools, step_limit=step_limit,
            step_budget_usd=step_budget_usd, run_id=run_id, subject=subject, cutoff=cutoff, deadline=deadline,
            hold_back_usd=hold_back_usd)

    def worst_case_usd(self, input_chars: int) -> float:
        return self.gateway.worst_case(self.spec, input_chars)


def to_json_text(value: Any) -> str:
    """Stable JSON for prompts (sorted keys, so identical inputs render identically)."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=1, default=str)
