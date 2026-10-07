# Foundation Docs — Integration Brief

> Read this entire brief before acting. Documentation only: no code, no Finviz requests.

## 1. Context

The owner added foundation documents written in the design discussions:

- `docs/00-vision.md` — purpose, hypothesis, what we avoid, stage gates
- `docs/01-architecture.md` — the company model, design principles, memory, technical architecture, architecture rules
- `docs/02-glossary.md` — company concepts ↔ code names, finance terms (with a Turkish column for the owner)
- `docs/03-roadmap.md` — done, v0, v0.5, v1, v2, v3
- `docs/decisions/0002-foundation-decisions.md` — 30 decisions with reasons
- `docs/versions/v0.md` — the v0 build specification (not built yet)

They become the project's entry point. The next phase (building v0) will start from them.

## 2. Tasks

1. **Read** `CLAUDE.md`, `README.md`, `docs/README.md` and all new documents.
2. **Check them against the repository.** Paths, module and file names, capability names and counts, existing decisions (`0001`), the Python version, config file names, the gateway's behaviour.
   - Fix **factual mismatches** directly (a wrong path, a wrong count, a wrong name) and list every fix.
   - Do **not** change design content. If something looks like a design conflict with existing code or docs, leave it and list it as a question for the owner.
3. **Link them:**
   - `docs/README.md`: a "Start here" reading order: `00-vision` → `01-architecture` → `02-glossary` → `03-roadmap` → `versions/v0.md` → `decisions/`. Keep the existing Finviz and gateway sections.
   - Root `README.md`: point to the same reading order.
   - `CLAUDE.md`: add the reading order and the key rules from `01-architecture.md` §7 in a few lines; set the current phase to "Foundation docs done; next: build v0 (docs/versions/v0.md)". Stay within its existing length limit.
4. **Archive** this brief to `docs/history/briefs/` like the earlier ones.
5. **Verify:** link check over `docs/`, `README.md` and `CLAUDE.md` (zero broken links); run the existing tests and checks (they must still pass).
6. **Commit** as `docs: foundation documents`. Do not push.

## 3. Done when

All links resolve, tests and checks pass, the work is committed, and you give the owner a Turkish summary of at most 10 lines: the facts you fixed, the open questions (if any), and confirmation that the docs are linked.
