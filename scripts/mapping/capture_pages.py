"""Phase 3 bulk capture: config/capture_targets.yaml -> fixtures (rendered DOM HTML + full-page PNG).

Usage:
  .venv/Scripts/python scripts/mapping/capture_pages.py [--only name1,name2] [--section PREFIX]
                                                        [--priority P1,P2,P3] [--dry-run] [--headed]
                                                        [--force]
  --force  re-capture the selected targets even if cached (replaces their fixtures). Requires --only;
           only for exceptions approved by the owner (cache-by-URL rule), recorded in docs/finviz/README.md §7.
  Exit code: 0 = all steps succeeded; 1 = at least one failed step (listed in the summary);
             2 = usage error; 3 = stopped on 403/429/CAPTCHA or budget.

Behaviour (crawling etiquette from the brief and owner decisions of 2026-10-05):
  - One page load at a time; >= MIN_DELAY_SECONDS (4 s) since the previous logged load; stops when
    the 400-load budget is exhausted. Every document navigation is logged in logs/requests.log
    (source = script); redirect hops are noted in the log line.
  - Cache by URL + state: a target (or state) that already has a rendered_dom entry in
    fixtures/finviz/manifest.json is skipped (MCP captures were imported there).
  - A fresh, empty browser context per target (UI settings are persisted in cookies by
    /api/set_cookie), normal desktop User-Agent, viewport 1440x900. The page is closed right after
    capture (open quote pages poll Finviz).
  - Saves page.content() to fixtures/finviz/<section_id>/<name>__<date>.html and a full-page PNG,
    records the fixture (kind rendered_dom, source script) and masks UI-hidden data immediately
    (mask_hidden_data.mask_fixture; owner rule).
  - JS states: `states` in the YAML are applied in order in the same session after the base page is
    saved; each state is saved as <state_prefix or name>__<state>__<date>.html plus an element
    screenshot (`shot` selector) or a full-page screenshot.
    Step syntax: {click: {within: <selector>, role: button|link, name: <accessible name>}}
                 {click: {selector: <selector>}}   {wait_ms: 1500}
  - Stops immediately on HTTP 403/429 or a CAPTCHA/challenge page and prints what happened.
  - A URL that starts a download (exports) is not saved; the attempt is logged with note "download".
  - No error is swallowed (owner rule 2026-10-05): a load-state timeout, a failed click, a failed or
    degraded screenshot and a masking error are each recorded as a failed step, printed, listed in
    the end-of-run summary and make the script exit with code 1.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import yaml
from playwright.sync_api import Error as PWError
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402
import import_mcp_capture as imc  # noqa: E402
import mask_hidden_data  # noqa: E402

TARGETS = common.ROOT / "config" / "capture_targets.yaml"
CHALLENGE = ("Just a moment", "Attention Required", "captcha", "cf-chl", "challenge-platform")


READY = [  # (section_id prefix, CSS selector of the key element); first match wins
    ("quote.", "table.snapshot-table2"),
    ("screener.filters", "select[data-filter]"),
    ("screener.export_csv", "body"),
    ("screener", "#screener-total"),
    ("home", "table"),
    ("news.article", "body"),
    ("news", "table.styled-table-new"),
    ("insider", "body"),
    ("calendar", "body"),
    ("groups", "body"),
]


def ready_selector(section_id: str, url: str, final_url: str) -> str:
    if "elite" in final_url:  # documented redirects to the pricing page
        return "table.js-comparison-table"
    if "/login" in final_url or "/register" in final_url:  # login_required redirects
        return "form"
    if section_id.startswith("screener") and "v=711" in url:
        return "canvas"
    for prefix, sel in READY:
        if section_id.startswith(prefix):
            return sel
    return "body"


def cached(manifest: dict, url: str, state: str = "") -> bool:
    return imc.manifest_key(url, state, "rendered_dom") in manifest


def locate(page, spec: dict):
    root = page.locator(spec["within"]).first if spec.get("within") else page
    if spec.get("selector"):
        return root.locator(spec["selector"]).first
    return root.get_by_role(spec.get("role", "button"), name=spec["name"], exact=True).first


def run_steps(page, steps: list) -> None:
    for st in steps or []:
        if "click" in st:
            locate(page, st["click"]).click(timeout=10000)
            page.wait_for_timeout(st.get("wait_ms", 1800))
        elif "wait_ms" in st:
            page.wait_for_timeout(st["wait_ms"])


def save(page, section_id: str, name: str, url: str, state: str, shot: str | None, full: bool,
         failures: list, extra: dict | None = None) -> str:
    html_path = common.fixture_path(section_id, name, None, "html")
    png_path = common.fixture_path(section_id, name, None, "png")
    html_path.parent.mkdir(parents=True, exist_ok=True)
    html_path.write_text(page.content(), encoding="utf-8")
    try:
        if shot and not full:
            page.locator(shot).first.screenshot(path=str(png_path))
        else:
            page.screenshot(path=str(png_path), full_page=True)
    except PWError as e:
        msg = f"{section_id}/{name}: screenshot failed ({e.message[:120]}); only a viewport screenshot was saved"
        failures.append(msg)
        print(f"    ERROR {msg}")
        page.screenshot(path=str(png_path))
    key = imc.record(url, section_id, name, html_path, png_path, "script", state, extra=extra)
    m = imc.load_manifest()
    try:
        rep = mask_hidden_data.mask_fixture(m[key], m)
    except mask_hidden_data.MaskingError as err:
        imc.save_manifest(m)
        failures.append(f"{section_id}/{name}: masking failed: {err}")
        print(f"    ERROR masking failed: {err}")
        return key
    imc.save_manifest(m)
    masked = sum(r["masked"] for r in rep)
    unknown = [r["block"] for r in rep if r["rule"] is None]
    print(f"    saved {html_path.relative_to(common.ROOT)}; masked {masked}"
          + (f"; NEW BLOCKS WITHOUT RULE (fully masked): {unknown}" if unknown else ""))
    return key


def capture_target(browser, t: dict, defaults: dict, manifest: dict, dry: bool, failures: list,
                   force: bool = False) -> str:
    url, section_id, name = t["url"], t["section_id"], t["name"]
    states = t.get("states") if isinstance(t.get("states"), list) else []
    states = [s for s in states if not s.get("pending")]
    base_needed = not t.get("states_only") and (force or not cached(manifest, url))
    state_needed = [s for s in states if force or not cached(manifest, url, s["name"])]
    if not base_needed and not state_needed:
        return "cached"
    if dry:
        return f"would load ({'base' if base_needed else ''} {len(state_needed)} states)"
    if common.loads_remaining() < 1:
        return "BUDGET"
    vp = defaults.get("viewport", {"width": 1440, "height": 900})
    ctx = browser.new_context(user_agent=common.USER_AGENT, viewport=vp, locale="en-US")
    page = ctx.new_page()
    try:
        common.wait_for_delay()
        try:
            resp = page.goto(url, wait_until="domcontentloaded", timeout=60000)
        except PWError as e:
            if "Download is starting" in e.message:
                common.log_request(url, "download", "script", f"phase3 {section_id}/{name}: download started (not saved)")
                return "download (not saved)"
            raise
        hops = 0
        req = resp.request if resp else None
        while req is not None and req.redirected_from is not None:
            hops += 1
            req = req.redirected_from
        status = resp.status if resp else "none"
        common.log_request(url, status, "script", f"phase3 {section_id}/{name}" + (f"; redirects={hops} -> {page.url}" if hops else ""))
        # Readiness = the section's key element is attached (the browser 'load' event is not used: on
        # Finviz it often never fires within 30 s because of ad/analytics scripts).
        ready = t.get("ready") or ready_selector(section_id, url, page.url)
        try:
            page.wait_for_selector(ready, state="attached", timeout=30000)
        except PWError as e:
            msg = f"{section_id}/{name}: ready element {ready!r} not found within 30 s ({e.message[:80]}); captured anyway"
            failures.append(msg)
            print(f"    ERROR {msg}")
        page.wait_for_timeout(defaults.get("extra_wait_ms", 2500))
        title = page.title()
        head = page.content()[:30000]
        if status in (403, 429) or any(c in title or c in head for c in CHALLENGE[:2]) or "cf-chl" in head:
            return f"STOP: status {status}, title {title!r}"
        extra = {"final_url": page.url, "http_status": status, "title": title}
        if base_needed:
            save(page, section_id, name, url, "", None, True, failures, extra)
        prefix = t.get("state_prefix", name)
        for s in states:
            try:
                run_steps(page, s.get("steps"))
            except PWError as e:
                msg = f"{section_id}/{name}: state '{s['name']}' steps failed ({e.message[:120]}); state not saved"
                failures.append(msg)
                print(f"    ERROR {msg}")
                continue
            if s in state_needed:
                save(page, section_id, f"{prefix}__{s['name']}", url, s["name"], s.get("shot"),
                     s.get("full_page", False), failures, {"final_url": page.url})
        return f"ok {status}"
    finally:
        page.close()
        ctx.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--section", default="")
    ap.add_argument("--priority", default="")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    cfg = yaml.safe_load(TARGETS.read_text(encoding="utf-8"))
    defaults, targets = cfg.get("defaults", {}), cfg["targets"]
    only = set(filter(None, a.only.split(",")))
    prios = set(filter(None, a.priority.split(",")))
    sel = [t for t in targets if (not only or t["name"] in only or f"{t['section_id']}:{t['name']}" in only)
           and (not a.section or t["section_id"].startswith(a.section))
           and (not prios or t.get("priority") in prios) and not t.get("pending")]
    if a.force and not only:
        print("--force requires --only (explicit, owner-approved targets)")
        return 2
    failures: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not a.headed)
        try:
            for t in sel:
                manifest = imc.load_manifest()
                try:
                    r = capture_target(browser, t, defaults, manifest, a.dry_run, failures, a.force)
                except PWError as e:
                    r = f"FAILED ({e.message[:160]})"
                    failures.append(f"{t['section_id']}/{t['name']}: {e.message[:160]}")
                if r != "cached":
                    print(f"{t['section_id']}:{t['name']}: {r}")
                if r.startswith("STOP") or r == "BUDGET":
                    print("STOPPING - record in docs/finviz/README.md §7 and ask the owner.")
                    return 3
        finally:
            browser.close()
    print(f"done; loads used={common.loads_used()} remaining={common.loads_remaining()}; "
          f"FAILED steps: {len(failures)}")
    for f in failures:
        print(f"  FAILED {f}")
    common.log_run("capture_pages.py " + " ".join(sys.argv[1:]), len(sel), failures)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
