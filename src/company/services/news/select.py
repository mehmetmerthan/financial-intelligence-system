"""Which headlines the analyst gets in full (decision D46): code only, no model call.

1. Fresh headlines: dated within `fresh_days` before the run. The catalyst story is the headline behind Finviz's
   why_moving line, matched by word similarity and time; it is read even when older.
2. Events: headlines that report the same event are grouped. Two headlines belong together when the cosine similarity
   of their word vectors reaches `min_similarity` (or `min_similarity_shared_number` when both carry the same figure,
   e.g. "71.9" or "240.9") and they are at most `max_hours_apart` apart; groups are closed transitively. Words are
   weighted by their rarity on the ticker's own page (IDF over its up to 100 headlines), so the company name and
   words like "announces" carry little weight. A scheduling or conference notice ("Schedules Third Quarter 2026
   Earnings Webcast", "to Report ... on November 18", "to Present at the ... Conference") never joins a headline
   with substance ("Announces Preliminary Third Quarter 2026 Results"): rehearsal 20261023-39ab74 grouped ITG's two
   and read only the notice. Headlines of different calendar days (New York) are one event only when their titles are
   near-identical (the same story republished, cosine >= NEAR_IDENTICAL): dry run 20261026-65a080 grouped GPRO's
   22 October filter launch with its 20 October TIME list item (owner 2026-10-26).
3. One headline per event is read: the catalyst story itself when it is in the event, then the company's own press
   release (a press-release wire source), the newest first; other stories by the kind of link (a wire's own page, a
   free copy, a Finviz-hosted copy, other sites), then the newest. Never just the oldest.
4. Events are read in this order: the catalyst story, then press-release events, then other news, newest first.
5. An Associated Press "Earnings Snapshot" (also from "Associated Press Finance") is never opened (owner 2026-10-27):
   a short automated summary that never reached a full text (all six too short in the live test of 27 October, about
   53 of its 167 s). It stays in the analyst's headline list as skipped, in no event.
"""
from __future__ import annotations

import datetime as dt
import math
import re
from dataclasses import dataclass, field
from typing import Callable, Optional
from zoneinfo import ZoneInfo

from .settings import Selection

WORD = re.compile(r"\$?\d+(?:[.,]\d+)*%?|[a-z][a-z0-9'&\-]*")
STOP = frozenset("""
a an the of to for in on at by from with and or as is are be been its it this that these those into over after
before about than new announces announced announce announcing reports reported report says said inc corp corporation
company co ltd plc llc group holdings stock stocks shares share today update million billion thousand mln bln
""".split())
LINK_RANK = {"wire": 0, "free": 1, "finviz": 2, "other": 3, "none": 9}
NY = ZoneInfo("America/New_York")
NEAR_IDENTICAL = 0.8                      # cosine of two titles that tell the same story (republished, retitled slightly)
# a notice of a coming event (a date, a call, a webcast, a conference), not the news itself
NOTICE = re.compile(r"\b(?:schedules?|scheduled|to (?:report|announce|release|host|hold|present|participate|webcast|"
                    r"ring|attend|discuss)|will (?:report|announce|release|host|hold|present|participate)|"
                    r"conference call|earnings (?:call|webcast)|webcast|investor (?:day|conference)|fireside chat|"
                    r"(?:present|participate|presentation) at)\b")
AP_SNAPSHOT = "AP earnings snapshot (short automated summary)"     # the outcome the analyst sees: "skipped: ..."


@dataclass(frozen=True)
class Headline:
    position: int                       # order on the Finviz page (0 = newest)
    when: Optional[dt.datetime]
    title: str
    source: str
    link: str


@dataclass
class Event:
    number: int
    members: list[Headline]             # reading order: the preferred headline first
    role: str                           # catalyst | press_release | other

    @property
    def newest(self) -> Optional[dt.datetime]:
        stamps = [m.when for m in self.members if m.when]
        return max(stamps) if stamps else None


@dataclass
class Plan:
    headlines: list[Headline]
    fresh: list[Headline]
    catalyst: Optional[Headline]
    catalyst_note: str
    events: list[Event] = field(default_factory=list)      # in reading order
    skipped: list[Headline] = field(default_factory=list)  # fresh (or catalyst) AP earnings snapshots, never opened


def tokens(text: str) -> list[str]:
    out = []
    for m in WORD.finditer(text.lower().replace("’", "'")):
        t = m.group(0).lstrip("$").rstrip("%").replace(",", "").strip("'-")
        if t.endswith("'s"):
            t = t[:-2]
        if not t or t in STOP or (len(t) < 2 and not t.isdigit()):
            continue
        out.append(t)
    return out


def is_number(t: str) -> bool:
    return bool(re.fullmatch(r"\d+(?:\.\d+)?", t))


class Vectors:
    """TF-IDF word vectors over one ticker's headline page (numbers count double)."""

    def __init__(self, corpus: list[str]) -> None:
        self.n = max(1, len(corpus))
        self.df: dict[str, int] = {}
        for text in corpus:
            for t in set(tokens(text)):
                self.df[t] = self.df.get(t, 0) + 1

    def vector(self, text: str) -> dict[str, float]:
        out = {}
        for t in set(tokens(text)):
            idf = math.log((self.n + 1) / (self.df.get(t, 0) + 1)) + 1
            out[t] = idf * (2.0 if is_number(t) else 1.0)
        return out

    @staticmethod
    def cosine(a: dict[str, float], b: dict[str, float]) -> float:
        dot = sum(w * b[t] for t, w in a.items() if t in b)
        na, nb = math.sqrt(sum(w * w for w in a.values())), math.sqrt(sum(w * w for w in b.values()))
        return dot / (na * nb) if na and nb else 0.0


