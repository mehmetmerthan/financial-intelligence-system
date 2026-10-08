"""The LLM gateway: the one entry point for every LLM call (docs/01-architecture.md §6.4).

Per call: cutoff and deadline checks, the budget reservation, a `llm_calls` row written before the request (so a
crash leaves the reservation booked), the stored request (replay, D38), transient retries, and settlement with the
actual usage. `structured()` adds the tool loop, the final turn, validation and one repair.

Times: a *cutoff* limits starts (no call or retry starts at or after it); a *deadline* limits ends (the timeout is
cut so the call finishes by it).
"""
from __future__ import annotations

import datetime as dt
import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

from pydantic import BaseModel, ValidationError

from company.core.clock import Clock
from company.services.database.engine import Database
from company.services.database.repositories import Blobs
from company.services.database.tables import LlmCallRow

from .budget import BudgetExceeded, BudgetGuard
from .pricing import PriceTable, cost_usd, estimate_tokens, worst_case_usd
from .providers.base import (LLMRequest, LLMResponse, Provider, ProviderError, ProviderStop, ToolChoice, ToolSpec,
                             canonical_json)
from .replay import store_request
from .schema import api_schema, normalize_enums

FINAL_TURN_TEXT = ("Stop using tools now. Return the final answer in the required JSON format, "
                   "based on what you have found so far.")
STOP_STATUS = {"end_turn": "ok", "tool_use": "ok", "stop_sequence": "ok", "refusal": "refused",
               "max_tokens": "truncated"}

Validator = Callable[[Any], list[str]]
ToolExecutor = Callable[[list[dict[str, Any]]], list[dict[str, Any]]]


@dataclass(frozen=True)
class CallSpec:
    """Everything fixed per run for one agent's calls (taken from the run's config snapshot)."""
    agent: str
    provider: str
    model: str
    effort: str | None
    max_tokens: int
    timeout_s: float
    prompt_version: str = ""
    prompt_hash: str = ""


@dataclass
class CallOutcome:
    status: str                       # ok | refused | truncated | failed | late | budget_reached
    response: LLMResponse | None = None
    call_id: int | None = None
    booked_usd: float = 0.0
    error: str = ""


@dataclass
class StructuredOutcome:
    status: str                       # ok | invalid_output | refused | truncated | failed | late | budget_reached
    value: Any = None
    errors: list[str] = field(default_factory=list)
    call_ids: list[int] = field(default_factory=list)
    booked_usd: float = 0.0

    @property
    def last_call_id(self) -> int | None:
        return self.call_ids[-1] if self.call_ids else None


