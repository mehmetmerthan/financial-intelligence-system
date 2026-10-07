"""Checks for the capability catalog (docs/history/briefs/CAPABILITY_CATALOG_PROMPT.md §4.5); also run by check_consistency.py.

Usage:
  .venv/Scripts/python scripts/mapping/check_capabilities.py            # checks + negative self-test

Checks (on the generated files; no page loads):
  1. every output reference exists in the catalog and is `free`; excluded references exist and are not free
     (visuals: free_visual with usage_status deferred); screener schema paths resolve
  2. every role capability exists; every role prompt file exists
  3. the brief's minimum capability set exists with its v0 flags; shares_request_with is symmetric
  4. every free inventory section and every catalog block is served by a capability or has a not_served reason
  5. screener tree counts match the catalog (filters, per-filter option counts, stock view, signals, views, columns)
  6. preset screens use known signal, filter and column codes
  7. prompt-facing files: token estimate (characters / 4); screener-tree.stock.md must stay under 4,000
  8. computed outputs (owner decision 2026-10-07, one key = one scalar): every source ref exists, is free and is an
     output of the capability; `same_as` names a catalog value with the same key; a computed key that is also a
     catalog key must declare `same_as` or be the key of its own source cell; a value from no cell (attach_to)
     names an output section of the capability
Negative test: each check is run once more on an in-memory copy with one deliberate error injected; a check
that does not report its injected error is a failure. Exit 1 on any failure (owner rule: no silent errors).
"""
from __future__ import annotations

import copy
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

ROOT = common.ROOT
TOKEN_LIMIT = {"docs/finviz/screener-tree.stock.md": 4000}
MIN_SET = {"get_quote": True, "get_news": True, "get_analyst_ratings": True, "get_insider": True,  # v0 since 2026-10-07
           "get_insider_market": False, "get_filings": False, "get_financials": False, "get_short_interest": False,
           "get_options": False, "get_market_news": False, "get_market_overview": False, "get_groups": False,
           "get_calendar": False, "track_prices": True, "run_preset_screen": True,
           # screener toolset in v0 since docs/history/briefs/FINVIZ_GATEWAY_PROMPT.md (2026-10-06): the AI chooses its own filters
           "list_filters": True, "describe_filter": True, "find_option": True, "list_signals": True,
           "list_columns": True, "build_screen": True, "run_screen": True}
NON_FREE_INV = ("elite_only", "login_required", "not found")


def jload(rel: str):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def load_data() -> dict:
    sections = {}
    for p in sorted((ROOT / "catalog" / "sections").glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        sections[d["section_id"]] = d
    roles = jload("catalog/role_views.json")["roles"]
    prompt_files = sorted({f for r in roles.values() for f in r["prompt_files"]} | set(TOKEN_LIMIT))
    import yaml
    vis = {v["id"]: v for v in yaml.safe_load((ROOT / "config" / "visual_elements.yaml").read_text(encoding="utf-8"))["elements"]}
    return {
        "fields": {(sid, r["key"]): r["availability"] for sid, s in sections.items() for r in s["fields"]},
        "blocks": sorted(sections),
        "columns": {c["id"] for c in jload("catalog/screener/columns.json")["columns"]},
        "column_keys": {c["id"]: c["key"] for c in jload("catalog/screener/columns.json")["columns"]},
        "filters": jload("catalog/screener/filters.json")["filters"],
        "signals": [s["code"] for s in jload("catalog/screener/signals.json")["signals"] if s["code"]],
        "views": jload("catalog/screener/views.json")["views"],
        "caps": jload("catalog/capabilities.json")["capabilities"],
        "roles": roles,
        "tree": jload("catalog/screener_tree.json"),
        "site": jload("catalog/site_tree.json"),
        "visuals": vis,
        "inventory": inventory_ids(),
        "texts": {f: ((ROOT / f).read_text(encoding="utf-8") if (ROOT / f).exists() else None) for f in prompt_files},
    }


def inventory_ids() -> dict:
    text = (common.DOCS_DIR / "site-inventory.md").read_text(encoding="utf-8").split("## Documentation map")[0]
    out = {}
    for line in text.splitlines():
        if line.startswith("| `"):
            cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip())[1:-1]]
            out[re.match(r"`([a-z0-9_.]+)`", cells[0])[1]] = cells[5]
    return out


