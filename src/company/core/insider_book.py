"""The insider book (D63): paper positions in the small caps whose directors or officers bought the company's shares
on the open market, held 60 sessions. Shared by Research (step 9 records the day's positions) and Audit (step 2
measures them); departments never import each other, so the settings and the buyer rule live here.

Why: the Lab's insider study (D61, D62) found no edge at the firm's 5-session trade, but held 60 sessions the buys
beat a random open of the same universe by about 1.6-1.8 % (2024-2026) and, out of sample, 3.0 % (2020-2023), in six
of seven years. Nothing is traded; the book records and measures, as the rest of the firm does.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

# Finviz's Relationship column holds the filer's title as filed. A pure 10 % owner (often a fund) is left out, as the
# Lab left out owners who are neither directors nor officers; a title naming a director or an officer is kept.
TEN_PCT = re.compile(r"10\s*%|ten percent|beneficial owner", re.I)
OFFICER = re.compile(r"\b(chief|ceo|cfo|coo|cto|cao|president|officer|vp|vice|evp|svp|treasurer|secretary|"
                     r"counsel|controller|founder|chair\w*|managing|general manager|head|see remarks)\b", re.I)
DIRECTOR = re.compile(r"\bdirector\b", re.I)


def is_insider(relationship: str) -> bool:
    """A director or an officer (the Lab's buyer rule, D61); a title only of a 10 % owner is not."""
    rel = (relationship or "").strip()
    if not rel:
        return False
    return bool(DIRECTOR.search(rel) or OFFICER.search(rel) or not TEN_PCT.search(rel))


def is_officer(relationship: str) -> bool:
    """An officer title, or an insider title that does not name a director ("Vicepresident")."""
    rel = relationship or ""
    return bool(OFFICER.search(rel)) or (is_insider(rel) and not DIRECTOR.search(rel))


class InsiderBookSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    horizon_sessions: int = Field(ge=1)          # sessions after the entry session; the exit is that close
    cooldown_sessions: int = Field(ge=0)         # a ticker's next position only after this many sessions
    stale_days: int = Field(ge=0)                # a purchase traded longer before its filing is left out
    lookback_sessions: int = Field(ge=1)         # the universe's averages
    min_avg_volume: float = Field(ge=0)
    max_avg_dollar_volume: float = Field(gt=0)

    @classmethod
    def load(cls, path: Path) -> "InsiderBookSettings":
        return cls.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))
