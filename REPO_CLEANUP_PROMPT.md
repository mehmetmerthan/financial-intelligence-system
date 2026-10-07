# Repository Cleanup — Task Brief

> Read this entire brief before acting. This is a housekeeping phase. No new features, no Finviz requests.

## 1. Context

The Finviz mapping phase and the Finviz gateway phase are complete. The next phase (v0, the first agent system) will be built **in this same repository**. Before that, the owner wants a clean, well-organised workspace, without losing anything valuable and without breaking anything.

The owner is not sure what is still needed. Your job is to find out with evidence, propose, wait for approval, then execute and prove nothing broke.

## 2. Rules

- **No Finviz requests** in this phase (no gateway calls, no mapping scripts that load pages).
- **Evidence, not guesses.** "Used" means referenced by code, tests, configs, scripts, `.mcp.json` or doc links, verified by search or import analysis.
- **Prefer move or archive over delete.** Delete only what nothing uses and has no historical value (scratch files, temporary dumps, empty folders, duplicates).
- **Moving means updating every reference** (code paths, configs, doc links, `CLAUDE.md`).
- **Runtime data stays on disk but out of git:** caches, debug dumps, logs, state files, screen logs.
- **No secrets in git.** Never commit `.env` or any key. Never push to a remote.
- Communicate with the owner in Turkish; repository files stay in English.

## 3. Phases

### Phase 0 — Safety net
- If this is not a git repository, initialise one.
- Write a `.gitignore` covering at least `.venv/`, `.env`, caches, `__pycache__/`, runtime data (`data/cache/`, `data/debug/`, `data/gateway/`, `data/screen_log.jsonl`), `logs/`, and tool leftovers such as `.playwright-mcp/`.
- Check that no secret is present in tracked files.
- Commit the current state as `snapshot: before cleanup` so every later change is reversible.

### Phase 1 — Inventory (read-only)
Write `docs/cleanup/inventory.md`: every top-level file and folder, plus the notable subfolders. For each item:
- purpose (one line)
- who uses it (the actual references you found, or "nothing")
- size
- proposed action: `keep` | `move → <path>` | `archive → docs/history/...` | `ignore` (keep on disk, out of git) | `delete`
- reason

Expected examples (verify, do not assume):
- old task briefs in the root (`FINVIZ_MAPPING_PROMPT.md`, `CAPABILITY_CATALOG_PROMPT.md`, `FINVIZ_GATEWAY_PROMPT.md`, this file) → `docs/history/briefs/`
- `scripts/mapping/` stays: it is the frozen toolchain needed to re-map Finviz if the site changes
- fixtures and their screenshots stay if tests or checks use them

Also propose the target layout (a tree), including a short root `README.md` (what the project is, where to start reading) and a `docs/README.md` index listing the existing docs.

**CHECKPOINT: stop and give the owner a short Turkish summary of the inventory (counts per action, the deletions with reasons, the target tree). Wait for approval.**

### Phase 2 — Execute (after approval)
- Apply the approved actions; update every reference.
- Add `.env.example` with `ANTHROPIC_API_KEY=` (empty) for the next phase.
- Add the root `README.md` and `docs/README.md`.
- Update `CLAUDE.md`: current phase "Repository cleanup — done; next: v0 agent system", and the new layout. Keep it short.
- Record the cleanup in `docs/finviz/PROGRESS.md` (or a new `docs/history/cleanup.md` if more fitting).

### Phase 3 — Prove nothing broke
- Run all offline tests and all checks (`check_consistency`, `check_capabilities`, `verify_masking`, `check_fixtures`). Everything must pass as before.
- Check that every link in `docs/` and `CLAUDE.md` points to an existing file.
- Commit as `chore: repository cleanup`.

## 4. Done when
- The approved actions are applied, tests and checks pass, links resolve, and the work is committed.
- Final message to the owner in Turkish, at most 12 lines: what moved, what was deleted, what is now ignored, before/after top-level tree, test results.
