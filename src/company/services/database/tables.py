"""Database tables (docs/versions/v0.md §7). SQLite in v0; timestamps are timezone-aware and stored as UTC text."""
from __future__ import annotations

import datetime as dt
from typing import Any, Optional

from sqlalchemy import JSON, Boolean, Date, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

UTC = dt.timezone.utc
TS_FORMAT = "%Y-%m-%dT%H:%M:%S.%f+00:00"     # fixed width, so text order equals time order


class AwareDateTime(TypeDecorator):
    """Timezone-aware datetime stored as fixed-format UTC text; naive values are rejected."""
    impl = String(32)
    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Any) -> Optional[str]:
        if value is None:
            return None
        if not isinstance(value, dt.datetime) or value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"timestamps must be timezone-aware datetimes, got {value!r}")
        return value.astimezone(UTC).strftime(TS_FORMAT)

    def process_result_value(self, value: Any, dialect: Any) -> Optional[dt.datetime]:
        return None if value is None else dt.datetime.fromisoformat(value)


class Base(DeclarativeBase):
    type_annotation_map = {dt.datetime: AwareDateTime, dict[str, Any]: JSON, list[Any]: JSON}


# ----------------------------------------------------------------------------- runs and the board
class RunRow(Base):
    __tablename__ = "runs"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))                        # daily | measure | dryrun | rehearsal
    trading_date: Mapped[Optional[dt.date]] = mapped_column(Date)        # the target session
    slot: Mapped[bool] = mapped_column(Boolean, default=False)           # owns the once-per-day slot
    calibration: Mapped[bool] = mapped_column(Boolean, default=False)
    started_at: Mapped[dt.datetime]
    ended_at: Mapped[Optional[dt.datetime]]
    status: Mapped[str] = mapped_column(String(32))
    cohort_key: Mapped[str] = mapped_column(String(64), default="")
    cohort: Mapped[dict[str, Any]] = mapped_column(default=dict)         # the key's JSON (decision D35)
    config_snapshot: Mapped[dict[str, Any]] = mapped_column(default=dict)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    finviz_requests: Mapped[int] = mapped_column(Integer, default=0)
    notes: Mapped[list[Any]] = mapped_column(default=list)
    __table_args__ = (Index("ux_runs_slot", "trading_date", unique=True, sqlite_where=text("slot = 1")),)


class RunStepRow(Base):
    __tablename__ = "run_steps"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    step: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16))
    started_at: Mapped[Optional[dt.datetime]]
    ended_at: Mapped[Optional[dt.datetime]]
    note: Mapped[str] = mapped_column(Text, default="")
    __table_args__ = (UniqueConstraint("run_id", "step"),)


class MessageRow(Base):
    __tablename__ = "messages"
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)   # delivery order
    id: Mapped[str] = mapped_column(String(32), unique=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    type: Mapped[str] = mapped_column(String(64))
    author: Mapped[str] = mapped_column(String(64))
    subject: Mapped[str] = mapped_column(String(64), default="")
    payload: Mapped[dict[str, Any]]
    created_at: Mapped[dt.datetime]
    __table_args__ = (UniqueConstraint("run_id", "type", "subject"),)


class BlobRow(Base):
    """Content-addressed text: rendered prompts, tools, schemas, messages and input snapshots (replay, D38)."""
    __tablename__ = "blobs"
    sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    text: Mapped[str] = mapped_column(Text)


# ----------------------------------------------------------------------------- research and executive
class ScreenRow(Base):
    __tablename__ = "screens"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    attempt: Mapped[int] = mapped_column(Integer)
    n: Mapped[int] = mapped_column(Integer)                              # screen number within the attempt
    caller: Mapped[str] = mapped_column(String(128), unique=True)        # link to the gateway's screen log
    kind: Mapped[str] = mapped_column(String(16), default="custom")     # custom | preset
    filters: Mapped[list[Any]] = mapped_column(default=list)
    signal: Mapped[str] = mapped_column(String(64), default="")
    sort: Mapped[str] = mapped_column(String(64), default="")
    descending: Mapped[bool] = mapped_column(Boolean, default=False)
    columns: Mapped[list[Any]] = mapped_column(default=list)
    preset: Mapped[str] = mapped_column(String(64), default="")
    rationale: Mapped[str] = mapped_column(Text, default="")
    urls: Mapped[list[Any]] = mapped_column(default=list)
    total: Mapped[Optional[int]] = mapped_column(Integer)                # Finviz's total for the screen
    rows_loaded: Mapped[Optional[int]] = mapped_column(Integer)          # rows parsed from the loaded pages
    rows_dropped: Mapped[Optional[int]] = mapped_column(Integer)         # dropped by the row bounds (D43)
    rows_dropped_empty: Mapped[Optional[int]] = mapped_column(Integer)   # ... of which without a value
    rows: Mapped[list[Any]] = mapped_column(default=list)                # the rows left (the baseline universe)
    accepted: Mapped[bool] = mapped_column(Boolean, default=False)       # part of the accepted CandidateList
    created_at: Mapped[dt.datetime]


class CandidateRow(Base):
    __tablename__ = "candidates"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    ticker: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str] = mapped_column(Text)
    screen_id: Mapped[int] = mapped_column(ForeignKey("screens.id"))
    status: Mapped[str] = mapped_column(String(16), default="proposed")
    __table_args__ = (UniqueConstraint("run_id", "ticker"),)


