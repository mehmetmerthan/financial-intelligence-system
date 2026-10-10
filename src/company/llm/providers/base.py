"""Provider-neutral request, response and error types of the LLM gateway.

Messages use the Anthropic content-block shape ({"role", "content": [blocks]}) as the neutral form: assistant
content is echoed back exactly as returned (append-only history), and every request is stored for replay (D38).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal, Protocol

ToolChoice = Literal["auto", "none"]          # forced tool choice (any/tool) is rejected by Fable 5.1 and Opus 5.5


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True)
class LLMRequest:
    agent: str                                 # bookkeeping only, never sent to the provider
    model: str
    system: str
    messages: list[dict[str, Any]]
    max_tokens: int
    timeout_s: float
    effort: str | None = None
    tools: tuple[ToolSpec, ...] = ()
    tool_choice: ToolChoice = "auto"
    output_schema: dict[str, Any] | None = None
    cache_messages: bool = False               # top-level automatic cache breakpoint (tool loops)

    def head(self) -> dict[str, Any]:
        """Everything except the messages, as plain JSON data."""
        return {"agent": self.agent, "model": self.model, "system": self.system, "max_tokens": self.max_tokens,
                "timeout_s": self.timeout_s, "effort": self.effort,
                "tools": [{"name": t.name, "description": t.description, "input_schema": t.input_schema}
                          for t in self.tools],
                "tool_choice": self.tool_choice, "output_schema": self.output_schema,
                "cache_messages": self.cache_messages}

    @classmethod
    def from_parts(cls, head: dict[str, Any], messages: list[dict[str, Any]]) -> "LLMRequest":
        h = dict(head)
        h["tools"] = tuple(ToolSpec(**t) for t in h.get("tools") or [])
        return cls(messages=messages, **h)

    def input_chars(self) -> int:
        """Characters the model reads: system, messages, tools and output schema (basis of the token estimate)."""
        return (len(self.system) + len(canonical_json(self.messages)) + len(canonical_json(self.head()["tools"]))
                + (len(canonical_json(self.output_schema)) if self.output_schema else 0))


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0                     # includes thinking tokens (billed as output)
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0
    thinking_tokens: int | None = None         # only when the provider reports it

    @property
    def prompt_tokens(self) -> int:
        return self.input_tokens + self.cache_write_tokens + self.cache_read_tokens


@dataclass(frozen=True)
class LLMResponse:
    content: list[dict[str, Any]]
    stop_reason: str
    usage: Usage
    model: str
    request_id: str = ""

    def text(self) -> str:
        return "".join(b.get("text", "") for b in self.content if b.get("type") == "text")

    def tool_uses(self) -> list[dict[str, Any]]:
        return [b for b in self.content if b.get("type") == "tool_use"]

    def to_json(self) -> dict[str, Any]:
        return {"content": self.content, "stop_reason": self.stop_reason, "model": self.model,
                "request_id": self.request_id, "usage": self.usage.__dict__}


class ProviderError(Exception):
    """A provider call failed. `transient`: worth retrying (429, 5xx, connection). `billed`: tokens may have been
    charged (the response had started), so the gateway keeps the reservation booked."""

    def __init__(self, message: str, *, transient: bool = False, billed: bool = False, status: int | None = None,
                 kind: str = "error") -> None:
        super().__init__(message)
        self.transient, self.billed, self.status, self.kind = transient, billed, status, kind


class ProviderStop(ProviderError):
    """No further LLM call can succeed in this run (credit exhausted, bad credentials)."""


class ProviderBudgetExhausted(ProviderStop):
    pass


class ProviderUnavailable(ProviderStop):
    pass


class Provider(Protocol):
    name: str

    def complete(self, request: LLMRequest) -> LLMResponse: ...

    def check_access(self, models: list[str]) -> list[str]:
        """A zero-cost check that the credentials work and each model is available (no tokens are billed)."""
        ...


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
