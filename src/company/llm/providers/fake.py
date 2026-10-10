"""Fake provider: scripted or rule-based answers for offline tests and `company run-daily --dry-run`.

Replies are chosen per agent: a list is consumed in order, a callable builds the reply from the request. It can
answer with text, tool calls, a refusal, a truncation or an error, and it records every request it receives.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from typing import Any, Callable, Union

from .base import LLMRequest, LLMResponse, ProviderError, Usage


@dataclass
class FakeReply:
    text: str | None = None
    json: Any = None                                        # serialized as the text answer
    tool_uses: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    stop_reason: str | None = None                          # e.g. "refusal" or "max_tokens"
    error: ProviderError | None = None
    usage: Usage | None = None


Responder = Callable[[LLMRequest], FakeReply]
Script = Union[Responder, list]


class FakeProvider:
    name = "fake"

    def __init__(self, scripts: dict[str, Script] | None = None, default: Script | None = None) -> None:
        self.scripts = dict(scripts or {})
        self.default = default
        self.requests: list[LLMRequest] = []
        self._n = 0
        self.access_error: Exception | None = None          # tests: what check_access raises
        self.access_checks: list[list[str]] = []

    def check_access(self, models: list[str]) -> list[str]:
        self.access_checks.append(list(models))
        if self.access_error is not None:
            raise self.access_error
        return [f"{m}: fake provider" for m in models]

    def _reply(self, req: LLMRequest) -> FakeReply:
        script = self.scripts.get(req.agent, self.default)
        if script is None:
            raise AssertionError(f"fake provider has no script for agent {req.agent!r}")
        if callable(script):
            return script(req)
        if not script:
            raise AssertionError(f"fake provider ran out of replies for agent {req.agent!r}")
        return script.pop(0)

    def complete(self, req: LLMRequest) -> LLMResponse:
        self.requests.append(req)
        reply = self._reply(req)
        if reply.error is not None:
            raise reply.error
        self._n += 1
        text = reply.text if reply.text is not None else (json.dumps(reply.json) if reply.json is not None else "")
        content: list[dict[str, Any]] = [{"type": "text", "text": text}] if text else []
        for i, (name, args) in enumerate(reply.tool_uses):
            content.append({"type": "tool_use", "id": f"toolu_fake_{self._n}_{i}", "name": name, "input": args})
        stop = reply.stop_reason or ("tool_use" if reply.tool_uses else "end_turn")
        usage = reply.usage or Usage(input_tokens=math.ceil(req.input_chars() / 4),
                                     output_tokens=max(1, math.ceil(len(json.dumps(content)) / 4)))
        return LLMResponse(content=content, stop_reason=stop, usage=usage, model=req.model,
                           request_id=f"fake-{self._n}")
