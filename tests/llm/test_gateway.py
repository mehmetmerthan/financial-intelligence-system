"""LLM gateway: cutoffs and deadlines, reservations, retries, logging, replay, tool loop, final turn and repair."""
from __future__ import annotations

import datetime as dt
from typing import Literal

import pytest
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from company.llm.gateway import FINAL_TURN_TEXT, parse_output
from company.llm.providers.base import (LLMRequest, ProviderBudgetExhausted, ProviderError, ToolSpec, Usage,
                                        canonical_json)
from company.llm.providers.fake import FakeReply
from company.llm.replay import load_request
from company.llm.schema import SchemaError, api_schema
from company.services.database.tables import LlmCallRow

from .conftest import SPEC, T0

MSGS = [{"role": "user", "content": [{"type": "text", "text": "Assess KOSS."}]}]
TOOLS = [ToolSpec("list_filters", "List filters.", {"type": "object", "properties": {}, "additionalProperties": False})]


class Verdict(BaseModel):
    model_config = ConfigDict(extra="forbid")
    direction: Literal["up", "down", "unclear"]
    confidence: int = Field(ge=1, le=5)
    summary: str = Field(max_length=200)


GOOD = {"direction": "up", "confidence": 3, "summary": "fine"}


def rows(db):
    with db.session() as s:
        return list(s.scalars(select(LlmCallRow).order_by(LlmCallRow.id)))


def executor(log):
    def run(tool_uses):
        log.append([t["name"] for t in tool_uses])
        return [{"type": "tool_result", "tool_use_id": t["id"], "content": "[]"} for t in tool_uses]
    return run


# ---------------------------------------------------------------------------------------------- call()
def test_a_call_is_reserved_logged_settled_and_replayable(make_gateway, db):
    gw = make_gateway({"news_analyst": [FakeReply(text="hi", usage=Usage(1000, 500, 200, 300, 400))]})
    out = gw.call(SPEC, system="SYSTEM", messages=MSGS, subject="KOSS")
    assert out.status == "ok" and out.response.text() == "hi"
    (r,) = rows(db)
    assert (r.status, r.cost_status, r.agent, r.subject, r.model, r.effort, r.max_tokens) == \
        ("ok", "settled", "news_analyst", "KOSS", "claude-opus-5-5", "medium", 1000)
    assert (r.input_tokens, r.output_tokens, r.cache_write_tokens, r.cache_read_tokens, r.thinking_tokens) == \
        (1000, 500, 200, 300, 400)
    assert r.cost_usd == pytest.approx((1000 * 4 + 200 * 5 + 300 * 0.2 + 500 * 20) / 1e6)
    assert r.reserved_usd > r.cost_usd and r.prompt_version == "news_analyst.v1" and r.input_chars > 0
    with db.session() as s:
        rebuilt = load_request(s, r.request_blobs)
    sent = gw.fake.requests[0]
    assert canonical_json(rebuilt.head()) == canonical_json(sent.head())
    assert canonical_json(rebuilt.messages) == canonical_json(sent.messages)
    assert rebuilt == sent


def test_cutoff_limits_starts_and_deadline_limits_ends(make_gateway):
    gw = make_gateway({"news_analyst": [FakeReply(text="hi")]})
    assert gw.call(SPEC, system="S", messages=MSGS, cutoff=T0).status == "late"            # at the cutoff: no start
    assert gw.call(SPEC, system="S", messages=MSGS, deadline=T0).status == "late"
    assert gw.fake.requests == []
    out = gw.call(SPEC, system="S", messages=MSGS, cutoff=T0 + dt.timedelta(seconds=1),
                  deadline=T0 + dt.timedelta(seconds=100))
    assert out.status == "ok" and gw.fake.requests[0].timeout_s == 100


def test_transient_errors_are_retried_with_backoff(make_gateway, clock, db):
    busy = ProviderError("overloaded", transient=True, kind="overloaded_error")
    gw = make_gateway({"news_analyst": [FakeReply(error=busy), FakeReply(text="ok")]})
    assert gw.call(SPEC, system="S", messages=MSGS).status == "ok" and clock.sleeps == [2.0]
    assert [(r.attempt, r.status, r.cost_status) for r in rows(db)] == [(1, "failed", "settled"), (2, "ok", "settled")]
    assert rows(db)[0].cost_usd == 0.0                    # rejected before the stream started: not billed


