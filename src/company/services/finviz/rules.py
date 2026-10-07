"""Mandatory screen rules and visible-data guards.

- required_filters (config/finviz_rules.yaml): validated against the catalog at startup, appended to every
  executed screen; a caller's other option of the same filter is an error.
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

SECTION_BY_PATH = {"/stock": "quote.overview", "/quote.ashx": "quote.overview", "/screener": "screener.views"}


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
    section_id = SECTION_BY_PATH.get(path)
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
