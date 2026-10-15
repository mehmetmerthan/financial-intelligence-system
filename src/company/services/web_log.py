"""The log of every web request that is not a Finviz page load (D45-D47): news pages and robots.txt opened by the
browser, SEC EDGAR and Alpaca. Finviz loads (also Finviz-hosted article pages) stay in logs/requests.log, so the Finviz
gateway's spacing and the mapping budget see only Finviz. Never holds a key or a page body."""
from __future__ import annotations

import datetime as dt
import threading
from pathlib import Path

HEADER = "timestamp\turl\tstatus\tsource\tseconds\tnote"


class WebLog:
    def __init__(self, path: Path | None) -> None:
        self.path = Path(path) if path else None
        self._lock = threading.Lock()

    def write(self, url: str, status: int | str, source: str, seconds: float = 0.0, note: str = "") -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        stamp = dt.datetime.now().astimezone().isoformat(timespec="seconds")
        clean = " ".join(str(note).split())[:300]
        with self._lock:
            new = not self.path.exists()
            with self.path.open("a", encoding="utf-8") as fh:
                if new:
                    fh.write(HEADER + "\n")
                fh.write(f"{stamp}\t{url}\t{status}\t{source}\t{seconds:.2f}\t{clean}\n")
