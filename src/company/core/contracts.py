"""Payload contracts of every message type on the board.

They live in core, not in a department, because a message is read by other departments (decision D19: departments
never import each other). Each build stage adds the contracts of the steps it builds.
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from .message import message_type

StepStatus = Literal["pending", "running", "done", "failed", "skipped", "late", "blocked", "budget_reached"]
RunKind = Literal["daily", "measure", "dryrun", "rehearsal", "ask"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


@message_type("run.started")
class RunStarted(Contract):
    kind: RunKind
    target_session: dt.date
    slot: bool                   # True when this run owns the target session's once-per-day slot
    cohort_key: str
    calibration: bool = False


@message_type("run.completed")
class RunCompleted(Contract):
    status: str
    steps: dict[str, StepStatus]
    notes: list[str] = []


# ----------------------------------------------------------------------------- agent outputs (LLM structured output)
# Every field is required and none is nullable: structured outputs stay within their limits, and the model always
# states every value. Word and item limits are nominal (stated in the prompts) and checked by the departments'
# validators at 1.5 x the nominal value (owner decision 2026-10-08).
Direction = Literal["up", "down", "unclear"]


class Agentic(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ScreenNote(Agentic):
    screen_id: int               # from the run_screen / run_preset_screen tool result
    rationale: str               # 1-2 sentences: why this screen fits the mandate


class CandidatePick(Agentic):
    ticker: str
    reason: str                  # one sentence
    screen_id: int


class LeftOut(Agentic):
    ticker: str
    screen_id: int
    reason: str                  # what the row shows, about 15 words


class CandidateList(Agentic):
    screens: list[ScreenNote]
    candidates: list[CandidatePick]
    left_out: list[LeftOut]      # every usable row (a headline from the last 7 days) not proposed (2026-10-26)


class Evidence(Agentic):
    headline: str
    date: str                    # YYYY-MM-DD of the headline
    source: str
    article: str                 # the article id (A1, A2, ...) whose text is quoted; "" for a headline alone (D46)
    quote: str                   # a short passage copied exactly from that article; "" without an article
    why: str                     # why it matters, one short sentence


PricingCase = Literal["under_reaction", "over_reaction", "fully_priced", "no_catalyst"]   # desk, 2026-10-11


class Assessment(Agentic):
    ticker: str
    direction: Direction
    confidence: int = Field(ge=1, le=5)
    expected_move: Literal["small", "medium", "large"]
    news_verdict: Literal["genuine", "promotional", "mixed", "no_recent_news"]
    pricing_case: PricingCase
    catalyst: str
    evidence: list[Evidence]
    red_flags: list[str]
    thesis_breakers: list[str]
    summary: str


class Prediction(Agentic):
    ticker: str
    direction: Literal["up"]                 # v0 picks are long-only
    conviction: int = Field(ge=1, le=5)
    horizon_sessions: Literal[5]             # fixed in v0; measurement uses 1, 3, 5 and 10 sessions anyway
    rank: int = Field(ge=1)
    thesis: str
    invalidation: str
    rationale_tr: str


class PredictionSet(Agentic):
    predictions: list[Prediction]
    rejected_note: str                       # once per day: why other strong candidates were not picked
    no_pick_reason: str                      # "" when there are picks


OUTPUT_SCHEMAS: dict[str, type[Agentic]] = {"CandidateList": CandidateList, "Assessment": Assessment,
                                            "PredictionSet": PredictionSet}


# ----------------------------------------------------------------------------- step messages
class StepResult(Contract):
    status: StepStatus
    note: str = ""


class AlpacaCapture(Contract):
    """The Alpaca part of step 1 (D47): opens, closes filled for Finviz gaps, and the close cross-check."""
    status: Literal["done", "failed", "not_configured", "nothing_needed"] = "not_configured"
    requests: int = 0
    sessions: list[dt.date] = []
    opens_stored: int = 0
    closes_filled: list[str] = []            # "TICKER YYYY-MM-DD" closes Finviz did not capture
    closes_checked: int = 0
    closes_differ: list[str] = []            # "TICKER YYYY-MM-DD finviz x alpaca y (d %)" above the threshold
    missing: list[str] = []                  # "TICKER YYYY-MM-DD" asked for and not returned
    splits: list[str] = []                   # "TICKER ex YYYY-MM-DD new:old"
    errors: list[str] = []


@message_type("prices.captured")
class PricesCaptured(StepResult):
    session: Optional[dt.date] = None
    requested: int = 0
    returned: int = 0
    missing: list[str] = []
    failed: list[str] = []
    alpaca: AlpacaCapture = AlpacaCapture()


@message_type("outcomes.measured")
class OutcomesMeasured(StepResult):
    measured: int = 0
    pending: int = 0
    missing_data: int = 0
    ticker_missing: int = 0
    open_measured: int = 0                   # open-based measures (D47), next to the close-to-close ones
    open_pending: int = 0
    open_missing_data: int = 0
    trade_measured: int = 0                  # trade outcomes (D51), the primary measure
    trade_pending: int = 0
    trade_no_entry: int = 0
    trade_missing_data: int = 0
    book_open: int = 0                       # the insider book (D63): positions still open after this pass
    book_closed: int = 0                     # closed in this pass
    book_no_entry: int = 0


class ScreenInfo(Contract):
    screen_id: int
    kind: str                                # custom | preset
    filters: list[str]
    signal: str
    sort: str
    preset: str
    rationale: str
    total: Optional[int]
    tickers: list[str]


class CandidateInfo(Contract):
    ticker: str
    reason: str
    screen_id: int
    added_by_code: bool = False              # the candidate rule filled the list (owner 2026-10-26)


@message_type("candidates.proposed")
class CandidatesProposed(StepResult):
    attempt: int = 0
    screens: list[ScreenInfo] = []
    candidates: list[CandidateInfo] = []
    universe: list[str] = []                 # deduplicated tickers of all accepted screens' rows (baseline)
    left_out: list[dict[str, Any]] = []      # the specialist's usable rows not proposed, with its reasons


class RiskFlag(Contract):
    code: str                                # offering | unregistered_sale | delisting_notice | reverse_split | thin_liquidity
    severity: Literal["veto", "warn"]
    detail: str                              # what was seen, with its date
    source: str                              # sec | alpaca
    url: str = ""


class RiskCheck(Contract):
    ticker: str
    role: Literal["candidate", "baseline"]
    flags: list[RiskFlag] = []
    would_veto: bool = False                 # a flag of severity veto (veto mode, D60: a candidate is not assessed)
    checked: list[str] = []                  # the sources that answered: sec, alpaca_splits, alpaca_bars
    missing: list[str] = []                  # the sources that did not, with the reason


@message_type("risk.assessed")
class RiskAssessed(StepResult):
    mode: Literal["shadow", "veto"] = "shadow"
    checks: list[RiskCheck] = []
    sec_requests: int = 0
    alpaca_requests: int = 0


@message_type("insiders.scanned")
class InsidersScanned(StepResult):
    """Step 9 (D63): the insider book's new positions of this run."""
    tickers: list[str] = []
    page_rows: int = 0                       # rows on Finviz's insider page (buys only)
    new_buys: int = 0                        # buys by directors or officers filed since the previous session
    out_of_universe: list[str] = []          # "TICKER reason"