class LLMGateway:
    def __init__(self, *, providers: dict[str, Provider], prices: PriceTable, budget: BudgetGuard, db: Database,
                 clock: Clock, chars_per_token: float = 2.5, max_attempts: int = 3,
                 backoff_s: Sequence[float] = (2.0, 6.0), sleep: Callable[[float], None] = time.sleep,
                 monotonic: Callable[[], float] = time.monotonic) -> None:
        self.providers, self.prices, self.budget, self.db, self.clock = providers, prices, budget, db, clock
        self.chars_per_token, self.max_attempts, self.backoff_s = chars_per_token, max_attempts, list(backoff_s)
        self.sleep, self.monotonic = sleep, monotonic

    # ------------------------------------------------------------------ estimates
    def reservation(self, spec: CallSpec, req: LLMRequest) -> float:
        est = estimate_tokens(req.input_chars(), self.chars_per_token)
        return worst_case_usd(self.prices.get(spec.model), est, spec.max_tokens, spec.model)

    def worst_case(self, spec: CallSpec, input_chars: int) -> float:
        """Worst-case cost of one call of `spec` reading `input_chars` characters (budget planning)."""
        return worst_case_usd(self.prices.get(spec.model), estimate_tokens(input_chars, self.chars_per_token),
                              spec.max_tokens, spec.model)

    # ------------------------------------------------------------------ one call
    def call(self, spec: CallSpec, *, system: str, messages: list[dict[str, Any]], tools: Sequence[ToolSpec] = (),
             tool_choice: ToolChoice = "auto", output_schema: dict[str, Any] | None = None,
             run_id: str | None = None, subject: str = "", step: int = 0, purpose: str = "call",
             cutoff: dt.datetime | None = None, deadline: dt.datetime | None = None,
             hold_back_usd: float = 0.0) -> CallOutcome:
        provider = self.providers[spec.provider]
        booked = 0.0
        last_error = ""
        last_id: int | None = None
        for attempt in range(1, self.max_attempts + 1):
            now = self.clock.now()
            if cutoff is not None and now >= cutoff:
                return CallOutcome("late", call_id=last_id, booked_usd=booked,
                                   error=last_error or "the cutoff passed before the call could start")
            timeout = spec.timeout_s
            if deadline is not None:
                timeout = min(timeout, (deadline - now).total_seconds())
                if timeout <= 0:
                    return CallOutcome("late", call_id=last_id, booked_usd=booked, error="the deadline has passed")
            req = LLMRequest(agent=spec.agent, model=spec.model, system=system, messages=list(messages),
                             max_tokens=spec.max_tokens, timeout_s=timeout, effort=spec.effort, tools=tuple(tools),
                             tool_choice=tool_choice, output_schema=output_schema, cache_messages=bool(tools))
            reserve = self.reservation(spec, req)
            try:
                self.budget.check(reserve, now, hold_back_usd)
            except BudgetExceeded as e:
                self._record_blocked(spec, req, run_id, subject, step, attempt, purpose, now, str(e))
                return CallOutcome("budget_reached", call_id=last_id, booked_usd=booked, error=str(e))
            call_id = self._open(spec, provider.name, req, reserve, run_id, subject, step, attempt, purpose, now)
            last_id = call_id
            t0 = self.monotonic()
            try:
                resp = provider.complete(req)
            except ProviderError as e:
                charged = reserve if e.billed else 0.0
                booked += charged
                self._close_failed(call_id, e, charged, self.monotonic() - t0)
                last_error = f"{e.kind}: {e}"
                if isinstance(e, ProviderStop):
                    raise
                if e.transient and attempt < self.max_attempts:
                    self.sleep(self.backoff_s[min(attempt - 1, len(self.backoff_s) - 1)])
                    continue
                return CallOutcome("failed", call_id=call_id, booked_usd=booked, error=last_error)
            status = STOP_STATUS.get(resp.stop_reason, "failed")
            cost = cost_usd(self.prices.get(spec.model), resp.usage, spec.model)
            booked += cost
            self._close(call_id, resp, status, cost, self.monotonic() - t0)
            error = "" if status != "failed" else f"unexpected stop reason {resp.stop_reason!r}"
            return CallOutcome(status, response=resp, call_id=call_id, booked_usd=booked, error=error)
        return CallOutcome("failed", call_id=last_id, booked_usd=booked, error=last_error)   # pragma: no cover

    # ------------------------------------------------------------------ structured output (+ tools, + repair)
    def structured(self, spec: CallSpec, *, system: str, user: str, output_model: type[BaseModel],
                   validators: Sequence[Validator] = (), tools: Sequence[ToolSpec] = (),
                   execute_tools: ToolExecutor | None = None, step_limit: int = 1,
                   step_budget_usd: float | None = None, run_id: str | None = None, subject: str = "",
                   cutoff: dt.datetime | None = None, deadline: dt.datetime | None = None,
                   hold_back_usd: float = 0.0) -> StructuredOutcome:
        if tools and execute_tools is None:
            raise ValueError("tools need an executor")
        schema = api_schema(output_model)
        messages: list[dict[str, Any]] = [{"role": "user", "content": [{"type": "text", "text": user}]}]
        out = StructuredOutcome(status="failed")
        step, repaired, final = 0, False, not tools
        while True:
            if tools and not final and self._must_finish(spec, system, messages, tools, schema, step, step_limit,
                                                         out.booked_usd, step_budget_usd):
                final = True
                _append_text(messages[-1], FINAL_TURN_TEXT)
            purpose = "repair" if repaired else ("final_turn" if tools and final else "call")
            res = self.call(spec, system=system, messages=messages, tools=tools,
                            tool_choice="none" if final else "auto", output_schema=schema, run_id=run_id,
                            subject=subject, step=step, purpose=purpose, cutoff=cutoff, deadline=deadline,
                            hold_back_usd=hold_back_usd)
            out.booked_usd += res.booked_usd
            if res.call_id is not None and res.call_id not in out.call_ids:
                out.call_ids.append(res.call_id)
            if res.status != "ok":
                out.status, out.errors = res.status, [res.error] if res.error else []
                return out
            resp = res.response
            messages.append({"role": "assistant", "content": resp.content})     # echoed unchanged (append-only)
            if resp.stop_reason == "tool_use":
                if final:
                    out.status, out.errors = "failed", ["the model asked for tools on the final turn"]
                    self._mark(res.call_id, "failed", out.errors)
                    return out
                messages.append({"role": "user", "content": execute_tools(resp.tool_uses())})
                step += 1
                continue
            value, errors = parse_output(resp.text(), output_model, validators)
            if not errors:
                out.status, out.value, out.errors = "ok", value, []
                return out
            self._mark(res.call_id, "invalid_output", errors)
            if repaired:
                out.status, out.errors = "invalid_output", errors
                return out
            repaired, final = True, True
            messages.append({"role": "user", "content": [{"type": "text", "text": repair_text(errors)}]})

    def _must_finish(self, spec: CallSpec, system: str, messages: list, tools: Sequence[ToolSpec],
                     schema: dict, step: int, step_limit: int, spent: float, step_budget: float | None) -> bool:
        if step >= step_limit - 1:
            return True
        if step_budget is None:
            return False
        probe = LLMRequest(agent=spec.agent, model=spec.model, system=system, messages=messages,
                           max_tokens=spec.max_tokens, timeout_s=spec.timeout_s, tools=tuple(tools),
                           output_schema=schema)
        return spent + 2 * self.reservation(spec, probe) > step_budget     # this call plus a final turn

    # ------------------------------------------------------------------ llm_calls bookkeeping
    def _row(self, spec: CallSpec, provider: str, req: LLMRequest, run_id: str | None, subject: str, step: int,
             attempt: int, purpose: str, now: dt.datetime) -> LlmCallRow:
        return LlmCallRow(run_id=run_id, agent=spec.agent, subject=subject, step=step, attempt=attempt,
                          purpose=purpose, provider=provider, model=spec.model, effort=spec.effort or "",
                          max_tokens=spec.max_tokens, timeout_s=req.timeout_s, prompt_version=spec.prompt_version,
                          prompt_hash=spec.prompt_hash, input_chars=req.input_chars(), started_at=now)

    def _open(self, spec: CallSpec, provider: str, req: LLMRequest, reserve: float, run_id: str | None,
              subject: str, step: int, attempt: int, purpose: str, now: dt.datetime) -> int:
        with self.db.session() as s:
            row = self._row(spec, provider, req, run_id, subject, step, attempt, purpose, now)
            row.reserved_usd, row.cost_status, row.status = reserve, "reserved", "running"
            row.request_blobs = store_request(s, req)
            s.add(row)
            s.flush()
            return row.id

    def _record_blocked(self, spec: CallSpec, req: LLMRequest, run_id: str | None, subject: str, step: int,
                        attempt: int, purpose: str, now: dt.datetime, error: str) -> None:
        with self.db.session() as s:
            row = self._row(spec, self.providers[spec.provider].name, req, run_id, subject, step, attempt, purpose,
                            now)
            row.reserved_usd, row.cost_usd, row.cost_status = 0.0, 0.0, "settled"
            row.status, row.error, row.ended_at = "budget_blocked", error, now
            s.add(row)

    def _close(self, call_id: int, resp: LLMResponse, status: str, cost: float, seconds: float) -> None:
        with self.db.session() as s:
            row = s.get(LlmCallRow, call_id)
            u = resp.usage
            row.input_tokens, row.output_tokens = u.input_tokens, u.output_tokens
            row.cache_write_tokens, row.cache_read_tokens, row.thinking_tokens = (u.cache_write_tokens,
                                                                                  u.cache_read_tokens,
                                                                                  u.thinking_tokens)
            row.cost_usd, row.cost_status, row.status = cost, "settled", status
            row.stop_reason, row.request_id = resp.stop_reason, resp.request_id
            row.latency_ms, row.ended_at = int(seconds * 1000), self.clock.now()
            row.response_blob = Blobs.put(s, canonical_json(resp.to_json()))

    def _close_failed(self, call_id: int, e: ProviderError, charged: float, seconds: float) -> None:
        with self.db.session() as s:
            row = s.get(LlmCallRow, call_id)
            row.cost_usd = charged
            row.cost_status = "estimated" if e.billed else "settled"
            row.status, row.error = "failed", f"{e.kind}: {e}"
            row.latency_ms, row.ended_at = int(seconds * 1000), self.clock.now()

    def _mark(self, call_id: int | None, status: str, errors: list[str]) -> None:
        if call_id is None:
            return
        with self.db.session() as s:
            row = s.get(LlmCallRow, call_id)
            row.status, row.error = status, "; ".join(errors)[:4000]


def parse_output(text: str, model: type[BaseModel], validators: Sequence[Validator]) -> tuple[Any, list[str]]:
    """JSON → enum normalisation → Pydantic → code validators. Returns (value, []) or (None, errors)."""
    try:
        data = json.loads(text)
    except ValueError as e:
        return None, [f"the answer is not valid JSON ({e})"]
    try:
        value = model.model_validate(normalize_enums(model, data))
    except ValidationError as e:
        return None, [f"{'.'.join(str(p) for p in err['loc']) or 'answer'}: {err['msg']}" for err in e.errors()]
    errors = [msg for v in validators for msg in v(value)]
    return (None, errors) if errors else (value, [])


def repair_text(errors: list[str]) -> str:
    listed = "\n".join(f"- {e}" for e in errors[:20])
    return ("Your previous answer failed these checks:\n" + listed +
            "\nReturn the complete corrected answer in the required JSON format.")


def _append_text(message: dict[str, Any], text: str) -> None:
    """Add a text block to the pending user message (after its tool results), before it is sent."""
    content = message["content"]
    if isinstance(content, str):
        message["content"] = [{"type": "text", "text": content}, {"type": "text", "text": text}]
    else:
        content.append({"type": "text", "text": text})
