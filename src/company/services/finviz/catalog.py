"""Read-only access to the Finviz map (catalog/*.json): capabilities, screener catalog, v0 sections.

The catalog is the single source of truth for every code, label, field key and value type the gateway uses.
Nothing here talks to Finviz.
"""
from __future__ import annotations

import difflib
import json
import os
from functools import cached_property
from pathlib import Path
from typing import Any

ROOT_MARKER = Path("catalog") / "capabilities.json"
V0_SECTIONS = ("quote.overview.header", "quote.overview.snapshot", "quote.etf.snapshot", "quote.overview.profile",
               "quote.overview.news", "quote.overview.why_moving", "quote.overview.analyst_ratings",
               "quote.overview.insider_trading")
# Sections read by code only, never through an agent's tool (the insider book's page, D63)
LIBRARY_SECTIONS = ("insider.latest",)
COLUMN_REF = "screener.custom_column"


def find_root(start: Path | None = None) -> Path:
    """Repository root: env CATALYST_ROOT, else the first parent of this package holding catalog/capabilities.json."""
    env = os.environ.get("CATALYST_ROOT")
    if env:
        root = Path(env).resolve()
        if not (root / ROOT_MARKER).exists():
            raise FileNotFoundError(f"CATALYST_ROOT={env} has no {ROOT_MARKER}")
        return root
    for d in (start or Path(__file__).resolve()).parents:
        if (d / ROOT_MARKER).exists():
            return d
    raise FileNotFoundError(f"no {ROOT_MARKER} above {start or __file__}; set CATALYST_ROOT")


def nearest(value: Any, choices: list[str], n: int = 5) -> list[str]:
    """Closest valid choices for an invalid value (difflib, then prefix matches)."""
    v = str(value).strip().lower()
    lowered = {c.lower(): c for c in choices}
    out = [lowered[m] for m in difflib.get_close_matches(v, list(lowered), n=n, cutoff=0.5)]
    for c in choices:
        if len(out) >= n:
            break
        if v and c not in out and (c.lower().startswith(v) or v in c.lower()):
            out.append(c)
    return out[:n]


def ref_parts(ref: str) -> tuple[str, str]:
    a, b = ref.split(":", 1)
    return a, b


