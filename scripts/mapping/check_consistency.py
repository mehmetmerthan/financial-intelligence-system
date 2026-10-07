"""Phase 6: offline consistency checks between catalog, docs, inventory and config (no page loads).

Usage:
  .venv/Scripts/python scripts/mapping/check_consistency.py

Checks (each failure is listed; exit 1 if any - owner rule: no silent errors):
  1. Docs <-> catalog: every catalog section has a field table in a section document (item 6) with exactly
     the catalog's keys, and every field table in the docs belongs to a catalog section.
  2. Inventory: every inventory section_id is in the documentation map of site-inventory.md and points to
     an existing file (or to an entry of sections/other-pages.md).
  3. Cross-references: every `also_available_in` entry (fields and screener columns) points to an existing
     section key or screener column id.
  4. Field records: key, examples, value_type, data_category, availability, EN/TR descriptions (< 20
     words), description_source and status present; keys unique per section; availability values valid.
  5. Screener: every filter code prefix has a heading in screener/filters.md; every column id appears in
     screener/views-and-columns.md; every filter has applies_to and EN/TR/why texts.
  6. catalog/index.json lists every section file with the right field count.
  7. Capability catalog (check_capabilities.py): outputs exist and are free, roles, minimum set, served or
     not_served, screener tree counts, presets, prompt token sizes - plus its negative self-test.
Writes docs/finviz/consistency-report.md.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_capabilities  # noqa: E402
import common  # noqa: E402

DOCS = common.DOCS_DIR
CAT = common.CATALOG_DIR
AVAIL = {"free", "free_visual", "elite_only", "login_required"}
failures: list[str] = []
passed: list[str] = []


def check(name: str, errs: list[str]) -> None:
    if errs:
        failures.extend(f"[{name}] {e}" for e in errs)
    else:
        passed.append(name)


def main() -> int:
    sections = {}
    for p in sorted((CAT / "sections").glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        sections[d["section_id"]] = d
    cols = json.loads((CAT / "screener" / "columns.json").read_text(encoding="utf-8"))["columns"]
    filters = json.loads((CAT / "screener" / "filters.json").read_text(encoding="utf-8"))["filters"]

    # 1. docs <-> catalog
    doc_tables: dict[str, set[str]] = {}
    for p in sorted((DOCS / "sections").glob("*.md")):
        cur = None
        for line in p.read_text(encoding="utf-8").split("\n"):
            m = re.match(r"^### `([a-z0-9_.]+)` \(\d+ fields\)", line)
            if m:
                cur = m[1]
                doc_tables.setdefault(cur, set())
                continue
            if line.startswith("## "):
                cur = None
            if cur and line.startswith("| ") and not line.startswith("| Label"):
                km = re.search(r"\| `([a-z0-9_]+)` \|", line)
                if km:
                    doc_tables[cur].add(km[1])
    errs = []
    for sid, sec in sections.items():
        keys = {r["key"] for r in sec["fields"]}
        if sid not in doc_tables:
            errs.append(f"catalog section {sid} has no field table in docs/finviz/sections/")
        elif doc_tables[sid] != keys:
            errs.append(f"{sid}: docs keys differ from catalog (missing in docs {sorted(keys - doc_tables[sid])[:5]}, "
                        f"extra in docs {sorted(doc_tables[sid] - keys)[:5]})")
    errs += [f"docs field table {sid} has no catalog section" for sid in doc_tables if sid not in sections]
    check("docs<->catalog fields", errs)

    # 2. inventory documentation map
    inv = (DOCS / "site-inventory.md").read_text(encoding="utf-8")
    inv_ids = re.findall(r"^\| `([a-z0-9_.]+)`(?: / `[^`]+`)* \|", inv.split("## Documentation map")[0], flags=re.M)
    block = inv.split("<!-- BEGIN GENERATED: doc-map -->")[1].split("<!-- END GENERATED: doc-map -->")[0]
    docmap = dict(re.findall(r"^\| `([a-z0-9_.]+)` \| (.+?) \|$", block, flags=re.M))
    other = (DOCS / "sections" / "other-pages.md").read_text(encoding="utf-8")
    errs = []
    for i in inv_ids:
        target = docmap.get(i)
        if not target:
            errs.append(f"inventory item {i} missing from the documentation map")
            continue
        m = re.search(r"`([^`]+\.md)`", target)
        if not m:
            errs.append(f"inventory item {i}: unreadable doc reference {target!r}")
            continue
        path = DOCS / m[1]
        if not path.exists():
            errs.append(f"inventory item {i}: {m[1]} does not exist")
        elif m[1] == "sections/other-pages.md" and f"(`{i}`)" not in other:
            errs.append(f"inventory item {i}: no entry in sections/other-pages.md")
    errs += [f"documentation map lists {i}, which is not in the inventory table" for i in docmap if i not in inv_ids]
    check(f"inventory coverage ({len(inv_ids)} items)", errs)

    # 3. cross-references
    have = {(sid, r["key"]) for sid, sec in sections.items() for r in sec["fields"]}
    col_ids = {c["id"] for c in cols}
    errs, n = [], 0
    def ref_ok(ref: str) -> bool:
        a, b = ref.split(":", 1)
        return int(b) in col_ids if a == "screener.custom_column" else (a, b) in have
    for sid, sec in sections.items():
        for r in sec["fields"]:
            for ref in r["also_available_in"]:
                n += 1
                if not ref_ok(ref):
                    errs.append(f"{sid}:{r['key']} -> {ref}")
    for c in cols:
        for ref in c.get("also_available_in", []):
            n += 1
            if not ref_ok(ref):
                errs.append(f"column {c['id']} -> {ref}")
    check(f"also_available_in ({n} references)", errs)

    # 4. field records
    errs = []
    for sid, sec in sections.items():
        keys = [r["key"] for r in sec["fields"]]
        if len(keys) != len(set(keys)):
            errs.append(f"{sid}: duplicate keys")
        for r in sec["fields"]:
            where = f"{sid}:{r['key']}"
            for k in ("key", "value_type", "data_category", "availability", "description_en", "aciklama_tr",
                      "description_source", "status"):
                if not r.get(k):
                    errs.append(f"{where}: {k} missing")
            if not any(k.startswith("example") for k in r):
                errs.append(f"{where}: no example field")
            if r.get("availability") not in AVAIL:
                errs.append(f"{where}: availability {r.get('availability')!r}")
            for k in ("description_en", "aciklama_tr"):
                if r.get(k) and len(r[k].split()) >= 20:
                    errs.append(f"{where}: {k} has {len(r[k].split())} words")
            if r.get("availability") == "elite_only" and any(r.get(k) for k in r if k.startswith("example_")):
                errs.append(f"{where}: elite_only field has an example value")
    check("field records", errs)

    # 5. screener docs and filter records
    fmd = (DOCS / "screener" / "filters.md").read_text(encoding="utf-8")
    vmd = (DOCS / "screener" / "views-and-columns.md").read_text(encoding="utf-8")
    errs = []
    for f in filters:
        if f"— `{f['code_prefix']}`" not in fmd:
            errs.append(f"filter {f['code_prefix']} missing in filters.md")
        for k in ("applies_to", "description_en", "aciklama_tr", "neden_onemli_tr"):
            if not f.get(k):
                errs.append(f"filter {f['code_prefix']}: {k} missing")
        for o in f["options"]:
            if o["availability"] == "free" and o["kind"] == "preset" and f["option_style"] != "list" \
                    and o.get("semantics_status") not in ("parsed", "unparsed"):
                errs.append(f"{o['code']}: no semantics_status")
    for c in cols:
        if not re.search(rf"^\| {c['id']} \|", vmd, flags=re.M):
            errs.append(f"column {c['id']} missing in views-and-columns.md")
    check("screener docs and records", errs)

    # 6. index.json
    idx = json.loads((CAT / "index.json").read_text(encoding="utf-8"))
    errs = []
    listed = {s["section_id"]: s for s in idx["sections"]}
    for sid, sec in sections.items():
        if sid not in listed:
            errs.append(f"{sid} not in index.json")
        elif listed[sid]["fields"] != sec["field_count"] or sec["field_count"] != len(sec["fields"]):
            errs.append(f"{sid}: field count mismatch")
    for f in idx.get("screener", []) + idx.get("other", []):
        if not (common.ROOT / f).exists():
            errs.append(f"index.json lists missing file {f}")
    check("catalog/index.json", errs)

    # 7. capability catalog (docs/history/briefs/CAPABILITY_CATALOG_PROMPT.md) and its negative test
    cap_data = check_capabilities.load_data()
    check("capability catalog", check_capabilities.run_checks(cap_data))
    check("capability checks negative test", check_capabilities.self_test(cap_data))

    lines = ["# Consistency report", "",
             "<!-- Generated by scripts/mapping/check_consistency.py - do not edit by hand. -->", "",
             f"Result: **{'PASS' if not failures else 'FAIL'}** — {len(passed)} checks passed, "
             f"{len(failures)} problems.", ""]
    if failures:
        lines += ["## Problems", ""] + [f"- {f}" for f in failures] + [""]
    lines += ["## Checks passed", ""] + [f"- {p}" for p in passed]
    (DOCS / "consistency-report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"consistency: {len(passed)} checks passed, {len(failures)} problems")
    for f in failures[:40]:
        print(f"  FAILED {f}")
    common.log_run("check_consistency.py", len(passed), failures)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
