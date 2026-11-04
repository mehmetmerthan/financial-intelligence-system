"""Typed gateway errors. Every error has `to_dict()` so an AI (CLI --json, MCP) can read and correct it."""
from __future__ import annotations

from typing import Any


class FinvizGatewayError(Exception):
    """Base class; `details` holds the machine-readable fields."""

    def __init__(self, message: str, **details: Any) -> None:
        super().__init__(message)
        self.details = details

    def to_dict(self) -> dict[str, Any]:
        return {"error": type(self).__name__, "message": str(self), **self.details}


class ValidationError(FinvizGatewayError):
    """An input is invalid; nothing was sent to Finviz. `suggestions` lists the nearest valid values."""

    def __init__(self, input: str, value: Any, problem: str, suggestions: list[Any] | None = None) -> None:
        suggestions = list(suggestions or [])
        msg = f"{input}={value!r}: {problem}" + (f" (nearest valid: {', '.join(map(str, suggestions))})" if suggestions else "")
        super().__init__(msg, input=input, value=value, problem=problem, suggestions=suggestions)
        self.input, self.value, self.problem, self.suggestions = input, value, problem, suggestions


class BlockedError(FinvizGatewayError):
    """Finviz answered 403 / 429 / CAPTCHA (or the circuit breaker is open): no request until `until`."""

    def __init__(self, reason: str, until: str, url: str | None = None) -> None:
        super().__init__(f"Finviz access blocked: {reason}; the gateway refuses Finviz requests until {until}",
                         reason=reason, until=until, url=url)
        self.reason, self.until = reason, until


class ArticleBlockedError(FinvizGatewayError):
    """A Finviz-hosted article page answered 403 / 429 / CAPTCHA, or article pages are already stopped for the New York
    day (decision D46). Deliberately not a BlockedError: it never opens the circuit breaker and never stops a run; the
    news reader falls back to another source."""

    def __init__(self, reason: str, url: str | None = None) -> None:
        super().__init__(f"Finviz article pages are stopped for today: {reason}", reason=reason, url=url)
        self.reason = reason


class ParseError(FinvizGatewayError):
    """The page does not match the catalog; no partial data is returned. A masked copy may be in data/debug/."""

    def __init__(self, problem: str, url: str | None = None, capability: str | None = None,
                 debug_path: str | None = None) -> None:
        super().__init__(f"page does not match the catalog: {problem}", problem=problem, url=url,
                         capability=capability, debug_path=debug_path)
        self.problem, self.url, self.capability, self.debug_path = problem, url, capability, debug_path

    def with_context(self, url: str | None = None, capability: str | None = None,
                     debug_path: str | None = None, debug_note: str | None = None) -> "ParseError":
        problem = self.problem + (f" [{debug_note}]" if debug_note else "")
        return ParseError(problem, url or self.url, capability or self.capability, debug_path or self.debug_path)


class CapExceededError(FinvizGatewayError):
    """A request cap (daily requests, pages or tickers per call) would be exceeded."""

    def __init__(self, limit_name: str, limit: int, used: int, problem: str | None = None) -> None:
        super().__init__(problem or f"{limit_name} cap reached ({used} of {limit})",
                         limit_name=limit_name, limit=limit, used=used)
        self.limit_name, self.limit, self.used = limit_name, limit, used


class FetchError(FinvizGatewayError):
    """Finviz could not be reached or answered unexpectedly (after the allowed retries)."""

    def __init__(self, problem: str, url: str | None = None, status: int | str | None = None) -> None:
        super().__init__(f"Finviz request failed: {problem}", problem=problem, url=url, status=status)
        self.problem, self.url, self.status = problem, url, status
