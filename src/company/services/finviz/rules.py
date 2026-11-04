"""Mandatory screen rules and visible-data guards.

- required_filters (config/finviz_rules.yaml): validated against the catalog at startup, appended to every
  executed screen; a caller's other option of the same filter is an error.
- required_columns (config/finviz_rules.yaml): columns every executed screen returns (News Time, for the research
  step's candidate rule, owner 2026-10-26).
- row_bounds (config/finviz_rules.yaml): a lower and/or upper bound on a numeric screener column that no single free
  option expresses (owner decision 2026-10-10, 0002 D43). The column is added to every executed screen; rows outside
  the bound, or without a value, are dropped before anything is returned or logged.
- Elite guard: only free option codes are ever sent (Finviz ignores unknown codes silently).
- Debug pages: a page that failed to parse is saved to data/debug/ only after masking with the existing
  scripts/mapping/mask_hidden_data.py. That module is imported lazily here, on this error path only; the normal
  request path never touches scripts/mapping (owner decision 2026-10-07: the cache holds parsed results).
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import re
from pathlib import Path
from urllib.parse import urlparse

import yaml

from .catalog import Catalog, nearest
from .errors import ValidationError

# /screener/stocks: the screener's address since 2026-10-21 (/screener redirects there), same page and masking rules
SECTION_BY_PATH = {"/stock": "quote.overview", "/quote.ashx": "quote.overview", "/screener": "screener.views",
                   "/screener/stocks": "screener.views", "/screener/etf": "screener.views"}
NUMERIC_TYPES = {"decimal", "integer", "number_with_suffix", "percent"}


def check_filter_code(catalog: Catalog, code: str, input_name: str = "filters") -> tuple[dict, dict]:
    """-> (filter, option) for a free option code, else ValidationError with the nearest valid codes."""
    hit = catalog.option_by_code.get(code)
    if hit is None:
        prefix = code.rsplit("_", 1)[0] if "_" in code else code
        f = catalog.filter_by_prefix.get(prefix) or catalog.filter_by_prefix.get(code)
        if f is not None and f["option_style"] == "elite_locked":
            raise ValidationError(input_name, code, f"filter {f['code_prefix']} ({f['label']}) is Elite-only; no free option")
        pool = ([o["code"] for o in f["options"] if o.get("code") and o["availability"] == "free"]
                if f is not None else catalog.free_codes())
        raise ValidationError(input_name, code, "unknown filter code (describe_filter lists the valid codes)",
                              nearest(code, pool))
    f, o = hit
    if o["availability"] != "free":
        raise ValidationError(input_name, code, f"Elite-only option of {f['code_prefix']} ({o['label']})",
                              nearest(code, [x["code"] for x in f["options"] if x.get("code") and x["availability"] == "free"]))
    return f, o


class Rules:
    def __init__(self, catalog: Catalog, path: Path) -> None:
        self.catalog = catalog
        self.path = Path(path)
        cfg = yaml.safe_load(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        req = (cfg or {}).get("required_filters") or []
        if not isinstance(req, list):
            raise ValidationError("required_filters", req, f"must be a list in {self.path}")
        seen: dict[str, str] = {}
        for code in req:
            f, _ = check_filter_code(catalog, str(code), "required_filters")
            if f["code_prefix"] in seen:
                raise ValidationError("required_filters", [seen[f["code_prefix"]], code],
                                      f"two options of filter {f['code_prefix']} in {self.path}")
            seen[f["code_prefix"]] = str(code)
        self.required: list[str] = [str(c) for c in req]
        self.row_bounds: dict[str, dict[str, float]] = self._row_bounds((cfg or {}).get("row_bounds") or {})
        cols = (cfg or {}).get("required_columns") or []
        unknown = [c for c in cols if c not in catalog.column_by_key] if isinstance(cols, list) else cols
        if unknown:
            raise ValidationError("required_columns", unknown, f"not screener column keys in {self.path}",
                                  nearest(str(unknown[0] if isinstance(unknown, list) else unknown),
                                          list(catalog.column_by_key)))
        self.required_columns: list[str] = [str(c) for c in cols]

    def _row_bounds(self, raw: object) -> dict[str, dict[str, float]]:
        if not isinstance(raw, dict):
            raise ValidationError("row_bounds", raw, f"must be a mapping of column key -> {{min, max}} in {self.path}")
        out: dict[str, dict[str, float]] = {}
        for key, spec in raw.items():
            col = self.catalog.column_by_key.get(key)
            if col is None or col["value_type"] not in NUMERIC_TYPES:
                raise ValidationError("row_bounds", key, f"not a numeric screener column key in {self.path}",
                                      nearest(str(key), [k for k, c in self.catalog.column_by_key.items()
                                                         if c["value_type"] in NUMERIC_TYPES]))
            if not isinstance(spec, dict) or not spec or set(spec) - {"min", "max"} or \
                    not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in spec.values()):
                raise ValidationError("row_bounds", {key: spec}, f"needs a numeric min and/or max in {self.path}")
            if "min" in spec and "max" in spec and spec["min"] > spec["max"]:
                raise ValidationError("row_bounds", {key: spec}, f"min above max in {self.path}")
            out[str(key)] = {k: float(v) for k, v in spec.items()}
        return out

    def describe_bounds(self) -> str:
        def num(v: float) -> str:
            return f"{v:,.0f}" if v == int(v) else f"{v:g}"
        parts = []
        for key, b in self.row_bounds.items():
            parts += [f"{key} >= {num(b['min'])}"] if "min" in b else []
            parts += [f"{key} <= {num(b['max'])}"] if "max" in b else []
        return ", ".join(parts)

    def with_bound_columns(self, columns: list[int]) -> list[int]:
        """The screen's columns plus the column of every row bound and every required column (appended when
        missing)."""
        ids = list(columns)
        def cid_of(c: object) -> int | None:
            s = str(c).strip()
            return int(s) if s.isdigit() else (self.catalog.column_by_key.get(s) or {}).get("id")
        present = {cid_of(c) for c in ids}
        for key in [*self.row_bounds, *self.required_columns]:
            cid = self.catalog.column_by_key[key]["id"]
            if cid not in present:
                ids.append(cid)
        return ids

    def apply_bounds(self, rows: list[dict]) -> tuple[list[dict], dict[str, int], list[str]]:
        """-> (rows inside every bound, counts, a note). A row without a value for a bounded column is dropped too.

        counts: rows_loaded (parsed from the pages), rows_dropped (outside a bound or without a value) and
        rows_dropped_empty (the part of rows_dropped without a value); rows left = rows_loaded - rows_dropped."""
        empty = [r for r in rows if any(r.get(key) is None for key in self.row_bounds)]

        def inside(row: dict) -> bool:
            for key, b in self.row_bounds.items():
                v = row.get(key)
                if v is None or ("min" in b and v < b["min"]) or ("max" in b and v > b["max"]):
                    return False
            return True
        kept = [r for r in rows if inside(r)]
        counts = {"rows_loaded": len(rows), "rows_dropped": len(rows) - len(kept), "rows_dropped_empty": len(empty)}
        if not self.row_bounds:
            return kept, counts, []
        return kept, counts, [f"row bounds from {self.path.name} ({self.describe_bounds()}): {counts['rows_dropped']} "
                              f"of {len(rows)} loaded rows dropped ({len(empty)} without a value); the total counts "
                              "them"]

    def conflicts(self, filters: list[str]) -> list[str]:
        """The mandatory filters that `filters` contradict (another option of the same filter)."""
        out = []
        for code in self.required:
            prefix = self.catalog.option_by_code[code][0]["code_prefix"]
            if any(self.catalog.option_by_code.get(mine, ({},))[0].get("code_prefix") == prefix and mine != code
                   for mine in filters):
                out.append(code)
        return out

    def merge(self, filters: list[str]) -> tuple[list[str], list[str]]:
        """-> (filters + mandatory ones, mandatory filters applied). Conflict -> ValidationError."""
        merged = list(filters)
        for code in self.required:
            f, _ = check_filter_code(self.catalog, code, "required_filters")
            for mine in filters:
                mf = self.catalog.option_by_code.get(mine, ({},))[0]
                if mf.get("code_prefix") == f["code_prefix"] and mine != code:
                    raise ValidationError("filters", mine, f"conflicts with the mandatory filter {code} "
                                          f"({f['label']}) from {self.path.name}", [code])
            if code not in merged:
                merged.append(code)
        return merged, list(self.required)


# ----------------------------------------------------------------------------- debug pages (error path only)
def _masking_module(root: Path):
    path = root / "scripts" / "mapping" / "mask_hidden_data.py"
    spec = importlib.util.spec_from_file_location("mask_hidden_data", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def save_debug_page(root: Path, debug_dir: Path, text: str, url: str, problem: str, capability: str | None) -> Path:
    """Mask the page with mask_hidden_data.mask_page and save it with a .meta.json sidecar; -> html path.

    Raises (MaskingError, ImportError, OSError) if the page cannot be masked or written: then nothing is saved.
    """
    path = urlparse(url).path
    section_id = SECTION_BY_PATH.get(path) or ("news.article" if re.match(r"^/news/\d+/", path) else None)
    if section_id is None:
        raise ValueError(f"no masking section for {path}")
    masked = _masking_module(root).mask_page(text, section_id, url)
    now = dt.datetime.now(dt.timezone.utc)
    slug = re.sub(r"[^A-Za-z0-9]+", "_", urlparse(url).path + "_" + urlparse(url).query).strip("_")[:80]
    debug_dir.mkdir(parents=True, exist_ok=True)
    out = debug_dir / f"{now:%Y%m%dT%H%M%SZ}_{slug}.html"
    out.write_text(masked, encoding="utf-8")
    out.with_name(out.stem + ".meta.json").write_text(json.dumps({
        "url": url, "section_id": section_id, "capability": capability, "problem": problem,
        "saved_at": now.isoformat(timespec="seconds"), "masked_by": "scripts/mapping/mask_hidden_data.py mask_page",
    }, indent=2), encoding="utf-8")
    return out
