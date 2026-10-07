"""Import a page saved during Playwright MCP exploration into the fixture tree.

Why: every MCP page load counts against the 400-load budget. Pages opened with the MCP are
saved once (live DOM via `browser_evaluate(... outerHTML, filename=...)`, which writes a
JSON-encoded string, plus a full-page screenshot) and promoted to fixtures here, so that
capture_pages.py treats them as cached and never reloads the same URL.

Usage:
  .venv/Scripts/python scripts/mapping/import_mcp_capture.py <raw.json.html> <section_id> <name> <url>
      [--png <screenshot.png>] [--date YYYY-MM-DD] [--state "<description of JS state>"]
      [--api --counterpart <rendered fixture>]   # XHR body -> fixtures/finviz/api/<name>__raw_http__<date>.json
      [--keep-source]                            # default: the unmasked MCP output file is deleted
  Every imported fixture is masked immediately with mask_hidden_data.mask_fixture (owner rule
  2026-10-05: UI-hidden values -> "__ELITE_MASKED__", keys and list lengths kept).

Effects:
  - writes fixtures/finviz/<section_id>/<name>__<date>.html (decoded HTML)
  - copies the screenshot to fixtures/finviz/<section_id>/<name>__<date>.png (if given)
  - upserts an entry in fixtures/finviz/manifest.json keyed by "<url>#<state>"

Fixture kinds (manifest field "kind", required by the owner on 2026-10-05):
  - "rendered_dom": live DOM serialised after JavaScript ran (MCP or Python Playwright).
    File name: <name>__<date>.html
  - "raw_http": body of a plain HTTP response (httpx, no JavaScript).
    File name: <name>__raw_http__<date>.html (written by the Phase 2 HTTP test script)
MCP captures are always "rendered_dom".
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

MANIFEST = common.FIXTURES_DIR / "manifest.json"
FIXTURE_KINDS = ("rendered_dom", "raw_http")


def load_manifest() -> dict:
    if MANIFEST.exists():
        return json.loads(MANIFEST.read_text(encoding="utf-8"))
    return {}


def save_manifest(m: dict) -> None:
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(dict(sorted(m.items())), indent=2, ensure_ascii=False) + "\n",
                        encoding="utf-8")


def manifest_key(url: str, state: str = "", kind: str = "rendered_dom") -> str:
    key = f"{url}#{state}" if state else url
    return key if kind == "rendered_dom" else f"{key}#{kind}"


def record(url: str, section_id: str, name: str, html_path: Path, png_path: Path | None,
           source: str, state: str = "", extra: dict | None = None,
           kind: str = "rendered_dom") -> str:
    if kind not in FIXTURE_KINDS:
        raise ValueError(f"kind must be one of {FIXTURE_KINDS}")
    m = load_manifest()
    entry = {
        "url": url,
        "state": state,
        "kind": kind,
        "section_id": section_id,
        "name": name,
        "html": html_path.relative_to(common.ROOT).as_posix(),
        "png": png_path.relative_to(common.ROOT).as_posix() if png_path else None,
        "source": source,
        "captured_at": common._now().isoformat(timespec="seconds"),
    }
    if extra:
        entry.update(extra)
    key = manifest_key(url, state, kind)
    m[key] = entry
    save_manifest(m)
    return key


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("raw")
    ap.add_argument("section_id")
    ap.add_argument("name")
    ap.add_argument("url")
    ap.add_argument("--png")
    ap.add_argument("--date")
    ap.add_argument("--state", default="")
    ap.add_argument("--api", action="store_true",
                    help="raw is an XHR/API response body: stored as fixtures/finviz/api/<name>__raw_http__<date>.json")
    ap.add_argument("--counterpart", help="rendered_dom fixture whose DOM shows this API body (for masking)")
    ap.add_argument("--keep-source", action="store_true", help="do not delete the unmasked MCP output file")
    a = ap.parse_args()

    txt = Path(a.raw).read_text(encoding="utf-8")
    if txt.startswith('"'):
        txt = json.loads(txt)
    png_out = None
    if a.api:
        out = common.fixture_path("api", f"{a.name}__raw_http", a.date, "json")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(txt, encoding="utf-8")
        extra = {"counterpart": Path(a.counterpart).resolve().relative_to(common.ROOT).as_posix()} if a.counterpart else None
        key = record(a.url, "api", f"{a.name}__raw_http", out, None, "mcp", a.state, extra=extra, kind="raw_http")
    else:
        out = common.fixture_path(a.section_id, a.name, a.date, "html")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(txt, encoding="utf-8")
        if a.png:
            png_out = common.fixture_path(a.section_id, a.name, a.date, "png")
            if Path(a.png).resolve() != png_out.resolve():
                shutil.copyfile(a.png, png_out)
        key = record(a.url, a.section_id, a.name, out, png_out, "mcp", a.state)
    # owner rule 2026-10-05: mask UI-hidden data immediately and keep no unmasked copy
    import mask_hidden_data  # noqa: E402 (local import avoids a cycle at module load)
    m = load_manifest()
    try:
        report = mask_hidden_data.mask_fixture(m[key], m)
    except mask_hidden_data.MaskingError as err:
        save_manifest(m)  # stored with masked = false, so verify_masking.py fails loudly
        print(f"FAILED: masking could not be completed: {err}. Fixture and source kept for inspection; "
              "verify_masking.py will FAIL until this is resolved.")
        return 1
    save_manifest(m)
    if not a.keep_source and Path(a.raw).resolve() != out.resolve():
        Path(a.raw).unlink()
    masked = sum(r["masked"] for r in report)
    print(f"{out.relative_to(common.ROOT)} ({len(txt)} chars)"
          + (f" + {png_out.relative_to(common.ROOT)}" if png_out else "")
          + f"; masked {masked} hidden values" + ("" if a.keep_source else "; source deleted"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