def test_no_retry_starts_after_the_cutoff(make_gateway, clock):
    busy = ProviderError("overloaded", transient=True, kind="overloaded_error")
    gw = make_gateway({"news_analyst": [FakeReply(error=busy), FakeReply(text="never sent")]})
    out = gw.call(SPEC, system="S", messages=MSGS, cutoff=clock.now() + dt.timedelta(seconds=1))
    assert out.status == "late" and len(gw.fake.requests) == 1 and "overloaded" in out.error


def test_non_transient_errors_are_not_retried(make_gateway):
    gw = make_gateway({"news_analyst": [FakeReply(error=ProviderError("400 bad field")), FakeReply(text="unused")]})
    assert gw.call(SPEC, system="S", messages=MSGS).status == "failed" and len(gw.fake.requests) == 1


def test_errors_that_may_have_been_billed_keep_the_reservation(make_gateway, db):
    gw = make_gateway({"news_analyst": [FakeReply(error=ProviderError("timeout", billed=True, kind="timeout"))]})
    out = gw.call(SPEC, system="S", messages=MSGS)
    (r,) = rows(db)
    assert out.status == "failed" and r.cost_status == "estimated" and r.cost_usd == r.reserved_usd > 0
    assert out.booked_usd == r.reserved_usd


def test_credit_exhaustion_stops_everything(make_gateway, db):
    gw = make_gateway({"news_analyst": [FakeReply(error=ProviderBudgetExhausted("402 billing_error"))]})
    with pytest.raises(ProviderBudgetExhausted):
        gw.call(SPEC, system="S", messages=MSGS)
    assert rows(db)[0].status == "failed"


def test_budget_blocks_a_call_that_could_cross_a_cap(make_gateway, db):
    gw = make_gateway({"news_analyst": [FakeReply(text="hi")]}, daily=0.01)    # max_tokens alone reserves $0.02
    out = gw.call(SPEC, system="S", messages=MSGS)
    assert out.status == "budget_reached" and gw.fake.requests == []
    assert [(r.status, r.cost_usd) for r in rows(db)] == [("budget_blocked", 0.0)]
    gw = make_gateway({"news_analyst": [FakeReply(text="hi")]}, daily=1.0)
    assert gw.call(SPEC, system="S", messages=MSGS, hold_back_usd=0.99).status == "budget_reached"


def test_stop_reasons_map_to_statuses(make_gateway):
    gw = make_gateway({"news_analyst": [FakeReply(text="x", stop_reason="refusal"),
                                        FakeReply(text="x", stop_reason="max_tokens"),
                                        FakeReply(text="x", stop_reason="pause_turn")]})
    assert [gw.call(SPEC, system="S", messages=MSGS).status for _ in range(3)] == ["refused", "truncated", "failed"]


# ---------------------------------------------------------------------------------------------- structured()
def test_enum_casing_is_normalised_before_validation():
    v, errors = parse_output('{"direction": "UP", "confidence": 4, "summary": "fine"}', Verdict, [])
    assert errors == [] and v.direction == "up"


def test_invalid_output_gets_one_repair_with_the_errors(make_gateway, db):
    gw = make_gateway({"news_analyst": [FakeReply(json={"direction": "sideways", "confidence": 9, "summary": "s"}),
                                        FakeReply(json=GOOD)]})
    out = gw.structured(SPEC, system="S", user="Assess KOSS.", output_model=Verdict)
    assert out.status == "ok" and out.value.confidence == 3 and len(out.call_ids) == 2
    first, second = gw.fake.requests
    assert second.messages[0] == first.messages[0]                                  # append-only history
    assert second.messages[1]["role"] == "assistant"
    assert "failed these checks" in second.messages[2]["content"][0]["text"]
    assert [(r.purpose, r.status) for r in rows(db)] == [("call", "invalid_output"), ("repair", "ok")]


