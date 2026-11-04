"""Phase 6: check that screener filter codes take effect - exactly one option per filter (brief §7, Phase 6).

Usage:
  .venv/Scripts/python scripts/mapping/validate_screener_codes.py [--dry-run] [--extra CODE ...]
      --extra loads additional option codes once (targeted checks, e.g. label typos); they are stored in
      validation.json -> extra_checks and do not change the one-option-per-filter verdicts.

For every filter with at least one free option (catalog/screener/filters.json) one option is loaded:
  GET https://finviz.com/screener?v=111&f=<code>   (plain HTTP, desktop User-Agent; the screener total is
  in the server HTML - Phase 2) and the total in `#screener-total` ("#1 / N Total") is compared with the
  unfiltered total.
Option choice: the first free option; for time-window filters (earningsdate, ipodate, news_date) the last
  (widest) one, so that an empty result is unlikely. "Custom TA" is never chosen.
Control: one request with an invalid code (`cap_zzzz`) shows how unknown codes behave; when it returns the
  full universe it is also the fresh unfiltered baseline. Otherwise the baseline is the total in the
  rendered v111_default fixture (cache rule: that URL is not reloaded).
Verdicts: changed (code takes effect) · unchanged (count = baseline: the code may be ignored) ·
  zero (0 results: takes effect, or the code is invalid - review) · error.
Rules: >= MIN_DELAY_SECONDS between loads, budget check before starting, every load logged in
  logs/requests.log (source = script), a URL already loaded is not loaded again (its earlier result in
  logs/validate_screener_codes.json is reused), STOP on 403/429/CAPTCHA. Pages are not saved (only the total).
Outputs: logs/validate_screener_codes.json (raw results), catalog/screener/validation.json,
  docs/finviz/screener/validation.md. Exit 1 on any error or STOP (owner rule: no silent errors).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import httpx
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

BASE = "https://finviz.com/screener?v=111&f="
RAW = common.ROOT / "logs" / "validate_screener_codes.json"
OUT_JSON = common.CATALOG_DIR / "screener" / "validation.json"
OUT_MD = common.DOCS_DIR / "screener" / "validation.md"
HEADERS = {"User-Agent": common.USER_AGENT,
           "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
           "Accept-Language": "en-US,en;q=0.9"}
CHALLENGE_MARKERS = ("cf-chl", "challenge-platform", "captcha", "Just a moment...", "Attention Required")
TOTAL_RE = re.compile(r"#(\d+) / (\d+) Total")
WIDEST_LAST = {"earningsdate", "ipodate", "news_date"}
CONTROL = "cap_zzzz"


def pick_option(f: dict) -> dict | None:
    opts = [o for o in f["options"] if o["availability"] == "free" and o["kind"] == "preset" and o.get("code")]
    if not opts:
        return None
    return opts[-1] if f["code_prefix"] in WIDEST_LAST else opts[0]


def total_of(html: str) -> tuple[int | None, str]:
    s = BeautifulSoup(html, "lxml")
    el = s.select_one("#screener-total")
    text = el.get_text(" ", strip=True) if el else ""
    m = TOTAL_RE.search(text)
    if m:
        return int(m[2]), text
    if el is not None and re.search(r"\b0 Total\b", text):
        return 0, text
    return None, text or "(no #screener-total element)"


def fixture_baseline() -> tuple[int | None, str]:
    p = common.existing_fixture("screener.views", "v111_default")
    if not p:
        return None, "missing fixture screener.views/v111_default"
    t, text = total_of(p.read_text(encoding="utf-8"))
    return t, f"{p.relative_to(common.ROOT).as_posix()} ({text})"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--extra", nargs="*", default=[],
                    help="additional option codes to load once (targeted checks); stored as extra_checks")
    a = ap.parse_args()
    filters = json.loads((common.CATALOG_DIR / "screener" / "filters.json").read_text(encoding="utf-8"))["filters"]
    plan = [("(control: invalid code)", CONTROL, "zzzz")]
    no_free = []
    for f in filters:
        o = pick_option(f)
        if o:
            plan.append((f["code_prefix"], o["code"], o["label"]))
        else:
            no_free.append(f["code_prefix"])
    prev = json.loads(RAW.read_text(encoding="utf-8")) if RAW.exists() else {}
    codes = {c for _, c, _ in plan}
    by_code = {o["code"]: (f["code_prefix"], o["label"]) for f in filters for o in f["options"] if o.get("code")}
    for c in a.extra:
        if c not in by_code:
            print(f"STOP: --extra code {c!r} is not an option code in filters.json")
            return 1
        if c not in codes:
            plan.append((by_code[c][0], c, by_code[c][1]))
    extra = [(by_code[c][0], c, by_code[c][1]) for c in a.extra]
    todo = [p for p in plan if BASE + p[1] not in prev]
    print(f"plan: {len(plan)} loads ({len(no_free)} filters without a free option skipped); "
          f"{len(plan) - len(todo)} already done; budget remaining {common.loads_remaining()}")
    if a.dry_run:
        for p in plan[:12]:
            print("  ", p)
        return 0
    if len(todo) > common.loads_remaining():
        print(f"STOP: {len(todo)} loads needed but only {common.loads_remaining()} left - ask the owner first.")
        return 1
    failures: list[str] = []
    stopped = False
    with httpx.Client(headers=HEADERS, follow_redirects=False, timeout=30.0) as client:
        for prefix, code, label in todo:
            url = BASE + code
            if common.was_loaded(url):
                failures.append(f"{code}: URL in requests.log but no stored result - not reloaded (cache rule)")
                continue
            common.wait_for_delay()
            try:
                r = client.get(url)
            except httpx.HTTPError as e:
                common.log_request(url, "error", "script", f"validate {code}: {type(e).__name__}")
                failures.append(f"{code}: request failed: {e}")
                prev[url] = {"filter": prefix, "code": code, "label": label, "error": str(e)}
                continue
            body = r.text
            challenge = r.status_code in (403, 429) or any(m in body[:20000] for m in CHALLENGE_MARKERS)
            total, text = total_of(body) if r.status_code == 200 else (None, f"HTTP {r.status_code}")
            common.log_request(url, r.status_code, "script", f"validate {code}: total={total}")
            prev[url] = {"filter": prefix, "code": code, "label": label, "extra": code in a.extra,
                         "http_status": r.status_code,
                         "total": total, "total_text": text[:80], "loaded_at": common._now().isoformat(timespec="seconds")}
            print(f"  {code:<34} {r.status_code} total={total}")
            RAW.write_text(json.dumps(prev, indent=1, ensure_ascii=False), encoding="utf-8")
            if challenge:
                print("STOP: 403/429/CAPTCHA encountered - record in docs/finviz/README.md §7 and ask the owner.")
                failures.append(f"{code}: STOP (HTTP {r.status_code}, challenge/block)")
                stopped = True
                break
            if total is None:
                failures.append(f"{code}: total not found ({text[:60]})")
    RAW.write_text(json.dumps(prev, indent=1, ensure_ascii=False), encoding="utf-8")
    if stopped:
        common.log_run("validate_screener_codes.py", len(prev), failures)
        return 1
    # ---------------------------------------------------------------- verdicts
    ctrl = prev.get(BASE + CONTROL, {})
    fx_total, fx_src = fixture_baseline()
    if ctrl.get("total") and fx_total and abs(ctrl["total"] - fx_total) <= 0.01 * fx_total:
        baseline, b_src, tol = ctrl["total"], f"control request `f={CONTROL}` (unknown code ignored)", 0
        control_behaviour = "ignored (returns the unfiltered universe)"
    else:
        baseline, b_src, tol = fx_total, f"fixture {fx_src}", max(1, round(0.002 * (fx_total or 0)))
        control_behaviour = f"returned {ctrl.get('total')} (fixture total {fx_total})"
    if baseline is None:
        failures.append("no baseline total (control and fixture both unusable)")
    rows = []
    for prefix, code, label in [x for x in plan[1:] if not prev.get(BASE + x[1], {}).get("extra")]:
        e = prev.get(BASE + code, {})
        t = e.get("total")
        if t is None:
            verdict = "error"
        elif t == 0:
            verdict = "zero"
        elif baseline is not None and abs(t - baseline) <= tol:
            verdict = "unchanged"
        else:
            verdict = "changed"
        rows.append({"filter": prefix, "code": code, "option_label": label, "total": t, "verdict": verdict,
                     "http_status": e.get("http_status"), "loaded_at": e.get("loaded_at")})
    counts = {v: sum(1 for r in rows if r["verdict"] == v) for v in ("changed", "unchanged", "zero", "error")}
    doc = {"generator": "scripts/mapping/validate_screener_codes.py", "url_template": BASE + "<code>",
           "baseline_total": baseline, "baseline_source": b_src, "tolerance": tol,
           "invalid_code_behaviour": control_behaviour, "skipped_no_free_option": no_free,
           "counts": counts, "results": rows,
           "extra_checks": [{"filter": e["filter"], "code": e["code"], "option_label": e["label"],
                             "total": e.get("total"), "loaded_at": e.get("loaded_at")}
                            for e in sorted(prev.values(), key=lambda x: x["code"]) if e.get("extra")]}
    OUT_JSON.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    md = ["# Screener filter code validation", "",
          "<!-- Generated by scripts/mapping/validate_screener_codes.py - do not edit by hand. -->", "",
          f"One option per filter loaded as `{BASE}<code>` (plain HTTP); the total in `#screener-total` is "
          f"compared with the unfiltered total **{baseline}** ({b_src}; tolerance {tol}).",
          f"Invalid code `{CONTROL}`: {control_behaviour}.", "",
          "Verdicts: " + ", ".join(f"**{k}** {v}" for k, v in counts.items()) +
          f". Filters without a free option (not testable): {len(no_free)}.", "",
          "| Filter | Code tested | Option | Total | Verdict |", "|---|---|---|---|---|"]
    md += [f"| `{r['filter']}` | `{r['code']}` | {r['option_label']} | {r['total']} | {r['verdict']} |" for r in rows]
    md += ["", "Not testable (Elite only): " + ", ".join(f"`{p}`" for p in no_free)]
    if doc["extra_checks"]:
        md += ["", "## Targeted extra checks", "", "| Filter | Code | Option | Total | Loaded |", "|---|---|---|---|---|"]
        md += [f"| `{e['filter']}` | `{e['code']}` | {e['option_label']} | {e['total']} | {e['loaded_at']} |"
               for e in doc["extra_checks"]]
    OUT_MD.write_text("\n".join(md) + "\n", encoding="utf-8")
    flagged = [r for r in rows if r["verdict"] != "changed"]
    print(f"baseline {baseline} ({b_src}); invalid code: {control_behaviour}")
    print(f"verdicts {counts}; flagged: " + ", ".join(f"{r['code']}={r['verdict']}" for r in flagged))
    failures += [f"{r['code']}: no total" for r in rows if r["verdict"] == "error"]
    for f in failures:
        print(f"  FAILED {f}")
    common.log_run("validate_screener_codes.py", counts["changed"] + counts["unchanged"] + counts["zero"], failures)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
