"""Inventory every finviz.com URL path and query parameter observed in the fixtures.

Usage:
  .venv/Scripts/python scripts/mapping/url_params_inventory.py
      Scans fixtures/finviz/**/*.html (rendered_dom and raw_http) for URLs in <a href>,
      <option value>, onclick="window.location='...'" and data-href attributes; writes
      catalog/url_params.json (sorted, stable output: re-run on new fixtures and diff).

Path normalisation (to group pages of the same kind):
  /news/<id>/<slug>, /insidertrading/managers/<slug>, /insidertrading/funds/<slug>,
  /blog/<slug>, /knowledge-base/<slug>, /index/<symbol>, /api/options/<ticker>[/expiries],
  /api/news/quote/<ticker>, /api/stocks-why-moving/<ticker>.
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from urllib.parse import parse_qsl, urljoin, urlparse

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

OUT = common.CATALOG_DIR / "url_params.json"
ONCLICK = re.compile(r"window\.location(?:\.href)?\s*=\s*['\"]([^'\"]+)['\"]")
NORMALISE = [
    (re.compile(r"^/news/\d+/.+"), "/news/<id>/<slug>"),
    (re.compile(r"^/insidertrading/managers/.+"), "/insidertrading/managers/<slug>"),
    (re.compile(r"^/insidertrading/funds/.+"), "/insidertrading/funds/<slug>"),
    (re.compile(r"^/blog/.+"), "/blog/<slug>"),
    (re.compile(r"^/knowledge-base/.+"), "/knowledge-base/<slug>"),
    (re.compile(r"^/index/[^/]+$"), "/index/<symbol>"),
    (re.compile(r"^/api/options/[^/]+/expiries$"), "/api/options/<ticker>/expiries"),
    (re.compile(r"^/api/options/[^/]+$"), "/api/options/<ticker>"),
    (re.compile(r"^/api/news/quote/[^/]+$"), "/api/news/quote/<ticker>"),
    (re.compile(r"^/api/stocks-why-moving/.+$"), "/api/stocks-why-moving/<ticker>"),
]
SAMPLE = 25


def norm_path(path: str) -> str:
    path = "/" + path.lstrip("/")
    for rx, rep in NORMALISE:
        if rx.match(path):
            return rep
    return path


def urls_in(html: str) -> list[str]:
    s = BeautifulSoup(html, "lxml")
    out = [a["href"] for a in s.find_all("a", href=True)]
    out += [o["value"] for o in s.find_all("option", value=True) if ("?" in o["value"] or "/" in o["value"])]
    for el in s.find_all(attrs={"onclick": True}):
        out += ONCLICK.findall(el["onclick"])
    out += [el["data-href"] for el in s.find_all(attrs={"data-href": True})]
    return out


def page_urls() -> dict[str, str]:
    """fixture html path (posix, relative to repo) -> final page URL (for resolving relative links)."""
    m = json.loads((common.FIXTURES_DIR / "manifest.json").read_text(encoding="utf-8"))
    return {v["html"]: v.get("final_url") or v["url"] for v in m.values()}


def main() -> int:
    data: dict = defaultdict(lambda: {"params": defaultdict(set), "examples": set(), "sections": set(), "count": 0})
    files = sorted(common.FIXTURES_DIR.glob("**/*.html"))
    bases = page_urls()
    for f in files:
        section = f.parent.name
        base = bases.get(f.relative_to(common.ROOT).as_posix(), common.BASE_URL + "/")
        for raw in urls_in(f.read_text(encoding="utf-8")):
            raw = raw.strip()
            if not raw or raw.startswith(("javascript:", "mailto:", "#", "tel:")):
                continue
            raw = urljoin(base, raw)
            u = urlparse(raw)
            if u.netloc and u.netloc != "finviz.com":
                continue  # other hosts (incl. subdomains like logo.finviz.com) are not page URLs
            if not u.path and not u.query:
                continue
            p = norm_path(u.path or "/")
            d = data[p]
            d["count"] += 1
            d["sections"].add(section)
            if len(d["examples"]) < 3 or (u.query and len(d["examples"]) < 5):
                d["examples"].add(u.path + (f"?{u.query}" if u.query else ""))
            for k, v in parse_qsl(u.query, keep_blank_values=True):
                d["params"][k].add(v)
    out = {}
    for p in sorted(data):
        d = data[p]
        out[p] = {
            "occurrences": d["count"],
            "seen_in_sections": sorted(d["sections"]),
            "examples": sorted(d["examples"])[:5],
            "params": {k: {"distinct_values": len(v), "values_sample": sorted(v)[:SAMPLE]}
                       for k, v in sorted(d["params"].items())},
        }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"generated_from": f"{len(files)} fixture files", "paths": out},
                              indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(common.ROOT)}: {len(out)} paths, "
          f"{sum(len(v['params']) for v in out.values())} (path, param) pairs from {len(files)} files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
