"""Value conversion per catalog value_type, plus the two-value cell splits declared as `computed` outputs.

Input: raw display strings exactly as the free UI prints them (parsers). Output: Python values
(float, int, bool, str, list[str], date, timezone-aware datetime in America/New_York).
Conventions (documented for agents in docs/gateway/README.md):
  - percent values are numbers in percent points ("0.92%" -> 0.92);
  - K/M/B/T suffixes and "$" are expanded to absolute numbers ("3842.94B" -> 3842940000000.0);
  - null tokens ("-", "—", "- -", empty) become None;
  - dates without a year get the year that puts them nearest to (earnings) or at/before (prices, news) today.
Any value that does not match its catalog type raises ParseError (never a silent partial value).
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Callable, Any
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import yaml

from .errors import ParseError

NULL_TOKENS = {"", "-", "—", "- -", "— —"}
SUFFIX = {"K": Decimal(10) ** 3, "M": Decimal(10) ** 6, "B": Decimal(10) ** 9, "T": Decimal(10) ** 12}
NUMBER_RE = re.compile(r"^([-+])?\$?([\d,]*\.?\d+)([KMBT])?(%)?$")
MONTHS = {m: i for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}
DATE_FORMATS = ("%b %d, %Y", "%m/%d/%Y", "%b-%d-%y", "%b %d '%y", "%Y-%m-%d")
TIMING = {"AMC": "after_close", "BMO": "before_open", "a": "after_close", "b": "before_open"}

# Two-value cells (catalog notes) -> how the display string splits into its parts (owner decision 2026-10-07).
SPLIT_FORMATS = {
    "dividend_est": "paren", "dividend_ttm": "paren",                       # "3.90 (0.75%)"
    "dividend_growth_3y_5y": "pair", "eps_growth_past_3y_5y": "pair",       # "10.20% 10.20%"
    "sales_growth_past_3y_5y": "pair", "eps_sales_surprise": "pair",
    "volatility_week_month": "pair", "high_52w": "pair", "low_52w": "pair",  # "553.72 -6.54%"
    "option_short": "slash",                                                # "Yes / Yes"
    "earnings_date": "earnings",                                            # "Jul 29 AMC" | "Jul 29/a"
    "range_52w": "dash",                                                    # "349.20 - 553.72"
    "rating_change": "arrow", "rating_price_target_change": "arrow",        # "Hold → Buy", "$550 → $610", "$575"
}
PART_INDEX = {"first": 0, "amount": 0, "date": 0, "second": 1, "yield": 1, "timing": 1}


@dataclass(frozen=True)
class Context:
    """What a conversion needs besides the raw string: when the page was fetched, today, the site base URL."""
    fetched_at: dt.datetime   # aware, in `tz`
    today: dt.date            # in `tz`
    base_url: str
    tz: ZoneInfo


def is_null(raw: Any) -> bool:
    return raw is None or (isinstance(raw, str) and raw.strip() in NULL_TOKENS)


def _bad(key: str, raw: Any, expected: str) -> ParseError:
    return ParseError(f"{key}: {raw!r} is not a valid {expected}")


def number(raw: str, key: str = "value") -> float:
    m = NUMBER_RE.match(raw.strip())
    if not m:
        raise _bad(key, raw, "number")
    try:
        v = Decimal(m[2].replace(",", ""))
    except InvalidOperation:
        raise _bad(key, raw, "number") from None
    if m[3]:
        v *= SUFFIX[m[3]]
    return float(-v if m[1] == "-" else v)


def parse_date(raw: str, key: str, ctx: Context) -> dt.date:
    s = raw.strip()
    if s == "Today":  # analyst ratings print "Today" for today's rows (America/New_York date of the fetch)
        return ctx.fetched_at.date()
    for fmt in DATE_FORMATS:
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    m = re.match(r"^([A-Z][a-z]{2}) (\d{1,2})$", s)
    if m and m[1] in MONTHS:
        return nearest_year(MONTHS[m[1]], int(m[2]), ctx.today)
    raise _bad(key, raw, "date")


def _candidates(month: int, day: int, years) -> list[dt.date]:
    out = []
    for y in years:
        try:
            out.append(dt.date(y, month, day))
        except ValueError:  # Feb 29 in a non-leap year
            continue
    return out


def nearest_year(month: int, day: int, ref: dt.date) -> dt.date:
    """Date without a year -> the year that puts it nearest to `ref` (earnings: last or next report)."""
    return min(_candidates(month, day, (ref.year - 1, ref.year, ref.year + 1)), key=lambda d: abs((d - ref).days))


def latest_year(month: int, day: int, ref: dt.date) -> dt.date:
    """Date without a year that cannot be in the future (prices, news) -> the latest such date <= ref (+1 day)."""
    return max(d for d in _candidates(month, day, (ref.year - 1, ref.year, ref.year + 1)) if d <= ref + dt.timedelta(days=1))


def _clock(hour: str, minute: str, ampm: str, key: str, raw: str) -> dt.time:
    h, mi = int(hour), int(minute)
    if not (1 <= h <= 12 and 0 <= mi <= 59):
        raise _bad(key, raw, "time")
    return dt.time((h % 12) + (12 if ampm.upper() == "PM" else 0), mi)


def price_datetime(raw: str, ctx: Context, key: str = "price_datetime") -> dt.datetime:
    """'Oct 02 • 3:59 PM ET' -> aware datetime (year: latest date not after the fetch date)."""
    m = re.match(r"^([A-Z][a-z]{2}) (\d{1,2}) • (\d{1,2}):(\d{2}) ([AP]M) ET$", raw.strip())
    if not m or m[1] not in MONTHS:
        raise _bad(key, raw, "date/time ('Oct 02 • 3:59 PM ET')")
    d = latest_year(MONTHS[m[1]], int(m[2]), ctx.fetched_at.date())
    return dt.datetime.combine(d, _clock(m[3], m[4], m[5], key, raw), ctx.tz)


def ext_price_datetime(raw: str, ctx: Context, main: dt.datetime | None) -> dt.datetime:
    """'Aftermarket • 7:59 PM ET' -> the main quote's date (after-hours follow that close);
    'Premarket • 8:30 AM ET' -> the fetch date (pre-market runs before today's open). A dated form is read as is."""
    s = raw.strip()
    if re.match(r"^[A-Z][a-z]{2} \d{1,2} •", s):
        return price_datetime(s, ctx, "ext_price_datetime")
    m = re.match(r"^(Aftermarket|After Hours|Premarket|Pre-market) • (\d{1,2}):(\d{2}) ([AP]M) ET$", s)
    if not m:
        raise _bad("ext_price_datetime", raw, "extended-hours time ('Aftermarket • 7:59 PM ET')")
    if m[1] in ("Aftermarket", "After Hours"):
        if main is None:
            raise _bad("ext_price_datetime", raw, "after-hours time (no main quote date to anchor it)")
        day = main.date()
    else:
        day = ctx.fetched_at.date()
    return dt.datetime.combine(day, _clock(m[2], m[3], m[4], "ext_price_datetime", raw), ctx.tz)


def why_moving_datetime(raw: str, ctx: Context) -> dt.datetime:
    """'Oct 02, 1:30 PM' -> aware datetime (minute precision, as displayed)."""
    m = re.match(r"^([A-Z][a-z]{2}) (\d{1,2}), (\d{1,2}):(\d{2}) ([AP]M)$", raw.strip())
    if not m or m[1] not in MONTHS:
        raise _bad("why_moving_datetime", raw, "date/time ('Oct 02, 1:30 PM')")
    d = latest_year(MONTHS[m[1]], int(m[2]), ctx.fetched_at.date())
    return dt.datetime.combine(d, _clock(m[3], m[4], m[5], "why_moving_datetime", raw), ctx.tz)


def sec_form4_datetime(raw: str, ctx: Context) -> dt.datetime:
    """Insider table 'Sep 15 06:04 PM' (SEC Form 4 filing) -> aware datetime (year: latest date not after the fetch)."""
    m = re.match(r"^([A-Z][a-z]{2}) (\d{1,2}) (\d{1,2}):(\d{2}) ([AP]M)$", raw.strip())
    if not m or m[1] not in MONTHS:
        raise _bad("insider_sec_form4", raw, "date/time ('Sep 15 06:04 PM')")
    d = latest_year(MONTHS[m[1]], int(m[2]), ctx.fetched_at.date())
    return dt.datetime.combine(d, _clock(m[3], m[4], m[5], "insider_sec_form4", raw), ctx.tz)


def news_datetimes(raws: list[str], ctx: Context) -> list[dt.datetime]:
    """News table: the date is printed only on the first headline of each day; 'Today' = fetch date (ET)."""
    out, day = [], None
    for raw in raws:
        s = (raw or "").strip()
        m = re.match(r"^(?:(Today)|([A-Z][a-z]{2})-(\d{2})-(\d{2}))? ?(\d{1,2}):(\d{2})([AP]M)$", s)
        if not m or (m[2] and m[2] not in MONTHS):
            raise _bad("news_datetime", raw, "news date/time ('Sep-29-26 06:00AM', 'Today 07:30AM', '07:30AM')")
        if m[1]:
            day = ctx.fetched_at.date()
        elif m[2]:
            day = dt.date(2000 + int(m[4]), MONTHS[m[2]], int(m[3]))
        elif day is None:
            raise _bad("news_datetime", raw, "first news row with a date (time-only row has no day)")
        out.append(dt.datetime.combine(day, _clock(m[5], m[6], m[7], "news_datetime", raw), ctx.tz))
    return out


def convert(value_type: str, raw: Any, key: str, ctx: Context) -> Any:
    """Raw display string -> value of the catalog value_type (None for null tokens)."""
    if is_null(raw):
        return None
    s = str(raw).strip()
    if value_type in ("decimal", "currency", "number_with_suffix"):
        return number(s, key)
    if value_type == "percent":
        if not (s.endswith("%") or NUMBER_RE.match(s)):
            raise _bad(key, raw, "percent")
        return number(s, key)
    if value_type == "integer":
        return int(round(number(s, key)))
    if value_type == "boolean":
        if s not in ("Yes", "No"):
            raise _bad(key, raw, "Yes/No value")
        return s == "Yes"
    if value_type == "date":
        return parse_date(s, key, ctx)
    if value_type == "text_list":
        return [x.strip() for x in s.split(",") if x.strip()]
    if value_type == "url":
        return urljoin(ctx.base_url.rstrip("/") + "/", s)
    if value_type == "time":
        m = re.match(r"^(\d{1,2}):(\d{2}) ?([AP]M)$", s)
        if not m:
            raise _bad(key, raw, "time")
        return _clock(m[1], m[2], m[3], key, raw).strftime("%H:%M")
    if value_type in ("text", "enum", "ticker", "range", "change_arrow"):
        return s
    if value_type == "datetime":
        raise ParseError(f"{key}: datetime fields need a key-specific reader")
    raise ParseError(f"{key}: unknown value_type {value_type!r} in the catalog")


# ----------------------------------------------------------------------------- two-value cells
def split_cell(source_key: str, raw: Any) -> list[str | None]:
    """Display string of a two-value cell -> [first, second] (None for null parts)."""
    fmt = SPLIT_FORMATS.get(source_key)
    if fmt is None:
        raise ParseError(f"{source_key}: no split format for this two-value cell")
    if is_null(raw):
        return [None, None]
    s = str(raw).strip()
    if fmt == "paren":                     # "3.90 (0.75%)"; also "0.81 ( 27.98% )" (seen live 2026-10-09, ABR)
        m = re.match(r"^(\S+) \(\s*(\S+?)\s*\)$", s)
        parts = [m[1], m[2]] if m else None
    elif fmt == "pair":
        parts = s.split()
        parts = parts if len(parts) == 2 else None
    elif fmt == "slash":
        parts = [p.strip() for p in s.split("/")]
        parts = parts if len(parts) == 2 else None
    elif fmt == "dash":
        m = re.match(r"^(\S+) - (\S+)$", s)
        parts = [m[1], m[2]] if m else None
    elif fmt == "arrow":  # "Hold → Buy" -> [Hold, Buy]; a single value is the new/current one -> [None, value]
        bits = [p.strip() for p in s.split("\u2192")]
        parts = bits if len(bits) == 2 and all(bits) else ([None, bits[0]] if len(bits) == 1 else None)
    else:  # earnings: "Jul 29 AMC", "Jul 29", screener "Jul 29/a"
        m = re.match(r"^([A-Z][a-z]{2} \d{1,2})(?:(?: |/)(AMC|BMO|a|b))?$", s)
        parts = [m[1], m[2]] if m else None
    if parts is None:
        raise _bad(source_key, raw, f"two-value cell ({fmt})")
    return [None if is_null(p) else p for p in parts]


def convert_part(name: str, definition: dict, parts: list[str | None], ctx: Context) -> Any:
    part = definition.get("part")
    if part == "derived":
        if name == "earnings_is_upcoming":
            return None if parts[0] is None else parse_date(parts[0], name, ctx) >= ctx.today
        raise ParseError(f"{name}: no rule for the derived value")
    if part == "timing":
        if parts[1] is None:
            return None
        if parts[1] not in TIMING:
            raise _bad(name, parts[1], "earnings session (AMC/BMO)")
        return TIMING[parts[1]]
    if part not in PART_INDEX:
        raise ParseError(f"{name}: unknown part {part!r} in the capability catalog")
    return convert(definition["value_type"], parts[PART_INDEX[part]], name, ctx)


def expand_cell(key: str, value: Any, entries: list[tuple[str, dict]], own, ctx: Context) -> list[tuple[str, Any]]:
    """One displayed cell -> [(key, value)]: a two-value cell becomes its computed parts, otherwise own() converts it."""
    if not entries:
        return [(key, own())]
    pieces = split_cell(key, value)
    return [(n, convert_part(n, d, pieces, ctx)) for n, d in entries]


def normalize_record(raw: dict[str, Any], section_id: str, value_types: dict[str, str],
                     splits: dict[str, list[tuple[str, dict]]], ctx: Context,
                     lenient: Callable[[str], bool] | None = None,
                     warnings: list[dict[str, str]] | None = None) -> dict[str, Any]:
    """Convert one record of raw strings; two-value cells are replaced by their computed single-value keys.

    `lenient(key)` marks cells that only go to an LLM as input (owner decision 2026-10-09): an unrecognised format
    sets that cell's keys to None and appends {field, raw, problem} to `warnings` (the raw text a free user sees)
    instead of failing the page. Every other cell stays strict and raises ParseError."""
    out: dict[str, Any] = {}

    def own(key: str, value: Any) -> Any:
        if key == "price_datetime":
            return None if is_null(value) else price_datetime(value, ctx)
        if key == "ext_price_datetime":
            return None if is_null(value) else ext_price_datetime(value, ctx, out.get("price_datetime"))
        if key == "why_moving_datetime":
            return None if is_null(value) else why_moving_datetime(value, ctx)
        if key == "insider_sec_form4":
            return None if is_null(value) else sec_form4_datetime(value, ctx)
        return convert(value_types[key], value, key, ctx)

    for key, value in raw.items():
        entries = splits.get(f"{section_id}:{key}", [])
        try:
            pairs = expand_cell(key, value, entries, lambda: own(key, value), ctx)
        except ParseError as e:
            if lenient is None or warnings is None or not lenient(key):
                raise
            warnings.append({"field": key, "raw": str(value), "problem": e.problem})
            pairs = [(n, None) for n, _d in entries] or [(key, None)]
        for name, v in pairs:
            if name in out:
                raise ParseError(f"{section_id}: key {name} appears twice")
            out[name] = v
    return out


# ----------------------------------------------------------------------------- market session (price_session)
@dataclass(frozen=True)
class MarketCalendar:
    """US equity market calendar (config/finviz_market_calendar.yaml): regular hours, holidays, early closes."""
    tz: ZoneInfo
    open: dt.time
    close: dt.time
    early_close: dt.time
    holidays: frozenset
    early_closes: frozenset
    years: frozenset

    @classmethod
    def load(cls, path: Path) -> "MarketCalendar":
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        hol, early = set(), set()
        for year, d in (raw.get("years") or {}).items():
            for day in (d.get("holidays") or []) + (d.get("early_closes") or []):
                if not isinstance(day, dt.date) or day.year != int(year) or day.weekday() >= 5:
                    raise ValueError(f"{path}: {day!r} under {year} is not a weekday date of that year")
            hol |= set(d.get("holidays") or [])
            early |= set(d.get("early_closes") or [])
        if hol & early:
            raise ValueError(f"{path}: dates both holiday and early close: {sorted(hol & early)}")
        t = lambda s: dt.time.fromisoformat(str(s))  # noqa: E731
        return cls(ZoneInfo(raw["timezone"]), t(raw["regular_open"]), t(raw["regular_close"]), t(raw["early_close"]),
                   frozenset(hol), frozenset(early), frozenset(int(y) for y in raw.get("years") or {}))

    def session(self, at: dt.datetime) -> tuple[str, str | None]:
        """-> (premarket | intraday | after_close | closed, note when the year has no holiday list)."""
        t = at.astimezone(self.tz)
        d = t.date()
        note = None if d.year in self.years else (
            f"price_session: the market calendar has no holiday list for {d.year} (weekends only); "
            "update config/finviz_market_calendar.yaml")
        if d.weekday() >= 5 or d in self.holidays:
            return "closed", note
        close = self.early_close if d in self.early_closes else self.close
        if t.time() < self.open:
            return "premarket", note
        return ("intraday" if t.time() < close else "after_close"), note

    # ------------------------------------------------------------------ session arithmetic (v0 runtime and audit)
    # Unlike session(), these never fall back to weekends only: a year without a holiday list raises.
    def _require_year(self, d: dt.date) -> None:
        if d.year not in self.years:
            raise ValueError(f"market calendar has no holiday list for {d.year}; "
                             "update config/finviz_market_calendar.yaml")

    def is_trading_day(self, d: dt.date) -> bool:
        self._require_year(d)
        return d.weekday() < 5 and d not in self.holidays

    def session_open(self, d: dt.date) -> dt.datetime:
        """Regular-session open of trading day `d` (aware, exchange time zone)."""
        if not self.is_trading_day(d):
            raise ValueError(f"{d} is not a trading day")
        return dt.datetime.combine(d, self.open, self.tz)

    def session_close(self, d: dt.date) -> dt.datetime:
        """Regular-session close of trading day `d` (early close included)."""
        if not self.is_trading_day(d):
            raise ValueError(f"{d} is not a trading day")
        return dt.datetime.combine(d, self.early_close if d in self.early_closes else self.close, self.tz)

    def next_trading_day(self, d: dt.date) -> dt.date:
        """First trading day strictly after `d`."""
        d += dt.timedelta(days=1)
        while not self.is_trading_day(d):
            d += dt.timedelta(days=1)
        return d

    def previous_trading_day(self, d: dt.date) -> dt.date:
        """Last trading day strictly before `d`."""
        d -= dt.timedelta(days=1)
        while not self.is_trading_day(d):
            d -= dt.timedelta(days=1)
        return d

    def first_open_after(self, ts: dt.datetime) -> dt.date:
        """Trading day of the first regular-session open strictly after `ts` (the v0 entry session)."""
        if ts.tzinfo is None:
            raise ValueError("first_open_after needs an aware datetime")
        d = ts.astimezone(self.tz).date()
        if self.is_trading_day(d) and self.session_open(d) > ts:
            return d
        return self.next_trading_day(d)

    def nth_session(self, first: dt.date, n: int) -> dt.date:
        """Session number `n` counting `first` (a trading day) as session 1."""
        if n < 1:
            raise ValueError("n must be >= 1")
        if not self.is_trading_day(first):
            raise ValueError(f"{first} is not a trading day")
        d = first
        for _ in range(n - 1):
            d = self.next_trading_day(d)
        return d

    def last_completed_session(self, ts: dt.datetime) -> dt.date:
        """Latest trading day whose regular close is at or before `ts` (Monday pre-market -> Friday)."""
        if ts.tzinfo is None:
            raise ValueError("last_completed_session needs an aware datetime")
        d = ts.astimezone(self.tz).date()
        if self.is_trading_day(d) and self.session_close(d) <= ts:
            return d
        return self.previous_trading_day(d)
