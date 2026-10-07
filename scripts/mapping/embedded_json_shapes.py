"""List embedded JSON blocks (<script type="application/json">) in fixtures and print their shapes.

Values are not printed (owner rule 2026-10-05: UI-locked data must not be copied into docs).

Usage:
  .venv/Scripts/python scripts/mapping/embedded_json_shapes.py <fixture.html> [--depth N] [--id ID]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent))
from json_shape import walk, tname  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--depth", type=int, default=2)
    ap.add_argument("--keys", type=int, default=25)
    ap.add_argument("--id", default="")
    a = ap.parse_args()
    s = BeautifulSoup(Path(a.file).read_text(encoding="utf-8"), "lxml")
    failures = 0
    for sc in s.find_all("script", attrs={"type": "application/json"}):
        sid = sc.get("id")
        if a.id and sid != a.id:
            continue
        txt = sc.string or ""
        try:
            data = json.loads(txt)
        except json.JSONDecodeError as e:
            print(f"ERROR {sid}: not parseable as JSON ({len(txt)} chars): {e}")
            failures += 1
            continue
        out = [f"## {sid} ({len(txt)} chars): {tname(data)}"]
        walk(data, "", 1, a.depth, a.keys, out)
        print("\n".join(out))
    if failures:
        print(f"FAILED: {failures} block(s) could not be parsed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
