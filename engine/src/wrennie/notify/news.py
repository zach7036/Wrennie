"""What makes a bird worth telling someone about. The Today page's badges and the alerts use the
same rules, so the app and a phone never disagree about what's new."""

from __future__ import annotations

import datetime as dt
import sqlite3
from dataclasses import asdict, dataclass

from ..likely import POSSIBLE, chance_on, year
from ..settings import Counting

COUNTED = "('confirmed', 'verified')"
BACK_AFTER_DAYS = Counting().back_after_days  # unless the station says otherwise (Settings, Detection)
RARE_MIN_HISTORY = 30  # only a station with a month of days behind it announces a rarity
# Unusual for the area, by BirdNET's location model (``wrennie.likely``): a bird it gives less than
# REGION_FLOOR in every week of the year (a vagrant here), or less than REGION_NOW this week and under
# a quarter of its own best week (out of season).
REGION_FLOOR = 0.1
REGION_NOW = 0.2
# One heard here on more than this many days around this time of year (within a month either side of
# today's date, in any year) is no longer unusual for the station, whatever the map says: an owl
# that lives here is not news every night, and a summer bird in December is, however many summers
# it has been heard in.
AROUND_DAYS = 30
USED_TO = 10

# Most notable first; a detection carries the most notable kind that fits.
UNUSUAL = ("first_ever", "rare", "unusual_here", "back")


LISTENED_HOURS = 4  # a day the station listened on at all, for telling who was away


def away_since(con: sqlite3.Connection, today: dt.date, back_after_days: int = BACK_AFTER_DAYS) -> str:
    """The day a bird must have been last heard before, to be "back" today: ``back_after_days`` ago,
    and earlier by every day since on which the station didn't listen. After two weeks without power
    it was the station that was away, not every bird. (A day from before Wrennie kept count of its
    listening is one it listened on if any bird was heard.) Empty when it hasn't listened that long."""
    span = back_after_days + 7
    while True:
        first = (today - dt.timedelta(days=span)).isoformat()
        listened = con.execute(
            "SELECT local_date FROM (SELECT local_date, local_hour FROM listening_hourly "
            "WHERE local_date >= ?1 AND local_date < ?2 AND seconds >= 1800 GROUP BY local_date, local_hour) "
            "GROUP BY local_date HAVING count(*) >= ?3 "
            "UNION SELECT DISTINCT local_date FROM daily_species d WHERE local_date >= ?1 AND local_date < ?2 "
            "AND NOT EXISTS (SELECT 1 FROM listening_hourly l WHERE l.local_date = d.local_date) "
            "ORDER BY local_date DESC LIMIT ?4",
            (first, today.isoformat(), LISTENED_HOURS, back_after_days - 1),
        ).fetchall()
        if len(listened) >= back_after_days - 1:
            return listened[-1][0]
        if span > 366 * 20:
            return ""
        span *= 5


def arrival(
    before: str | None, today: dt.date, back_after_days: int = BACK_AFTER_DAYS, since: str | None = None
) -> tuple[str | None, int | None]:
    """How a bird's first detection today stands against its history: ('first_ever', None),
    ('back', days away) or (None, days since last heard). A bird's first song of a calendar year
    is not news of its own: each January nearly every bird would
    be. One heard again after time away is "back", whichever year it was last heard in, unless it
    was the station that was away meanwhile (``since``, from ``away_since``)."""
    if before is None:
        return "first_ever", None
    gap = (today - dt.date.fromisoformat(before)).days
    if gap >= back_after_days and (since is None or before < since):
        return "back", gap
    return None, gap


def last_heard_before(con: sqlite3.Connection, species_id: int, date: str) -> str | None:
    row = con.execute(
        "SELECT max(local_date) FROM daily_species WHERE species_id = ? AND local_date < ?",
        (species_id, date),
    ).fetchone()
    return row[0] if row else None


def days_heard(con: sqlite3.Connection, species_id: int, until: str) -> int:
    """On how many days this bird has been heard here, up to and including ``until``."""
    return con.execute(
        "SELECT count(*) FROM daily_species WHERE species_id = ? AND local_date <= ?", (species_id, until)
    ).fetchone()[0]


def is_rare(
    con: sqlite3.Connection, species_id: int, today: dt.date, rare_days: int = Counting().rare_days
) -> bool:
    """Rare here: heard on ``rare_days`` days or fewer in all the time the station has listened,
    today included. Review and Records use the same number (``settings.counting.rare_days``). An
    alert also waits until the station has a month of days behind it: in its first weeks every
    bird would be rare."""
    history = con.execute(
        "SELECT count(*) FROM (SELECT DISTINCT local_date FROM daily_species WHERE local_date < ? LIMIT ?)",
        (today.isoformat(), RARE_MIN_HISTORY),
    ).fetchone()[0]
    if history < RARE_MIN_HISTORY:
        return False
    return 0 < days_heard(con, species_id, today.isoformat()) <= rare_days


def days_around(con: sqlite3.Connection, sci_name: str, today: dt.date) -> int:
    """On how many days a bird has been heard here around this time of year, today included."""
    apart = "(CAST(abs(julianday(d.local_date) - julianday(?)) AS INTEGER) % 365)"
    return con.execute(
        "SELECT count(*) FROM daily_species d JOIN species s ON s.id = d.species_id WHERE s.sci_name = ? "
        f"AND d.local_date <= ? AND ({apart} <= {AROUND_DAYS} OR {apart} >= {365 - AROUND_DAYS})",
        (sci_name, today.isoformat(), today.isoformat(), today.isoformat()),
    ).fetchone()[0]


