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
    added_by_code: Mapped[bool] = mapped_column(Boolean, default=False)   # schema 5: the candidate rule (2026-10-26)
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
    # schema 4 (D47): where each value came from, and the Alpaca cross-check of a Finviz close
    open_source: Mapped[str] = mapped_column(String(32), default="")      # alpaca.sip.daily_bar | ""
    close_source: Mapped[str] = mapped_column(String(32), default="")     # finviz.prev_close | alpaca.sip.daily_bar
    alpaca_close: Mapped[Optional[float]] = mapped_column(Float)          # Alpaca's close next to a Finviz close
    close_diff_pct: Mapped[Optional[float]] = mapped_column(Float)        # (alpaca - finviz) / finviz * 100
    close_check: Mapped[str] = mapped_column(String(16), default="")      # "" | ok | differs (above the threshold)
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


class OpenOutcomeRow(Base):
    """Open-based measures (D47), next to the close-to-close outcomes, which stay the primary measure.

    Entry = the open of the same entry session as the close-based outcome. Horizon 0 is the day-1 move (that session's
    open to its close); horizon N runs from that open to the close of the session N sessions after the entry session,
    the close-based outcome's exit. So 1 + open-based return = (1 + day-1 move) x (1 + close-to-close return)."""
    __tablename__ = "open_outcomes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    subject_type: Mapped[str] = mapped_column(String(16))
    subject_id: Mapped[int] = mapped_column(Integer)
    ticker: Mapped[str] = mapped_column(String(16))
    subject_at: Mapped[dt.datetime]
    horizon: Mapped[int] = mapped_column(Integer)             # 0 = day-1 move
    entry_session: Mapped[dt.date] = mapped_column(Date)
    exit_session: Mapped[dt.date] = mapped_column(Date)
    entry_open: Mapped[Optional[float]] = mapped_column(Float)
    exit_close: Mapped[Optional[float]] = mapped_column(Float)
    ret: Mapped[Optional[float]] = mapped_column(Float)
    spy_return: Mapped[Optional[float]] = mapped_column(Float)
    excess: Mapped[Optional[float]] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(16))           # pending | measured | missing_data | ticker_missing
    flags: Mapped[list[Any]] = mapped_column(default=list)
    measured_at: Mapped[Optional[dt.datetime]]
    __table_args__ = (UniqueConstraint("subject_type", "subject_id", "ticker", "horizon"),)


class TradeOutcomeRow(Base):
    """Trade outcomes (schema 6, D51), the primary measure: each subject as the long trade from its entry session's
    open, under one exit rule (config/measurement.yaml), after an assumed round-trip cost. `ret` and `excess` are net
    of the cost; `gross_ret` is before it."""
    __tablename__ = "trade_outcomes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    subject_type: Mapped[str] = mapped_column(String(16))     # prediction | candidate | baseline
    subject_id: Mapped[int] = mapped_column(Integer)
    ticker: Mapped[str] = mapped_column(String(16))
    subject_at: Mapped[dt.datetime]
    rule: Mapped[str] = mapped_column(String(32))
    horizon: Mapped[int] = mapped_column(Integer)             # the rule's horizon in sessions after the entry session
    entry_session: Mapped[dt.date] = mapped_column(Date)
    exit_session: Mapped[dt.date] = mapped_column(Date)       # the rule's time exit
    entry_open: Mapped[Optional[float]] = mapped_column(Float)
    exit_at: Mapped[Optional[dt.date]] = mapped_column(Date)  # the session the trade left on
    exit_price: Mapped[Optional[float]] = mapped_column(Float)   # on the entry session's price basis (splits)
    exit_reason: Mapped[str] = mapped_column(String(16), default="")    # stop | target | time | last_close
    gross_ret: Mapped[Optional[float]] = mapped_column(Float)
    cost: Mapped[Optional[float]] = mapped_column(Float)      # round trip, as a fraction of the entry
    ret: Mapped[Optional[float]] = mapped_column(Float)       # net: gross_ret - cost
    spy_return: Mapped[Optional[float]] = mapped_column(Float)   # SPY from the entry open to the exit session's close
    excess: Mapped[Optional[float]] = mapped_column(Float)    # ret - spy_return
    status: Mapped[str] = mapped_column(String(16))           # pending | measured | no_entry | missing_data
    flags: Mapped[list[Any]] = mapped_column(default=list)
    measured_at: Mapped[Optional[dt.datetime]]
    __table_args__ = (UniqueConstraint("subject_type", "subject_id", "ticker", "rule"),)


