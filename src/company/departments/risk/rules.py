"""The risk rules (D55): settings from config/risk.yaml and pure functions from filings, splits and bars to flags."""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any, Iterable, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from company.core.contracts import RiskFlag


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OfferingRule(_Strict):
    forms: list[str]
    veto_forms: list[str]
    veto_days: int = Field(ge=0)
    warn_days: int = Field(ge=0)

    @model_validator(mode="after")
    def _veto_forms_are_forms(self) -> "OfferingRule":
        if extra := sorted(set(self.veto_forms) - set(self.forms)):
            raise ValueError(f"offering.veto_forms not in offering.forms: {extra}")
        return self


class ItemRule(_Strict):
    item: str
    veto_days: int | None = Field(default=None, ge=0)
    warn_days: int | None = Field(default=None, ge=0)


class SplitRule(_Strict):
    veto_days: int = Field(ge=0)
    warn_days: int = Field(ge=0)


class LiquidityRule(_Strict):
    sessions: int = Field(ge=1, le=60)
    warn_below_usd: float = Field(ge=0)
    veto_below_usd: float = Field(ge=0)


class HeadlineRule(_Strict):
    """D64: a candidate whose fresh news (since the previous session's close) is of a vetoed kind is vetoed."""
    veto_kinds: list[str]

    @model_validator(mode="after")
    def _known_kinds(self) -> "HeadlineRule":
        from .headlines import KIND_NAMES
        unknown = sorted(set(self.veto_kinds) - set(KIND_NAMES))
        if unknown:
            raise ValueError(f"headlines.veto_kinds: unknown kinds {unknown} (known: {list(KIND_NAMES)})")
        return self


class RiskSettings(_Strict):
    mode: Literal["shadow", "veto"]          # veto (D60): a vetoed candidate is not assessed, so never picked
    lookback_days: int = Field(ge=1, le=365)
    offering: OfferingRule
    unregistered_sale: ItemRule
    delisting_notice: ItemRule
    reverse_split: SplitRule
    liquidity: LiquidityRule
    headlines: HeadlineRule | None = None    # D64: the kinds of fresh news a candidate is vetoed for (Alpaca news)

    @model_validator(mode="after")
    def _windows_fit_the_lookback(self) -> "RiskSettings":
        days = [self.offering.warn_days, self.offering.veto_days, self.unregistered_sale.veto_days or 0,
                self.delisting_notice.warn_days or 0]
        if max(days) > self.lookback_days:
            raise ValueError(f"a filing window ({max(days)} days) is longer than lookback_days ({self.lookback_days})")
        return self

    @classmethod
    def load(cls, path: Path) -> "RiskSettings":
        return cls.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


def _age(today: dt.date, day: dt.date) -> int:
    return (today - day).days


def filing_flags(filings: Iterable[Any], today: dt.date, s: RiskSettings) -> list[RiskFlag]:
    """`filings`: objects with form, filed, items and url (services.news.edgar.Filing), any order."""
    out: list[RiskFlag] = []
    for f in sorted(filings, key=lambda x: x.filed, reverse=True):
        age = _age(today, f.filed)
        if f.form in s.offering.forms and age <= s.offering.warn_days:
            veto = f.form in s.offering.veto_forms and age <= s.offering.veto_days
            out.append(RiskFlag(code="offering", severity="veto" if veto else "warn", source="sec", url=f.url,
                                detail=f"{f.form} filed {f.filed} ({age} days before)"))
        if f.form.startswith("8-K") and s.unregistered_sale.item in f.items and \
                age <= (s.unregistered_sale.veto_days or 0):
            out.append(RiskFlag(code="unregistered_sale", severity="veto", source="sec", url=f.url,
                                detail=f"8-K item {s.unregistered_sale.item} filed {f.filed} ({age} days before)"))
        if f.form.startswith("8-K") and s.delisting_notice.item in f.items and \
                age <= (s.delisting_notice.warn_days or 0):
            out.append(RiskFlag(code="delisting_notice", severity="warn", source="sec", url=f.url,
                                detail=f"8-K item {s.delisting_notice.item} filed {f.filed} ({age} days before)"))
    return out


def split_flags(splits: Iterable[Any], ticker: str, today: dt.date, s: RiskSettings) -> list[RiskFlag]:
    """`splits`: objects with ticker, kind, ex_date, old_rate and new_rate (services.prices.alpaca.Split)."""
    out: list[RiskFlag] = []
    for sp in splits:
        if sp.ticker != ticker or sp.kind != "reverse_split":
            continue
        age = _age(today, sp.ex_date)
        if 0 <= age <= s.reverse_split.warn_days or sp.ex_date > today:
            veto = sp.ex_date > today or age <= s.reverse_split.veto_days
            when = "announced for" if sp.ex_date > today else f"{age} days before, ex-date"
            out.append(RiskFlag(code="reverse_split", severity="veto" if veto else "warn", source="alpaca",
                                detail=f"reverse split {sp.old_rate:g}:{sp.new_rate:g} ({when} {sp.ex_date})"))
    return out


def dollar_volume(bars: Iterable[Any], ticker: str, sessions: int) -> tuple[float | None, int]:
    """Average close x volume of the ticker's last `sessions` bars -> (average or None, bars used)."""
    rows = sorted((b for b in bars if b.ticker == ticker and b.close is not None and b.volume is not None),
                  key=lambda b: b.session)[-sessions:]
    if not rows:
        return None, 0
    return sum(b.close * b.volume for b in rows) / len(rows), len(rows)


def liquidity_flags(average: float | None, used: int, s: RiskSettings) -> list[RiskFlag]:
    if average is None:
        return []
    rule = s.liquidity
    if average >= rule.warn_below_usd:
        return []
    severity = "veto" if average < rule.veto_below_usd else "warn"
    return [RiskFlag(code="thin_liquidity", severity=severity, source="alpaca",
                     detail=f"average dollar volume ${average:,.0f} over {used} sessions")]
