"""MCP server over FinvizGateway (official MCP Python SDK, stdio transport).

  .venv/Scripts/python -m company.services.finviz.mcp_server

One tool per v0 capability (tool name = capability id); input schemas come from the contracts in
catalog/capabilities.json; descriptions are the agent-facing role-card text (docs/finviz/roles/*.md, generated
by scripts/mapping/build_capabilities.py - no service traps, no Finviz codes for fixed tools). The filter overview
docs/finviz/screener-tree.stock.md is exposed as a resource. Connecting Claude: docs/how-to/connect-finviz-mcp.md.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import anyio
import mcp_types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from .catalog import Catalog
from .errors import FinvizGatewayError
from .gateway import FinvizGateway

SERVER_NAME = "finviz"
TREE_URI = "finviz://docs/screener-tree.stock.md"
TREE_FILE = "docs/finviz/screener-tree.stock.md"
INSTRUCTIONS = (
    "Finviz data through one gateway (free, public Finviz only; quotes delayed about 1 minute). "
    "Outputs use catalog field keys. Numbers are plain numbers: percent values are in percent points "
    "(0.92 means 0.92 %), K/M/B suffixes are expanded (3842940000000.0). null means no value. Dates are ISO; "
    "date-times are ISO with the America/New_York offset. Every result has `meta` (source URLs, fetched_at, "
    "from_cache, requests_used, notes). Errors are JSON with `problem` and `suggestions`: correct the input and "
    "retry. Screens: list_filters -> describe_filter / find_option -> build_screen -> run_screen; read the "
    f"resource {TREE_URI} for the filter overview."
)
INTENT_PROPERTIES = {
    "operator": {"type": "string", "description": ">, <, >=, <=, =, between, ..."},
    "value": {"description": "number (after unit) or a word such as 'today'"},
    "min": {"type": "number"}, "max": {"type": "number"},
    "unit": {"type": "string", "description": "%, USD, K$/M$/B$, shares, K/M (shares), ratio, index, days, years"},
    "measure": {"type": "string"}, "period": {"type": "string"}, "name": {"type": "string"},
    "session": {"type": "string"}, "subject": {"type": "string"}, "reference": {"type": "string"},
    "label": {"type": "string", "description": "option label, for list filters (sector, industry, ...)"},
}


def role_blocks(root: Path) -> dict[str, str]:
    """capability id -> its '## <id>' block from the generated role cards (agent-facing text)."""
    out: dict[str, str] = {}
    for card in sorted((root / "docs" / "finviz" / "roles").glob("*.md")):
        for m in re.finditer(r"^## (\w+)\n(.*?)(?=^## |\Z)", card.read_text(encoding="utf-8"), flags=re.M | re.S):
            out.setdefault(m[1], m[2].strip())
    return out


def tool_description(catalog: Catalog, cid: str, blocks: dict[str, str]) -> str:
    if cid not in blocks:
        raise KeyError(f"no role card describes {cid}; run scripts/mapping/build_capabilities.py")
    text = blocks[cid]
    presets = catalog.capability(cid).get("presets")
    if presets:
        text += "\n- Presets: " + "; ".join(f"{p['name']} = {p['description']}" for p in presets)
    return text


def _input_description(catalog: Catalog, i: dict) -> str:
    """Plain-words input description; validator names are spelled out without Finviz URL details."""
    v = i.get("validation")
    if isinstance(v, list):
        v = None  # enum values are in the schema
    words = {"ticker": "ticker symbol, uppercase (e.g. MSFT, BRK-B)", "tickers": "1-100 ticker symbols"}
    text = words.get(v, v) if isinstance(v, str) else None
    return "; ".join(x for x in (text, i.get("note")) if x)


def input_schema(catalog: Catalog, cid: str) -> dict[str, Any]:
    props: dict[str, Any] = {}
    required: list[str] = []
    ticker_re = re.search(r"regex (\S+)", catalog.validators["ticker"])[1]
    for i in catalog.capability(cid)["inputs"]:
        t, v = i["type"], i.get("validation")
        if t == "enum":
            s: dict[str, Any] = {"type": "string", "enum": list(v)}
        elif t == "integer":
            s = {"type": "integer"}
            m = re.fullmatch(r"(\d+)-(\d+)", str(v or ""))
            if m:
                s.update(minimum=int(m[1]), maximum=int(m[2]))
        elif t == "boolean":
            s = {"type": "boolean"}
        elif t == "list":
            item: dict[str, Any] = {"type": "string"}
            s = {"type": "array", "items": item}
            if v == "tickers":
                item["pattern"] = ticker_re
                s.update(minItems=1, maxItems=100)
            elif i["name"] == "columns":
                s["items"] = {"type": ["integer", "string"]}
        elif t == "object":
            s = {"type": "object", "properties": INTENT_PROPERTIES, "additionalProperties": False}
        else:
            s = {"type": "string"}
            if v == "ticker":
                s["pattern"] = ticker_re
        if i.get("default") is not None:
            s["default"] = i["default"]
        desc = _input_description(catalog, i)
        if desc:
            s["description"] = desc
        props[i["name"]] = s
        if i.get("required"):
            required.append(i["name"])
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


def build_tools(gw: FinvizGateway) -> list[types.Tool]:
    blocks = role_blocks(gw.root)
    return [types.Tool(name=cid, description=tool_description(gw.catalog, cid, blocks),
                       input_schema=input_schema(gw.catalog, cid)) for cid in gw.catalog.v0_ids]


def build_server(gw: FinvizGateway | None = None) -> Server:
    gw = gw or FinvizGateway()
    tools = build_tools(gw)
    tree = gw.root / TREE_FILE

    async def on_list_tools(ctx, params) -> types.ListToolsResult:
        return types.ListToolsResult(tools=tools)

    async def on_call_tool(ctx, params: types.CallToolRequestParams) -> types.CallToolResult:
        args = dict(params.arguments or {})
        try:
            result = await anyio.to_thread.run_sync(lambda: gw.call(params.name, args, caller="mcp"))
        except FinvizGatewayError as e:
            text = json.dumps(e.to_dict(), ensure_ascii=False, default=str)
            return types.CallToolResult(content=[types.TextContent(type="text", text=text)], is_error=True)
        payload = result.to_dict()
        return types.CallToolResult(content=[types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))],
                                    structured_content=payload, is_error=False)

    async def on_list_resources(ctx, params) -> types.ListResourcesResult:
        return types.ListResourcesResult(resources=[types.Resource(
            name="screener-tree.stock", uri=TREE_URI, mime_type="text/markdown",
            description="Screener filters for stocks by tab (name, code prefix, description, option count), signals, views, column groups.")])

    async def on_read_resource(ctx, params: types.ReadResourceRequestParams) -> types.ReadResourceResult:
        if str(params.uri) != TREE_URI:
            raise ValueError(f"unknown resource {params.uri}; available: {TREE_URI}")
        return types.ReadResourceResult(contents=[types.TextResourceContents(
            uri=TREE_URI, mime_type="text/markdown", text=tree.read_text(encoding="utf-8"))])

    return Server(SERVER_NAME, version="0.2.0", instructions=INSTRUCTIONS, on_list_tools=on_list_tools,
                  on_call_tool=on_call_tool, on_list_resources=on_list_resources, on_read_resource=on_read_resource)


async def serve() -> None:
    server = build_server()
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main() -> None:
    anyio.run(serve)


if __name__ == "__main__":
    main()
