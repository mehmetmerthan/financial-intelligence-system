# Connect Claude to the Finviz gateway (MCP)

The gateway runs as a local MCP server on stdio:

```
C:\Projects\Finance\finvizz-map\.venv\Scripts\python.exe -m company.services.finviz.mcp_server
```

It provides:
- **13 tools.** Each is named after its capability: `get_quote`, `get_news`, `get_analyst_ratings`, `get_insider`,
  `track_prices`, `run_preset_screen`, `list_filters`, `describe_filter`, `find_option`, `list_signals`,
  `list_columns`, `build_screen`, `run_screen`.
- **1 resource:** `finviz://docs/screener-tree.stock.md` (the filter overview).

All calls go through `FinvizGateway`, so its delay, cache, caps and circuit breaker apply to them (see
[docs/gateway/README.md](../gateway/README.md)).

## Prerequisite (once)

```
cd C:\Projects\Finance\finvizz-map
.venv\Scripts\python -m pip install -e ".[test]"
```

This installs the package and its dependencies (mcp, pydantic, filelock, tzdata) into the project's virtual
environment.

To check the setup without loading any Finviz page, run:

```
.venv\Scripts\python -m pytest tests\finviz\test_cli_mcp.py
```

## Claude Code

The project file `.mcp.json` already contains the server, next to the Playwright entry:

```json
"finviz": {
  "command": "C:/Projects/Finance/finvizz-map/.venv/Scripts/python.exe",
  "args": ["-m", "company.services.finviz.mcp_server"],
  "env": {"FINVIZ_MAP_ROOT": "C:/Projects/Finance/finvizz-map"}
}
```

1. Start Claude Code in `C:\Projects\Finance\finvizz-map`. Approve the project MCP server `finviz` when Claude Code
   asks.
2. Check the connection with `/mcp` inside the session, or with `claude mcp list` in a terminal.
3. To use the gateway from another folder, register it for your user instead:

   ```
   claude mcp add finviz --scope user -e FINVIZ_MAP_ROOT=C:/Projects/Finance/finvizz-map -- C:/Projects/Finance/finvizz-map/.venv/Scripts/python.exe -m company.services.finviz.mcp_server
   ```

## Claude Desktop (Windows)

1. Open the config file `%APPDATA%\Claude\claude_desktop_config.json`. In Claude Desktop you can reach it through
   Settings → Developer → Edit Config. Create the file if it does not exist.
2. Add the server. If the file already has an `mcpServers` object, merge this entry into it.

   ```json
   {
     "mcpServers": {
       "finviz": {
         "command": "C:\\Projects\\Finance\\finvizz-map\\.venv\\Scripts\\python.exe",
         "args": ["-m", "company.services.finviz.mcp_server"],
         "env": {"FINVIZ_MAP_ROOT": "C:\\Projects\\Finance\\finvizz-map"}
       }
     }
   }
   ```

3. Quit Claude Desktop completely (tray icon → Quit) and start it again. The finviz tools appear in the tools menu
   of a new chat.
4. If the tools do not appear, look at the server log in `%APPDATA%\Claude\logs\` (`mcp*.log`).

## Talking to it

Ask in plain language. For example:

- "What does MSFT look like right now? Is its next earnings date upcoming?" → `get_quote`
- "Why is TDUP moving? Show the latest headlines." → `get_news`
- "What do analysts say about MSFT? Are insiders selling?" → `get_analyst_ratings`, `get_insider` (same page)
- "Track AAPL, MSFT and NVDA." → `track_prices` (unknown tickers are listed in `missing_tickers`)
- "Show today's top gainers." → `run_preset_screen`
- "Find US mega caps with RSI under 30, sorted by market cap." → `list_filters` → `find_option` / `describe_filter`
  → `build_screen` → `run_screen`

Errors come back as JSON with `problem` and `suggestions`, so the model can correct its input and try again.
Every executed screen is recorded in `data/screen_log.jsonl` with caller `mcp`.
