"""Escape '|' inside `code spans` in Markdown table rows (GitHub tables split cells on unescaped pipes).

Usage:
  .venv/Scripts/python scripts/mapping/fix_table_pipes.py <file.md> [...]
Rewrites the files in place; prints how many pipes were escaped per file. Exit 1 if a file is missing.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path


def fix_line(line: str) -> tuple[str, int]:
    if not line.lstrip().startswith("|"):
        return line, 0
    n = 0

    def esc(m: re.Match) -> str:
        nonlocal n
        inner = m.group(0)
        fixed = re.sub(r"(?<!\\)\|", r"\\|", inner)
        n += fixed.count("\\|") - inner.count("\\|")
        return fixed

    return re.sub(r"`[^`]*`", esc, line), n


def main() -> int:
    failed = []
    for name in sys.argv[1:]:
        p = Path(name)
        if not p.exists():
            failed.append(name)
            print(f"FAILED missing file {name}")
            continue
        total = 0
        out = []
        for line in p.read_text(encoding="utf-8").split("\n"):
            new, n = fix_line(line)
            total += n
            out.append(new)
        p.write_text("\n".join(out), encoding="utf-8")
        print(f"{name}: {total} pipes escaped")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
