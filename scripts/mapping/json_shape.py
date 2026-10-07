"""Print the shape of a JSON response (keys, types, lengths) without printing its values.

Used in Phase 2 to document internal JSON/XHR endpoints. Values are NOT printed by default, so
data that the UI locks for free users (owner rule 2026-10-05) is never copied into the docs.

Usage:
  .venv/Scripts/python scripts/mapping/json_shape.py <file.json> [--depth N] [--sample-keys K]
      Prints a tree: key: type [len] ... ; for lists, describes the first element and the union of
      keys over all dict elements.
  ... --values PATH1,PATH2
      Additionally prints the values at the given dotted paths (e.g. "data.0.ticker") — use only for
      fields that are visible to free users in the UI.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def load(path: str):
    txt = Path(path).read_text(encoding="utf-8").strip()
    # MCP saves response bodies verbatim; some files are wrapped in a JSON string.
    data = json.loads(txt)
    if isinstance(data, str) and data.lstrip()[:1] in ("{", "["):
        data = json.loads(data)  # double-encoded JSON; a parse error here is a real error and is raised
    return data


def tname(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, int):
        return "int"
    if isinstance(v, float):
        return "float"
    if isinstance(v, str):
        return "str"
    if isinstance(v, list):
        return f"list[{len(v)}]"
    if isinstance(v, dict):
        return f"dict{{{len(v)}}}"
    return type(v).__name__


def walk(v, prefix: str, depth: int, max_depth: int, sample_keys: int, out: list[str]) -> None:
    if depth > max_depth:
        return
    if isinstance(v, dict):
        keys = list(v.keys())
        for k in keys[:sample_keys]:
            out.append(f"{'  ' * depth}{prefix}{k}: {tname(v[k])}")
            walk(v[k], "", depth + 1, max_depth, sample_keys, out)
        if len(keys) > sample_keys:
            out.append(f"{'  ' * depth}... {len(keys) - sample_keys} more keys: "
                       + ", ".join(map(str, keys[sample_keys:sample_keys + 30])))
    elif isinstance(v, list) and v:
        types = sorted({tname(x).split('[')[0].split('{')[0] for x in v})
        out.append(f"{'  ' * depth}[elements: {len(v)}, types: {types}]")
        dicts = [x for x in v if isinstance(x, dict)]
        if dicts:
            union = []
            for d in dicts:
                for k in d:
                    if k not in union:
                        union.append(k)
            out.append(f"{'  ' * depth}[union of keys over {len(dicts)} dicts: {union[:60]}]")
        walk(v[0], "[0].", depth + 1, max_depth, sample_keys, out)


def get_path(data, path: str):
    cur = data
    for part in path.split("."):
        cur = cur[int(part)] if isinstance(cur, list) else cur[part]
    return cur


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--depth", type=int, default=4)
    ap.add_argument("--sample-keys", type=int, default=40)
    ap.add_argument("--values", default="")
    a = ap.parse_args()
    data = load(a.file)
    out = [f"root: {tname(data)}"]
    walk(data, "", 1, a.depth, a.sample_keys, out)
    print("\n".join(out))
    for p in filter(None, a.values.split(",")):
        v = get_path(data, p)
        s = json.dumps(v, ensure_ascii=False)
        print(f"VALUE {p} = {s[:300]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
