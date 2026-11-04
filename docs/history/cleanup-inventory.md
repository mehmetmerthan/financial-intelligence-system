# Repository inventory (cleanup, 2026-10-08)

Phase 1 of the repository cleanup brief (`REPO_CLEANUP_PROMPT.md`). Read-only survey; nothing was changed except the
Phase 0 safety net (`git init`, `.gitignore`, `.gitattributes`, commit `snapshot: before cleanup`, 513 files).

**Method.** "Used" = referenced by code, tests, configs, scripts, `.mcp.json` or docs, found with `git grep` on the
path and the file name (modules also by dotted name / relative import; `config/glossary/*.yaml` is loaded by glob in
`build_docs.py` and `extract_fields.py`). Fixture use was checked against `fixtures/finviz/manifest.json`, the tests and
the docs. Sizes are on-disk sizes of the files git tracks (ignored items: `du`).

**Baseline before any change (2026-10-08, offline):** `pytest` 210 passed / 4 deselected (live);
`check_consistency` 8 checks, 0 problems; `check_capabilities` pass; `verify_masking` 164 fixtures, 0 FAIL → PASS;
`check_fixtures` 164 fixtures, 0 problems → PASS; links in `docs/` + `CLAUDE.md`: 0 broken.

Actions: `keep` · `move → <path>` · `archive → docs/history/...` · `ignore` (stays on disk, out of git) · `delete`.

## Top level

