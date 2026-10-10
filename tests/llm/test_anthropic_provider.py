"""Anthropic adapter, offline: request parameters, response mapping, error classification."""
from __future__ import annotations

import pytest

from company.llm.providers.anthropic import (AnthropicProvider, message_from_dict, status_error, timeout_error)
from company.llm.providers.base import (LLMRequest, ProviderBudgetExhausted, ProviderError, ProviderUnavailable,
                                        ToolSpec)

MSG = {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-fable-5-1", "stop_reason": "end_turn",
       "stop_sequence": None,
       "content": [{"type": "thinking", "thinking": "", "signature": "sig-1"}, {"type": "text", "text": "{\"a\": 1}"}],
       "usage": {"input_tokens": 100, "output_tokens": 900, "cache_creation_input_tokens": 2000,
                 "cache_read_input_tokens": 50, "output_tokens_details": {"thinking_tokens": 700}}}


class Stream:
    def __init__(self, enter_error=None, final_error=None, msg=None):
        self.enter_error, self.final_error, self.msg, self.request_id = enter_error, final_error, msg, "req_1"

    def __enter__(self):
        if self.enter_error:
            raise self.enter_error
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        if self.final_error:
            raise self.final_error
        return self.msg


class Client:
    def __init__(self, stream):
        self.calls, self._stream = [], stream
        self.messages = self

    def stream(self, **params):
        self.calls.append(params)
        return self._stream


def req(**kw):
    base = dict(agent="news_analyst", model="claude-fable-5-1", system="SYSTEM", max_tokens=16000, timeout_s=120.0,
                messages=[{"role": "user", "content": [{"type": "text", "text": "hi"}]}])
    return LLMRequest(**{**base, **kw})


def test_parameters_follow_the_model_rules():
    p = AnthropicProvider.params(req(effort="high", output_schema={"type": "object"}))
    assert p["system"] == [{"type": "text", "text": "SYSTEM", "cache_control": {"type": "ephemeral"}}]
    assert p["output_config"] == {"effort": "high", "format": {"type": "json_schema", "schema": {"type": "object"}}}
    assert not {"thinking", "temperature", "top_p", "top_k", "tools", "tool_choice", "cache_control"} & set(p)
    tool = ToolSpec("list_filters", "List filters.", {"type": "object", "properties": {}})
    p = AnthropicProvider.params(req(tools=(tool,), tool_choice="none", cache_messages=True))
    assert p["tool_choice"] == {"type": "none"} and p["tools"][0]["name"] == "list_filters"
    assert p["cache_control"] == {"type": "ephemeral"}


def test_response_keeps_blocks_unchanged_and_maps_usage():
    client = Client(Stream(msg=message_from_dict(MSG)))
    r = AnthropicProvider(client=client).complete(req())
    assert r.content[0] == {"type": "thinking", "thinking": "", "signature": "sig-1"}     # echoed back as is
    assert r.text() == '{"a": 1}' and r.stop_reason == "end_turn" and r.request_id == "req_1"
    u = r.usage
    assert (u.input_tokens, u.output_tokens, u.cache_write_tokens, u.cache_read_tokens, u.thinking_tokens) == \
        (100, 900, 2000, 50, 700)
    assert client.calls[0]["timeout"] == 120.0


def test_thinking_count_is_optional():
    m = {**MSG, "usage": {"input_tokens": 1, "output_tokens": 2}}
    assert AnthropicProvider(client=Client(Stream(msg=message_from_dict(m)))).complete(req()).usage.thinking_tokens \
        is None


@pytest.mark.parametrize("error,cls,transient,billed", [
    (status_error(429, "rate_limit_error", "slow down"), ProviderError, True, False),
    (status_error(529, "overloaded_error", "overloaded"), ProviderError, True, False),
    (status_error(500, "api_error", "boom"), ProviderError, True, False),
    (status_error(402, "billing_error", "out of credit"), ProviderBudgetExhausted, False, False),
    (status_error(400, "invalid_request_error", "Your credit balance is too low"), ProviderBudgetExhausted, False,
     False),
    (status_error(401, "authentication_error", "bad key"), ProviderUnavailable, False, False),
    (status_error(400, "invalid_request_error", "bad field"), ProviderError, False, False),
])
def test_status_errors_before_the_stream_starts(error, cls, transient, billed):
    with pytest.raises(cls) as got:
        AnthropicProvider(client=Client(Stream(enter_error=error))).complete(req())
    assert type(got.value) is cls and got.value.transient is transient and got.value.billed is billed


def test_errors_after_the_stream_started_may_be_billed():
    with pytest.raises(ProviderError) as got:
        AnthropicProvider(client=Client(Stream(final_error=status_error(529, "overloaded_error", "x")))).complete(req())
    assert got.value.transient and got.value.billed
    with pytest.raises(ProviderError) as got:
        AnthropicProvider(client=Client(Stream(final_error=timeout_error()))).complete(req())
    assert got.value.kind == "timeout" and got.value.billed and not got.value.transient


# ---------------------------------------------------------------------------------------------- zero-cost access check
class Models:
    """The SDK's Models API (no tokens billed); a client with no `messages` proves no paid call is made."""

    def __init__(self, error: Exception | None = None) -> None:
        self.error, self.asked = error, []

    def retrieve(self, model: str):
        from types import SimpleNamespace
        self.asked.append(model)
        if self.error is not None:
            raise self.error
        return SimpleNamespace(id=model, display_name=f"Display {model}")


def test_the_access_check_reads_only_the_models_api():
    from types import SimpleNamespace
    models = Models()
    out = AnthropicProvider(client=SimpleNamespace(models=models)).check_access(["claude-fable-5-1", "claude-opus-5-5"])
    assert out == ["claude-fable-5-1: Display claude-fable-5-1", "claude-opus-5-5: Display claude-opus-5-5"]
    assert models.asked == ["claude-fable-5-1", "claude-opus-5-5"]


@pytest.mark.parametrize("error,cls,text", [
    (status_error(401, "authentication_error", "invalid x-api-key"), ProviderUnavailable,
     "401 authentication_error: invalid x-api-key"),
    (status_error(404, "not_found_error", "model: claude-x"), ProviderError, "404 not_found_error: model: claude-x")])
def test_a_failed_access_check_raises_with_the_api_message(error, cls, text):
    from types import SimpleNamespace
    with pytest.raises(cls) as e:
        AnthropicProvider(client=SimpleNamespace(models=Models(error))).check_access(["claude-x"])
    assert str(e.value) == text
