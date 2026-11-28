"""Timestamp parsing and relative date phrase resolution (stdlib only)."""
import re
from datetime import datetime, timedelta

_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_WD = "|".join(_DAYS)


class TimeParseError(ValueError):
    pass


def parse_ts(s: str) -> datetime:
    if not isinstance(s, str):
        raise TimeParseError(f"not a string: {s!r}")
    raw = s.strip()
    if raw.endswith(("Z", "z")):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError as e:
        raise TimeParseError(f"bad timestamp: {s!r}") from e
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise TimeParseError(f"timestamp has no offset: {s!r}")
    return dt


def offset_min(dt: datetime) -> int:
    return int(dt.utcoffset().total_seconds() // 60)


def to_iso(dt: datetime) -> str:
    return dt.isoformat()


def _midnight(dt: datetime, days: int = 0) -> datetime:
    base = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    return base + timedelta(days=days)


def _this_weekday(m, a):
    wd = _DAYS.index(m.group(1).lower())
    delta = (wd - a.weekday()) % 7
    if delta == 0 and a.hour >= 12:
        delta = 7
    return _midnight(a, delta)


def _next_weekday(m, a):
    wd = _DAYS.index(m.group(1).lower())
    return _midnight(a, 7 - a.weekday() + wd)


def _nth(m, a):
    n = int(m.group(1))
    if not 1 <= n <= 31:
        return None
    y, mo = a.year, a.month
    for _ in range(24):
        try:
            cand = a.replace(year=y, month=mo, day=n, hour=0, minute=0, second=0, microsecond=0)
        except ValueError:
            cand = None
        if cand is not None and cand.date() >= a.date():
            return cand
        mo += 1
        if mo > 12:
            mo, y = 1, y + 1
    return None


_PHRASES = [
    (re.compile(r"(?:today|tonight)"), lambda m, a: _midnight(a)),
    (re.compile(r"tomorrow"), lambda m, a: _midnight(a, 1)),
    (re.compile(rf"this ({_WD})"), _this_weekday),
    (re.compile(rf"next ({_WD})"), _next_weekday),
    (re.compile(r"(?:from )?next week"), lambda m, a: _midnight(a, 7 - a.weekday())),
    (re.compile(r"(?:the )?(\d{1,2})(?:st|nd|rd|th)"), _nth),
]


def resolve_phrase(phrase: str, anchor: datetime):
    p = " ".join(phrase.strip().lower().split())
    for rx, fn in _PHRASES:
        m = rx.fullmatch(p)
        if m:
            return fn(m, anchor)
    return None


def day_table(now: datetime, days: int = 14) -> str:
    return "\n".join(
        (now + timedelta(days=i)).strftime("%Y-%m-%d %a") for i in range(days)
    )


def next_local(now: datetime, hh: int, mm: int) -> datetime:
    cand = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if cand <= now:
        cand += timedelta(days=1)
    return cand