@message_type("baseline.drawn")
class BaselineDrawn(StepResult):
    tickers: list[str] = []
    seed: int = 0
    universe_size: int = 0


AssessmentStatus = Literal["assessed", "failed", "refused", "truncated", "late", "budget_skipped", "vetoed"]


@message_type("assessment.completed")
class AssessmentCompleted(Contract):
    ticker: str
    status: AssessmentStatus
    assessment: Optional[Assessment] = None
    assessment_id: Optional[int] = None
    note: str = ""


@message_type("assessments.completed")
class AssessmentsCompleted(StepResult):
    assessed: list[str] = []
    failed: list[str] = []                   # failed, refused or truncated (see each assessment.completed)
    late: list[str] = []
    budget_skipped: list[str] = []
    vetoed: list[str] = []                   # the Risk veto (D60): not assessed, so never picked
    quote_pages: int = 0                     # candidates whose data loaded
    news_table_missing: list[str] = []       # quote pages without a news table (owner decision 2026-10-09)
    parse_warnings: dict[str, list[str]] = {}   # ticker -> snapshot cells kept as raw text
    news_coverage: dict[str, Any] = {}       # fresh headlines, events, texts read, sources, failures (D46)


DecisionStatus = Literal["made", "insufficient_input", "budget_reached", "late", "failed"]


@message_type("decision.made")
class DecisionMade(StepResult):
    decision: DecisionStatus = "failed"
    predictions: list[Prediction] = []
    rejected_note: str = ""
    no_pick_reason: str = ""
    decided_at: Optional[dt.datetime] = None
