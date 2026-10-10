"""The screener specialist's tools: the gateway's screener toolset with the run's limits (docs/versions/v0.md §5.1).

Every executed screen is stored with all its rows (the random-baseline universe). Error policy:
- ValidationError: returned to the model as an error result with `problem` and `suggestions`, so it can correct;
- a limit (screens, pages, columns, the run's Finviz page loads): returned as an error result, the call is not made;
- FetchError: one error result; a second one fails the step (ToolStepFailed);
- ParseError, BlockedError, CapExceededError: raised at once (layout change or a block; the run stops).
"""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select

from company.core.department import RunContext
from company.services.database.tables import ScreenRow
from company.services.finviz.errors import FetchError, ValidationError

SCREEN_TOOLS = ("run_screen", "run_preset_screen")


class ToolStepFailed(Exception):
    pass


class ScreenerTools:
    def __init__(self, ctx: RunContext, gw: Any, *, attempt: int, allowed: list[str], max_screens: int,
                 max_pages: int, max_columns: int, caller_prefix: str = "research.screen") -> None:
        self.ctx, self.gw, self.attempt, self.allowed = ctx, gw, attempt, set(allowed)
        self.max_screens, self.max_pages, self.max_columns = max_screens, max_pages, max_columns
        self.caller_prefix = caller_prefix
        self.built: dict[str, dict[str, Any]] = {}          # url -> the build_screen arguments
        self.fetch_errors = 0

    # ------------------------------------------------------------------ state
    def screens(self) -> list[ScreenRow]:
        with self.ctx.db.session() as s:
            return list(s.scalars(select(ScreenRow).where(ScreenRow.run_id == self.ctx.run_id,
                                                          ScreenRow.attempt == self.attempt).order_by(ScreenRow.n)))

    def executed(self) -> dict[int, set[str]]:
        return {r.id: {row.get("ticker") for row in r.rows if row.get("ticker")} for r in self.screens()}

    # ------------------------------------------------------------------ executor (called by the gateway's tool loop)
    def __call__(self, tool_uses: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [self._one(t) for t in tool_uses]

    def _one(self, t: dict[str, Any]) -> dict[str, Any]:
        name, args = t["name"], dict(t.get("input") or {})
        try:
            payload = self._run(name, args)
        except ValidationError as e:
            return _result(t, e.to_dict(), error=True)
        except FetchError as e:
            self.fetch_errors += 1
            if self.fetch_errors > 1:
                raise ToolStepFailed(f"second fetch error in the screener step: {e}") from e
            return _result(t, {**e.to_dict(), "note": "Finviz could not be loaded; you may retry once"}, error=True)
        except _Refused as e:
            return _result(t, {"error": "limit", "problem": str(e)}, error=True)
        return _result(t, payload)

    def _run(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name not in self.allowed:
            raise _Refused(f"{name} is not one of your tools")
        if name == "build_screen":
            cols = args.get("columns") or []
            if len(cols) > self.max_columns:
                raise _Refused(f"at most {self.max_columns} columns per screen")
            res = self.gw.call("build_screen", args)
            self.built[res.url] = args
            return res.to_dict()
        if name in SCREEN_TOOLS:
            return self._screen(name, args)
        return self.gw.call(name, args).to_dict()          # list_filters, describe_filter, find_option, ...

    def _screen(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        n = len(self.screens()) + 1
        if n > self.max_screens:
            raise _Refused(f"at most {self.max_screens} screens; answer with the screens you have")
        pages = int(args.get("pages") or 1)
        if pages > self.max_pages:
            raise _Refused(f"at most {self.max_pages} pages per screen")
        if self.ctx.finviz_left() < pages:
            raise _Refused("the run's Finviz page-load budget is used up; answer with the screens you have")
        built: dict[str, Any] = {}
        if name == "run_screen":
            built = self.built.get(args.get("url", ""))
            if built is None:
                raise _Refused("run_screen needs a URL returned by build_screen in this session")
        caller = f"{self.caller_prefix}:{self.ctx.run_id}:{self.attempt}:{n}"
        res = self.ctx.finviz_call(self.gw.call, name, args, caller=caller)
        rows = [r if isinstance(r, dict) else r.model_dump(mode="json") for r in res.to_dict()["rows"]]
        with self.ctx.db.session() as s:
            row = ScreenRow(run_id=self.ctx.run_id, attempt=self.attempt, n=n, caller=caller,
                            kind="custom" if name == "run_screen" else "preset",
                            filters=list(built.get("filters") or []), signal=built.get("signal") or "",
                            sort=built.get("sort") or "", descending=bool(built.get("descending")),
                            columns=list(built.get("columns") or []), preset=args.get("name") or "",
                            urls=res.meta.source_urls, total=res.meta.total_results if res.meta.total_results
                            is not None else getattr(res, "total", None), rows_loaded=res.meta.rows_loaded,
                            rows_dropped=res.meta.rows_dropped, rows_dropped_empty=res.meta.rows_dropped_empty,
                            rows=rows, created_at=self.ctx.now())
            s.add(row)
            s.flush()
            screen_id = row.id
        out = res.to_dict()
        meta = out.pop("meta", {})
        return {"screen_id": screen_id, **out, "notes": meta.get("notes", [])}


class _Refused(Exception):
    pass


def _result(t: dict[str, Any], payload: dict[str, Any], error: bool = False) -> dict[str, Any]:
    block = {"type": "tool_result", "tool_use_id": t["id"], "content": json.dumps(payload, ensure_ascii=False,
                                                                                   default=str)}
    if error:
        block["is_error"] = True
    return block
