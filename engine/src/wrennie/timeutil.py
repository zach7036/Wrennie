"""Time handling: UTC milliseconds everywhere, local time only for display and grouping.

Every stored moment is an integer number of milliseconds since the Unix epoch (UTC),
stored beside the UTC offset that applied locally at that moment. That makes the
repeated hour when clocks go back unambiguous, and lets a station move time zones
without rewriting history.
"""

from __future__ import annotations

import datetime as dt
import os
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

UTC = dt.UTC


def birdnet_week(day: dt.date) -> int:
    """Return the week number BirdNET's location model expects (1-48).

    BirdNET divides every month into four "weeks": days 1-7, 8-14, 15-21 and 22 to
    the end of the month. This is *not* the ISO week; passing an ISO week drifts the
    model by up to a month by late autumn and falls off the end in December.
    """
    return (day.month - 1) * 4 + min(3, (day.day - 1) // 7) + 1


@lru_cache(maxsize=64)
def zone(name: str) -> ZoneInfo:
    """Return a cached ZoneInfo for an IANA time zone name such as 'America/Chicago'."""
    return ZoneInfo(name)


def computer_zone(etc: Path = Path("/etc")) -> str | None:
    """This computer's own time zone, as its clock is set: the zone a BirdNET-Pi on it keeps its
    times in. The one ``/etc/localtime`` leads to (which the clock follows), else the one named in
    ``/etc/timezone``. None when neither says (another kind of computer), or not a zone that's known."""
    found = []
    try:
        target = os.path.realpath(etc / "localtime").replace(os.sep, "/")
    except (OSError, ValueError):
        target = ""
    if "/zoneinfo/" in target:
        name = target.split("/zoneinfo/", 1)[1]
        found.append(name.removeprefix("posix/").removeprefix("right/"))
    try:
        found.append((etc / "timezone").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        pass
    for name in filter(None, found):
        try:
            ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError, OSError):
            continue
        return name
    return None


def now_utc_ms() -> int:
    return int(dt.datetime.now(UTC).timestamp() * 1000)


def to_utc_ms(moment: dt.datetime) -> int:
    """Convert an aware datetime to UTC milliseconds."""
    if moment.tzinfo is None:
        raise ValueError("naive datetime; attach a time zone first")
    return round(moment.timestamp() * 1000)


def from_utc_ms(ms: int, tz: ZoneInfo | None = None) -> dt.datetime:
    moment = dt.datetime.fromtimestamp(ms / 1000, UTC)
    return moment.astimezone(tz) if tz is not None else moment


class LocalStamp(NamedTuple):
    local_date: str  # YYYY-MM-DD
    local_hour: int  # 0-23
    offset_min: int  # minutes east of UTC


def local_stamp(ms: int, tz: ZoneInfo) -> LocalStamp:
    local = from_utc_ms(ms, tz)
    offset = local.utcoffset() or dt.timedelta(0)
    return LocalStamp(local.date().isoformat(), local.hour, int(offset.total_seconds() // 60))


def local_to_utc_ms(date_str: str, time_str: str, tz: ZoneInfo, fold: int = 0) -> int:
    """Convert a naive local date and time (as BirdNET-Pi stores them) to UTC milliseconds.

    During the repeated hour in autumn, ``fold=0`` picks the first occurrence. Times that
    do not exist (the skipped hour in spring) are interpreted with the offset in force
    before the change, as PEP 495 specifies, which moves them forward by an hour.
    """
    naive = dt.datetime.fromisoformat(f"{date_str}T{time_str}")
    return to_utc_ms(naive.replace(tzinfo=tz, fold=fold))


def day_bounds_utc_ms(local_date: dt.date, tz: ZoneInfo) -> tuple[int, int]:
    """Return [start, end) of a local calendar day in UTC milliseconds (23 or 25 hours on DST days)."""
    start = dt.datetime.combine(local_date, dt.time(0), tzinfo=tz)
    end = dt.datetime.combine(local_date + dt.timedelta(days=1), dt.time(0), tzinfo=tz)
    return to_utc_ms(start), to_utc_ms(end)


def local_today(tz: ZoneInfo, now_ms: int | None = None) -> dt.date:
    return from_utc_ms(now_ms if now_ms is not None else now_utc_ms(), tz).date()
