"""What every insight needs: the station's clock, how long it listened, sunrise, and who was heard when.

Listening time comes from ``listening_hourly``, which the engine writes as it analyses audio.
Imported history has no such record, so a day with any detection counts as a full day of
listening there ("estimated"), and a day without detections as a day the station was off.
"""

from __future__ import annotations

import datetime as dt
import sqlite3
from dataclasses import dataclass, field
from functools import cached_property
from zoneinfo import ZoneInfo

from .. import fmt
from ..settings import Counting
from ..store.queries import Evidence, hardly_named, moved_on
from ..sun import SunTimes, sun_times
from ..timeutil import from_utc_ms

COUNTED = "('confirmed', 'verified')"
NIGHT_HOURS = (21, 22, 23, 0, 1, 2, 3, 4)
LISTENING_DAY_HOURS = 12.0  # a day counts as a listening day after this many hours of audio


def iso(day: dt.date) -> str:
    return day.isoformat()


def parse(day: str) -> dt.date:
    return dt.date.fromisoformat(day)


def year_before(day: dt.date) -> dt.date:
    try:
        return day.replace(year=day.year - 1)
    except ValueError:  # February 29
        return day.replace(year=day.year - 1, day=28)


def year_after(day: dt.date) -> dt.date:
    try:
        return day.replace(year=day.year + 1)
    except ValueError:
        return day.replace(year=day.year + 1, day=28)


class Effort:
    """Seconds of audio analysed per local (date, hour), measured or estimated."""

    def __init__(
        self, by_hour: dict[tuple[str, int], float], estimated: set[str], today: str, elapsed_hours: float
    ):
        self.by_hour = by_hour
        self.estimated = estimated
        self.today = today
        self.elapsed_hours = elapsed_hours
        self._days: dict[str, float] = {}
        for (day, _hour), seconds in by_hour.items():
            self._days[day] = self._days.get(day, 0.0) + seconds / 3600

    def hours(self, day: str) -> float:
        return self._days.get(day, 0.0)

    def seconds(self, day: str, hour: int) -> float:
        return self.by_hour.get((day, hour), 0.0)

    def is_listening_day(self, day: str) -> bool:
        need = (
            LISTENING_DAY_HOURS if day != self.today else min(LISTENING_DAY_HOURS, self.elapsed_hours * 0.5)
        )
        return self._days.get(day, 0.0) >= max(need, 0.25)

    @property
    def days(self) -> dict[str, float]:
        return self._days


