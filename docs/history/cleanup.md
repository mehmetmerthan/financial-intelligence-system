# Repository cleanup (2026-10-07 → 2026-10-08)

Brief: `docs/history/briefs/REPO_CLEANUP_PROMPT.md`. Inventory and owner decisions: `docs/cleanup/inventory.md`.
No Finviz requests were made in this phase.

## Phase 0: safety net
- `git init` (branch `main`, local only, never pushed). `.gitignore` covers `.venv/`, `.env`, caches, `__pycache__/`,
  `*.egg-info/`, runtime data (`data/cache/`, `data/debug/`, `data/gateway/`, `data/screen_log.jsonl`), `logs/` and
  `.playwright-mcp/`.
- `.gitattributes` `* -text`: git stores every file byte for byte. The machine has `core.autocrlf=true`, and the
  repository mixes LF and CRLF files; fixtures are captured evidence.
- Secret scan: no keys, tokens, private keys or `auth=` parameters; no `.env`.
- Commit `snapshot: before cleanup` (513 files).

## Phase 2: changes
- **Archived:** the four task briefs moved from the root to `docs/history/briefs/`. All references were updated:
  `CLAUDE.md`, PROGRESS, ADR 0001, header comments of `config/{capabilities,roles,site_tree,finviz_gateway,finviz_rules}.yaml`,
  docstrings and comments in `build_capabilities.py`, `check_capabilities.py`, `check_consistency.py`,
  `src/company/services/finviz/__init__.py` and `models.py`.
- **Deleted:** `.playwright-mcp/page-*.yml` (6 empty files, no references).
- **Ignored (on disk, out of git):** `.venv/`, `data/`, `logs/`, `.playwright-mcp/`, `.pytest_cache/`,
  `__pycache__/`, `src/finviz_map.egg-info/`.
- **Frozen mapping logs (owner decision 2026-10-08; no test or check may depend on a file outside git):**
  - `docs/history/mapping-requests.log`: the 239 mapping loads (source mcp / script / http_test) from
    `logs/requests.log`. `common.read_mapping_log()` reads this file. `common.read_log()` = this file + the rows of
    `logs/requests.log` after its last row, so the budget (`reqlog.py --status`, `loads_used()`) stays correct
    without `logs/`. `check_fixtures.py`, `build_docs.py` (coverage report) and `report_phase1_verification.py`
    read the frozen file only.
  - `docs/history/mapping-script-runs.log`: end-of-run lines of `logs/script_runs.log` up to the last `build_docs.py`
    run (2026-10-06T16:25:34), without failure details. `build_docs.py` takes the coverage report's "Last checks"
    line from it, so the generated docs are unchanged.
  - `docs/history/mapping-mcp-network.txt`: the finviz.com GET lines of `.playwright-mcp/net_*.txt`.
    `check_fixtures.py` gets the HTTP status of 6 API-body fixtures from it.
  - New mapping loads (if any) still go to `logs/requests.log`. Extend the frozen file when the owner wants them in git.
- **New:** `README.md`, `docs/README.md` (docs index), `.env.example` (`ANTHROPIC_API_KEY=`), this file.
  `CLAUDE.md` now records the phase ("Repository cleanup: done; next: v0 agent system") and the new layout.

## Phase 3: proof
- Offline tests: 210 passed, 4 deselected (live), the same as before the cleanup.
- `check_consistency` 8 checks, 0 problems; `check_capabilities` pass; `verify_masking` 164 fixtures, 0 FAIL → PASS;
  `check_fixtures` 164 fixtures, 0 problems → PASS. These match the baseline. `fixture-health.md` changed only in its
  timestamp and status source (`requests.log` → `mapping-requests.log`).
- `build_docs.py` and `build_capabilities.py` re-run: no change in any generated doc or catalog file.
- Links: every Markdown link and backticked repo path in `CLAUDE.md`, `README.md` and `docs/**/*.md` resolves.
- Clean-clone test: see below.

## Clean-clone test
2026-10-08, commit `chore: repository cleanup`, cloned into a scratch folder with no `logs/`, `data/` or
`.playwright-mcp/`. A new venv was made with `py -3.10 -m venv` and `pip install -e ".[test]"`; `FINVIZ_MAP_ROOT` was
not set.
- Fixture bytes are identical to the original working copy (checked by md5 on a sample).
- `pytest`: 210 passed, 4 deselected. `check_consistency`, `check_capabilities`, `verify_masking` and `check_fixtures`
  all PASS, with the same counts as above.
- `build_docs.py` and `build_capabilities.py`: exit 0. Afterwards `git status` showed only the timestamp line of
  `fixture-health.md`, so every generated doc and catalog file is reproduced exactly from git alone.
- `reqlog.py --status`: used=239, remaining=161 (from the frozen log). Links: 0 broken.
- Runs write only to `logs/script_runs.log` and leave empty `data/cache/` and `data/gateway/` folders. Both are
  ignored, and nothing reads them.
- The clone was deleted afterwards.