def unusual_here(con: sqlite3.Connection, sci_name: str, today: dt.date) -> bool | None:
    """Whether this bird is unusual for the station this week: BirdNET's location model says so (see
    REGION_FLOOR), and it isn't one the station is used to at this time of year (USED_TO). None
    when there is nothing to judge by. The Today page and the alerts both go by this."""
    now = chance_on(con, sci_name, today)
    if now is None:
        return None
    best = max(year(con, sci_name))
    odd = best < REGION_FLOOR or (now < REGION_NOW and now < 0.25 * best)
    return odd and days_around(con, sci_name, today) <= USED_TO


@dataclass
class News:
    kind: str  # first_ever, back, rare, unusual_here, first_of_day, repeat or possible
    event_id: int
    species_id: int
    sci_name: str
    common_name: str
    utc_ms: int
    local_date: str
    max_conf: float
    days_away: int | None
    first_today: bool

    @property
    def unusual(self) -> bool:
        return self.kind in UNUSUAL

    def as_dict(self) -> dict:
        return asdict(self)


def classify(con: sqlite3.Connection, event_id: int, counting: Counting | None = None) -> News | None:
    """The news in a counted detection; None when it isn't counted (yet). ``counting`` is the
    station's own meaning of "back" and "rare" (Settings, Detection)."""
    counting = counting or Counting()
    row = con.execute(
        f"""SELECT e.id, e.species_id, e.start_utc_ms, e.local_date, e.max_conf, s.sci_name, s.common_name
            FROM events e JOIN species s ON s.id = e.species_id
            WHERE e.id = ? AND e.status IN {COUNTED}""",
        (event_id,),
    ).fetchone()
    if row is None:
        return None
    event_id, species_id, utc_ms, date, conf, sci, common = row
    earlier = con.execute(
        f"SELECT 1 FROM events WHERE species_id = ? AND local_date = ? AND status IN {COUNTED} "
        "AND (start_utc_ms < ? OR (start_utc_ms = ? AND id < ?)) LIMIT 1",
        (species_id, date, utc_ms, utc_ms, event_id),
    ).fetchone()
    first_today = earlier is None
    today = dt.date.fromisoformat(date)
    kind, days_away = arrival(
        last_heard_before(con, species_id, date),
        today,
        counting.back_after_days,
        away_since(con, today, counting.back_after_days),
    )
    if not first_today:
        kind = "repeat"  # the first of the day carried the news
    elif kind != "first_ever":
        # Rare here, or unusual for the area, says more than "back", and is what the Today page
        # says of the bird: a rare bird's second visit nearly always comes after a while away.
        if is_rare(con, species_id, today, counting.rare_days):
            kind = "rare"
        elif unusual_here(con, sci, today):
            kind = "unusual_here"
        elif kind is None:
            kind = "first_of_day"
    return News(kind, event_id, species_id, sci, common, utc_ms, date, round(conf, 4), days_away, first_today)


def possible(con: sqlite3.Connection, event_id: int, *, min_hits: int, single_hit_conf: float) -> News | None:
    """A detection that would have counted, of a bird that waits for a yes: one only possible here at
    this time of year, and not on the station's list. It has a recording to judge it by: worth a
    listen, for those who ask to hear of them. None for any other detection, one of a bird that is
    unlikely here (set aside) and one of a bird its owner has said no or never to among them."""
    row = con.execute(
        """SELECT e.id, e.species_id, e.start_utc_ms, e.local_date, e.max_conf, e.hits, e.flags, s.sci_name,
                  s.common_name
           FROM events e JOIN species s ON s.id = e.species_id
           WHERE e.id = ? AND e.status = 'unconfirmed'
             AND EXISTS (SELECT 1 FROM clips c WHERE c.event_id = e.id)""",
        (event_id,),
    ).fetchone()
    if row is None:
        return None
    if POSSIBLE not in (row["flags"] or "").split(","):
        return None
    settled = con.execute(
        "SELECT 1 FROM species_verdicts WHERE species_id = ? AND verdict = 'not_here' UNION ALL "
        "SELECT 1 FROM review_birds WHERE species_id = ?",
        (row["species_id"], row["species_id"]),
    ).fetchone()
    if settled is not None:
        return None
    if row["hits"] < min_hits and row["max_conf"] < single_hit_conf:
        return None  # too faint to have counted anyway
    return News(
        "possible",
        row["id"],
        row["species_id"],
        row["sci_name"],
        row["common_name"],
        row["start_utc_ms"],
        row["local_date"],
        round(row["max_conf"], 4),
        None,
        False,
    )


def wanted(level: str, bird_alerts: str, news: News) -> bool:
    """Whether a target at ``level`` hears about ``news``, given the bird's own alert setting.
    A bird left as it was ('unusual') follows the target's level; any other setting is the bird's
    own and decides for it, quieter or louder than the level ('never', 'first_ever', 'news' for
    only when it's news, 'first_of_day', 'every'), as a bird's own setting did in BirdNET-Pi."""
    if bird_alerts == "never":
        return False
    if bird_alerts == "first_ever":
        return news.kind == "first_ever"
    if bird_alerts == "news":
        return news.unusual
    if bird_alerts == "first_of_day":
        return news.first_today
    if bird_alerts == "every":
        return True
    if level == "reports":
        return False
    if news.unusual or level == "everything":
        return True
    return news.first_today and level == "firsts"