@dataclass
class Ctx:
    con: sqlite3.Connection
    tz: ZoneInfo
    now_ms: int
    latitude: float | None = None
    longitude: float | None = None
    # What the station means by a visit, a return and a rarity (Settings, Detection).
    counting: Counting = field(default_factory=Counting)
    # What it calls a detection clear by itself.
    evidence: Evidence = field(default_factory=Evidence)
    _sun: dict[dt.date, SunTimes | None] = field(default_factory=dict, repr=False)

    # -- the calendar ---------------------------------------------------------------

    @cached_property
    def now(self) -> dt.datetime:
        return from_utc_ms(self.now_ms, self.tz)

    @cached_property
    def today(self) -> dt.date:
        return self.now.date()

    @cached_property
    def first_date(self) -> dt.date | None:
        """The first day the station heard or recorded listening."""
        row = self.con.execute(
            "SELECT min(d) FROM (SELECT min(local_date) AS d FROM daily_species "
            "UNION ALL SELECT min(local_date) FROM listening_hourly)"
        ).fetchone()
        return parse(row[0]) if row and row[0] else None

    @cached_property
    def dates(self) -> list[str]:
        """Every date from the first listening day to today."""
        if self.first_date is None:
            return []
        span = (self.today - self.first_date).days
        return [iso(self.first_date + dt.timedelta(days=i)) for i in range(span + 1)]

    @cached_property
    def index(self) -> dict[str, int]:
        return {d: i for i, d in enumerate(self.dates)}

    # -- listening time ---------------------------------------------------------------

    @cached_property
    def effort(self) -> Effort:
        today = iso(self.today)
        elapsed = (
            self.now - self.now.replace(hour=0, minute=0, second=0, microsecond=0)
        ).total_seconds() / 3600
        if self.first_date is None:
            return Effort({}, set(), today, elapsed)
        first = iso(self.first_date)
        by_hour: dict[tuple[str, int], float] = {}
        for day, hour, seconds in self.con.execute(
            "SELECT local_date, local_hour, max(seconds) FROM listening_hourly WHERE local_date >= ? "
            "GROUP BY local_date, local_hour",
            (first,),
        ):
            by_hour[(day, hour)] = float(seconds)
        measured = {day for day, _ in by_hour}
        heard = {
            r[0]
            for r in self.con.execute(
                "SELECT DISTINCT local_date FROM daily_species WHERE local_date >= ?", (first,)
            )
        }
        estimated = heard - measured
        for day in estimated:
            hours = 24 if day != today else int(elapsed)
            for hour in range(hours):
                by_hour[(day, hour)] = 3600.0
            if day == today and elapsed % 1:
                by_hour[(day, int(elapsed))] = 3600.0 * (elapsed % 1)
        return Effort(by_hour, estimated, today, elapsed)

    @cached_property
    def listening_days(self) -> list[str]:
        return [d for d in self.dates if self.effort.is_listening_day(d)]

    @cached_property
    def listening_cumulative(self) -> list[int]:
        """cum[i] = listening days among dates[0..i]."""
        out, total = [], 0
        for d in self.dates:
            total += self.effort.is_listening_day(d)
            out.append(total)
        return out

    def listening_between(self, a: str, b: str) -> int:
        """Listening days strictly between dates a and b (a < b)."""
        i, j = self.index.get(a), self.index.get(b)
        if i is None or j is None or j - i < 2:
            return 0
        return self.listening_cumulative[j - 1] - self.listening_cumulative[i]

    def listening_share(self, first: dt.date, last: dt.date) -> tuple[int, int]:
        """(listening days, calendar days) in [first, last]."""
        days = [iso(first + dt.timedelta(days=i)) for i in range((last - first).days + 1)]
        return sum(self.effort.is_listening_day(d) for d in days), len(days)

    # -- birds ---------------------------------------------------------------------------

    @cached_property
    def species(self) -> dict[int, dict]:
        return {
            r["id"]: {"species_id": r["id"], "sci_name": r["sci_name"], "common_name": r["common_name"]}
            for r in self.con.execute("SELECT id, sci_name, common_name FROM species WHERE kind = 'bird'")
        }

    @cached_property
    def presence(self) -> dict[int, list[str]]:
        """Sorted dates each bird was heard (confirmed or verified detections)."""
        out: dict[int, list[str]] = {}
        for sid, day in self.con.execute(
            "SELECT species_id, local_date FROM daily_species ORDER BY species_id, local_date"
        ):
            if sid in self.species:
                out.setdefault(sid, []).append(day)
        return out

    # -- the move from an older app ----------------------------------------------------------

    @cached_property
    def moved_on(self) -> str | None:
        """The day another model began to name the birds here (``queries.moved_on``), if one did."""
        return moved_on(self.con)

    def moved_between(self, first: str, last: str) -> bool:
        """Whether the birds of these two days were named by different models."""
        return self.moved_on is not None and first < self.moved_on <= last

    def hardly_named(self, species_id: int) -> bool:
        return hardly_named(self.con, species_id, self.moved_on)

    def new_model(self, may_be: str) -> str:
        """The sentence that goes with a change across the move: "… , so that may be part of the reason"."""
        return (
            f" A newer BirdNET model has named the birds here since {long_date(self.moved_on)}, so {may_be}."
        )

    @cached_property
    def night_species(self) -> set[int]:
        """Birds whose detections mostly fall between 9 PM and 5 AM over the last year."""
        since = iso(self.today - dt.timedelta(days=365))
        hours = ",".join(str(h) for h in NIGHT_HOURS)
        rows = self.con.execute(
            f"""SELECT species_id, sum(CASE WHEN local_hour IN ({hours}) THEN events ELSE 0 END) AS night,
                       sum(events) AS total FROM hourly_species WHERE local_date >= ? GROUP BY species_id""",
            (since,),
        )
        return {r["species_id"] for r in rows if r["total"] >= 3 and r["night"] / r["total"] >= 0.6}

    # -- the sun ---------------------------------------------------------------------------

    @property
    def has_location(self) -> bool:
        return self.latitude is not None and self.longitude is not None

    def sun(self, day: dt.date) -> SunTimes | None:
        if not self.has_location:
            return None
        if day not in self._sun:
            self._sun[day] = sun_times(day, self.latitude, self.longitude, self.tz)
        return self._sun[day]

    def sunrise_ms(self, day: dt.date) -> int | None:
        s = self.sun(day)
        return round(s.sunrise.timestamp() * 1000) if s and s.sunrise else None

    def sunset_ms(self, day: dt.date) -> int | None:
        s = self.sun(day)
        return round(s.sunset.timestamp() * 1000) if s and s.sunset else None

    def local_minutes(self, ms: int) -> float:
        t = from_utc_ms(ms, self.tz)
        return t.hour * 60 + t.minute + t.second / 60


def _curly(text: str) -> str:
    """Typographic apostrophes, as in the rest of the app."""
    return text.replace("'", "’")


def finding(
    fid: str,
    topic: str,
    title: str,
    body: str,
    *,
    strength: str,
    how: str,
    score: float,
    species: dict | None = None,
    birds: list[dict] | None = None,
    spark: list[float | None] | None = None,
    link: str,
) -> dict:
    """One insight, as the front page and topic pages show it."""
    assert strength in ("clear", "early", "too_early")
    return {
        "id": fid,
        "topic": topic,
        "title": _curly(title),
        "body": _curly(body),
        "strength": strength,
        "how": _curly(how),
        "score": round(score, 3),
        "species": species,
        "birds": birds or ([species] if species else []),  # the ones it is about, for their pictures
        "spark": spark,
        "link": link,
    }


def long_date(day: str | dt.date) -> str:
    d = parse(day) if isinstance(day, str) else day
    return f"{d.strftime('%B')} {d.day}"


def clock(minutes: float) -> str:
    """A time of day, written out for each reader when the sentence is shown (``wrennie.fmt``)."""
    return fmt.at(minutes)


def in_words(names: list[str]) -> str:
    """ "A", "A and B", "A, B and C"."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def plural(n: int, one: str, many: str | None = None) -> str:
    return f"{fmt.count(n)} {one if n == 1 else (many or one + 's')}"
