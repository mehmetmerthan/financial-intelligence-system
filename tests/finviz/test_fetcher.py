"""Fetcher with a fake transport: delay, cross-process lock, parsed-result cache, retry, blocking, daily cap."""
from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
import time

import pytest

from company.services.finviz.errors import BlockedError, CapExceededError, FetchError, ParseError
from company.services.finviz.fetcher import Fetcher, FetcherSettings, SimulatedNetworkError, mock_transport

from .conftest import Clock

START = dt.datetime(2026, 10, 5, 10, 0, tzinfo=dt.timezone(dt.timedelta(hours=-4)))


def settings(tmp_path, **kw) -> FetcherSettings:
    return FetcherSettings(request_log=tmp_path / "requests.log", state_path=tmp_path / "gateway" / "state.json",
                           lock_path=tmp_path / "gateway" / "fetch.lock", cache_dir=tmp_path / "cache", **kw)


class Responder:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls: list[str] = []

    def __call__(self, url):
        self.calls.append(url)
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, Exception):
            raise a
        return a


def parse(text, url, fetched_at):
    return {"body": text, "url": url}


def make(tmp_path, responder, **kw):
    clock = Clock(START)
    f = Fetcher(settings(tmp_path, **kw), transport=mock_transport(responder), clock=clock, sleep=clock.sleep)
    return f, clock


def test_min_delay_between_requests(tmp_path):
    f, clock = make(tmp_path, Responder((200, "ok", None)))
    f.get("/a", parse, "p", ttl=180)
    assert clock.sleeps == []
    clock.t += 1
    f.get("/b", parse, "p", ttl=180)
    assert clock.sleeps == [pytest.approx(3.0)]


def test_delay_respects_other_sources_in_request_log(tmp_path):
    f, clock = make(tmp_path, Responder((200, "ok", None)))
    stamp = dt.datetime.fromtimestamp(clock.t - 1).astimezone().isoformat(timespec="seconds")
    (tmp_path / "requests.log").write_text(f"timestamp\turl\tstatus\tsource\tnote\n{stamp}\thttps://finviz.com/\t200\tscript\t\n",
                                           encoding="utf-8")
    f.get("/a", parse, "p", ttl=180)
    assert clock.sleeps == [pytest.approx(3.0)]


def test_request_log_line(tmp_path):
    f, _ = make(tmp_path, Responder((200, "ok", None)))
    f.get("/screener?v=151&c=1", parse, "p", ttl=180, note="run_screen")
    lines = (tmp_path / "requests.log").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "timestamp\turl\tstatus\tsource\tnote"
    ts, url, status, source, note = lines[1].split("\t")
    assert (url, status, source, note) == ("https://finviz.com/screener?v=151&c=1", "200", "gateway", "run_screen")
    dt.datetime.fromisoformat(ts)


def test_parsed_cache_hit_and_ttl(tmp_path):
    r = Responder((200, "<html>page</html>", None))
    f, clock = make(tmp_path, r)
    a = f.get("/a", parse, "p", ttl=180)
    b = f.get("/a", parse, "p", ttl=180)
    assert (a.from_cache, a.requests_used, b.from_cache, b.requests_used) == (False, 1, True, 0)
    assert b.data == a.data and len(r.calls) == 1
    files = list((tmp_path / "cache").iterdir())
    assert len(files) == 1 and files[0].suffix == ".json"
    assert set(json.loads(files[0].read_text(encoding="utf-8"))) == {"url", "parser", "fetched_at", "fetched_epoch", "data"}
    clock.t += 181
    assert not f.get("/a", parse, "p", ttl=180).from_cache and len(r.calls) == 2


def test_parse_error_is_not_cached(tmp_path):
    r = Responder((200, "x", None))
    f, _ = make(tmp_path, r)

    def bad(text, url, at):
        raise ParseError("broken")
    with pytest.raises(ParseError):
        f.get("/a", bad, "p", ttl=180)
    assert list((tmp_path / "cache").glob("*.json")) == []


def test_retry_on_5xx_and_network_error(tmp_path):
    r = Responder((503, "busy", None), SimulatedNetworkError("reset"), (200, "ok", None))
    f, clock = make(tmp_path, r)
    res = f.get("/a", parse, "p", ttl=180)
    # backoff 2 s, top-up to the 4 s minimum delay (2 s), backoff 6 s (already past the minimum delay)
    assert res.requests_used == 3 and clock.sleeps == [2.0, pytest.approx(2.0), 6.0]
    statuses = [ln.split("\t")[2] for ln in (tmp_path / "requests.log").read_text(encoding="utf-8").splitlines()[1:]]
    assert statuses == ["503", "ERR", "200"]