def is_notice(title: str) -> bool:
    return bool(NOTICE.search(title.lower()))


def is_ap_snapshot(h: Headline) -> bool:
    return h.source.casefold().startswith("associated press") and "earnings snapshot" in h.title.casefold()


def is_press_release(h: Headline, sources: list[str]) -> bool:
    names = {s.casefold() for s in sources}
    return h.source.casefold() in names


def match_why_moving(headlines: list[Headline], why_text: str, why_at: Optional[dt.datetime], vec: Vectors,
                     cfg: Selection) -> tuple[Optional[Headline], str]:
    """The headline behind the why_moving line: the most similar one within the time window."""
    if not why_text:
        return None, "no why_moving line"
    w = vec.vector(why_text)
    m = cfg.why_moving_match
    best, score = None, 0.0
    for h in headlines:
        if why_at is not None and h.when is not None:
            if not (why_at - dt.timedelta(hours=m.hours_before) <= h.when <= why_at + dt.timedelta(hours=m.hours_after)):
                continue
        sim = vec.cosine(w, vec.vector(h.title))
        if sim > score or (sim == score and best is not None and is_press_release(h, cfg.press_release_sources)
                           and not is_press_release(best, cfg.press_release_sources)):
            best, score = h, sim
    if best is None or score < m.min_similarity:
        return None, f"why_moving line matched no headline (best similarity {score:.2f} < {m.min_similarity})"
    return best, f"why_moving line matched headline {best.position} (similarity {score:.2f})"


def group(headlines: list[Headline], vec: Vectors, cfg: Selection) -> list[list[Headline]]:
    """Union of pairs that report the same event (see the module docstring)."""
    g = cfg.grouping
    parent = list(range(len(headlines)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    vecs = [vec.vector(h.title) for h in headlines]
    nums = [{t for t in v if is_number(t)} for v in vecs]
    notices = [is_notice(h.title) for h in headlines]
    for i in range(len(headlines)):
        for j in range(i + 1, len(headlines)):
            a, b = headlines[i], headlines[j]
            if a.when and b.when and abs((a.when - b.when).total_seconds()) > g.max_hours_apart * 3600:
                continue
            if notices[i] != notices[j]:                        # a notice is never the news it announces
                continue
            sim = vec.cosine(vecs[i], vecs[j])
            if a.when and b.when and a.when.astimezone(NY).date() != b.when.astimezone(NY).date() \
                    and sim < NEAR_IDENTICAL:                  # other days: only the same story republished
                continue
            bar = g.min_similarity_shared_number if nums[i] & nums[j] else g.min_similarity
            if sim >= bar:
                parent[root(i)] = root(j)
    groups: dict[int, list[Headline]] = {}
    for i, h in enumerate(headlines):
        groups.setdefault(root(i), []).append(h)
    return sorted(groups.values(), key=lambda m: min(x.position for x in m))


def plan_reading(headlines: list[Headline], why_text: str, why_at: Optional[dt.datetime], now: dt.datetime,
                 cfg: Selection, link_kind: Callable[[str], str]) -> Plan:
    vec = Vectors([h.title for h in headlines] + ([why_text] if why_text else []))
    since = now - dt.timedelta(days=cfg.fresh_days)
    fresh = [h for h in headlines if h.when is not None and since <= h.when <= now]
    catalyst, note = match_why_moving(headlines, why_text, why_at, vec, cfg)
    pool = list(fresh)
    if catalyst is not None and catalyst not in pool:
        pool.append(catalyst)
    skipped = sorted((h for h in pool if is_ap_snapshot(h)), key=lambda h: h.position)
    pool = sorted((h for h in pool if h not in skipped), key=lambda h: h.position)
    plan = Plan(headlines=headlines, fresh=fresh, catalyst=catalyst, catalyst_note=note, skipped=skipped)

    def member_key(h: Headline) -> tuple:
        newest = -h.when.timestamp() if h.when else float("inf")
        rank = LINK_RANK.get(link_kind(h.link), 9)
        release = is_press_release(h, cfg.press_release_sources)
        return (0 if h == catalyst else 1, 0 if release else 1, newest if release else rank,
                rank if release else newest, h.position)

    events = []
    for members in group(pool, vec, cfg):
        members = sorted(members, key=member_key)
        role = ("catalyst" if catalyst is not None and catalyst in members
                else "press_release" if any(is_press_release(m, cfg.press_release_sources) for m in members)
                else "other")
        events.append(Event(number=0, members=members, role=role))
    order = {"catalyst": 0, "press_release": 1, "other": 2}
    events.sort(key=lambda e: (order[e.role], -(e.newest.timestamp() if e.newest else 0.0), e.members[0].position))
    for n, e in enumerate(events, 1):
        e.number = n
    plan.events = events
    return plan
