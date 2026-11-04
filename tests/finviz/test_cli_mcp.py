"""CLI (python -m, Windows-safe) and MCP server (stdio, official SDK client) - offline commands only."""
from __future__ import annotations

import json
import os
import subprocess
import sys

import anyio

from .conftest import ROOT


def cli(*args, data_dir):
    env = {**os.environ, "FINVIZ_MAP_ROOT": str(ROOT), "PYTHONIOENCODING": "utf-8"}
    return subprocess.run([sys.executable, "-m", "company.services.finviz.cli", *args], capture_output=True,
                          text=True, encoding="utf-8", timeout=120, cwd=data_dir, env=env)


def test_cli_filters_json(tmp_path):
    out = cli("filters", "--tab", "Technical", "--json", data_dir=tmp_path)
    assert out.returncode == 0, out.stderr
    d = json.loads(out.stdout)
    assert d["meta"]["capability"] == "list_filters" and any(r["code_prefix"] == "ta_rsi" for r in d["rows"])


def test_cli_find_and_table_output(tmp_path):
    out = cli("find", "cap", "--op", "<", "--value", "300", "--unit", "M$", data_dir=tmp_path)
    assert out.returncode == 0 and "cap_microunder" in out.stdout
    out = cli("signals", data_dir=tmp_path)
    assert out.returncode == 0 and "ta_topgainers" in out.stdout and "[meta]" in out.stdout


def test_cli_validation_error_exit_code(tmp_path):
    out = cli("screen", "--filter", "cap_mega,cap_large", "--build-only", "--json", data_dir=tmp_path)
    assert out.returncode == 2
    assert json.loads(out.stdout)["error"] == "ValidationError"


def test_cli_build_only_prints_url(tmp_path):
    out = cli("screen", "--filter", "geo_usa", "--columns", "1,65", "--build-only", data_dir=tmp_path)
    assert out.stdout.strip() == "https://finviz.com/screener/stocks?v=151&f=geo_usa&c=1,65"   # mandatory filters: at run time


def test_mcp_server_over_stdio(tmp_path):
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    async def go():
        params = StdioServerParameters(command=sys.executable, args=["-m", "company.services.finviz.mcp_server"],
                                       env={"FINVIZ_MAP_ROOT": str(ROOT)}, cwd=str(tmp_path))
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                init = await s.initialize()
                tools = (await s.list_tools()).tools
                listed = await s.call_tool("list_filters", {"tab": "News"})
                bad = await s.call_tool("find_option", {"code_prefix": "capp", "intent": {"operator": "<", "value": 1}})
                res = (await s.list_resources()).resources
                text = (await s.read_resource(res[0].uri)).contents[0].text
                return init, tools, listed, bad, res, text

    init, tools, listed, bad, res, text = anyio.run(go)
    assert init.server_info.name == "finviz" and "percent points" in init.instructions
    assert len(tools) == 13
    assert not listed.is_error and json.loads(listed.content[0].text)["rows"][0]["code_prefix"] == "news_date"
    assert bad.is_error and json.loads(bad.content[0].text)["suggestions"][0] == "cap"
    assert str(res[0].uri) == "finviz://docs/screener-tree.stock.md" and text.startswith("# Screener tree")
