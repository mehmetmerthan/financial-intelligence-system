"""Anthropic adapter (official SDK). With fake.py, the only code that talks to an LLM (decision D24).

Rules for Fable 5.1 and Opus 5.5 (verified 2026-10-08): thinking is always on, so no `thinking` parameter is sent;
depth is `output_config.effort`; `tool_choice` is `auto` or `none` (forced choices return a 400); sampling
parameters are never sent. Requests always stream, so large `max_tokens` values never hit HTTP timeouts.
"""
from __future__ import annotations

from typing import Any

import anthropic
import httpx2

from .base import (LLMRequest, LLMResponse, ProviderBudgetExhausted, ProviderError, ProviderUnavailable, Usage)

NEVER_SENT = ("temperature", "top_p", "top_k", "thinking")


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, api_key: str | None = None, *, client: Any = None, max_retries: int = 0) -> None:
        # The gateway retries itself (each attempt reserved and logged), so the SDK's own retries stay off.
        self.client = client or anthropic.Anthropic(api_key=api_key, max_retries=max_retries)

    @staticmethod
    def params(req: LLMRequest) -> dict[str, Any]:
        p: dict[str, Any] = {
            "model": req.model, "max_tokens": req.max_tokens, "messages": req.messages, "timeout": req.timeout_s,
            "system": [{"type": "text", "text": req.system, "cache_control": {"type": "ephemeral"}}]}
        if req.tools:
            p["tools"] = [{"name": t.name, "description": t.description, "input_schema": t.input_schema}
                          for t in req.tools]
            p["tool_choice"] = {"type": req.tool_choice}
        config: dict[str, Any] = {}
        if req.effort:
            config["effort"] = req.effort
        if req.output_schema is not None:
            config["format"] = {"type": "json_schema", "schema": req.output_schema}
        if config:
            p["output_config"] = config
        if req.cache_messages:
            p["cache_control"] = {"type": "ephemeral"}
        bad = [k for k in NEVER_SENT if k in p]
        if bad:
            raise ValueError(f"parameters {bad} must never be sent to these models")
        return p

    def check_access(self, models: list[str]) -> list[str]:
        """Zero cost: the Models API bills no tokens. Checks the key and each model; not the credit balance, which
        only a paid call shows (a credit error then stops the run as `budget_reached`)."""
        out = []
        for model in models:
            try:
                info = self.client.models.retrieve(model)
            except anthropic.APIConnectionError as e:
                raise ProviderError(f"connection error: {e}", kind="connection") from e
            except anthropic.APIStatusError as e:
                raise classify_status_error(e, started=False) from e
            out.append(f"{model}: {getattr(info, 'display_name', '') or info.id}")
        return out

    def complete(self, req: LLMRequest) -> LLMResponse:
        started = False
        try:
            with self.client.messages.stream(**self.params(req)) as stream:
                started = True                    # HTTP status accepted; tokens may be billed from here on
                msg = stream.get_final_message()
                request_id = getattr(stream, "request_id", None) or ""
        except anthropic.APITimeoutError as e:
            raise ProviderError(f"timeout after {req.timeout_s:.0f} s", billed=True, kind="timeout") from e
        except anthropic.APIConnectionError as e:
            raise ProviderError(f"connection error: {e}", transient=True, billed=started, kind="connection") from e
        except anthropic.APIStatusError as e:
            raise classify_status_error(e, started) from e
        return to_response(msg, request_id)


def classify_status_error(e: Any, started: bool) -> ProviderError:
    status = getattr(e, "status_code", None)
    kind = error_type(e)
    text = f"{status} {kind}: {getattr(e, 'message', e)}"
    if kind == "billing_error" or status == 402 or "credit balance" in text.lower():
        return ProviderBudgetExhausted(text, status=status, kind="credit_exhausted", billed=started)
    if status in (401, 403):
        return ProviderUnavailable(text, status=status, kind=kind or "auth", billed=False)
    if status == 429 or (status is not None and status >= 500):
        return ProviderError(text, transient=True, status=status, kind=kind or "server", billed=started)
    return ProviderError(text, status=status, kind=kind or "request", billed=started)


def error_type(e: Any) -> str:
    t = getattr(e, "type", None)
    if isinstance(t, str) and t:
        return t
    body = getattr(e, "body", None)
    err = body.get("error") if isinstance(body, dict) else None
    return err.get("type", "") if isinstance(err, dict) else ""


def to_response(msg: Any, request_id: str = "") -> LLMResponse:
    u = msg.usage
    details = getattr(u, "output_tokens_details", None)
    usage = Usage(input_tokens=u.input_tokens or 0, output_tokens=u.output_tokens or 0,
                  cache_write_tokens=getattr(u, "cache_creation_input_tokens", None) or 0,
                  cache_read_tokens=getattr(u, "cache_read_input_tokens", None) or 0,
                  thinking_tokens=getattr(details, "thinking_tokens", None) if details is not None else None)
    return LLMResponse(content=[b.to_dict(mode="json") for b in msg.content], stop_reason=msg.stop_reason or "",
                       usage=usage, model=msg.model, request_id=request_id)


# ----------------------------------------------------------------------------- test helpers (no network)
def message_from_dict(d: dict[str, Any]) -> Any:
    """An SDK Message built from a dict, for offline adapter tests."""
    return anthropic.types.Message.model_validate(d)


def status_error(status: int, error_type_: str, message: str) -> Exception:
    """An SDK status error as the client would raise it, for offline adapter tests."""
    body = {"type": "error", "error": {"type": error_type_, "message": message}}
    response = httpx2.Response(status, request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"),
                               json=body)
    cls = {400: anthropic.BadRequestError, 401: anthropic.AuthenticationError, 403: anthropic.PermissionDeniedError,
           429: anthropic.RateLimitError, 500: anthropic.InternalServerError,
           529: anthropic.OverloadedError}.get(status, anthropic.APIStatusError)
    return cls(message, response=response, body=body)


def timeout_error() -> Exception:
    return anthropic.APITimeoutError(request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))