class AssessmentRow(Base):
    __tablename__ = "assessments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id"))
    ticker: Mapped[str] = mapped_column(String(16))
    direction: Mapped[str] = mapped_column(String(8))
    confidence: Mapped[int] = mapped_column(Integer)
    expected_move: Mapped[str] = mapped_column(String(8))
    news_verdict: Mapped[str] = mapped_column(String(16))
    pricing_case: Mapped[str] = mapped_column(String(16), default="")    # "" in rows written before 2026-10-11
    catalyst: Mapped[str] = mapped_column(Text)
    evidence: Mapped[list[Any]]
    red_flags: Mapped[list[Any]]
    thesis_breakers: Mapped[list[Any]]
    summary: Mapped[str] = mapped_column(Text)
    input_blob: Mapped[str] = mapped_column(ForeignKey("blobs.sha256"))
    llm_call_id: Mapped[int] = mapped_column(ForeignKey("llm_calls.id"))
    assessed_at: Mapped[dt.datetime]
    __table_args__ = (UniqueConstraint("run_id", "ticker"),)


class DecisionRow(Base):
    __tablename__ = "decisions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), unique=True)
    status: Mapped[str] = mapped_column(String(32))     # made | insufficient_input | budget_reached | late | failed
    rejected_note: Mapped[str] = mapped_column(Text, default="")    # once per day: strong candidates not picked
    no_pick_reason: Mapped[str] = mapped_column(Text, default="")
    decided_at: Mapped[dt.datetime]
    llm_call_id: Mapped[Optional[int]] = mapped_column(ForeignKey("llm_calls.id"))


class PredictionRow(Base):
    __tablename__ = "predictions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    decision_id: Mapped[int] = mapped_column(ForeignKey("decisions.id"))
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    assessment_id: Mapped[int] = mapped_column(ForeignKey("assessments.id"))
    ticker: Mapped[str] = mapped_column(String(16))
    direction: Mapped[str] = mapped_column(String(8))
    conviction: Mapped[int] = mapped_column(Integer)
    horizon_sessions: Mapped[int] = mapped_column(Integer)
    rank: Mapped[int] = mapped_column(Integer)
    thesis: Mapped[str] = mapped_column(Text)
    invalidation: Mapped[str] = mapped_column(Text)
    rationale_tr: Mapped[str] = mapped_column(Text)
    __table_args__ = (UniqueConstraint("decision_id", "ticker"), UniqueConstraint("decision_id", "rank"))


class BaselineRow(Base):
    __tablename__ = "baselines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), unique=True)
    tickers: Mapped[list[Any]]
    seed: Mapped[int] = mapped_column(Integer)
    universe_size: Mapped[int] = mapped_column(Integer)
    drawn_at: Mapped[dt.datetime]


# ----------------------------------------------------------------------------- audit
class PriceCaptureRow(Base):
    __tablename__ = "price_captures"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[Optional[str]] = mapped_column(ForeignKey("runs.id"))
    session: Mapped[dt.date] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(32))
    requested: Mapped[list[Any]]
    returned: Mapped[list[Any]]
    failed_chunks: Mapped[list[Any]] = mapped_column(default=list)    # tickers of chunks whose request failed
    session_state: Mapped[str] = mapped_column(String(16))            # calendar session at fetch time
    captured_at: Mapped[dt.datetime]