def resolve_path(spec: str) -> bool:
    file, path = spec.split("#", 1)
    p = ROOT / file
    if not p.exists():
        return False
    objs = [json.loads(p.read_text(encoding="utf-8"))]
    for seg in path.split("."):
        key, many = (seg[:-2], True) if seg.endswith("[]") else (seg, False)
        objs = [x for o in objs if isinstance(o, dict) and key in o
                for x in (o[key] if many and isinstance(o[key], list) else [o[key]])]
        if not objs:
            return False
    return True


# ----------------------------------------------------------------------------- checks (each returns errors)
def check_outputs(d: dict) -> list[str]:
    errs = []
    for c in d["caps"]:
        for ref in c["outputs"]["fields"]:
            a, b = ref.split(":", 1)
            if a == "screener.custom_column":
                if not (b.isdigit() and int(b) in d["columns"]):
                    errs.append(f"{c['id']}: output {ref} does not exist")
            elif (a, b) not in d["fields"]:
                errs.append(f"{c['id']}: output {ref} does not exist")
            elif d["fields"][(a, b)] != "free":
                errs.append(f"{c['id']}: output {ref} is {d['fields'][(a, b)]}, not free")
        for e in c["excluded_fields"]:
            a, b = e["ref"].split(":", 1)
            if a == "visual":
                v = d["visuals"].get(b)
                if not v or v["availability"] != "free_visual" or v.get("usage_status") != "deferred":
                    errs.append(f"{c['id']}: excluded {e['ref']} is not a deferred free_visual element")
            elif d["fields"].get((a, b)) in (None, "free"):
                errs.append(f"{c['id']}: excluded {e['ref']} missing or free")
        for k, spec in (c["outputs"].get("schema") or {}).items():
            for m in re.findall(r"catalog/[^\s#)]+#[^\s)]+", str(spec)):
                if not resolve_path(m):
                    errs.append(f"{c['id']}: schema {k} path {m} does not resolve")
        if c["kind"] == "fixed" and not c["outputs"]["fields"]:
            errs.append(f"{c['id']}: no outputs")
        for k, v in (c["outputs"].get("computed") or {}).items():
            if not v or not str(v).strip():
                errs.append(f"{c['id']}: computed output {k} has no description")
    tp = next((c for c in d["caps"] if c["id"] == "track_prices"), None)
    if tp and "missing_tickers" not in (tp["outputs"].get("computed") or {}):
        errs.append("track_prices: contract must report missing_tickers (owner decision 2026-10-06)")
    return errs


def check_roles(d: dict) -> list[str]:
    ids = {c["id"] for c in d["caps"]}
    errs = [f"role {r}: unknown capability {c}" for r, v in d["roles"].items() for c in v["capabilities"] if c not in ids]
    errs += [f"role {r}: prompt file {f} missing" for r, v in d["roles"].items() for f in v["prompt_files"]
             if d["texts"].get(f) is None]
    return errs


def check_min_set(d: dict) -> list[str]:
    by = {c["id"]: c for c in d["caps"]}
    errs = [f"minimum capability {k} missing" for k in MIN_SET if k not in by]
    errs += [f"{k}: v0 is {by[k]['v0']}, brief says {v}" for k, v in MIN_SET.items() if k in by and by[k]["v0"] != v]
    for c in d["caps"]:
        for o in c["shares_request_with"]:
            if o not in by or c["id"] not in by[o]["shares_request_with"]:
                errs.append(f"shares_request_with not symmetric: {c['id']} -> {o}")
    return errs


def check_served(d: dict) -> list[str]:
    errs, seen_sec, seen_blk = [], set(), set()
    for a in d["site"]["areas"]:
        for s in a["sections"]:
            seen_sec.add(s["id"])
            free = not any(s["availability"].startswith(x) for x in NON_FREE_INV)
            if free and not s["served_by"] and not s.get("not_served"):
                errs.append(f"free section {s['id']} neither served nor not_served")
            for b in s["blocks"]:
                seen_blk.add(b["id"])
                if b["availability"] == "free" and not b["served_by"] and not b.get("not_served"):
                    errs.append(f"block {b['id']} neither served nor not_served")
    errs += [f"inventory section {i} missing from the site tree" for i in d["inventory"] if i not in seen_sec]
    errs += [f"catalog block {b} missing from the site tree" for b in d["blocks"] if b not in seen_blk]
    return errs


