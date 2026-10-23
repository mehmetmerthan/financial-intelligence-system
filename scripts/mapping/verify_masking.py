"""Verify that no value hidden from free users remains anywhere (owner rule 2026-10-05). Phase 6 check.

Usage:
  .venv/Scripts/python scripts/mapping/verify_masking.py [--extra-dir DIR ...]
      Exit code 0 = PASS, 1 = FAIL. Prints one line per problem.

Checks:
  1. Every fixture in fixtures/finviz/manifest.json is marked masked with the current MASK_VERSION.
  2. Re-planning mask_hidden_data on every fixture changes nothing (all rule-hidden leaves are masked).
  3. Rule-independent assertions (MUST_MASK): known hidden categories are "__ELITE_MASKED__"
     (statement periods beyond the visible 3 values, earnings revisions, recommendation history,
     annual earnings outside the displayed years, option keys not shown in any free view, chart
     OHLCV arrays, why-moving summary/sentiment, ...).
  4. DOM check: no statements table row shows more value cells than the free UI shows (3).
  5. Data blocks without a reviewed rule (fully masked by default) are listed as WARN.
  6. No unmasked copies: no `*.json.html` or `body_*.json` in .playwright-mcp/, no fixture-like file
     under fixtures/finviz/ missing from the manifest, nothing HTML/JSON in --extra-dir directories
     (e.g. the session scratchpad).
  7. Gateway debug pages (data/debug/*.html, written only when a page fails to parse): each has a
     `<name>.meta.json` sidecar (section_id, url), re-masking it changes nothing, MUST_MASK holds; any other
     file there is a FAIL. (The gateway cache holds parsed visible values only, no HTML.)
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402
import mask_hidden_data as M  # noqa: E402

MASK = M.MASK


def leaves(obj, path=()):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from leaves(v, path + (k,))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from leaves(v, path + (i,))
    else:
        yield path, obj


# (rule name, predicate(path) -> must be masked). Independent of the keep functions in mask_hidden_data.
def _must(rule: str, pred):
    return rule, pred


MUST_MASK = [
    _must("api.statement", lambda p: len(p) == 3 and p[0] == "data"
          and p[1] not in ("Period", "Period End Date") and p[2] >= 3),
    _must("quote.earnings", lambda p: p and p[0] in ("earningsRevisionsData", "recommendationsData")),
    _must("quote.earnings", lambda p: len(p) == 3 and p[0] == "earningsData" and p[2] == "fiscalEndDate"),
    _must("quote.earnings", lambda p: len(p) >= 3 and p[0] == "priceReactionData"
          and (p[2] in ("fiscalEndDate", "chartStartDate", "chartEndDate") or p[-1] in ("date", "prevPrice"))),
    _must("quote.options", lambda p: len(p) == 3 and p[0] == "options"
          and p[2] in ("ivPCP", "lambda", "averageVolume", "lastSize")),
    _must("api.options_chain", lambda p: len(p) == 3 and p[0] == "options"
          and p[2] in ("ivPCP", "lambda", "averageVolume", "lastSize")),
    _must("etf.fundflows", lambda p: True),
    _must("why_moving", lambda p: len(p) == 2 and p[1] in ("summary", "sentiment", "catalyst", "source",
                                                         "bulletPointsList", "id", "instrument")),
    _must("chart.inline", lambda p: p and p[0] in ("open", "high", "low", "close", "volume", "date",
                                                  "chartEvents", "patterns")),
    _must("api.quote_chart", lambda p: p and p[0] in ("open", "high", "low", "close", "volume", "date",
                                                     "chartEvents", "patterns")),
    _must("home.js_indices", lambda p: len(p) >= 2 and p[1] in ("open", "high", "low", "close", "volume", "date")),
    _must("home.map_data", lambda p: "nodes" in p),
    _must("api.map_perf", lambda p: "nodes" in p),
    _must("tiles", lambda p: len(p) >= 2 and p[1] in ("sparkline", "sparklineDateChanges", "prevClose")),
    _must("quote.insider_chart", lambda p: len(p) == 2 and p[1] != "date"),
    _must("quote.filings", lambda p: p and (p[0] == "availableForms" or p[-1] in ("interactive", "totalItemsCount"))),
    _must("quote.revenue", lambda p: p and p[-1] in ("report_end_date", "source_filing_url")),
]


def check_must_mask(rule: str | None, data, soup=None) -> list[str]:
    bad = []
    for r, pred in MUST_MASK:
        if r != rule:
            continue
        for p, v in leaves(data):
            if pred(p) and v != MASK:
                bad.append("/".join(map(str, p)))
    if rule == "screener.page" and isinstance(data, dict):       # a result row: only the shown columns stay
        shown = M.screener_shown_keys(data, soup)
        for p, v in leaves(data):
            if len(p) >= 5 and p[0] == "data" and p[1] == "rows" and p[3] in ("text", "numbers") \
                    and p[4] not in shown and v != MASK:
                bad.append("/".join(map(str, p)))
    return bad


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--extra-dir", action="append", default=[])
    a = ap.parse_args()
    manifest = json.loads(M.MANIFEST.read_text(encoding="utf-8"))
    fails, warns = [], []
    listed = set()
    for key, e in sorted(manifest.items(), key=lambda kv: kv[1]["html"]):
        path = common.ROOT / e["html"]
        listed.add(path.resolve())
        if e.get("png"):
            listed.add((common.ROOT / e["png"]).resolve())
        if not path.exists():
            fails.append(f"missing file {e['html']}")
            continue
        if not e.get("masked") or e.get("mask_version") != M.MASK_VERSION:
            fails.append(f"not masked (v{M.MASK_VERSION}): {e['html']}")
        new_text, report = M.plan_file(e, manifest)
        if new_text is not None:
            fails.append(f"hidden values would still be masked by a re-run: {e['html']} "
                         f"({sum(r['masked'] for r in report)} masked leaves in plan)")
        for r in report:
            if r["rule"] == "PARSE_ERROR":
                fails.append(f"data block could not be parsed/located (cannot be verified): {r['block']} in "
                             f"{e['html']}: {r.get('error')}")
            if r["rule"] is None:
                warns.append(f"block without reviewed rule (fully masked): {r['block']} in {e['html']}")
        # rule-independent assertions
        text = path.read_text(encoding="utf-8")
        if path.suffix == ".json":
            from urllib.parse import urlparse
            rule, _ = M.find_rule(None, e["section_id"], urlparse(e["url"]).path)
            bad = check_must_mask(rule, json.loads(text))
            if bad:
                fails.append(f"MUST_MASK violated in {e['html']}: {len(bad)} leaves, e.g. {bad[:3]}")
        else:
            cp = M.counterpart_path(e, manifest)
            soup = M._dom(str(cp) if cp else None).soup
            for bid, _a, _b, data in M.html_blocks(text):
                rule, _ = M.find_rule(bid, e["section_id"], None)
                bad = check_must_mask(rule, data, soup)
                if bad:
                    fails.append(f"MUST_MASK violated in {e['html']} block {bid}: {len(bad)} leaves, e.g. {bad[:3]}")
            # DOM check: statements tables show at most 3 value cells per row
            if "quote_statements-table" in text:
                from bs4 import BeautifulSoup
                t = BeautifulSoup(text, "lxml").select_one("table.quote_statements-table")
                if t:
                    for r in t.find_all("tr")[3:]:
                        cells = [c for c in r.find_all(["td", "th"])[2:] if not c.get("colspan")]
                        if len(cells) > 3:
                            fails.append(f"statement row with {len(cells)} value cells in DOM: {e['html']}")
                            break
    # unmasked copies
    mcp = common.ROOT / ".playwright-mcp"
    if mcp.exists():
        for f in list(mcp.glob("*.json.html")) + list(mcp.glob("body_*.json")):
            fails.append(f"unmasked copy in .playwright-mcp: {f.name}")
    for f in common.FIXTURES_DIR.rglob("*"):
        if f.is_file() and f.suffix in (".html", ".json") and f.name != "manifest.json" and f.resolve() not in listed:
            fails.append(f"fixture file not in manifest (unmasked?): {f.relative_to(common.ROOT)}")
    for d in a.extra_dir:
        for f in Path(d).rglob("*"):
            if f.is_file() and f.suffix in (".html", ".json"):
                fails.append(f"possible unmasked copy in {d}: {f.name}")
    debug = common.ROOT / "data" / "debug"
    n_debug = 0
    if debug.exists():
        for f in sorted(debug.rglob("*")):
            if not f.is_file() or f.name.endswith(".meta.json"):
                continue
            if f.suffix != ".html":
                fails.append(f"unexpected file in data/debug: {f.name}")
                continue
            n_debug += 1
            side = f.with_name(f.stem + ".meta.json")
            if not side.exists():
                fails.append(f"debug page without .meta.json sidecar: {f.name}")
                continue
            meta = json.loads(side.read_text(encoding="utf-8"))
            text = f.read_text(encoding="utf-8")
            try:
                if M.mask_page(text, meta["section_id"], meta["url"]) != text:
                    fails.append(f"debug page not masked: {f.name}")
            except (M.MaskingError, KeyError) as ex:
                fails.append(f"debug page cannot be verified: {f.name}: {ex}")
                continue
            for bid, _a, _b, data in M.html_blocks(text):
                rule, _ = M.find_rule(bid, meta["section_id"], None)
                bad = check_must_mask(rule, data)
                if bad:
                    fails.append(f"MUST_MASK violated in data/debug/{f.name} block {bid}: {len(bad)} leaves")
    for w in warns:
        print("WARN", w)
    for f in fails:
        print("FAIL", f)
    print(f"verify_masking: {len(manifest)} fixtures, {n_debug} debug pages, {len(fails)} FAIL, {len(warns)} WARN -> "
          f"{'PASS' if not fails else 'FAIL'}")
    common.log_run("verify_masking.py", len(manifest), fails, f"warn={len(warns)}")
    return 0 if not fails else 1


if __name__ == "__main__":
    raise SystemExit(main())