class PriceBarRow(Base):
    __tablename__ = "price_bars"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String(16))
    session: Mapped[dt.date] = mapped_column(Date)
    open: Mapped[Optional[float]] = mapped_column(Float)
    high: Mapped[Optional[float]] = mapped_column(Float)
    low: Mapped[Optional[float]] = mapped_column(Float)
    close: Mapped[Optional[float]] = mapped_column(Float)
    prev_close: Mapped[Optional[float]] = mapped_column(Float)
    volume: Mapped[Optional[float]] = mapped_column(Float)
    capture_id: Mapped[int] = mapped_column(ForeignKey("price_captures.id"))
    __table_args__ = (UniqueConstraint("ticker", "session"),)


class OutcomeRow(Base):
    __tablename__ = "outcomes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    subject_type: Mapped[str] = mapped_column(String(16))     # prediction | candidate | baseline
    subject_id: Mapped[int] = mapped_column(Integer)          # predictions.id | assessments.id | baselines.id
    ticker: Mapped[str] = mapped_column(String(16))
    subject_at: Mapped[dt.datetime]                           # the stored timestamp the entry session comes from
    horizon: Mapped[int] = mapped_column(Integer)
    entry_session: Mapped[dt.date] = mapped_column(Date)
    exit_session: Mapped[dt.date] = mapped_column(Date)
    entry_price: Mapped[Optional[float]] = mapped_column(Float)
    exit_price: Mapped[Optional[float]] = mapped_column(Float)
    ret: Mapped[Optional[float]] = mapped_column(Float)
    spy_return: Mapped[Optional[float]] = mapped_column(Float)
    excess: Mapped[Optional[float]] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(16))           # pending | measured | missing_data | ticker_missing
    flags: Mapped[list[Any]] = mapped_column(default=list)
    measured_at: Mapped[Optional[dt.datetime]]
    __table_args__ = (UniqueConstraint("subject_type", "subject_id", "ticker", "horizon"),)


# ----------------------------------------------------------------------------- LLM calls
class LlmCallRow(Base):
    __tablename__ = "llm_calls"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[Optional[str]] = mapped_column(ForeignKey("runs.id"))
    agent: Mapped[str] = mapped_column(String(64))
    subject: Mapped[str] = mapped_column(String(64), default="")      # e.g. the candidate's ticker
    step: Mapped[int] = mapped_column(Integer, default=0)             # tool-loop turn
    attempt: Mapped[int] = mapped_column(Integer, default=1)          # retry / repair number
    purpose: Mapped[str] = mapped_column(String(16), default="call")  # call | repair | final_turn
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(64))
    effort: Mapped[str] = mapped_column(String(16), default="")
    max_tokens: Mapped[int] = mapped_column(Integer)
    timeout_s: Mapped[float] = mapped_column(Float)
    prompt_version: Mapped[str] = mapped_column(String(64), default="")
    prompt_hash: Mapped[str] = mapped_column(String(64), default="")
    input_tokens: Mapped[Optional[int]] = mapped_column(Integer)
    output_tokens: Mapped[Optional[int]] = mapped_column(Integer)    # includes thinking (billed as output)
    cache_write_tokens: Mapped[Optional[int]] = mapped_column(Integer)
    cache_read_tokens: Mapped[Optional[int]] = mapped_column(Integer)
    thinking_tokens: Mapped[Optional[int]] = mapped_column(Integer)  # only when the API reports it
    input_chars: Mapped[int] = mapped_column(Integer, default=0)
    reserved_usd: Mapped[float] = mapped_column(Float, default=0.0)
    cost_usd: Mapped[Optional[float]] = mapped_column(Float)
    cost_status: Mapped[str] = mapped_column(String(16), default="reserved")   # reserved | settled | estimated
    latency_ms: Mapped[Optional[int]] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="running")
    stop_reason: Mapped[str] = mapped_column(String(32), default="")
    request_id: Mapped[str] = mapped_column(String(64), default="")
    request_blobs: Mapped[list[Any]] = mapped_column(default=list)   # ordered blob hashes of the rendered request
    response_blob: Mapped[Optional[str]] = mapped_column(ForeignKey("blobs.sha256"))
    error: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[dt.datetime]
    ended_at: Mapped[Optional[dt.datetime]]