class InsiderSignalRow(Base):
    """The insider book (schema 7, D63): one paper position per ticker and entry session, recorded by step 9 before
    the open from Finviz's insider page, measured by step 2: bought at the entry session's open, sold at the close of
    the `horizon`-th session after it, minus the assumed round-trip cost. Prices on the entry session's basis
    (splits adjusted)."""
    __tablename__ = "insider_signals"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    ticker: Mapped[str] = mapped_column(String(16))
    entry_session: Mapped[dt.date] = mapped_column(Date)
    exit_session: Mapped[dt.date] = mapped_column(Date)       # the planned time exit
    horizon: Mapped[int] = mapped_column(Integer)
    filed_at: Mapped[dt.datetime]                              # the newest Form 4 filing among the buys
    buys: Mapped[int] = mapped_column(Integer)                 # purchase rows
    buyers: Mapped[int] = mapped_column(Integer)               # distinct insiders
    officer: Mapped[bool] = mapped_column(Boolean, default=False)
    value: Mapped[float] = mapped_column(Float)                # USD, the rows' sum
    owners: Mapped[list[Any]] = mapped_column(default=list)    # [{name, relationship, trade_date, value, filed}]
    prev_close: Mapped[Optional[float]] = mapped_column(Float)
    avg_volume: Mapped[Optional[float]] = mapped_column(Float)
    avg_dollar_volume: Mapped[Optional[float]] = mapped_column(Float)
    prev_dollar_volume: Mapped[Optional[float]] = mapped_column(Float)   # the session before entry (the cost bucket)
    created_at: Mapped[dt.datetime]
    status: Mapped[str] = mapped_column(String(16), default="open")     # open | closed | no_entry
    entry_open: Mapped[Optional[float]] = mapped_column(Float)
    last_session: Mapped[Optional[dt.date]] = mapped_column(Date)       # the latest close measured
    last_close: Mapped[Optional[float]] = mapped_column(Float)          # on the entry basis
    exit_reason: Mapped[str] = mapped_column(String(16), default="")    # time | last_close (no bars since)
    gross_ret: Mapped[Optional[float]] = mapped_column(Float)           # to the exit, or to the last close while open
    cost: Mapped[Optional[float]] = mapped_column(Float)
    ret: Mapped[Optional[float]] = mapped_column(Float)                 # net of the cost
    measured_at: Mapped[Optional[dt.datetime]]
    __table_args__ = (UniqueConstraint("ticker", "entry_session"),)


class CorporateActionRow(Base):
    """Stock splits from Alpaca's corporate actions (D47). A split whose ex-date falls after an outcome's entry
    session and on or before its exit flags the close-to-close outcome and adjusts the open-based one."""
    __tablename__ = "corporate_actions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String(16))
    kind: Mapped[str] = mapped_column(String(16))             # forward_split | reverse_split
    ex_date: Mapped[dt.date] = mapped_column(Date)
    new_rate: Mapped[float] = mapped_column(Float)
    old_rate: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(32))
    fetched_at: Mapped[dt.datetime]
    __table_args__ = (UniqueConstraint("ticker", "kind", "ex_date"),)


# ----------------------------------------------------------------------------- news texts (schema 4, D46)
class NewsItemRow(Base):
    """Every headline in the analyst's list and what happened to it: read in full, same event as another, over the
    limit, no text found (with the reason), skipped (an AP earnings snapshot), or older than the fresh window.
    `attempts` records each source tried."""
    __tablename__ = "news_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    ticker: Mapped[str] = mapped_column(String(16))
    position: Mapped[int] = mapped_column(Integer)            # order on the Finviz page (0 = newest)
    headline: Mapped[str] = mapped_column(Text)
    news_source: Mapped[str] = mapped_column(String(64), default="")
    news_datetime: Mapped[Optional[dt.datetime]]
    link: Mapped[str] = mapped_column(Text, default="")       # as listed on Finviz
    fresh: Mapped[bool] = mapped_column(Boolean, default=False)
    event: Mapped[Optional[int]] = mapped_column(Integer)     # event group within the ticker (fresh and catalyst)
    role: Mapped[str] = mapped_column(String(16))             # catalyst | press_release | other | older
    status: Mapped[str] = mapped_column(String(16))           # read | same_event | over_limit | no_text | skipped | older
    reason: Mapped[str] = mapped_column(String(64), default="")
    article_ref: Mapped[str] = mapped_column(String(8), default="")
    attempts: Mapped[list[Any]] = mapped_column(default=list)
    __table_args__ = (UniqueConstraint("run_id", "ticker", "position"),)


class NewsArticleRow(Base):
    """The full text given to the analyst for one event, with the page it came from."""
    __tablename__ = "news_articles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    ticker: Mapped[str] = mapped_column(String(16))
    ref: Mapped[str] = mapped_column(String(8))                # A1, A2, ... (the analyst cites it)
    position: Mapped[int] = mapped_column(Integer)             # the headline it is the text of
    headline: Mapped[str] = mapped_column(Text)
    news_source: Mapped[str] = mapped_column(String(64), default="")
    headline_date: Mapped[str] = mapped_column(String(10), default="")
    url: Mapped[str] = mapped_column(Text)                     # the source URL the text was read from
    site: Mapped[str] = mapped_column(String(128), default="")
    source_kind: Mapped[str] = mapped_column(String(16))       # finviz | wire | free | other | sec
    method: Mapped[str] = mapped_column(String(16))            # gateway | browser | edgar
    title: Mapped[str] = mapped_column(Text, default="")       # as extracted from the page
    published: Mapped[str] = mapped_column(String(64), default="")
    text: Mapped[str] = mapped_column(Text)                    # exactly what the analyst received
    chars_extracted: Mapped[int] = mapped_column(Integer, default=0)
    chars_trimmed: Mapped[int] = mapped_column(Integer, default=0)
    removed: Mapped[list[Any]] = mapped_column(default=list)   # boilerplate sections taken out
    truncated: Mapped[bool] = mapped_column(Boolean, default=False)
    fetched_at: Mapped[dt.datetime]
    seconds: Mapped[float] = mapped_column(Float, default=0.0)
    __table_args__ = (UniqueConstraint("run_id", "ticker", "ref"),)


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
