"""MCP server over FinvizGateway (official MCP Python SDK, stdio transport).

  .venv/Scripts/python -m company.services.finviz.mcp_server

One tool per v0 capability (tool name = capability id); input schemas come from the contracts in
catalog/capabilities.json; descriptions are the agent-facing role-card text (docs/finviz/roles/*.md, generated
by scripts/mapping/build_capabilities.py - no service traps, no Finviz codes for fixed tools). The filter overview
docs/finviz/screener-tree.stock.md is exposed as a resource. Connecting Claude: docs/how-to/connect-finviz-mcp.md.
"""
from __future__ import annotations

import json

import anyio
import mcp_types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from .errors import FinvizGatewayError
from .gateway import FinvizGateway
from .tool_specs import input_schema, role_blocks, tool_description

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


def build_tools(gw: FinvizGateway) -> list[types.Tool]:
    blocks = role_blocks(gw.root)
    return [types.Tool(name=cid, description=tool_description(gw.catalog, cid, blocks, gw.rules),
                       input_schema=input_schema(gw.catalog, cid, gw.rules)) for cid in gw.catalog.v0_ids]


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