def test_retries_exhausted(tmp_path):
    f, _ = make(tmp_path, Responder((500, "err", None)))
    with pytest.raises(FetchError, match="after 3 attempts"):
        f.get("/a", parse, "p", ttl=180)


@pytest.mark.parametrize("answer", [(403, "forbidden", None), (429, "slow down", None),
                                    (200, "<title>Just a moment...</title>", None)])
def test_block_opens_circuit_breaker(tmp_path, answer):
    r = Responder(answer)
    f, clock = make(tmp_path, r)
    with pytest.raises(BlockedError):
        f.get("/a", parse, "p", ttl=180)
    assert len(r.calls) == 1  # never retried
    with pytest.raises(BlockedError, match="refuses Finviz requests until"):
        f.get("/b", parse, "p", ttl=180)
    assert len(r.calls) == 1 and f.status()["breaker_open"]
    r.answers = [(200, "ok", None)]
    clock.t += 31 * 60
    assert f.get("/b", parse, "p", ttl=180).requests_used == 1


def test_cache_served_while_breaker_open(tmp_path):
    r = Responder((200, "ok", None), (403, "no", None))
    f, _ = make(tmp_path, r)
    f.get("/a", parse, "p", ttl=180)
    with pytest.raises(BlockedError):
        f.get("/b", parse, "p", ttl=180)
    assert f.get("/a", parse, "p", ttl=180).from_cache


def test_daily_cap(tmp_path):
    f, clock = make(tmp_path, Responder((200, "ok", None)), daily_cap=2)
    f.get("/a", parse, "p", ttl=180)
    f.get("/b", parse, "p", ttl=180)
    with pytest.raises(CapExceededError) as e:
        f.get("/c", parse, "p", ttl=180)
    assert (e.value.limit, e.value.used) == (2, 2)
    clock.t += 86400
    assert f.get("/c", parse, "p", ttl=180).requests_used == 1


def test_redirects(tmp_path):
    r = Responder((302, "", {"location": "/stock?t=MSFT"}), (200, "ok", None))
    f, _ = make(tmp_path, r)
    res = f.get("/quote.ashx?t=MSFT", parse, "p", ttl=180)
    assert res.requests_used == 2 and res.data["url"] == "https://finviz.com/stock?t=MSFT"
    f2, _ = make(tmp_path / "x", Responder((302, "", {"location": "https://elsewhere.example/x"})))
    with pytest.raises(FetchError, match="another host"):
        f2.get("/a", parse, "p", ttl=180)


def test_refuses_non_finviz_urls(tmp_path):
    f, _ = make(tmp_path, Responder((200, "ok", None)))
    with pytest.raises(FetchError, match="non-Finviz"):
        f.get("https://example.com/", parse, "p", ttl=180)


HOLD = """
import sys, time, filelock, pathlib
lock = filelock.FileLock(sys.argv[1])
with lock:
    pathlib.Path(sys.argv[2]).write_text("held")
    time.sleep(float(sys.argv[3]))
"""


def _hold_lock(tmp_path, seconds):
    marker = tmp_path / "held.txt"
    lock = tmp_path / "gateway" / "fetch.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    p = subprocess.Popen([sys.executable, "-c", HOLD, str(lock), str(marker), str(seconds)])
    deadline = time.time() + 20
    while not marker.exists():
        assert time.time() < deadline, "helper process did not take the lock"
        time.sleep(0.05)
    return p


def test_cross_process_lock_waits(tmp_path):
    p = _hold_lock(tmp_path, 1.5)
    f = Fetcher(settings(tmp_path), transport=mock_transport(Responder((200, "ok", None))), sleep=lambda s: None)
    t0 = time.time()
    f.get("/a", parse, "p", ttl=180)
    assert time.time() - t0 >= 1.0
    p.wait(10)


def test_cross_process_lock_timeout(tmp_path):
    p = _hold_lock(tmp_path, 3)
    f = Fetcher(settings(tmp_path, lock_timeout=0.3), transport=mock_transport(Responder((200, "ok", None))),
                sleep=lambda s: None)
    with pytest.raises(FetchError, match="lock"):
        f.get("/a", parse, "p", ttl=180)
    p.wait(10)
