"""config/llm.yaml: provider, profiles, per-agent timeouts, budget, calibration and the price table."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from company.core.config import load_yaml

from .gateway import CallSpec
from .pricing import Price, PriceTable

Effort = Literal["low", "medium", "high", "xhigh", "max"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProviderSettings(_Model):
    type: Literal["anthropic"]
    api_key_env: str
    max_retries: int = 0


class ProfileSettings(_Model):
    provider: str
    model: str
    effort: Effort | None = None
    max_tokens: int = Field(gt=0)


class RetrySettings(_Model):
    max_attempts: int = Field(default=3, ge=1)
    backoff_s: list[float] = [2.0, 6.0]


class BudgetSettings(_Model):
    daily_cap_usd: float = Field(gt=0)
    cycle_cap_usd: float = Field(gt=0)
    billing_cycle_day: int | None = Field(default=None, ge=1, le=31)


class CalibrationSettings(_Model):
    daily_cap_usd: float = Field(gt=0)
    max_tokens: dict[str, int]


class PriceSettings(_Model):
    input: float
    output: float
    cache_write_5m: float
    cache_read: float
    max_input_tokens: int | None = None


class LLMSettings(_Model):
    providers: dict[str, ProviderSettings]
    profiles: dict[str, ProfileSettings]
    timeouts_s: dict[str, float]
    default_timeout_s: float = 600.0
    retries: RetrySettings = RetrySettings()
    chars_per_token: float = Field(default=2.5, gt=0)
    budget: BudgetSettings
    calibration: CalibrationSettings
    prices: dict[str, PriceSettings]

    @model_validator(mode="after")
    def _references(self) -> "LLMSettings":
        for name, p in self.profiles.items():
            if p.provider not in self.providers:
                raise ValueError(f"profile {name!r} uses unknown provider {p.provider!r}")
            if p.model not in self.prices:
                raise ValueError(f"profile {name!r}: model {p.model!r} has no price row")
        return self

    @classmethod
    def load(cls, path: Path) -> "LLMSettings":
        return cls.model_validate(load_yaml(path))

    def price_table(self) -> PriceTable:
        return PriceTable({m: Price(**p.model_dump()) for m, p in self.prices.items()})

    def timeout_for(self, agent: str) -> float:
        return self.timeouts_s.get(agent, self.default_timeout_s)

    def spec(self, agent: str, profile: str, *, effort: str | None = None, max_tokens: int | None = None,
             prompt_version: str = "", prompt_hash: str = "", calibration: bool = False,
             dry_run: bool = False) -> CallSpec:
        """Resolve one agent's call parameters: profile, then the agent's overrides, then the calibration block.

        A dry run keeps every parameter but uses the free `fake` model, so its rows never look like real spend."""
        if profile not in self.profiles:
            raise ValueError(f"agent {agent!r} uses unknown profile {profile!r}")
        p = self.profiles[profile]
        tokens = max_tokens or p.max_tokens
        if calibration:
            tokens = self.calibration.max_tokens.get(agent, tokens)
        return CallSpec(agent=agent, provider=p.provider, model="fake" if dry_run else p.model,
                        effort=effort or p.effort, max_tokens=tokens, timeout_s=self.timeout_for(agent),
                        prompt_version=prompt_version, prompt_hash=prompt_hash)

    def daily_cap(self, calibration: bool = False) -> float:
        return self.calibration.daily_cap_usd if calibration else self.budget.daily_cap_usd