| Item | Purpose | Used by (evidence) | Size | Action | Reason |
|---|---|---|---|---|---|
| `CLAUDE.md` | Session instructions for Claude Code | loaded by Claude Code every session | 6 KB | keep (update) | Current phase + new layout must be recorded |
| `.mcp.json` | MCP servers: Playwright + `finviz` gateway | Claude Code; `docs/how-to/connect-finviz-mcp.md`, `docs/gateway/README.md` | 0.4 KB | keep | Active config; path to `.venv` + `FINVIZ_MAP_ROOT` |
| `pyproject.toml` | Package, deps, `finviz` CLI entry point, pytest config | `pip install -e`, pytest | 0.8 KB | keep | Build + test config |
| `.gitignore`, `.gitattributes` | Phase 0 safety net | git | <1 KB | keep | `.gitattributes` (`* -text`) stores fixtures byte-for-byte (global `core.autocrlf=true`) |
| `FINVIZ_MAPPING_PROMPT.md` | Brief: mapping phase (done 2026-10-05) | `CLAUDE.md`, `docs/finviz/PROGRESS.md` | 18 KB | archive → `docs/history/briefs/` | Finished brief; history, not active work |
| `CAPABILITY_CATALOG_PROMPT.md` | Brief: capability catalog (done 2026-10-06) | `CLAUDE.md`, PROGRESS, header comments of `config/capabilities.yaml`, `config/roles.yaml`, `config/site_tree.yaml`, `build_capabilities.py`, `check_capabilities.py`, `check_consistency.py` | 7 KB | archive → `docs/history/briefs/` | Same; the § references in comments are rewritten to the new path |
| `FINVIZ_GATEWAY_PROMPT.md` | Brief: Finviz gateway (done 2026-10-07) | `CLAUDE.md`, PROGRESS, `docs/decisions/0001-finviz-gateway.md`, `config/finviz_gateway.yaml`, `config/finviz_rules.yaml`, `check_capabilities.py`, `src/company/services/finviz/__init__.py`, `models.py` | 9 KB | archive → `docs/history/briefs/` | Same |
| `REPO_CLEANUP_PROMPT.md` | This brief | nothing | 4 KB | archive → `docs/history/briefs/` (at the end of Phase 2) | Done after this phase |
| `catalog/` | Machine-readable Finviz map (JSON) | gateway `catalog.py` (screener/*.json, capabilities), `build_*`/`check_*` scripts, docs | 3.0 MB, 64 files | keep | Core data of the project |
| `config/` | Sources for catalog/docs + gateway settings | scripts/mapping/*, gateway (`finviz_gateway.yaml`, `finviz_rules.yaml`, `finviz_market_calendar.yaml`) | 0.3 MB, 17 files | keep | Every file has a reader (see below) |
| `docs/` | Human-readable docs | `CLAUDE.md`, scripts (generated docs) | 0.7 MB, 56 files | keep (+ `README.md`, `history/`, `cleanup/`) | Needs an index |
| `fixtures/` | Masked captured pages (HTML + PNG) + `manifest.json` | tests (`conftest.py`, parsers, gateway), `check_fixtures`, `verify_masking`, `report_phase1_verification`, docs | 156 MB, 309 files | keep | Test oracle and evidence; all files in the manifest or linked from docs |
| `scripts/mapping/` | Frozen mapping toolchain (25 scripts) | `CLAUDE.md`, PROGRESS, docs; `common.py` imported by all; `mask_hidden_data.py` used by the gateway (debug pages) | 0.35 MB | keep | Needed to re-map Finviz if the site changes; checks live here |
| `src/company/services/finviz/` | The Finviz gateway (library, CLI, MCP server) | `pyproject.toml` entry point, `.mcp.json`, tests | 130 KB, 17 files | keep | Production code |
| `tests/finviz/` | Offline + live (opt-in) tests | pytest | 67 KB, 16 files | keep | |
| `.venv/` | Python 3.10 venv | `.mcp.json`, every command | 210 MB | ignore | Local environment |
| `data/` | Gateway runtime: `cache/` (14 parsed results), `gateway/` (state + lock, empty now), `screen_log.jsonl` | `config/finviz_gateway.yaml`, gateway | 0.24 MB | ignore | Runtime data |
| `logs/` | `requests.log` (every page load), `script_runs.log`, evidence outputs (`compare_raw_rendered.json`, `http_test_results.json`, `validate_screener_codes*.{json,log}`, `probe_screener.json`, `embedded_json_shapes.txt`, `capture_phase3_run1.log`) | `reqlog.py`/`common.py`, gateway, `check_fixtures.py` (reads `requests.log`), `build_docs.py` (reads `script_runs.log`), PROGRESS / docs cite the evidence files | 0.53 MB | ignore | Runtime + logs per brief; stays on disk (see open question) |
| `.playwright-mcp/` | Playwright MCP output folder: `net_*.txt` network listings, `req_*.txt`, console logs, 4 screenshots | `check_fixtures.py` (reads `net_*.txt`), `verify_masking.py` (scans it), PROGRESS | 4.3 MB | ignore | Tool output; checks read it from disk |
| `.playwright-mcp/page-*.yml` | 6 empty (0-byte) page snapshots | nothing | 0 B | **delete** | Empty MCP leftovers, no content, no reference |
| `.pytest_cache/`, `**/__pycache__/` | Tool caches | pytest / Python (regenerated) | 0.6 MB | ignore | Regenerated |
| `src/finviz_map.egg-info/` | Metadata from `pip install -e` | pip (regenerated) | 10 KB | ignore | Generated |

## Notable subfolders

| Item | Purpose | Used by | Action |
|---|---|---|---|
| `catalog/screener/` (7 JSON) | Filters, columns, signals, sort, views, URL, validation | gateway `catalog.py` / `screener_tools.py`, `build_docs.py`, checks | keep |
| `catalog/sections/` (49 JSON) | Field catalog per page section | `build_docs.py`, `check_consistency.py`, gateway quote parser (via catalog keys) | keep |
| `catalog/{index,capabilities,role_views,screener_tree,site_tree,endpoints,url_params}.json` | Entry point, capability catalog, trees, endpoints | gateway, `check_capabilities.py`, docs | keep |
| `config/glossary/*.yaml` (6) | Field keys, types, EN/TR texts | `build_docs.py`, `extract_fields.py` (glob) | keep |
| `config/capture_targets.yaml` | Capture plan | `capture_pages.py`, `report_phase1_verification.py` | keep |
| `config/{field_blocks,screener_filters,section_docs,visual_elements,capabilities,roles,site_tree}.yaml` | Pipeline sources | `extract_*`, `build_*`, `check_*` scripts | keep |
| `config/finviz_{gateway,rules,market_calendar}.yaml` | Gateway settings, mandatory screen rules, NYSE holidays | gateway, tests | keep |
| `docs/finviz/` (53 md) | Map docs, PROGRESS, reports | `CLAUDE.md`, generated by `build_docs`/`build_capabilities`/checks | keep |
| `docs/finviz/phase1-verification.template.md` | Template | `report_phase1_verification.py` reads it | keep |
| `docs/finviz/{consistency-report,fixture-health,phase1-verification}.md` | Generated check reports | written by `check_consistency.py`, `check_fixtures.py`, `report_phase1_verification.py` at these paths | keep |
| `docs/gateway/README.md`, `docs/decisions/0001-…`, `docs/how-to/connect-finviz-mcp.md` | Gateway docs, ADR, how-to | `CLAUDE.md`, `mcp_server.py`, `normalize.py`, `build_capabilities.py` | keep |
| `fixtures/finviz/navigation/hover_*.png` (15) | Menu hover-test screenshots (not in the manifest) | `docs/finviz/phase1-verification.md`, `site-inventory.md` | keep |
| `fixtures/finviz/<section>/` (54 folders) | Masked fixtures | manifest, tests, checks | keep |
| `scripts/mapping/{probe_screener,visibility_probe,embedded_json_shapes,scaffold_section_docs,fix_table_pipes}.py` | One-off helpers of the mapping phases | `CLAUDE.md`, PROGRESS, `masking-rules.md` (`visibility_probe`), `build_*` (`fix_table_pipes`) | keep (frozen toolchain, documented) |

## Counts

| Action | Count | Items |
|---|---|---|
| keep | 12 top-level (+ subfolders above) | `CLAUDE.md`, `.mcp.json`, `pyproject.toml`, `.gitignore`, `.gitattributes`, `catalog/`, `config/`, `docs/`, `fixtures/`, `scripts/`, `src/`, `tests/` |
| archive | 4 | the four `*_PROMPT.md` briefs → `docs/history/briefs/` |
| move | 0 | — |
| ignore | 7 | `.venv/`, `data/`, `logs/`, `.playwright-mcp/`, `.pytest_cache/`, `__pycache__/`, `*.egg-info/` |
| delete | 1 group | `.playwright-mcp/page-*.yml` (6 empty files) |

New files: `README.md`, `docs/README.md`, `.env.example`, `docs/history/cleanup.md` (cleanup record; PROGRESS gets a
one-line pointer, since PROGRESS is the Finviz log).

## Owner decision (2026-10-08) on `logs/`

Inventory approved with these changes, applied in Phase 2 (record: `docs/history/cleanup.md`):
1. `logs/` stays fully out of git (the gateway appends to `logs/requests.log` every day).
2. The mapping-phase rows of `logs/requests.log` (source mcp / script / http_test, 239 loads) are frozen as
   `docs/history/mapping-requests.log` (in git); `check_fixtures.py` reads that file.
3. `build_docs.py` read `logs/script_runs.log` (the "Last checks" line of the coverage report): those end-of-run lines
   are frozen as `docs/history/mapping-script-runs.log`. No test or check may depend on a file outside git; the
   finviz.com lines of `.playwright-mcp/net_*.txt` (`check_fixtures.py`, 6 API-body fixtures) are frozen as
   `docs/history/mapping-mcp-network.txt` for the same reason.
4. Phase 3 adds a clean-clone test (fresh clone + new venv, offline tests and all checks).

## Notes (as found before the decision)

- **`logs/` out of git (brief default).** `check_fixtures.py` reads `logs/requests.log` and `.playwright-mcp/net_*.txt`;
  `build_docs.py` reads `logs/script_runs.log`. These checks keep working because the files stay on disk, but a fresh
  clone would not have them. `logs/requests.log` (32 KB) is also the only record of the 260 page loads.
  Option: keep `logs/` ignored but track `logs/requests.log` as an exception (`!logs/requests.log`). Owner decision.
- `fixtures/` is 156 MB in git (largest file 3.5 MB). Acceptable for a local repo (no push); Git LFS would only matter
  for a remote.
- No secrets found (scan for API keys, tokens, private keys, `auth=` params in all tracked text; no `.env` exists).
- `docs/finviz/fixture-health.md` and `consistency-report.md` are rewritten (timestamp) whenever the checks run.

## Target layout

```
finvizz-map/
├── README.md                 new: what the project is, where to start
├── CLAUDE.md                 updated: phase + layout
├── .env.example              new: ANTHROPIC_API_KEY= (empty)
├── .gitignore  .gitattributes  .mcp.json  pyproject.toml
├── catalog/                  machine-readable Finviz map
├── config/                   pipeline sources + gateway settings
├── docs/
│   ├── README.md             new: index of all docs
│   ├── finviz/               map docs, PROGRESS, reports
│   ├── gateway/  decisions/  how-to/
│   ├── cleanup/inventory.md  this file
│   └── history/
│       ├── briefs/           4 finished briefs
│       └── cleanup.md        cleanup record
├── fixtures/finviz/          masked captures + manifest
├── scripts/mapping/          frozen mapping toolchain + checks
├── src/company/services/finviz/   Finviz gateway
├── tests/finviz/
└── (ignored, on disk) .venv/ data/ logs/ .playwright-mcp/ .pytest_cache/ __pycache__/ src/*.egg-info/
```