def test_second_invalid_answer_is_a_recorded_failure_never_a_silent_fix(make_gateway):
    gw = make_gateway({"news_analyst": [FakeReply(json=GOOD), FakeReply(json=GOOD)]})
    out = gw.structured(SPEC, system="S", user="u", output_model=Verdict,
                        validators=[lambda v: ["summary too short"] if len(v.summary) < 5 else []])
    assert out.status == "invalid_output" and out.errors == ["summary too short"] and out.value is None


@pytest.mark.parametrize("stop,status", [("max_tokens", "truncated"), ("refusal", "refused")])
def test_truncated_and_refused_answers_are_not_repaired(make_gateway, stop, status):
    gw = make_gateway({"news_analyst": [FakeReply(text='{"direction"', stop_reason=stop), FakeReply(text="unused")]})
    out = gw.structured(SPEC, system="S", user="u", output_model=Verdict)
    assert out.status == status and len(gw.fake.requests) == 1


def test_tool_loop_is_append_only_and_ends_with_a_final_turn_at_the_step_limit(make_gateway):
    log = []
    gw = make_gateway({"news_analyst": [FakeReply(tool_uses=[("list_filters", {}), ("list_filters", {})]),
                                        FakeReply(json=GOOD)]})
    out = gw.structured(SPEC, system="S", user="u", output_model=Verdict, tools=TOOLS,
                        execute_tools=executor(log), step_limit=2)
    assert out.status == "ok" and log == [["list_filters", "list_filters"]]
    first, final = gw.fake.requests
    assert first.tool_choice == "auto" and final.tool_choice == "none" and final.cache_messages
    assert final.messages[0] == first.messages[0] and final.messages[1]["role"] == "assistant"
    closing = final.messages[2]["content"]
    assert [b["type"] for b in closing] == ["tool_result", "tool_result", "text"]
    assert closing[-1]["text"] == FINAL_TURN_TEXT
    assert {r.tool_choice for r in gw.fake.requests} <= {"auto", "none"}       # never a forced choice


def test_step_budget_forces_the_final_turn_early(make_gateway):
    gw = make_gateway({"news_analyst": [FakeReply(tool_uses=[("list_filters", {})], usage=Usage(10, 30_000)),
                                        FakeReply(json=GOOD)]})
    probe = LLMRequest(agent="news_analyst", model=SPEC.model, system="S", messages=[
        {"role": "user", "content": [{"type": "text", "text": "u"}]}], max_tokens=SPEC.max_tokens, timeout_s=1,
        tools=tuple(TOOLS), output_schema=api_schema(Verdict))
    budget = 2 * gw.reservation(SPEC, probe) + 0.01          # enough for the first step, not for the 30k-token reply
    out = gw.structured(SPEC, system="S", user="u", output_model=Verdict, tools=TOOLS, execute_tools=executor([]),
                        step_limit=12, step_budget_usd=budget)
    assert out.status == "ok" and [r.tool_choice for r in gw.fake.requests] == ["auto", "none"]


def test_tool_use_on_the_final_turn_fails(make_gateway):
    gw = make_gateway({"news_analyst": [FakeReply(tool_uses=[("list_filters", {})])]})
    out = gw.structured(SPEC, system="S", user="u", output_model=Verdict, tools=TOOLS, execute_tools=executor([]),
                        step_limit=1)
    assert out.status == "failed" and "final turn" in out.errors[0]


# ---------------------------------------------------------------------------------------------- schemas
def test_api_schema_keeps_only_supported_keywords_and_requires_every_field():
    s = api_schema(Verdict)
    assert s["additionalProperties"] is False and sorted(s["required"]) == ["confidence", "direction", "summary"]
    text = canonical_json(s)
    assert not any(k in text for k in ('"minimum"', '"maximum"', '"maxLength"', '"title"'))


def test_optional_or_nullable_fields_are_refused():
    class WithDefault(BaseModel):
        a: str = "x"

    class Nullable(BaseModel):
        a: str | None

    with pytest.raises(SchemaError, match="optional"):
        api_schema(WithDefault)
    with pytest.raises(SchemaError, match="nullable"):
        api_schema(Nullable)
