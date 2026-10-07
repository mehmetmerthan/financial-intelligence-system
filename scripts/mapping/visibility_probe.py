"""Evidence tool: which JSON values are actually displayed in the free UI?

Usage:
  .venv/Scripts/python scripts/mapping/visibility_probe.py <json source> <rendered_dom fixture> [--block ID] [--inline NAME]
      <json source>: an HTML fixture (embedded <script type="application/json" id=ID> or an inline
      script `NAME(...)` / `var NAME = ...`) or a .json file (saved API body).
      Prints, for every leaf path pattern (list indices collapsed to []), how many of its values
      appear in the visible text / link URLs of the rendered DOM (several formatting variants are
      tried), and for top-level record lists the index range of records with at least one match.
      Values themselves are never printed (owner rule 2026-10-05).

This is an analysis aid used to write the explicit rules in mask_hidden_data.py; it is not used to
decide masking at run time.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from bs4 import BeautifulSoup


def load_json_source(path: str, block: str | None, inline: str | None):
    txt = Path(path).read_text(encoding="utf-8")
    if path.endswith(".json"):
        d = json.loads(txt)
        return json.loads(d) if isinstance(d, str) else d
    s = BeautifulSoup(txt, "lxml")
    if block:
        sc = s.find("script", id=block) if block != "None" else next(
            x for x in s.find_all("script", attrs={"type": "application/json"}) if not x.get("id"))
        return json.loads(sc.string)
    for sc in s.find_all("script"):
        t = sc.string or ""
        m = re.search(re.escape(inline) + r"\s*(?:=|\()\s*", t)
        if m:
            return json.JSONDecoder().raw_decode(t[m.end():])[0]
    raise SystemExit("block not found")


def dom_text(path: str) -> str:
    s = BeautifulSoup(Path(path).read_text(encoding="utf-8"), "lxml")
    hrefs = " ".join(a.get("href", "") for a in s.find_all("a"))
    for t in s(["script", "style", "noscript", "iframe", "svg"]):
        t.decompose()
    return re.sub(r"\s+", " ", s.get_text(" ")) + " " + hrefs


def variants(v) -> set[str]:
    out = set()
    if isinstance(v, bool) or v is None:
        return out
    if isinstance(v, str):
        v = v.strip()
        if len(v) >= 2:
            out.add(v)
        if not re.fullmatch(r"-?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?", v):  # not a number: text/date variants only
            m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", v)
            if m:
                d = dt.date(int(m[1]), int(m[2]), int(m[3]))
                out |= {d.strftime("%b %d, %Y"), d.strftime("%m/%d/%Y"), d.strftime("%b-%d-%y"),
                        d.strftime("%b %d '%y"), d.strftime("%m/%d/%y")}
            return out
        v = float(v.replace(",", ""))
    if isinstance(v, (int, float)):
        f = float(v)
        if 1e9 < f < 3e9 or 1e12 < f < 3e12:  # unix seconds / ms
            d = dt.datetime.utcfromtimestamp(f / (1000 if f > 1e12 else 1)).date()
            out |= {d.strftime("%b %d, %Y"), d.strftime("%m/%d/%Y"), d.strftime("%b-%d-%y"), d.isoformat()}
        for k in (0, 1, 2, 3, 4):
            s = f"{f:.{k}f}"
            out |= {s, f"{f:,.{k}f}", s + "%", f"{f * 100:.{k}f}%"}
        for div, suf in ((1e3, "K"), (1e6, "M"), (1e9, "B"), (1e12, "T")):
            if abs(f) >= div:
                out |= {f"{f / div:.2f}{suf}", f"{f / div:,.2f}{suf}"}
    return {x for x in out if len(x) >= 2 and x not in ("0", "00", "0%", "-0", "1", "1%")}


def walk(v, path, acc, top_index=None):
    if isinstance(v, dict):
        for k, x in v.items():
            walk(x, f"{path}.{k}", acc, top_index)
    elif isinstance(v, list):
        for i, x in enumerate(v):
            walk(x, f"{path}[]", acc, i if top_index is None else top_index)
    else:
        acc.append((path, v, top_index))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("source")
    ap.add_argument("rendered")
    ap.add_argument("--block")
    ap.add_argument("--inline")
    a = ap.parse_args()
    data = load_json_source(a.source, a.block, a.inline)
    text = dom_text(a.rendered)
    leaves = []
    walk(data, "$", leaves)
    stat = defaultdict(lambda: [0, 0, set()])  # path -> [hits, total, matched top indices]
    for path, v, ti in leaves:
        st = stat[path]
        st[1] += 1
        vs = variants(v)
        if vs and any(x in text for x in vs):
            st[0] += 1
            if ti is not None:
                st[2].add(ti)
    for path, (hit, tot, idx) in stat.items():
        rng = f" matched top-level indices {min(idx)}..{max(idx)} ({len(idx)} distinct)" if idx else ""
        print(f"{hit:>5}/{tot:<5} {path}{rng}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