def check_tree(d: dict) -> list[str]:
    t, errs = d["tree"], []
    free_n = {f["code_prefix"]: sum(1 for o in f["options"] if o["availability"] == "free" and o["kind"] != "custom_range")
              for f in d["filters"]}
    tf = [x for tab in t["tabs"] for x in tab["filters"]]
    stock = [f for f in d["filters"] if f["applies_to"] in ("stock", "both") and free_n[f["code_prefix"]]]
    want = {"filters": len(d["filters"]), "filters_stock_view": len(stock), "signals": len(d["signals"]),
            "views": len(d["views"]), "columns": len(d["columns"])}
    errs += [f"screener tree count {k} = {t['counts'].get(k)}, catalog {v}" for k, v in want.items() if t["counts"].get(k) != v]
    if len(tf) != len(d["filters"]):
        errs.append(f"screener tree lists {len(tf)} filters, catalog {len(d['filters'])}")
    errs += [f"{x['code_prefix']}: option_count {x['option_count']}, catalog {free_n.get(x['code_prefix'])}"
             for x in tf if x["option_count"] != free_n.get(x["code_prefix"])]
    ids = [i for g in t["column_groups"] for i in g["column_ids"]]
    if sorted(ids) != sorted(d["columns"]):
        errs.append("column groups do not cover the catalog columns exactly")
    text = d["texts"].get("docs/finviz/screener-tree.stock.md") or ""
    lines = len(re.findall(r"^- .+ `[a-z0-9_]+` — ", text, flags=re.M))
    if lines != len(stock):
        errs.append(f"screener-tree.stock.md has {lines} filter lines, expected {len(stock)}")
    return errs


def check_presets(d: dict) -> list[str]:
    codes = {o["code"] for f in d["filters"] for o in f["options"] if o.get("code") and o["availability"] == "free"}
    errs = []
    for c in d["caps"]:
        for p in c.get("presets") or []:
            q = dict(x.split("=", 1) for x in p["url"].split("?", 1)[1].split("&"))
            if q.get("s") and q["s"] not in d["signals"]:
                errs.append(f"preset {p['name']}: unknown signal {q['s']}")
            errs += [f"preset {p['name']}: unknown or non-free filter {f}" for f in q.get("f", "").split(",") if f and f not in codes]
            errs += [f"preset {p['name']}: unknown column {x}" for x in q.get("c", "").split(",") if x and int(x) not in d["columns"]]
    return errs


def check_tokens(d: dict) -> list[str]:
    errs = []
    for f, lim in TOKEN_LIMIT.items():
        text = d["texts"].get(f)
        if text is None:
            errs.append(f"{f} missing")
        elif round(len(text) / 4) >= lim:
            errs.append(f"{f}: ~{round(len(text) / 4)} tokens, limit {lim}")
    for r, v in d["roles"].items():
        for f, t in v["prompt_tokens"].items():
            if d["texts"].get(f) is not None and round(len(d["texts"][f]) / 4) != t:
                errs.append(f"role {r}: token estimate of {f} is stale ({t})")
    return errs


def _ref_info(d: dict, ref: str) -> tuple[str | None, str | None]:
    """-> (key, availability) of a catalog reference, (None, None) if it does not exist."""
    a, b = ref.split(":", 1)
    if a == "screener.custom_column":
        return (d["column_keys"][int(b)], "free") if b.isdigit() and int(b) in d["column_keys"] else (None, None)
    av = d["fields"].get((a, b))
    return (b, av) if av else (None, None)


def check_computed(d: dict) -> list[str]:
    errs = []
    catalog_keys = {k for _, k in d["fields"]} | set(d["column_keys"].values())
    for c in d["caps"]:
        o = c["outputs"]
        for name, v in (o.get("computed") or {}).items():
            if isinstance(v, str):
                continue  # plain description (checked by check_outputs)
            if not (v.get("description") or "").strip() or not v.get("value_type") or bool(v.get("from")) == bool(v.get("attach_to")):
                errs.append(f"{c['id']}: computed {name} needs value_type, description and either from or attach_to")
            if v.get("attach_to") and not any(f.startswith(v["attach_to"] + ":") for f in o["fields"]):
                errs.append(f"{c['id']}: computed {name} attach_to {v['attach_to']} is not an output section")
            src_keys = set()
            for ref in v.get("from") or []:
                key, av = _ref_info(d, ref)
                if key is None or av != "free":
                    errs.append(f"{c['id']}: computed {name} source {ref} missing or not free")
                    continue
                src_keys.add(key)
                if ref not in o["fields"] and not (ref.startswith("screener.custom_column:") and "rows" in (o.get("schema") or {})):
                    errs.append(f"{c['id']}: computed {name} source {ref} is not an output of the capability")
            if v.get("same_as"):
                key, _ = _ref_info(d, v["same_as"])
                if key != name:
                    errs.append(f"{c['id']}: computed {name} same_as {v['same_as']} has key {key}")
            elif name in catalog_keys and name not in src_keys:
                errs.append(f"{c['id']}: computed {name} reuses a catalog key without same_as")
    return errs