class Catalog:
    def __init__(self, root: Path | None = None) -> None:
        self.root = Path(root) if root else find_root()
        caps = self._json("catalog/capabilities.json")
        self.validators: dict[str, str] = caps["validators"]
        self.capabilities: dict[str, dict] = {c["id"]: c for c in caps["capabilities"]}
        self.filters: list[dict] = self._json("catalog/screener/filters.json")["filters"]
        self.filter_by_prefix: dict[str, dict] = {f["code_prefix"]: f for f in self.filters}
        self.option_by_code: dict[str, tuple[dict, dict]] = {}
        for f in self.filters:
            for o in f["options"]:
                if o.get("code") and (o["code"] not in self.option_by_code or o["availability"] == "free"):
                    self.option_by_code[o["code"]] = (f, o)
        self.signals: list[dict] = [s for s in self._json("catalog/screener/signals.json")["signals"] if s["code"]]
        self.signal_by_code = {s["code"]: s for s in self.signals}
        self.sort_options: list[dict] = self._json("catalog/screener/sort_options.json")["sort_options"]
        self.sort_codes = {s["code"] for s in self.sort_options}
        self.tree: dict = self._json("catalog/screener_tree.json")
        self.views: dict[str, dict] = {str(v["code"]): v for v in self.tree["views"] if v["code"]}
        self.columns: dict[int, dict] = {c["id"]: c for c in self._json("catalog/screener/columns.json")["columns"]}
        # the screener page since 2026-10-21: where each column's value is and how the page shows it
        page = self._json("catalog/screener/page_columns.json")
        self.page_columns: dict[int, dict] = {c["id"]: c for c in page["columns"]}
        self.etf_only_columns: set[int] = set(page.get("etf_only") or [])     # not on the stocks page since 2026-10-21
        self.column_by_key: dict[str, dict] = {c["key"]: c for c in self.columns.values()}
        self.url_spec: dict = self._json("catalog/screener/url.json")
        self.sections: dict[str, dict] = {sid: self._json(f"catalog/sections/{sid}.json")
                                          for sid in V0_SECTIONS + LIBRARY_SECTIONS}

    def _json(self, rel: str) -> Any:
        return json.loads((self.root / rel).read_text(encoding="utf-8"))

    # ------------------------------------------------------------------ capabilities
    @cached_property
    def v0_ids(self) -> list[str]:
        return [cid for cid, c in self.capabilities.items() if c["v0"]]

    def capability(self, cid: str) -> dict:
        return self.capabilities[cid]

    def computed(self, cid: str) -> dict[str, Any]:
        return self.capabilities[cid]["outputs"].get("computed") or {}

    def ref_key(self, ref: str) -> str:
        a, b = ref_parts(ref)
        return self.columns[int(b)]["key"] if a == COLUMN_REF else b

    def ref_value_type(self, ref: str) -> str:
        a, b = ref_parts(ref)
        if a == COLUMN_REF:
            return self.columns[int(b)]["value_type"]
        return self.field(a, b)["value_type"]

    def splits(self, cid: str) -> dict[str, list[tuple[str, dict]]]:
        """source ref -> [(computed key, definition)] for two-value cells (owner decision 2026-10-07)."""
        out: dict[str, list[tuple[str, dict]]] = {}
        for name, d in self.computed(cid).items():
            if isinstance(d, dict):
                for ref in d.get("from") or []:
                    out.setdefault(ref, []).append((name, d))
        return out

    def output_names(self, cid: str, ref: str, key: str, value_type: str) -> list[tuple[str, str]]:
        """(key, value_type) pairs one cell yields: a two-value cell is replaced by its computed parts."""
        entries = self.splits(cid).get(ref, [])
        return [(n, d["value_type"]) for n, d in entries] or [(key, value_type)]

    def attached(self, cid: str, section_id: str) -> list[tuple[str, dict]]:
        """Computed values that come from no cell but belong to a section's record (attach_to, e.g. price_session)."""
        return [(n, d) for n, d in self.computed(cid).items() if isinstance(d, dict) and d.get("attach_to") == section_id]

    def output_refs(self, cid: str, section_id: str) -> list[str]:
        """Free field refs of `section_id` that are outputs of `cid`."""
        return [r for r in self.capabilities[cid]["outputs"]["fields"] if r.startswith(section_id + ":")]

    def output_keys(self, cid: str) -> set[str]:
        """Every key a result of `cid` may carry: field keys, computed names, schema keys (contract test)."""
        o = self.capabilities[cid]["outputs"]
        return ({self.ref_key(r) for r in o["fields"]} | set(o.get("computed") or {}) | set(o.get("schema") or {}))

    def preset(self, name: str) -> dict | None:
        return next((p for p in self.capabilities["run_preset_screen"].get("presets") or [] if p["name"] == name), None)

    # ------------------------------------------------------------------ sections
    def field(self, section_id: str, key: str) -> dict:
        return next(f for f in self.sections[section_id]["fields"] if f["key"] == key)

    def free_fields(self, section_id: str) -> list[dict]:
        return [f for f in self.sections[section_id]["fields"] if f["availability"] == "free"]

    def label_map(self, section_id: str) -> dict[str, dict]:
        """label -> field record (labels are unique per section; duplicates carry ' (2)')."""
        return {f["label"]: f for f in self.sections[section_id]["fields"]}

    # ------------------------------------------------------------------ screener
    def free_codes(self) -> list[str]:
        return sorted(c for c, (_, o) in self.option_by_code.items() if o["availability"] == "free")

    def default_columns(self) -> list[int]:
        return [cid for cid, c in self.columns.items() if c.get("selected_in_default_custom_view")]
