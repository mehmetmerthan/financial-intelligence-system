"""Request log / page budget CLI.

Usage:
  .venv/Scripts/python scripts/mapping/reqlog.py --status
      Print mapping loads used, remaining mapping budget, gateway loads (not in the budget; owner decision
      2026-10-07) and seconds since the last load of any source.
  .venv/Scripts/python scripts/mapping/reqlog.py --log <url> <status> <source> [note]
      Append one page load (source = mcp | script | http_test). Used after every MCP navigation.
  .venv/Scripts/python scripts/mapping/reqlog.py --check <url>
      Print whether the URL was already loaded (cache-by-URL check before navigating).
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402


def main(argv: list[str]) -> int:
    if not argv or argv[0] == "--status":
        rows = common.read_log()
        last = common.last_load_time()
        by_src: dict[str, int] = {}
        for r in rows:
            by_src[r["source"]] = by_src.get(r["source"], 0) + 1
        since = f"{(common._now() - last).total_seconds():.1f}s" if last else "n/a"
        used = common.loads_used()
        print(f"used={used} remaining={common.PAGE_BUDGET - used} "
              f"by_source={by_src} gateway_loads={by_src.get(common.GATEWAY_SOURCE, 0)} (not in budget) "
              f"since_last={since}")
        return 0
    if argv[0] == "--log" and len(argv) >= 4:
        url, status, source = argv[1], argv[2], argv[3]
        note = " ".join(argv[4:])
        dup = common.was_loaded(url)
        common.log_request(url, status, source, note)
        print(f"logged ({'REPEAT URL' if dup else 'new'}); used={common.loads_used()} "
              f"remaining={common.loads_remaining()}")
        return 0
    if argv[0] == "--check" and len(argv) == 2:
        print("ALREADY LOADED" if common.was_loaded(argv[1]) else "not loaded")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
