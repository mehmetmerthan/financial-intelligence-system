"""Contract tests: every output key of every v0 method exists in that capability's outputs (field keys, computed
keys, schema keys); MCP tools mirror the contracts; fixed-tool descriptions carry no Finviz codes."""
from __future__ import annotations

import re

import pytest

from company.services.finviz.mcp_server import build_tools, input_schema

from .conftest import ALL_COLUMNS, ALL_COLUMNS_ORDER, QUOTE_FIXTURES, captured

V0 = ["get_quote", "get_news", "get_analyst_ratings", "get_insider", "track_prices", "run_preset_screen", "list_filters", "describe_filter",
      "find_option", "list_signals", "list_columns", "build_screen", "run_screen"]


def allowed(catalog, cid):
    o = catalog.capability(cid)["outputs"]
    fields = o["fields"]
    field_keys = {catalog.ref_key(r) for r in fields}
    computed = set(o.get("computed") or {})
    schema = set(o.get("schema") or {})
    containers: dict[str, set[str]] = {}
    for r in fields:
        if not r.startswith("screener.custom_column:"):
            containers[r.split(":", 1)[0].split(".")[-1]] = field_keys | computed
    if any(r.startswith("screener.custom_column:") for r in fields):
        containers["rows"] = field_keys | computed
    if cid == "run_screen":  # rows carry the chosen columns
        containers["rows"] = {c["key"] for c in catalog.columns.values()} | computed
    elif o["shape"] == "list" and schema and "rows" not in containers:
        containers["rows"] = schema
    for k in schema:
        if "_" in k and k.split("_", 1)[0] not in schema:
            containers.setdefault(k.split("_", 1)[0], set()).add(k.split("_", 1)[1])
    return schema | computed, containers


def bad_keys(catalog, cid, d):
    top, containers = allowed(catalog, cid)
    bad = []
    for k, v in d.items():
        if k == "meta":
            continue
        if k in containers:
            for item in (v if isinstance(v, list) else [v] if v else []):
                bad += [f"{k}.{x}" for x in item if x not in containers[k]]
        elif k not in top:
            bad.append(k)
    return bad


@pytest.fixture
def outputs(make_gateway):
    gw = make_gateway(at=captured(ALL_COLUMNS))
    gq = make_gateway(at=captured(QUOTE_FIXTURES["MSFT"][0]))
    return {
        "get_quote": [gq.get_quote("MSFT"), gq.get_quote("SPY")],
        "get_news": [gq.get_news("MSFT"), gq.get_news("MSFT", limit=100, since_days=3)],
        "get_analyst_ratings": [gq.get_analyst_ratings("MSFT"), gq.get_analyst_ratings("SPY")],
        "get_insider": [gq.get_insider("MSFT"), gq.get_insider("SPY")],
        "track_prices": [gw.track_prices(["MSFT", "TDUP", "ZZZZQ"])],
        "run_preset_screen": [gw.run_preset_screen("top_gainers")],
        "run_screen": [gw.run_screen(gw.build_screen(columns=ALL_COLUMNS_ORDER).url)],
        "list_filters": [gw.list_filters(applies_to="all")],
        "describe_filter": [gw.describe_filter("cap")],
        "find_option": [gw.find_option("cap", {"operator": ">=", "value": 200, "unit": "B$"})],
        "list_signals": [gw.list_signals()],
        "list_columns": [gw.list_columns()],
        "build_screen": [gw.build_screen(filters=["cap_mega"])],
    }


def test_every_v0_capability_is_implemented(catalog, outputs):
    assert sorted(catalog.v0_ids) == sorted(V0) == sorted(outputs)


@pytest.mark.parametrize("cid", V0)
def test_output_keys_exist_in_contract(catalog, outputs, cid):
    for result in outputs[cid]:
        d = result.to_dict()
        assert d["meta"]["capability"] == cid
        assert bad_keys(catalog, cid, d) == []


def test_contract_checker_catches_an_invented_key(catalog, outputs):
    d = outputs["get_quote"][0].to_dict()
    d["snapshot"]["invented_key"] = 1
    d["extra"] = 2
    assert bad_keys(catalog, "get_quote", d) == ["snapshot.invented_key", "extra"]


def test_mcp_tools_mirror_contracts(make_gateway, catalog):
    tools = {t.name: t for t in build_tools(make_gateway())}
    assert sorted(tools) == sorted(V0)
    for cid, t in tools.items():
        spec = catalog.capability(cid)["inputs"]
        assert set(t.input_schema["properties"]) == {i["name"] for i in spec}
        assert set(t.input_schema["required"]) == {i["name"] for i in spec if i.get("required")}
        assert t.input_schema == input_schema(catalog, cid)


def finviz_codes(catalog) -> re.Pattern:
    codes = set(catalog.option_by_code) | set(catalog.signal_by_code) | {f["code_prefix"] for f in catalog.filters if "_" in f["code_prefix"]}
    keys = {f["key"] for s in catalog.sections.values() for f in s["fields"]} | set(catalog.column_by_key)
    codes -= keys | {k for cid in catalog.v0_ids for k in catalog.computed(cid)}  # field keys are agent vocabulary
    words = "|".join(sorted(map(re.escape, codes), key=len, reverse=True))
    return re.compile(rf"\b(?:{words})\b|(?<![\w])[vfsotrc]=|custom_column|\?v=")


def test_fixed_tool_descriptions_have_no_finviz_codes(make_gateway, catalog):
    rx = finviz_codes(catalog)
    for t in build_tools(make_gateway()):
        if catalog.capability(t.name)["kind"] != "fixed":
            continue
        texts = [t.description] + [p.get("description", "") for p in t.input_schema["properties"].values()]
        hits = [m.group(0) for s in texts for m in rx.finditer(s)]
        assert hits == [], f"{t.name}: {hits}"
        assert "service" not in t.description.lower()


def test_get_quote_description_carries_the_price_session_trap(make_gateway):
    t = next(t for t in build_tools(make_gateway()) if t.name == "get_quote")
    assert "price_session: premarket | intraday | after_close | closed" in t.description
    assert "price is a live price delayed about 1 minute; price_label is not reliable" in t.description


def test_code_detector_works(catalog):
    rx = finviz_codes(catalog)
    assert rx.search("use ta_topgainers") and rx.search("filter cap_mega") and rx.search("comma-joined in t=")
    assert not rx.search("Biggest percentage gainers today")
