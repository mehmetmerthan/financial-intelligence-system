"""Shared constants and helpers for the Finviz mapping scripts.

Not a runnable script. Imported by capture_pages.py, validate_screener_codes.py, reqlog.py, etc.

Provides:
- MIN_DELAY_SECONDS / PAGE_BUDGET constants (crawling etiquette from the brief).
- Request log helpers for logs/requests.log (TSV: timestamp, url, status, source, note) and its frozen
  mapping-phase copy docs/history/mapping-requests.log.
- Budget / delay / cache-by-URL helpers.
"""
from __future__ import annotations

import datetime as _dt
import re
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOG_PATH = ROOT / "logs" / "requests.log"
# Frozen copies (in git) of the mapping-phase logs; logs/ and .playwright-mcp/ are not in git (cleanup 2026-10-08).
HISTORY_DIR = ROOT / "docs" / "history"
MAPPING_LOG_PATH = HISTORY_DIR / "mapping-requests.log"      # page loads with source mcp | script | http_test
MAPPING_RUNS_PATH = HISTORY_DIR / "mapping-script-runs.log"  # end-of-run lines up to the last build_docs run
MAPPING_NET_PATH = HISTORY_DIR / "mapping-mcp-network.txt"   # finviz.com GET lines of .playwright-mcp/net_*.txt
FIXTURES_DIR = ROOT / "fixtures" / "finviz"
CATALOG_DIR = ROOT / "catalog"
DOCS_DIR = ROOT / "docs" / "finviz"

MIN_DELAY_SECONDS = 4
PAGE_BUDGET = 400
BASE_URL = "https://finviz.com"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
)
VALID_SOURCES = ("mcp", "script", "http_test")  # mapping sources: they count against PAGE_BUDGET
# The Finviz gateway (src/company/services/finviz) appends its own rows with source "gateway". Owner decision
# 2026-10-07: gateway loads do not count against the 400-load mapping budget; the gateway has its own daily cap.
GATEWAY_SOURCE = "gateway"
LOG_HEADER = "timestamp\turl\tstatus\tsource\tnote"


def _now() -> _dt.datetime:
    return _dt.datetime.now().astimezone()


def read_log() -> list[dict]:
    """All page loads: the frozen mapping log (in git), then the rows of logs/requests.log after its last row.

    logs/ is runtime data and not in git, so logs/requests.log may be missing (fresh clone); the mapping loads are
    still counted from the frozen copy.
    """
    frozen = read_mapping_log()
    cutoff = _dt.datetime.fromisoformat(frozen[-1]["timestamp"]) if frozen else None
    live = _parse_log(LOG_PATH)
    return frozen + [r for r in live if cutoff is None or _dt.datetime.fromisoformat(r["timestamp"]) > cutoff]


def read_mapping_log() -> list[dict]:
    """Mapping-phase page loads only (frozen copy in git); checks and generated docs read this, never logs/."""
    return _parse_log(MAPPING_LOG_PATH)


def _parse_log(path: Path) -> list[dict]:
    """Return the rows of a request log as dicts (header and blank/comment lines skipped)."""
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#") or line == LOG_HEADER:
            continue
        parts = line.split("\t")
        parts += [""] * (5 - len(parts))
        rows.append(
            {"timestamp": parts[0], "url": parts[1], "status": parts[2],
             "source": parts[3], "note": parts[4]}
        )
    return rows


def log_request(url: str, status: int | str, source: str, note: str = "") -> None:
    """Append one page load to logs/requests.log."""
    if source not in VALID_SOURCES:
        raise ValueError(f"source must be one of {VALID_SOURCES}")
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    new = not LOG_PATH.exists()
    with LOG_PATH.open("a", encoding="utf-8") as fh:
        if new:
            fh.write(LOG_HEADER + "\n")
        note = note.replace("\t", " ").replace("\n", " ")
        fh.write(f"{_now().isoformat(timespec='seconds')}\t{url}\t{status}\t{source}\t{note}\n")


def loads_used() -> int:
    """Mapping page loads (gateway rows excluded, owner decision 2026-10-07)."""
    return sum(1 for r in read_log() if r["source"] in VALID_SOURCES)


def loads_remaining() -> int:
    return PAGE_BUDGET - loads_used()


def last_load_time() -> _dt.datetime | None:
    rows = read_log()
    if not rows:
        return None
    return _dt.datetime.fromisoformat(rows[-1]["timestamp"])


def wait_for_delay() -> None:
    """Sleep until at least MIN_DELAY_SECONDS have passed since the last logged load."""
    last = last_load_time()
    if last is None:
        return
    elapsed = (_now() - last).total_seconds()
    if elapsed < MIN_DELAY_SECONDS:
        time.sleep(MIN_DELAY_SECONDS - elapsed)


def was_loaded(url: str, sources: tuple[str, ...] = VALID_SOURCES) -> bool:
    return any(r["url"] == url and r["source"] in sources for r in read_log())


def today() -> str:
    return _now().strftime("%Y-%m-%d")


def fixture_path(section_id: str, name: str, date: str | None = None, ext: str = "html") -> Path:
    return FIXTURES_DIR / section_id / f"{name}__{date or today()}.{ext}"


def existing_fixture(section_id: str, name: str, ext: str = "html") -> Path | None:
    """Return the newest rendered_dom fixture <name>__<YYYY-MM-DD>.<ext> for (section_id, name), if any.

    Only the exact date pattern matches, so raw_http copies (<name>__raw_http__<date>) and longer names
    sharing the prefix are never returned (bug found 2026-10-05: the raw_http copy sorted last)."""
    d = FIXTURES_DIR / section_id
    if not d.exists():
        return None
    pat = re.compile(re.escape(name) + r"__\d{4}-\d{2}-\d{2}\." + re.escape(ext))
    hits = sorted(x for x in d.iterdir() if pat.fullmatch(x.name))
    return hits[-1] if hits else None


RUN_LOG = ROOT / "logs" / "script_runs.log"


def log_run(script: str, ok_count: int, failures: list[str], extra: str = "") -> None:
    """Append an end-of-run summary (and every failed step) to logs/script_runs.log.

    Owner rule 2026-10-05: no error is swallowed silently; failed steps are logged, shown in the
    summary and the script exits non-zero.
    """
    RUN_LOG.parent.mkdir(parents=True, exist_ok=True)
    with RUN_LOG.open("a", encoding="utf-8") as fh:
        fh.write(f"{_now().isoformat(timespec='seconds')}\t{script}\tok={ok_count}\tfailed={len(failures)}"
                 + (f"\t{extra}" if extra else "") + "\n")
        for f in failures:
            fh.write(f"\tFAILED\t{f}\n")
