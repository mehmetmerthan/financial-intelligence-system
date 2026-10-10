"""Pydantic output models. Record and row models are built from the catalog (field keys, value types and the
computed single-value keys of two-value cells), so no field key is copied by hand.
"""
from __future__ import annotations

import datetime as dt
from functools import lru_cache
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, SerializeAsAny, create_model

from .catalog import Catalog

PY_TYPES: dict[str, Any] = {
    "decimal": float, "percent": float, "number_with_suffix": float, "currency": float, "integer": int,
    "boolean": bool, "date": dt.date, "datetime": dt.datetime, "text_list": list[str],
}
STRICT = ConfigDict(extra="forbid")


def py_type(value_type: str) -> Any:
    return PY_TYPES.get(value_type, str)


class Meta(BaseModel):
    """Provenance of every result (docs/history/briefs/FINVIZ_GATEWAY_PROMPT.md §4.4)."""
    model_config = STRICT
    capability: str
    source_urls: list[str] = []
    fetched_at: Optional[dt.datetime] = None
    from_cache: bool = False
    requests_used: int = 0
    sections: list[str] = []
    mandatory_filters_applied: Optional[list[str]] = None
    total_results: Optional[int] = None
    rows_loaded: Optional[int] = None           # screens: rows parsed from the loaded pages (before row bounds)
    rows_dropped: Optional[int] = None          # screens: rows dropped by row bounds, incl. rows without a value
    rows_dropped_empty: Optional[int] = None    # screens: the part of rows_dropped without a value
    notes: list[str] = []
    parse_warnings: list[dict[str, str]] = []   # LLM-only cells kept as their raw visible text (owner, 2026-10-09)


class Result(BaseModel):
    model_config = STRICT
    meta: Meta

    def to_dict(self) -> dict:
        return self.model_dump(mode="json")


class QuoteResult(Result):
    header: SerializeAsAny[BaseModel]
    snapshot: SerializeAsAny[BaseModel]
    profile: Optional[SerializeAsAny[BaseModel]] = None


class NewsResult(Result):
    news: list[SerializeAsAny[BaseModel]]
    why_moving: Optional[SerializeAsAny[BaseModel]] = None


class TrackPricesResult(Result):
    rows: list[SerializeAsAny[BaseModel]]
    missing_tickers: list[str]


class PriceBarsResult(Result):
    """Library-only (not a capability): daily bars for the v0 audit (docs/versions/v0.md §6.2)."""
    rows: list[SerializeAsAny[BaseModel]]
    missing_tickers: list[str]        # requested in a chunk that loaded, but Finviz returned no row
    failed_tickers: list[str]         # in a chunk whose request failed: nothing is known about them
    errors: list[str]


class PresetScreenResult(Result):
    rows: list[SerializeAsAny[BaseModel]]


class ScreenResult(Result):
    rows: list[dict[str, Any]]   # keys = column keys of the chosen columns (+ computed splits)
    total: int


class AnalystRatingsResult(Result):
    analyst_ratings: list[SerializeAsAny[BaseModel]]
    snapshot: SerializeAsAny[BaseModel]


class InsiderResult(Result):
    insider_trading: list[SerializeAsAny[BaseModel]]
    snapshot: SerializeAsAny[BaseModel]


class FilterSummary(BaseModel):
    model_config = STRICT
    name: str
    code_prefix: str
    description: str
    option_count: int


class FilterOption(BaseModel):
    model_config = STRICT
    label: str
    code: str
    semantics: Optional[dict[str, Any]] = None


class SignalRow(BaseModel):
    model_config = STRICT
    name: str
    code: str


class ColumnRow(BaseModel):
    model_config = STRICT
    id: int
    header: str
    group: str
    key: str


class ListFiltersResult(Result):
    rows: list[FilterSummary]


class DescribeFilterResult(Result):
    description: str
    options: list[FilterOption]


class FindOptionResult(Result):
    code: str
    label: str
    semantics: Optional[dict[str, Any]] = None


class ListSignalsResult(Result):
    rows: list[SignalRow]


class ListColumnsResult(Result):
    rows: list[ColumnRow]


class BuildScreenResult(Result):
    url: str


class Models:
    """Record/row models derived from the catalog for one gateway instance."""

    def __init__(self, catalog: Catalog) -> None:
        self.catalog = catalog

    @lru_cache(maxsize=None)
    def record(self, section_id: str, capability: str) -> type[BaseModel]:
        fields: dict[str, Any] = {}
        refs = set(self.catalog.output_refs(capability, section_id))  # only the capability's fields of this section
        for f in self.catalog.free_fields(section_id):
            if f"{section_id}:{f['key']}" not in refs:
                continue
            for name, vt in self.catalog.output_names(capability, f"{section_id}:{f['key']}", f["key"], f["value_type"]):
                fields[name] = (Optional[py_type(vt)], None)
        for name, d in self.catalog.attached(capability, section_id):
            fields[name] = (Optional[py_type(d["value_type"])], None)
        name = "".join(p.capitalize() for p in section_id.replace(".", "_").split("_")) + "Record"
        return create_model(name, __config__=STRICT, **fields)

    @lru_cache(maxsize=None)
    def columns_row(self, column_ids: tuple[int, ...], capability: str) -> type[BaseModel]:
        fields: dict[str, Any] = {}
        for cid in column_ids:
            col = self.catalog.columns[cid]
            for name, vt in self.catalog.output_names(capability, f"screener.custom_column:{cid}", col["key"], col["value_type"]):
                fields[name] = (Optional[py_type(vt)], None)
        return create_model(f"{capability.title().replace('_', '')}Row", __config__=STRICT, **fields)