CHECKS = [("outputs exist and are free", check_outputs), ("roles", check_roles),
          ("minimum set, v0, shared requests", check_min_set), ("served or not_served", check_served),
          ("screener tree counts", check_tree), ("preset screens", check_presets), ("prompt token sizes", check_tokens),
          ("computed outputs", check_computed)]


def run_checks(d: dict | None = None) -> list[str]:
    d = d or load_data()
    return [f"[{name}] {e}" for name, fn in CHECKS for e in fn(d)]


# ----------------------------------------------------------------------------- negative test
def _cap(d, cid):
    return next(c for c in d["caps"] if c["id"] == cid)


def _free_section(d):
    return next(s for a in d["site"]["areas"] for s in a["sections"] if s["id"] == "groups")


INJECT = {
    "outputs exist and are free": [
        lambda d: _cap(d, "track_prices")["outputs"].__setitem__("computed", None),
        lambda d: _cap(d, "get_quote")["outputs"]["fields"].append("quote.overview.snapshot:no_such_key"),
        lambda d: _cap(d, "get_quote")["outputs"]["fields"].append("quote.etf.snapshot:etf_nav_per_share")],
    "roles": [lambda d: d["roles"]["news_analyst"]["capabilities"].append("get_everything")],
    "minimum set, v0, shared requests": [lambda d: _cap(d, "get_news").__setitem__("v0", False)],
    "served or not_served": [lambda d: (_free_section(d).__setitem__("served_by", []),
                                        [b.__setitem__("served_by", []) for b in _free_section(d)["blocks"]])],
    "screener tree counts": [lambda d: d["tree"]["counts"].__setitem__("filters_stock_view", 999)],
    "preset screens": [lambda d: _cap(d, "run_preset_screen")["presets"].append({"name": "bad", "url": "/screener?v=151&s=zz_bogus"})],
    "prompt token sizes": [lambda d: d["texts"].__setitem__("docs/finviz/screener-tree.stock.md", "x" * 20000)],
    "computed outputs": [
        lambda d: _cap(d, "get_quote")["outputs"]["computed"].__setitem__(
            "high_52w_price", {"from": ["quote.overview.snapshot:no_such_cell"], "value_type": "decimal", "description": "x"}),
        lambda d: _cap(d, "get_quote")["outputs"]["computed"].__setitem__(
            "volume", {"from": ["quote.overview.snapshot:high_52w"], "value_type": "decimal", "description": "x"}),
        lambda d: _cap(d, "get_quote")["outputs"]["computed"]["optionable"].__setitem__("same_as", "screener.custom_column:83"),
        lambda d: _cap(d, "get_quote")["outputs"]["computed"]["price_session"].__setitem__("attach_to", "quote.filings")],
}


def self_test(d: dict | None = None) -> list[str]:
    base = d or load_data()
    failures = []
    for name, fn in CHECKS:
        if fn(base):
            failures.append(f"negative test: check {name!r} already fails on the real data")
        for inj in INJECT[name]:
            bad = copy.deepcopy(base)
            inj(bad)
            if not fn(bad):
                failures.append(f"negative test: check {name!r} did not catch an injected error")
    return failures


def main() -> int:
    d = load_data()
    errs = run_checks(d)
    neg = self_test(d)
    n_inj = sum(len(v) for v in INJECT.values())
    print(f"capability checks: {len(CHECKS) - len({e.split(']')[0] for e in errs})}/{len(CHECKS)} passed, "
          f"{len(errs)} problems; negative test: {n_inj - len(neg)}/{n_inj} injected errors caught")
    for r, v in d["roles"].items():
        print(f"  {r:<32} " + ", ".join(f"{Path(f).name} ~{t}" for f, t in v["prompt_tokens"].items()))
    for e in errs + neg:
        print(f"  FAILED {e}")
    common.log_run("check_capabilities.py", len(CHECKS), errs + neg)
    return 1 if errs or neg else 0


if __name__ == "__main__":
    raise SystemExit(main())
