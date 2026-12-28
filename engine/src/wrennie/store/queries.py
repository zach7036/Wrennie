"""Read queries behind the app's screens.

Counts come from the rollup tables (confirmed and verified events only), so pages stay
fast however many years of data a station holds, and reviewed false positives never
inflate a number.

Where detections are read newest first or by day with their bird's name, the bird is joined with
``CROSS JOIN``: in SQLite that fixes the order of the join (detections first, each one's bird
looked up after), so the query walks its index and stops at its limit. Left to choose, SQLite
has started from the two hundred birds instead and sorted every detection, on a real station's
statistics: a fifth of a second for a page that should take a millisecond.
"""

from __future__ import annotations

import datetime as dt
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from typing import NamedTuple
from zoneinfo import ZoneInfo

from .. import fmt, likely
from ..likely import POSSIBLE, UNLIKELY
from ..notify.news import RARE_MIN_HISTORY, arrival, away_since, unusual_here
from ..settings import Counting, Detection
from ..sun import sun_json
from ..timeutil import birdnet_week, day_bounds_utc_ms, from_utc_ms

COUNTED = "('confirmed', 'verified')"
# Review needs something to listen to: it asks only about detections whose recording was kept.
# Whether any of an hour's weather is Open-Meteo's (what the station's own sensors read isn't, and a
# demo's is made up): it is shown with their name.
OPEN_METEO = (
    "(source != 'demo' AND ((temp_c IS NOT NULL AND NOT instr(own, 'temp')) OR (condition_code IS NOT NULL "
    "AND NOT instr(own, 'sky')) OR (wind_ms IS NOT NULL AND NOT instr(own, 'wind')))) AS open_meteo"
)
_LISTENABLE = "EXISTS (SELECT 1 FROM clips c WHERE c.event_id = e.id)"
# The answer that stands for a detection is the latest one nobody took back (``r`` is the review).
# The detections a person has answered, and no others: said the way the index events_reviewed is,
# so SQLite reads the few of them from it. (Asked for by ``status = 'verified'`` alone, it reads
# every detection the station ever made: 150 ms of a station with 200,000, on a PC.)
ANSWERED = "status IN ('verified', 'rejected')"
# The mark of a detection a person moved to a bird that has one of its own at that moment
# (``Repository._count_once``). It is left out of every count, so its status is "rejected"; but the
# person heard the bird, so it is a yes to it wherever a yes is asked after.
COUNTED_ALREADY = "counted_already"
# The mark of a detection held back because it scored under its bird's own score to count from, on a
# station whose owner had that score apply to what was heard before it was set as well
# (``species_prefs.score_past``, ``Repository.resettle``). Taken off again, it counts as it did.
UNDER_SCORE = "under_score"


def yes_sql(alias: str = "") -> str:
    """SQL for "a person heard this bird in this detection", counted or counted already."""
    a = f"{alias}." if alias else ""
    return f"({a}status = 'verified' OR instr({a}flags, '{COUNTED_ALREADY}') > 0)"


# (Of one bird, or of all: the few answered detections are what is read.)
CONFIRMED = f"{ANSWERED} AND {yes_sql()}"
CONFIRMED_BIRDS = f"SELECT DISTINCT species_id FROM events WHERE {CONFIRMED}"

STANDING = (
    "r.undone_utc_ms IS NULL AND r.id = (SELECT max(r2.id) FROM reviews r2 "
    "WHERE r2.event_id = r.event_id AND r2.undone_utc_ms IS NULL)"
)
# An answer someone gave after listening to that very detection, here or on the BirdNET-Pi it came
# from: a check of the model. One that only followed a whole-visit answer isn't ('visit',
# 'import_visit'), or one listen would count as many checks; nor is a bird a person named on a
# BirdNET-Pi where what the model had said is lost ('import_named'): the model never named it; nor
# "it was here", said of a bird that was set aside without a listen ('aside').
LISTENED = "r.source NOT IN ('visit', 'aside', 'import_visit', 'import_named')"
# (A detection, ``e``, that no person has decided: no answer stands, or the one that does is "not sure".)
UNDECIDED = (
    f"NOT EXISTS (SELECT 1 FROM reviews r WHERE r.event_id = e.id AND {STANDING} AND r.verdict != 'unsure')"
)
PENDING_DAYS = 30  # what Review asks about, and what it shows as set aside, was heard this lately
# What a visit and a rarity mean unless the station says otherwise (``settings.counting``: the API
# and Insights pass the station's own).
VISIT_GAP_MS = Counting().visit_gap_ms
RARE_DAYS = Counting().rare_days
# What makes a detection clear by itself unless the station says otherwise (``settings.detection``).
MIN_HITS = Detection().min_hits
SINGLE_HIT_CONF = Detection().single_hit_conf
# A station's first weeks, when every bird is new: none of them is asked about for being new.
CALM_DAYS = 28


@dataclass(frozen=True)
class Evidence:
    """What the station calls a detection clear by itself: enough windows, or one very sure."""

    min_hits: int = MIN_HITS
    single_hit_conf: float = SINGLE_HIT_CONF

    @classmethod
    def of(cls, settings) -> Evidence:
        """As the station's settings have it."""
        return cls(settings.detection.min_hits, settings.detection.single_hit_conf)

    @property
    def clear(self) -> tuple[int, float]:
        """The two values ``_clear`` takes."""
        return (self.min_hits, self.single_hit_conf)


# The mark (in ``events.flags``) on a detection brought over from a BirdNET-Pi that counts on
# BirdNET-Pi's word alone: it counted there, and by the station's own rule (heard twice, or once
# very surely) it wouldn't have. It counts here as it did there, whatever becomes of its bird's
# standing, until a person says otherwise; and it is never "clear by itself", so it doesn't make
# its bird known here: what Wrennie hears from then on has to earn that by Wrennie's rule.
BIRDNETPI_WORD = "birdnetpi_word"


def _clear(alias: str = "") -> str:
    """SQL for "this detection was clear by itself": heard in enough windows, or once very surely,
    whether or not it counts. One held back (its bird said never to be here, or not likely here
    when it was heard) is as clear as one that counts; one counted only because its bird is known
    here isn't, nor one that counts on a BirdNET-Pi's word alone (``BIRDNETPI_WORD``), and neither
    is one a person said no to, nor one held back for its score (``UNDER_SCORE``: what doesn't
    count for being too faint doesn't vouch for its bird). Takes the station's ``min_hits`` and ``single_hit_conf``
    (``Evidence.clear``), which settle it for a detection held back for how likely its bird was:
    its status doesn't say."""
    a = f"{alias}." if alias else ""
    return (
        f"({a}status != 'rejected' AND instr({a}flags, 'established') = 0 AND instr({a}flags, '{UNDER_SCORE}') = 0 "
        f"AND instr({a}flags, '{BIRDNETPI_WORD}') = 0 AND ({a}auto_status = 'confirmed' "
        f"OR instr({a}flags, 'doubted') > 0 "
        f"OR ({_marked(a)} AND ({a}hits >= ? OR {a}max_conf >= ?))))"
    )


def _marked(a: str = "") -> str:
    """SQL for "its bird was less than likely here in the week it was heard" (``wrennie.likely``)."""
    return f"(instr({a}flags, '{UNLIKELY}') > 0 OR instr({a}flags, '{POSSIBLE}') > 0)"


SOUND_NAMES = {  # BirdNET's names for sounds that aren't birds, as the app says them
    "Canis familiaris": "Dog",  # (BirdNET+ V3.0 names an animal that isn't a bird by its species)
    "Dog": "Dog",
    "Engine": "Engine",
    "Environmental": "Background sound",
    "Fireworks": "Fireworks",
    "Gun": "Gunshot",
    "Noise": "Noise",
    "Power tools": "Power tools",
    "Siren": "Siren",
}


def confidence_word(conf: float) -> str:
    if conf >= 0.9:
        return "Almost certain"
    if conf >= 0.75:
        return "Very likely"
    if conf >= 0.6:
        return "Likely"
    return "Possible"


def group_visits(
    events: list[sqlite3.Row] | list[dict], gap_ms: int = VISIT_GAP_MS, *, clip_ids: set[int] | None = None
) -> list[dict]:
    """Merge a species' events into visits: runs of activity with gaps shorter than ``gap_ms``.

    With ``clip_ids`` (events that have a recording), each visit also names its best
    recorded event as ``clip_event_id``, or None when nothing in the visit was kept.
    """
    visits: list[dict] = []
    clip_conf: list[float] = []
    for ev in sorted(events, key=lambda e: e["start_utc_ms"]):
        if visits and ev["start_utc_ms"] - visits[-1]["end_utc_ms"] <= gap_ms:
            v = visits[-1]
            v["end_utc_ms"] = max(v["end_utc_ms"], ev["end_utc_ms"])
            v["events"] += 1
            if ev["max_conf"] > v["max_conf"]:
                v["max_conf"], v["best_event_id"] = ev["max_conf"], ev["id"]
        else:
            v = {
                "start_utc_ms": ev["start_utc_ms"],
                "end_utc_ms": ev["end_utc_ms"],
                "events": 1,
                "max_conf": ev["max_conf"],
                "best_event_id": ev["id"],
            }
            if clip_ids is not None:
                v["clip_event_id"] = None
                clip_conf.append(-1.0)
            visits.append(v)
        if clip_ids is not None and ev["id"] in clip_ids and ev["max_conf"] > clip_conf[-1]:
            v["clip_event_id"], clip_conf[-1] = ev["id"], ev["max_conf"]
    return visits


def _clip_url(event_id: int) -> str:
    return f"/api/v2/clips/{event_id}"


def event_dict(row: sqlite3.Row) -> dict:
    keys = row.keys()
    has_clip = "clip_id" in keys and row["clip_id"] is not None
    return {
        "id": row["id"],
        "species_id": row["species_id"],
        "sci_name": row["sci_name"],
        "common_name": row["common_name"],
        "start_utc_ms": row["start_utc_ms"],
        "end_utc_ms": row["end_utc_ms"],
        "local_date": row["local_date"],
        "max_conf": round(row["max_conf"], 4),
        "mean_conf": round(row["mean_conf"], 4),
        "confidence_word": confidence_word(row["max_conf"]),
        "hits": row["hits"],
        "status": row["status"],
        "flags": [f for f in (row["flags"] or "").split(",") if f],
        "clip": {
            "url": _clip_url(row["id"]),
            "codec": row["codec"],
            "duration_ms": row["duration_ms"],
            "pinned": bool(row["pinned"]),
        }
        if has_clip
        else None,
    }


_EVENT_SELECT = """
    SELECT e.*, s.sci_name, s.common_name,
           c.id AS clip_id, c.codec, c.duration_ms, c.pinned
    FROM events e
    CROSS JOIN species s ON s.id = e.species_id
    LEFT JOIN clips c ON c.id = (SELECT id FROM clips WHERE event_id = e.id ORDER BY pinned DESC, id LIMIT 1)
"""


def get_event(con: sqlite3.Connection, event_id: int) -> dict | None:
    row = con.execute(_EVENT_SELECT + " WHERE e.id = ?", (event_id,)).fetchone()
    return event_dict(row) if row else None


def list_events(
    con: sqlite3.Connection,
    *,
    species_id: int | None = None,
    local_date: str | None = None,
    status: str | None = None,
    feed: bool = False,
    counted: bool = False,
    held: bool = False,
    from_ms: int | None = None,
    to_ms: int | None = None,
    before_ms: int | None = None,
    before_id: int | None = None,
    limit: int = 50,
) -> dict:
    """Detections, newest first by when they were heard.

    ``feed`` keeps what a listener cares about: counted detections, and unconfirmed ones that can be
    played; ``counted`` keeps only those that count, and ``held`` only those that don't (heard
    faintly, not expected here, doubted, or answered no: the detection log's "Not counted").
    ``from_ms`` and ``to_ms`` bound when they were
    heard (both included), which is how a visit's detections are asked for. The next page continues
    below (``before_ms``, ``before_id``), the last item's time and id; ``before_id`` alone still
    works and looks the time up.
    """
    where: list[str] = []
    args: list = []
    if species_id is not None:
        where.append("e.species_id = ?")
        args.append(species_id)
    if local_date is not None:
        where.append("e.local_date = ?")
        args.append(local_date)
    if status is not None:
        where.append("e.status = ?")
        args.append(status)
    if feed:
        where.append(
            f"(e.status IN {COUNTED} OR (e.status = 'unconfirmed' "
            "AND EXISTS (SELECT 1 FROM clips c2 WHERE c2.event_id = e.id)))"
        )
    if counted:
        where.append(f"e.status IN {COUNTED}")
    if held:
        where.append(f"e.status NOT IN {COUNTED}")
    if from_ms is not None:
        where.append("e.start_utc_ms >= ?")
        args.append(from_ms)
    if to_ms is not None:
        where.append("e.start_utc_ms <= ?")
        args.append(to_ms)
    if before_id is not None and before_ms is None:
        row = con.execute("SELECT start_utc_ms FROM events WHERE id = ?", (before_id,)).fetchone()
        before_ms = row[0] if row else None
    if before_ms is not None and before_id is not None:
        where.append("(e.start_utc_ms < ? OR (e.start_utc_ms = ? AND e.id < ?))")
        args += [before_ms, before_ms, before_id]
    sql = (
        _EVENT_SELECT
        + (" WHERE " + " AND ".join(where) if where else "")
        + " ORDER BY e.start_utc_ms DESC, e.id DESC LIMIT ?"
    )
    rows = con.execute(sql, (*args, limit + 1)).fetchall()
    items = [event_dict(r) for r in rows[:limit]]
    more = len(rows) > limit
    return {
        "items": items,
        "next_before_id": items[-1]["id"] if more else None,
        "next_before_ms": items[-1]["start_utc_ms"] if more else None,
    }


def moved_on(con: sqlite3.Connection) -> str | None:
    """The day Wrennie began to listen at a station whose history came over from an older app: from
    then on its birds are named by another model, so what changes there on a chart may be the
    model's doing. None for a station that has always been Wrennie's."""
    first = con.execute("SELECT min(local_date) FROM listening_hourly").fetchone()[0]
    if first is None:
        return None
    before = con.execute(
        "SELECT 1 FROM events WHERE local_date < ? AND origin = 'import' LIMIT 1", (first,)
    ).fetchone()
    return first if before else None


# A bird the station's own model has named on fewer days than this isn't said to have gone quiet: the
# older app's model may simply have named it more readily, and the bird be where it always was.
NAMED_DAYS = 5


def hardly_named(con: sqlite3.Connection, species_id: int, moved: str | None) -> bool:
    """Whether the model that names the birds since the move (``moved_on``) has hardly named this one
    yet. Never, at a station that has always been Wrennie's."""
    if moved is None:
        return False
    named = con.execute(
        "SELECT count(*) FROM daily_species WHERE species_id = ? AND local_date >= ?", (species_id, moved)
    ).fetchone()[0]
    return named < NAMED_DAYS


def _prior_dates(con: sqlite3.Connection, species_ids: list[int], before: str) -> dict[int, str | None]:
    """The last date each species was heard before ``before``."""
    out: dict[int, str | None] = {}
    for sid in species_ids:
        row = con.execute(
            "SELECT max(local_date) FROM daily_species WHERE species_id = ? AND local_date < ?", (sid, before)
        ).fetchone()
        out[sid] = row[0]
    return out


# A bird is one of the night's when this share of its day's detections fall in the night.
NIGHT_SHARE = 0.6
NIGHT_EDGE_MS = 45 * 60_000


def _night(utc_ms: int, sun: dict | None, tz: ZoneInfo) -> bool:
    """Whether a moment is in the night: more than 45 minutes outside sunrise to sunset, or from
    9 PM to 5 AM where the sun's times aren't known."""
    if sun and sun["sunrise_utc_ms"] and sun["sunset_utc_ms"]:
        return utc_ms < sun["sunrise_utc_ms"] - NIGHT_EDGE_MS or utc_ms > sun["sunset_utc_ms"] + NIGHT_EDGE_MS
    hour = from_utc_ms(utc_ms, tz).hour
    return hour >= 21 or hour < 5


def _first_song(
    birds: Iterable[tuple[list, list[dict]]], sun: dict | None, tz: ZoneInfo
) -> sqlite3.Row | dict | None:
    """The detection a day's first song began with; None while only the night's voices have been
    heard. ``birds`` is each bird's detections that day, and the visits they came in.

    The first song is a bird of the day's, and it is sung by day. A thrush calling overhead at
    midnight is one of the night's voices, and the Journal sets those apart the same way: a bird
    most of whose detections (six in ten) fall in the night, which starts 45 minutes after sunset
    and ends 45 before sunrise (9 PM to 5 AM for a station that hasn't said where it is). And an
    owl that hoots at 1 AM and again at noon hasn't sung the day in at 1 AM: of a bird of the day,
    a visit that was over before the night was doesn't count either. (One that ran on into the dawn
    does, from where it began: that is the dawn chorus starting.)"""
    first = None
    for evs, visits in birds:
        at_night = sum(v["events"] for v in visits if _night(v["start_utc_ms"], sun, tz))
        if at_night / len(evs) >= NIGHT_SHARE:
            continue
        began = next(
            (
                v["start_utc_ms"]
                for v in visits
                if not (_night(v["start_utc_ms"], sun, tz) and _night(v["end_utc_ms"], sun, tz))
            ),
            None,
        )
        if began is not None and (first is None or began < first["start_utc_ms"]):
            first = next(e for e in evs if e["start_utc_ms"] == began)
    return first


def first_song_on(
    con: sqlite3.Connection,
    date: str,
    tz: ZoneInfo,
    *,
    counting: Counting | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
) -> dict | None:
    """A day's first song, as the front page has it: the bird and the moment. None on a day when
    only the night's voices were heard."""
    by_species: dict[int, list[sqlite3.Row]] = {}
    for r in con.execute(
        f"""SELECT e.id, e.species_id, e.start_utc_ms, e.end_utc_ms, e.max_conf, s.sci_name, s.common_name
            FROM events e CROSS JOIN species s ON s.id = e.species_id
            WHERE e.local_date = ? AND e.status IN {COUNTED} ORDER BY e.start_utc_ms""",
        (date,),
    ):
        by_species.setdefault(r["species_id"], []).append(r)
    sun = sun_json(dt.date.fromisoformat(date), latitude, longitude, tz)
    gap = (counting or Counting()).visit_gap_ms
    f = _first_song(((evs, group_visits(evs, gap)) for evs in by_species.values()), sun, tz)
    return f and {"sci_name": f["sci_name"], "common_name": f["common_name"], "utc_ms": f["start_utc_ms"]}


def now_summary(
    con: sqlite3.Connection,
    tz: ZoneInfo,
    now_ms: int,
    *,
    counting: Counting | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
) -> dict:
    counting = counting or Counting()
    visit_gap = counting.visit_gap_ms
    today = from_utc_ms(now_ms, tz).date()
    today_s = today.isoformat()
    rows = con.execute(
        f"""SELECT e.id, e.species_id, e.start_utc_ms, e.end_utc_ms, e.max_conf, e.local_hour, s.sci_name,
                   s.common_name, {_LISTENABLE} AS recorded
            FROM events e CROSS JOIN species s ON s.id = e.species_id
            WHERE e.local_date = ? AND e.status IN {COUNTED} ORDER BY e.start_utc_ms""",
        (today_s,),
    ).fetchall()
    by_species: dict[int, list[sqlite3.Row]] = {}
    for r in rows:
        by_species.setdefault(r["species_id"], []).append(r)

    day_start, day_end = day_bounds_utc_ms(today, tz)
    quarters, quarters_of = _day_quarters(day_start, day_end, rows)
    prior = _prior_dates(con, list(by_species), today_s)
    since = away_since(con, today, counting.back_after_days)
    sun = sun_json(today, latitude, longitude, tz)
    species = []
    stories = []
    returned: list[
        tuple[sqlite3.Row, int]
    ] = []  # birds back after a while away: their first today, and how long
    activity = []
    visits_of = {sid: group_visits(evs, visit_gap) for sid, evs in by_species.items()}
    first_by_day = _first_song(((evs, visits_of[sid]) for sid, evs in by_species.items()), sun, tz)
    for sid, evs in by_species.items():
        visits = visits_of[sid]
        # The day's latest visits, one line each however often the bird called in them.
        activity += [
            {
                "species_id": sid,
                "sci_name": evs[0]["sci_name"],
                "common_name": evs[0]["common_name"],
                "start_utc_ms": v["start_utc_ms"],
                "end_utc_ms": v["end_utc_ms"],
                "events": v["events"],
                "max_conf": round(v["max_conf"], 4),
                "confidence_word": confidence_word(v["max_conf"]),
                "best_event_id": v["best_event_id"],
            }
            for v in visits[-ACTIVITY_MAX:]
        ]
        hours = [0] * 24
        for e in evs:
            hours[e["local_hour"]] += 1
        last = evs[-1]
        badge = None
        before = prior[sid]
        first = evs[0]
        standing, gap = arrival(before, today, counting.back_after_days, since)  # as the alerts have it
        if standing == "first_ever":
            badge = "new"
            stories.append(
                _story(
                    "first_ever",
                    first,
                    f"{first['common_name']} is new here",
                    f"First heard at {_hm(first['start_utc_ms'], tz)}. This is the first time it’s been heard here.",
                )
            )
        elif standing == "back":
            badge = "back"
            returned.append((first, gap))
        # Its latest detection today that can be played: the one a play button on its line plays.
        kept = next((e for e in reversed(evs) if e["recorded"]), None)
        species.append(
            {
                "species_id": sid,
                "sci_name": last["sci_name"],
                "common_name": last["common_name"],
                "events": len(evs),
                "visits": len(visits),
                "first_utc_ms": first["start_utc_ms"],
                "last_utc_ms": last["start_utc_ms"],
                "last_event_id": last["id"],
                "max_conf": round(max(e["max_conf"] for e in evs), 4),
                "confidence_word": confidence_word(max(e["max_conf"] for e in evs)),
                "hours": hours,
                "quarters": quarters_of[sid],
                "clip_event_id": kept["id"] if kept else None,
                "clip_utc_ms": kept["start_utc_ms"] if kept else None,
                "badge": badge,
            }
        )
    species.sort(key=lambda s: s["last_utc_ms"], reverse=True)
    activity.sort(key=lambda v: (v["end_utc_ms"], v["start_utc_ms"]), reverse=True)
    stories += _more_stories(con, tz, now_ms, today, by_species, {s["sci_name"] for s in stories}, counting)
    # A bird that is back after a while away is told of as that only if it is nothing more: one
    # that is rare here is nearly always back as well (its second visit comes weeks after its
    # first), and "returns" would hide what is said of it on the Today page.
    told = {s["sci_name"] for s in stories}
    stories += [
        _story(
            "back_after",
            first,
            f"{first['common_name']} returns",
            f"Heard at {_hm(first['start_utc_ms'], tz)} after {gap} days away.",
        )
        for first, gap in returned
        if first["sci_name"] not in told
    ]
    # The most notable first (a new bird before a busy morning), then as they happened.
    stories.sort(key=lambda s: (STORY_ORDER.index(s["kind"]), s["utc_ms"]))
    ids = {s["sci_name"]: s["species_id"] for s in species}

    hero = None
    latest = con.execute(
        _EVENT_SELECT + f" WHERE e.status IN {COUNTED} ORDER BY e.start_utc_ms DESC LIMIT 1"
    ).fetchone()
    if latest is not None:
        hero = event_dict(latest)
        hero["seconds_ago"] = max(0, (now_ms - latest["start_utc_ms"]) // 1000)
        todays = by_species.get(latest["species_id"], [])
        hero["visits_today"] = len(group_visits(todays, visit_gap))
        hero["events_today"] = len(todays)
        # The hero may be from an earlier day: count that day, not today.
        same_day = (
            todays
            if latest["local_date"] == today_s
            else con.execute(
                f"SELECT id, start_utc_ms, end_utc_ms, max_conf FROM events WHERE species_id = ? AND local_date = ? "
                f"AND status IN {COUNTED} ORDER BY start_utc_ms",
                (latest["species_id"], latest["local_date"]),
            ).fetchall()
        )
        hero["day_events"] = len(same_day)
        hero["day_visits"] = len(group_visits(same_day, visit_gap))

    first_song = None  # (and it stays so on a day with only the night's voices so far)
    if first_by_day is not None:
        f = first_by_day
        first_song = {"sci_name": f["sci_name"], "common_name": f["common_name"], "utc_ms": f["start_utc_ms"]}
    hour_totals = [0] * 24
    for r in rows:
        hour_totals[r["local_hour"]] += 1
    return {
        "generated_utc_ms": now_ms,
        "local_date": today_s,
        "hero": hero,
        "today": {
            "species": len(by_species),
            "events": len(rows),
            "visits": sum(s["visits"] for s in species),
            "first_song": first_song,
            "busiest_hour": max(range(24), key=lambda h: hour_totals[h]) if rows else None,
        },
        "species": species,
        # The day, for the page's chart: every counted detection in each quarter hour from one
        # midnight to the next (the hours still to come are there, and empty), and the sun's times
        # (for shading the night), when the station knows where it is.
        "day": {
            "start_utc_ms": day_start,
            "end_utc_ms": day_end,
            "bin_ms": QUARTER_MS,
            "counts": quarters,
            "sun": sun or None,
        },
        # A visit is still under way while the bird could call again and stay in it: for ``gap_ms``
        # after it was last heard. (The page works that out against its own clock as time passes.)
        "activity": {"gap_ms": visit_gap, "visits": activity[:ACTIVITY_MAX]},
        "stories": stories[:STORIES_MAX],
        # Every bird that is news today, however many (``stories`` keeps to a few): the Today page's
        # headline counts them, and names each on a pill under it.
        "news": [
            {
                "kind": s["kind"],
                "species_id": ids.get(s["sci_name"]),
                "sci_name": s["sci_name"],
                "common_name": s["common_name"],
                "utc_ms": s["utc_ms"],
            }
            for s in sorted(
                (s for s in stories if s["kind"] in NEWS_KINDS),
                key=lambda s: (NEWS_KINDS.index(s["kind"]), s["utc_ms"]),
            )
        ],
        "yesterday": _day_summary(con, (today - dt.timedelta(days=1)).isoformat(), visit_gap),
        "night": _night_so_far(con, today),
    }


QUARTER_MS = 15 * 60_000


def _day_quarters(
    day_start: int, day_end: int, today_rows: list[sqlite3.Row]
) -> tuple[list[int], dict[int, list[int]]]:
    """Counted detections in each quarter hour of the day, midnight to midnight: all birds
    together, and bird by bird. (96 quarters, but for the two days a year the clocks change.)

    The day is the one on the calendar: the last 24 hours, with yesterday
    afternoon at the left, were confusing beside "the day so far".
    """
    n = max(1, -(-(day_end - day_start) // QUARTER_MS))
    counts = [0] * n
    of: dict[int, list[int]] = {r["species_id"]: [0] * n for r in today_rows}
    for r in today_rows:
        quarter = (r["start_utc_ms"] - day_start) // QUARTER_MS
        if 0 <= quarter < n:
            counts[quarter] += 1
            of[r["species_id"]][quarter] += 1
    return counts, of


def _day_summary(con: sqlite3.Connection, local_date: str, gap_ms: int = VISIT_GAP_MS) -> dict:
    """Species, visits and detections on one day, and the bird with the most visits."""
    rows = con.execute(
        f"""SELECT e.id, e.species_id, e.start_utc_ms, e.end_utc_ms, e.max_conf, s.common_name FROM events e
            CROSS JOIN species s ON s.id = e.species_id
            WHERE e.local_date = ? AND e.status IN {COUNTED} ORDER BY e.species_id, e.start_utc_ms""",
        (local_date,),
    ).fetchall()
    per: dict[int, list[sqlite3.Row]] = {}
    for r in rows:
        per.setdefault(r["species_id"], []).append(r)
    visits = {sid: len(group_visits(evs, gap_ms)) for sid, evs in per.items()}
    top = max(visits, key=lambda sid: visits[sid]) if visits else None
    return {
        "local_date": local_date,
        "species": len(per),
        "visits": sum(visits.values()),
        "events": len(rows),
        "top": {"species_id": top, "common_name": per[top][0]["common_name"], "visits": visits[top]}
        if top
        else None,
    }


def _night_so_far(con: sqlite3.Connection, today: dt.date) -> dict:
    """Calls from 9 PM yesterday to 5 AM today: night birds and migrants passing over."""
    rows = con.execute(
        f"""SELECT e.species_id, s.common_name, count(*) AS n
            FROM events e CROSS JOIN species s ON s.id = e.species_id
            WHERE e.status IN {COUNTED} AND ((e.local_date = ? AND e.local_hour >= 21)
                OR (e.local_date = ? AND e.local_hour < 5))
            GROUP BY e.species_id ORDER BY n DESC""",
        ((today - dt.timedelta(days=1)).isoformat(), today.isoformat()),
    ).fetchall()
    return {
        "calls": sum(r["n"] for r in rows),
        "species": [
            {"species_id": r["species_id"], "common_name": r["common_name"], "calls": r["n"]}
            for r in rows[:4]
        ],
    }


STORIES_MAX = 4
# The birds that are news on the Today page, the biggest news first: its headline is the first kind
# the day has. A bird that is back after a while away is not among them (only a bird
# never heard here, a rare visitor, and one the location model doesn't expect near here this
# week); the bell still tells of it, and its line on the page says "Back".
NEWS_KINDS = ("first_ever", "rare", "unusual_here")
# How many of the day's latest visits the Today page is given for its feed of what is happening.
ACTIVITY_MAX = 12
STORY_ORDER = (
    "first_ever",
    "rare",
    "unusual_here",
    "back_after",
    "missing",
    "busy",
    "quiet",
)
REGULAR_DAYS, REGULAR_OF = 10, 14  # heard on this many of the last fourteen days: a regular
USUAL_MIN = 20  # detections usual by this time of day; fewer, and one day differs from the next by chance
BUSY, QUIET = 1.5, 0.5  # times the usual


def _more_stories(
    con: sqlite3.Connection,
    tz: ZoneInfo,
    now_ms: int,
    today: dt.date,
    by_species: dict[int, list[sqlite3.Row]],
    told: set[str],
    counting: Counting,
) -> list[dict]:
    """What else is unusual about today: a bird that is rare here, one BirdNET's map doesn't
    expect nearby this week, a regular that has gone quiet, and a day far busier or quieter than
    usual for the time of day. Each is said only when it is clearly so; most days have none."""
    out: list[dict] = []
    today_s = today.isoformat()
    hour = from_utc_ms(now_ms, tz).hour

    # Rare here, or unusual for the area: birds heard today that have been heard on few days in all.
    if by_species:
        marks = ",".join("?" * len(by_species))
        days = dict(
            con.execute(
                f"SELECT species_id, count(*) FROM daily_species WHERE species_id IN ({marks}) GROUP BY species_id",
                list(by_species),
            )
        )
        history = con.execute(
            "SELECT count(*) FROM (SELECT DISTINCT local_date FROM daily_species WHERE local_date < ? LIMIT ?)",
            (today_s, RARE_MIN_HISTORY),
        ).fetchone()[0]
        for sid, evs in by_species.items():
            first = evs[0]
            heard_on = days.get(sid, 1)
            if first["sci_name"] in told:
                continue
            if history >= RARE_MIN_HISTORY and heard_on <= counting.rare_days:
                out.append(
                    _story(
                        "rare",
                        first,
                        f"{first['common_name']} is a rare visitor",
                        f"Heard at {_hm(first['start_utc_ms'], tz)}. It has been heard here on only "
                        f"{heard_on} days so far.",
                    )
                )
            elif unusual_here(con, first["sci_name"], today):
                out.append(
                    _story(
                        "unusual_here",
                        first,
                        f"{first['common_name']} is unusual here this week",
                        f"Heard at {_hm(first['start_utc_ms'], tz)}. BirdNET doesn’t expect it near you at this time of year, so it’s worth a "
                        "listen.",
                    )
                )

    # What the last two weeks brought is set beside today only when one model named the birds in all of
    # them: in the first two weeks after a move, the difference is as likely the model's.
    moved = moved_on(con)
    just_moved = moved is not None and moved > (today - dt.timedelta(days=REGULAR_OF)).isoformat()

    # A regular that has gone quiet: heard most days of the last two weeks, but not yesterday or
    # today. Said only when the station heard other birds yesterday (so it was listening), and
    # from mid-morning, when a bird that sings at all has usually sung.
    yesterday = (today - dt.timedelta(days=1)).isoformat()
    if (
        hour >= 9
        and con.execute("SELECT 1 FROM daily_species WHERE local_date = ? LIMIT 1", (yesterday,)).fetchone()
    ):
        since = (today - dt.timedelta(days=REGULAR_OF)).isoformat()
        rows = con.execute(
            "SELECT d.species_id, s.sci_name, s.common_name, count(*) AS days, max(d.local_date) AS last, "
            "max(d.last_utc_ms) AS last_ms FROM daily_species d JOIN species s ON s.id = d.species_id "
            "WHERE d.local_date >= ? AND d.local_date < ? AND s.kind = 'bird' GROUP BY d.species_id "
            "HAVING days >= ? AND last < ? ORDER BY days DESC, last DESC",
            (since, today_s, REGULAR_DAYS, yesterday),
        ).fetchall()
        rows = [r for r in rows if not (just_moved and hardly_named(con, r["species_id"], moved))][:2]
        for r in rows:
            if r["species_id"] in by_species:
                continue
            last = dt.date.fromisoformat(r["last"])
            out.append(
                {
                    "kind": "missing",
                    "sci_name": r["sci_name"],
                    "common_name": r["common_name"],
                    "species_id": r["species_id"],
                    "title": f"{r['common_name']} has gone quiet",
                    "body": f"Heard on {r['days']} of the {REGULAR_OF} days before today, but not since "
                    f"{last.strftime('%A')}.",
                    "utc_ms": r["last_ms"],
                    "event_id": None,
                }
            )

    # Busier or quieter than usual for the time of day: today's detections in the hours that are
    # over, against the middle one of the last two weeks' days by the same hour.
    if hour >= 6 and not just_moved:
        first_day = (today - dt.timedelta(days=REGULAR_OF)).isoformat()
        by_day = dict(
            con.execute(
                "SELECT local_date, sum(events) FROM hourly_species WHERE local_date >= ? AND local_date <= ? "
                "AND local_hour < ? GROUP BY local_date",
                (first_day, today_s, hour),
            )
        )
        so_far = by_day.pop(today_s, 0)
        # Days the station heard anything at all: a day off is not a quiet day.
        heard_days = {
            r[0]
            for r in con.execute(
                "SELECT DISTINCT local_date FROM daily_species WHERE local_date >= ? AND local_date < ?",
                (first_day, today_s),
            )
        }
        before = sorted(by_day.get(d, 0) for d in heard_days)
        if len(before) >= 7:
            usual = before[len(before) // 2]
            by = fmt.at(hour * 60)
            if usual >= USUAL_MIN and so_far >= BUSY * usual:
                out.append(
                    _day_story(
                        "busy",
                        "A busy day so far",
                        f"{fmt.count(so_far)} detections by {by}, where about {fmt.count(usual)} is usual "
                        "for this time of day.",
                        now_ms,
                    )
                )
            elif (
                usual >= USUAL_MIN
                and so_far <= QUIET * usual
                and hour >= 9
                and _listening_today(con, today_s, hour)
            ):
                out.append(
                    _day_story(
                        "quiet",
                        "Quieter than usual",
                        f"{fmt.count(so_far)} detections by {by}, where about {fmt.count(usual)} is usual "
                        "for this time of day. Rain or wind is often the reason.",
                        now_ms,
                    )
                )
    return out


def _listening_today(con: sqlite3.Connection, today: str, hour: int) -> bool:
    """Whether the station is known to have listened through most of today so far. Without a
    record of its listening there is no telling a quiet day from a day off, so: no."""
    seconds = con.execute(
        "SELECT sum(s) FROM (SELECT max(seconds) AS s FROM listening_hourly WHERE local_date = ? AND local_hour < ? "
        "GROUP BY local_hour)",
        (today, hour),
    ).fetchone()[0]
    return bool(seconds) and seconds >= 0.75 * hour * 3600


def _day_story(kind: str, title: str, body: str, now_ms: int) -> dict:
    """A story about the day rather than about a bird."""
    return {
        "kind": kind,
        "sci_name": None,
        "common_name": None,
        "title": title,
        "body": body,
        "utc_ms": now_ms,
        "event_id": None,
    }


def _story(kind: str, ev: sqlite3.Row, title: str, body: str) -> dict:
    return {
        "kind": kind,
        "sci_name": ev["sci_name"],
        "common_name": ev["common_name"],
        "title": title,
        "body": body,
        "utc_ms": ev["start_utc_ms"],
        "event_id": ev["id"],
    }


def _hm(ms: int, tz: ZoneInfo) -> str:
    """The time of day, written out for each reader when the story is shown (``wrennie.fmt``)."""
    return fmt.at_ms(ms, tz)


NIGHT_HOURS = "(21, 22, 23, 0, 1, 2, 3, 4)"


def _first_listening_date(con: sqlite3.Connection) -> str | None:
    return con.execute("SELECT min(local_date) FROM daily_species").fetchone()[0]


def _presence(dates: list[dt.date], today: dt.date) -> dict:
    """How a bird has turned up this past week, from the sorted dates it was heard on.

    Whether it is new here, back, or has gone quiet is Insights → Migration's call
    (GET /api/v2/movement), so every page says the same.
    """
    week_ago = today - dt.timedelta(days=6)
    return {"heard_today": dates[-1] == today, "days_last_7": sum(1 for d in dates if d >= week_ago)}


def night_species(con: sqlite3.Connection, today: dt.date) -> set[int]:
    """Birds heard mostly at night over the last year (the Insights snapshot keeps this set)."""
    return _night_species(con, (today - dt.timedelta(days=365)).isoformat())


def _is_night_bird(con: sqlite3.Connection, species_id: int, today: dt.date) -> bool:
    """Whether one bird is mostly heard at night: the same test as ``night_species``, for one bird."""
    night, total = con.execute(
        f"SELECT sum(CASE WHEN local_hour IN {NIGHT_HOURS} THEN events ELSE 0 END), sum(events) "
        "FROM hourly_species WHERE species_id = ? AND local_date >= ?",
        (species_id, (today - dt.timedelta(days=365)).isoformat()),
    ).fetchone()
    return bool(total and total >= 3 and night / total >= 0.6)


def _night_species(con: sqlite3.Connection, since: str) -> set[int]:
    """Species whose detections mostly fall between 9 PM and 5 AM."""
    rows = con.execute(
        f"""SELECT species_id, sum(CASE WHEN local_hour IN {NIGHT_HOURS} THEN events ELSE 0 END) AS night,
                   sum(events) AS total
            FROM hourly_species WHERE local_date >= ? GROUP BY species_id""",
        (since,),
    )
    return {r["species_id"] for r in rows if r["total"] >= 3 and r["night"] / r["total"] >= 0.6}


def _review_counts(con: sqlite3.Connection, species_id: int | None = None) -> dict[int, dict[str, int]]:
    """Per species, how many detections a person confirmed ("verified"), said were another bird or
    no bird ("rejected"), or said weren't a wild bird ("not_wild"); served by the events_reviewed
    index."""
    sql = (
        f"SELECT species_id, CASE WHEN {yes_sql()} THEN 'verified' WHEN instr(flags, 'not_wild') > 0 THEN 'not_wild' "
        "ELSE status END AS said, count(*) AS n FROM events WHERE status IN ('verified', 'rejected')"
    )
    args: tuple = ()
    if species_id is not None:
        sql += " AND species_id = ?"
        args = (species_id,)
    out: dict[int, dict[str, int]] = {}
    for r in con.execute(sql + " GROUP BY species_id, said", args):
        out.setdefault(r["species_id"], {})[r["said"]] = r["n"]
    return out


def _week_of_year(day: dt.date) -> int:
    return min(51, (day.timetuple().tm_yday - 1) // 7)


def species_list(
    con: sqlite3.Connection,
    tz: ZoneInfo,
    now_ms: int,
    *,
    sort: str = "recent",
    night: set[int] | None = None,
) -> dict:
    """The Birds page. ``night`` is the set of night birds when the caller has it (from the Insights
    snapshot); otherwise it is worked out here. Apart from the per-bird totals, everything here reads
    at most a year of daily rows, so the page stays quick however long the station has listened.
    ``confirmed`` says whether a person has said yes to the bird, or to a recording of it."""
    today = from_utc_ms(now_ms, tz).date()
    order = {
        "recent": "last_date DESC, last_ms DESC",
        "count": "events DESC",
        "name": "s.common_name COLLATE NOCASE",
    }
    rows = con.execute(
        f"""SELECT s.id, s.sci_name, s.common_name, min(d.local_date) AS first_date, max(d.local_date) AS last_date,
                   max(d.last_utc_ms) AS last_ms, count(*) AS days, sum(d.events) AS events,
                   max(d.max_conf) AS best, coalesce(p.favorite, 0) AS favorite
            FROM daily_species d JOIN species s ON s.id = d.species_id
            LEFT JOIN species_prefs p ON p.species_id = s.id
            WHERE s.kind = 'bird'
            GROUP BY s.id ORDER BY {order.get(sort, order["recent"])}"""
    ).fetchall()
    first_listening_s = _first_listening_date(con)
    year = today.year
    year_start = f"{year}-01-01"

    # This year's days heard, week by week, counted by SQLite (week 52's extra day or two join week 51).
    week = "min(51, CAST((julianday(local_date) - julianday(?)) / 7 AS INTEGER))"
    weekly: dict[int, list[int]] = {}
    for sid, w, n in con.execute(
        f"SELECT species_id, {week} AS w, count(*) FROM daily_species WHERE local_date >= ? AND local_date <= ? "
        "GROUP BY species_id, w",
        (year_start, year_start, f"{year}-12-31"),
    ):
        weekly.setdefault(sid, [0] * 52)[w] = n
    listening_weeks = [0] * 52
    for w, n in con.execute(
        f"SELECT {week} AS w, count(DISTINCT local_date) FROM daily_species WHERE local_date >= ? "
        "AND local_date <= ? GROUP BY w",
        (year_start, year_start, f"{year}-12-31"),
    ):
        listening_weeks[w] = n
    week_ago = (today - dt.timedelta(days=6)).isoformat()
    recent = {
        r[0]: r[1]
        for r in con.execute(
            "SELECT species_id, count(*) FROM daily_species WHERE local_date >= ? AND local_date <= ? "
            "GROUP BY species_id",
            (week_ago, today.isoformat()),
        )
    }

    if night is None:
        night = night_species(con, today)
    reviewed = _review_counts(con)
    verdicts = _verdicts(con)
    items = []
    for r in rows:
        sid = r["id"]
        items.append(
            {
                "species_id": sid,
                "sci_name": r["sci_name"],
                "common_name": r["common_name"],
                "first_date": r["first_date"],
                "last_date": r["last_date"],
                "last_utc_ms": r["last_ms"],
                "days": r["days"],
                "events": r["events"],
                "best_conf": round(r["best"], 4),
                "favorite": bool(r["favorite"]),
                "confirmed": verdicts.get(sid) == "here" or reviewed.get(sid, {}).get("verified", 0) > 0,
                "night": sid in night,
                "heard_today": r["last_date"] == today.isoformat(),
                "days_last_7": recent.get(sid, 0),
                "weeks": weekly.get(sid, [0] * 52),
            }
        )
    return {
        "total": len(items),
        "year": year,
        "today": today.isoformat(),
        "current_week": _week_of_year(today),
        "first_listening_date": first_listening_s,
        "listening_weeks": listening_weeks,
        "items": items,
    }


HEARD_PERIODS = {"24h": 1, "7d": 7, "30d": 30, "90d": 90, "1y": 365}  # in days
# The last 24 hours, counted from the detections themselves: it starts at the day's first detection
# by time and reads on from there, never the whole table.
HEARD_LAST_DAY = (
    "SELECT e.species_id, count(*) AS events, count(DISTINCT e.local_date) AS days, max(e.max_conf) AS best, "
    "min(e.start_utc_ms) AS first_ms, max(e.start_utc_ms) AS last_ms FROM events e INDEXED BY events_time "
    f"WHERE e.start_utc_ms >= ? AND e.status IN {COUNTED} GROUP BY e.species_id"
)


def birds_heard(con: sqlite3.Connection, tz: ZoneInfo, now_ms: int, period: str) -> dict:
    """What each bird did in a stretch of time ending now, for the Birds page: its detections, the
    days it was heard on, its clearest score, and when it was first and last heard in that stretch.
    The last 24 hours are counted from the detections themselves; longer stretches from the daily
    counts, in whole days ending today."""
    today = from_utc_ms(now_ms, tz).date()
    if period == "24h":
        since_ms = now_ms - 24 * 3_600_000
        first = from_utc_ms(since_ms, tz).date()
        rows = con.execute(HEARD_LAST_DAY, (since_ms,)).fetchall()
    else:
        first = today - dt.timedelta(days=HEARD_PERIODS[period] - 1)
        rows = con.execute(
            "SELECT species_id, sum(events) AS events, count(*) AS days, max(max_conf) AS best, "
            "min(first_utc_ms) AS first_ms, max(last_utc_ms) AS last_ms FROM daily_species "
            "WHERE local_date >= ? AND local_date <= ? GROUP BY species_id",
            (first.isoformat(), today.isoformat()),
        ).fetchall()
    return {
        "period": period,
        "first_date": first.isoformat(),
        "last_date": today.isoformat(),
        "birds": [
            {
                "species_id": r["species_id"],
                "events": r["events"],
                "days": r["days"],
                "best_conf": round(r["best"], 4),
                "first_utc_ms": r["first_ms"],
                "last_utc_ms": r["last_ms"],
            }
            for r in rows
        ],
    }


def species_detail(
    con: sqlite3.Connection,
    species_id: int,
    tz: ZoneInfo,
    now_ms: int,
    *,
    night: set[int] | None = None,
    gap_ms: int = VISIT_GAP_MS,
    evidence: Evidence | None = None,
) -> dict | None:
    """One bird's page. Its typical first song comes from the insights package (the API adds it)."""
    sp = con.execute("SELECT * FROM species WHERE id = ?", (species_id,)).fetchone()
    if sp is None:
        return None
    today = from_utc_ms(now_ms, tz).date()
    days = con.execute(
        "SELECT local_date, events, first_utc_ms FROM daily_species WHERE species_id = ? ORDER BY local_date",
        (species_id,),
    ).fetchall()
    first_listening_s = _first_listening_date(con)
    listening_days = con.execute("SELECT count(DISTINCT local_date) FROM daily_species").fetchone()[0]
    reviewed = _review_counts(con, species_id).get(species_id, {})
    verdict = (_verdicts(con, species_id)).get(species_id)
    since = (today - dt.timedelta(days=30)).isoformat()

    rhythm = [0] * 24
    for r in con.execute(
        "SELECT local_hour, sum(events) AS n FROM hourly_species WHERE species_id = ? AND local_date >= ? "
        "GROUP BY local_hour",
        (species_id, since),
    ):
        rhythm[r["local_hour"]] = r["n"]
    is_night = species_id in night if night is not None else _is_night_bird(con, species_id, today)

    ranking = [
        r["species_id"]
        for r in con.execute(
            "SELECT species_id, sum(events) AS n FROM daily_species WHERE local_date >= ? "
            "GROUP BY species_id ORDER BY n DESC",
            (since,),
        )
    ]
    todays = con.execute(
        f"SELECT id, start_utc_ms, end_utc_ms, max_conf FROM events WHERE species_id = ? AND local_date = ? "
        f"AND status IN {COUNTED}",
        (species_id, today.isoformat()),
    ).fetchall()
    # Your checks of this bird: each detection someone listened to, once, by the answer that stands.
    # A detection moved to another bird is a "no" for the bird the model named; one that wasn't a
    # wild bird, or was answered along with the rest of its visit, isn't a check of the model.
    verdicts = {
        r["verdict"]: r["n"]
        for r in con.execute(
            "SELECT r.verdict, count(*) AS n FROM reviews r JOIN events e ON e.id = r.event_id "
            f"WHERE coalesce(e.original_species_id, e.species_id) = ? AND {STANDING} "
            f"AND {LISTENED} AND r.reason IS NULL GROUP BY r.verdict",
            (species_id,),
        )
    }

    # Average detections per listening day, month by month, this year and last.
    years = (today.year, today.year - 1)
    frm = f"{years[1]}-01-01"
    heard = {
        r["ym"]: r["n"]
        for r in con.execute(
            "SELECT substr(local_date, 1, 7) AS ym, sum(events) AS n FROM daily_species "
            "WHERE species_id = ? AND local_date >= ? GROUP BY ym",
            (species_id, frm),
        )
    }
    listening = {
        r["ym"]: r["n"]
        for r in con.execute(
            "SELECT substr(local_date, 1, 7) AS ym, count(DISTINCT local_date) AS n FROM daily_species "
            "WHERE local_date >= ? GROUP BY ym",
            (frm,),
        )
    }
    monthly = {
        str(y): [
            round(heard.get(f"{y}-{m:02d}", 0) / listening[f"{y}-{m:02d}"], 1)
            if listening.get(f"{y}-{m:02d}")
            else None
            for m in range(1, 13)
        ]
        for y in years
    }

    # Its best recordings: pinned ones, then the most confident detections that kept a recording
    # (read down the bird's confidence index, so it stops at the first three found).
    best = []
    if con.execute("SELECT EXISTS (SELECT 1 FROM clips)").fetchone()[0]:
        best = con.execute(
            _EVENT_SELECT
            + f""" WHERE e.id IN (
                SELECT e2.id FROM events e2 INDEXED BY events_species_conf
                WHERE e2.species_id = ? AND e2.status IN {COUNTED}
                  AND EXISTS (SELECT 1 FROM clips c2 WHERE c2.event_id = e2.id)
                ORDER BY e2.max_conf DESC LIMIT 3)
              OR e.id IN (
                SELECT c3.event_id FROM clips c3 INDEXED BY clips_pinned JOIN events e3 ON e3.id = c3.event_id
                WHERE c3.pinned = 1 AND e3.species_id = ? AND e3.status IN {COUNTED})
            ORDER BY c.pinned DESC, e.max_conf DESC LIMIT 3""",
            (species_id, species_id),
        ).fetchall()
    calendar = {r["local_date"]: r["events"] for r in days if r["local_date"].startswith(str(today.year))}
    prefs = con.execute("SELECT * FROM species_prefs WHERE species_id = ?", (species_id,)).fetchone()
    notes = con.execute(
        "SELECT id, body, local_date, created_utc_ms FROM notes WHERE species_id = ? ORDER BY created_utc_ms DESC",
        (species_id,),
    ).fetchall()
    presence = _presence([dt.date.fromisoformat(r["local_date"]) for r in days], today) if days else None
    # Days heard only faintly: kept, but not counted.
    faint = con.execute(
        "SELECT local_date, count(*) AS n FROM events WHERE species_id = ? AND status = 'unconfirmed' "
        "AND local_date NOT IN (SELECT local_date FROM daily_species WHERE species_id = ?) "
        "GROUP BY local_date ORDER BY local_date",
        (species_id, species_id),
    ).fetchall()
    kept = con.execute(
        "SELECT count(*), coalesce(sum(bytes), 0), coalesce(sum(pinned), 0) FROM clips WHERE species_id = ?",
        (species_id,),
    ).fetchone()
    detections = con.execute("SELECT count(*) FROM events WHERE species_id = ?", (species_id,)).fetchone()[0]
    return {
        "species": {"species_id": sp["id"], "sci_name": sp["sci_name"], "common_name": sp["common_name"]},
        "today": today.isoformat(),
        "stats": {
            "first_date": days[0]["local_date"] if days else None,
            "last_date": days[-1]["local_date"] if days else None,
            "last_utc_ms": con.execute(
                "SELECT max(last_utc_ms) FROM daily_species WHERE species_id = ?", (species_id,)
            ).fetchone()[0],
            "days_heard": len(days),
            "days_listening": listening_days,
            "first_listening_date": first_listening_s,
            "events": sum(r["events"] for r in days),
            "verified_events": reviewed.get("verified", 0),
            "rejected_events": reviewed.get("rejected", 0),
            "rank_30d": ranking.index(species_id) + 1 if species_id in ranking else None,
            "events_today": len(todays),
            "visits_today": len(group_visits(todays, gap_ms)),
            "night": is_night,
            "reviews": {k: verdicts.get(k, 0) for k in ("yes", "no", "unsure")},
            "faint_days": len(faint),
            "faint_detections": sum(r["n"] for r in faint),
            "faint_last": faint[-1]["local_date"] if faint else None,
            "verdict": verdict,  # the owner's word on the whole species: here, not_here, unsure or None
            # A person has said yes: to the bird, or to a recording of it.
            "confirmed": verdict == "here" or reviewed.get("verified", 0) > 0,
            **_where_it_stands(con, species_id, bool(days), verdict, evidence),
            "recordings": kept[0],  # how many recordings of it are kept (the Recordings library has them all)
            "recording_bytes": kept[1],
            "recordings_pinned": kept[2],
            "detections": detections,  # every detection of it, counted or not (what "delete everything" removes)
        },
        "presence": presence,
        "calendar": {
            "year": today.year,
            "days": calendar,
            "faint": [r["local_date"] for r in faint if r["local_date"].startswith(str(today.year))],
        },
        "rhythm": rhythm,
        "monthly": monthly,
        "best_recordings": [event_dict(r) for r in best],
        # The bird BirdNET may be naming this one in place of, when there is one.
        "like": sound_alike(con, species_id),
        "prefs": dict(prefs)
        if prefs
        else {"favorite": 0, "alerts": "unusual", "rule": "auto", "min_conf": None, "score_past": 0},
        "notes": [dict(n) for n in notes],
    }


def _where_it_stands(
    con: sqlite3.Connection, species_id: int, counts: bool, verdict: str | None, evidence: Evidence | None
) -> dict:
    """Whether a bird counts, and if not, why (``standing``): "counts"; "never" (its owner said so);
    "dropped" (they said no to its recordings in Review); "waits" (heard clearly when it was only
    possible here: a yes makes it count); "aside" (heard clearly, when it was unlikely here);
    "under" (what was heard of it scored under its own score) or "faint" (never heard clearly). With it, on how many days it was heard clearly and not counted,
    and the last of them."""
    out = {"waits_days": 0, "waits_last": None}
    if verdict == "not_here":
        return {"standing": "never", **out}
    dropped = con.execute(
        "SELECT 1 FROM review_birds WHERE species_id = ? AND outcome = 'dropped'", (species_id,)
    ).fetchone()
    if dropped and verdict != "here":
        return {"standing": "dropped", **out}
    possible, aside, days, last = con.execute(
        f"SELECT max(instr(flags, '{POSSIBLE}') > 0), max(instr(flags, '{UNLIKELY}') > 0), "
        "count(DISTINCT local_date), max(local_date) FROM events INDEXED BY events_faint "
        f"WHERE species_id = ? AND status = 'unconfirmed' AND {_marked()} AND {strong_sql()}",
        (species_id, *(evidence or Evidence()).clear),
    ).fetchone()
    out = {"waits_days": days, "waits_last": last}
    if counts:
        return {"standing": "counts", **out}
    if possible or aside:
        return {"standing": "waits" if possible else "aside", **out}
    under = con.execute(
        "SELECT 1 FROM events INDEXED BY events_faint WHERE species_id = ? AND status = 'unconfirmed' "
        f"AND instr(flags, '{UNDER_SCORE}') > 0 LIMIT 1",
        (species_id,),
    ).fetchone()
    return {"standing": "under" if under else "faint", **out}


def strong_sql(alias: str = "") -> str:
    """SQL for "heard well enough to count": in enough windows, or once very surely, or counted on
    the BirdNET-Pi it came from, and not held back for its score. Takes the values of
    ``Evidence.clear``."""
    a = f"{alias}." if alias else ""
    return (
        f"(({a}hits >= ? OR {a}max_conf >= ? OR instr({a}flags, '{BIRDNETPI_WORD}') > 0) "
        f"AND instr({a}flags, '{UNDER_SCORE}') = 0)"
    )


def under_own_score(con: sqlite3.Connection, species_id: int) -> dict | None:
    """What was heard of a bird before it had a score of its own to count from, by that score: how
    many of the station's own detections nobody has answered are under it and still count
    (``under``), how many are held back for it (``held``), and whether some that came over from a
    BirdNET-Pi are under it (``imported``: those stay as they were counted there). None for a bird
    that counts from the station's score."""
    own = con.execute("SELECT min_conf FROM species_prefs WHERE species_id = ?", (species_id,)).fetchone()
    if own is None or own[0] is None:
        return None
    under, held, imported = con.execute(
        f"SELECT coalesce(sum(e.origin != 'import' AND e.status = 'confirmed' AND {UNDECIDED}), 0), "
        f"coalesce(sum(instr(e.flags, '{UNDER_SCORE}') > 0 AND e.status = 'unconfirmed'), 0), "
        "coalesce(max(e.origin = 'import' AND e.status = 'confirmed'), 0) "
        "FROM events e WHERE e.species_id = ? AND e.original_species_id IS NULL AND e.max_conf < ?",
        (species_id, own[0]),
    ).fetchone()
    return {"score": own[0], "under": under, "held": held, "imported": bool(imported)}


def day_journal(
    con: sqlite3.Connection,
    local_date: str,
    tz: ZoneInfo,
    *,
    latitude: float | None = None,
    longitude: float | None = None,
    gap_ms: int = VISIT_GAP_MS,
    sound_names: dict[str, str] | None = None,
) -> dict:
    day = dt.date.fromisoformat(local_date)
    start_ms, end_ms = day_bounds_utc_ms(day, tz)
    rows = con.execute(
        f"""SELECT e.id, e.species_id, e.start_utc_ms, e.end_utc_ms, e.max_conf, s.sci_name, s.common_name
            FROM events e CROSS JOIN species s ON s.id = e.species_id
            WHERE e.local_date = ? AND e.status IN {COUNTED} ORDER BY e.start_utc_ms""",
        (local_date,),
    ).fetchall()
    with_clips = {
        r[0]
        for r in con.execute(
            "SELECT DISTINCT c.event_id FROM clips c JOIN events e ON e.id = c.event_id WHERE e.local_date = ?",
            (local_date,),
        )
    }
    lanes: dict[int, dict] = {}
    for r in rows:
        lane = lanes.setdefault(
            r["species_id"],
            {
                "species_id": r["species_id"],
                "sci_name": r["sci_name"],
                "common_name": r["common_name"],
                "events": [],
                "first": r["start_utc_ms"],
            },
        )
        lane["events"].append(r)
    out_lanes = []
    for lane in sorted(lanes.values(), key=lambda lane: lane["first"]):
        out_lanes.append(
            {
                "species_id": lane["species_id"],
                "sci_name": lane["sci_name"],
                "common_name": lane["common_name"],
                "events": len(lane["events"]),
                "visits": group_visits(lane["events"], gap_ms, clip_ids=with_clips),
            }
        )
    weather = [
        dict(r)
        for r in con.execute(
            f"SELECT local_hour AS hour, temp_c, condition_code, is_day, wind_ms, {OPEN_METEO} "
            "FROM weather_hourly WHERE local_date = ? ORDER BY local_hour",
            (local_date,),
        )
    ]
    return {
        "local_date": local_date,
        "start_utc_ms": start_ms,
        "end_utc_ms": end_ms,
        "sun": sun_json(day, latitude, longitude, tz),
        "summary": {
            "species": len(lanes),
            "events": len(rows),
            "visits": sum(len(lane["visits"]) for lane in out_lanes),
            "first_utc_ms": rows[0]["start_utc_ms"] if rows else None,
            "last_utc_ms": rows[-1]["start_utc_ms"] if rows else None,
        },
        "lanes": out_lanes,
        "weather": weather,
        "sounds": other_sounds(con, local_date, sound_names),
    }


def other_sounds(con: sqlite3.Connection, local_date: str, names: dict[str, str] | None = None) -> list[dict]:
    """Sounds that aren't birds noted on one day (when the station is asked to note them), by kind:
    how many times, when first and last, and hour by hour. Most often first. ``names`` are the
    model's own for what it hears (BirdNET+ V3.0 names frogs, insects and mammals too, each by its
    species): a sound the app has no word of its own for is called by the model's."""
    names = names or {}
    kinds: dict[str, dict] = {}
    for label, hour, times, first, last, recorded in con.execute(
        "SELECT label, local_hour, count(*), min(start_utc_ms), max(end_utc_ms), count(clip_path) "
        "FROM other_sounds WHERE local_date = ? GROUP BY label, local_hour",
        (local_date,),
    ):
        kind = kinds.setdefault(
            label,
            {
                "label": label,
                "name": SOUND_NAMES.get(label) or names.get(label) or label,
                "times": 0,
                "first_utc_ms": first,
                "last_utc_ms": last,
                "hours": [0] * 24,
                # How many of each hour's have a recording to listen to (the clearest few are kept).
                "recorded": [0] * 24,
            },
        )
        kind["times"] += times
        kind["hours"][hour] = times
        kind["recorded"][hour] = recorded
        kind["first_utc_ms"] = min(kind["first_utc_ms"], first)
        kind["last_utc_ms"] = max(kind["last_utc_ms"], last)
    return sorted(kinds.values(), key=lambda k: (-k["times"], k["name"]))


def sounds_in_hour(
    con: sqlite3.Connection, local_date: str, label: str, hour: int, names: dict[str, str] | None = None
) -> dict:
    """One kind of sound that isn't a bird in one hour of one day: each time it was noted, the
    clearest first, with its recording where one was kept."""
    rows = con.execute(
        "SELECT id, start_utc_ms, end_utc_ms, max_conf, hits, clip_path, clip_ms FROM other_sounds "
        "WHERE local_date = ? AND label = ? AND local_hour = ? ORDER BY max_conf DESC, start_utc_ms",
        (local_date, label, hour),
    ).fetchall()
    return {
        "label": label,
        "name": SOUND_NAMES.get(label) or (names or {}).get(label) or label,
        "local_date": local_date,
        "hour": hour,
        "times": len(rows),
        "items": [
            {
                "id": row["id"],
                "start_utc_ms": row["start_utc_ms"],
                "end_utc_ms": row["end_utc_ms"],
                "max_conf": row["max_conf"],
                "hits": row["hits"],
                "clip": {"url": f"/api/v2/sounds/{row['id']}/clip", "duration_ms": row["clip_ms"]}
                if row["clip_path"]
                else None,
            }
            for row in rows
        ],
    }


def likely_here(con: sqlite3.Connection, sci_name: str, today: dt.date, lines: likely.Lines) -> dict | None:
    """How likely a bird is here this week and through the year, as whole numbers from 0 to 100, with
    where the station's lines are (``wrennie.likely``). None while the station doesn't know: it has
    no place set, the model hasn't run here yet, or the model doesn't know the bird."""
    now = likely.chance_on(con, sci_name, today)
    if now is None:
        return None
    return {
        "now": of_100(now),
        "week": birdnet_week(today),
        "year": [of_100(v) for v in likely.year(con, sci_name)],
        "counts_from": of_100(lines[0]),
        "aside_under": of_100(lines[1]),
    }


def of_100(chance: float) -> int:
    """A likelihood as the app says it: a whole number, rounded down, so that a bird a hair under a
    line is never shown on it."""
    return int(chance * 100 + 1e-6)


def expected_birds(con: sqlite3.Connection, today: dt.date) -> dict:
    """Every bird the location model gives any chance here this week, likeliest first, with whether
    it has been heard here: Settings shows from this what moving a line would do."""
    week = birdnet_week(today)
    heard = {
        r[0]
        for r in con.execute(
            "SELECT s.sci_name FROM species s WHERE EXISTS (SELECT 1 FROM daily_species d WHERE d.species_id = s.id)"
        )
    }
    items = [
        {
            "sci_name": r["sci_name"],
            "common_name": r["common_name"],
            "probability": r["probability"],
            "heard_here": r["sci_name"] in heard,
        }
        for r in con.execute(
            "SELECT sci_name, common_name, probability FROM expected_species WHERE week = ? "
            "ORDER BY probability DESC, common_name",
            (week,),
        )
    ]
    return {"available": bool(items), "week": week, "items": items}


ESTABLISHED_DAYS = 2  # days heard clearly before one clear detection is enough
# A bird that is unlikely here this week counts on its owner's word alone, and that word has a
# season: a yes reaches this many days either side of its day in the year, every year. (A Wood
# Thrush confirmed in June says nothing of one BirdNET names in December.)
SEASON_DAYS = 30
# The location model "knows when a bird is here" when it is likely here in some week of the year. Of
# a bird it never gives that much it knows no season, so its owner's yes holds all year.
SEASONAL_FROM = likely.LIKELY
# What applying a bird's standing does to its detections nobody has decided, by how many of each
# (``Repository.resettle``): counted now because the bird is known here, is on the list or is no
# longer said never to be here ("established", "restored"), or held back because it is said never to
# be here, or is no longer known here or on the list ("doubted", "withdrawn"); and, by the bird's own
# score, held back for being under it or given back ("under", "given_back").
RESETTLED = ("established", "doubted", "restored", "withdrawn", "under", "given_back")


class Standing(NamedTuple):
    """Where birds stand at this station (``species_standing``)."""

    established: set[int]  # known here: one clear detection is enough
    doubted: set[int]  # said never to be here, or dropped in Review: nothing of theirs counts
    allowed: set[int]  # said yes to around this time of year: counted though they are unlikely now
    listed: set[int]  # on the list: counted when they are only possible here


def _near(a: str, b: str) -> str:
    """SQL for "these two dates lie within ``SEASON_DAYS`` of each other in the year", whatever
    their years (a leap day is a day's error at most)."""
    days = f"(CAST(abs(julianday({a}) - julianday({b})) AS INTEGER) % 365)"
    return f"({days} <= {SEASON_DAYS} OR {days} >= {365 - SEASON_DAYS})"


def near_in_year(a: dt.date, b: dt.date) -> bool:
    """Whether two dates lie within ``SEASON_DAYS`` of each other in the year (``_near``, in Python)."""
    days = abs((a - b).days) % 365
    return days <= SEASON_DAYS or days >= 365 - SEASON_DAYS


_VERDICT_DAY = "date(sv.updated_utc_ms / 1000, 'unixepoch')"


def _seasonal(con: sqlite3.Connection, species_id: int | None = None) -> set[int]:
    """Birds the location model knows a time of year for here (``SEASONAL_FROM``)."""
    only, args = (" WHERE s.id = ?", (species_id,)) if species_id is not None else ("", ())
    return {
        r[0]
        for r in con.execute(
            "SELECT s.id FROM species s JOIN expected_species x ON x.sci_name = s.sci_name"
            f"{only} GROUP BY s.id HAVING max(x.probability) >= ?",
            (*args, SEASONAL_FROM),
        )
    }


def past_filter_sql(con: sqlite3.Connection, species_id: int) -> str:
    """SQL, for a row of ``events`` of this bird, for "its owner's word counts this detection
    though the bird was unlikely here then": they said yes to the bird around that time of year (to
    one of its detections, or of the bird itself), or at any time when the location model knows no
    season for it here. A bird nobody has said yes to is never let past, heard day after day though
    it may be (BirdNET can mishear the same sound every day)."""
    said_yes = (
        con.execute(
            "SELECT 1 FROM species_verdicts WHERE species_id = ? AND verdict = 'here'", (species_id,)
        ).fetchone()
        or con.execute(
            f"SELECT 1 FROM events WHERE species_id = ? AND {CONFIRMED} LIMIT 1", (species_id,)
        ).fetchone()
    )
    if said_yes is None:
        return "0"
    if species_id not in _seasonal(con, species_id):
        return "1"
    return (
        "(EXISTS (SELECT 1 FROM events v WHERE v.species_id = events.species_id "
        f"AND v.status IN ('verified', 'rejected') AND {yes_sql('v')} "
        f"AND {_near('v.local_date', 'events.local_date')}) "
        "OR EXISTS (SELECT 1 FROM species_verdicts sv WHERE sv.species_id = events.species_id "
        f"AND sv.verdict = 'here' AND {_near(_VERDICT_DAY, 'events.local_date')}))"
    )


def species_standing(
    con: sqlite3.Connection,
    species_id: int | None = None,
    *,
    today: dt.date | None = None,
    min_hits: int = MIN_HITS,
    single_hit_conf: float = SINGLE_HIT_CONF,
) -> Standing:
    """Which birds are known here, which their owner has said are never here, which of the unlikely
    ones they have said yes to for ``today`` (the day of the newest detection, unless given), and
    which are on the list.

    Known here ("established"): heard clearly on at least ``ESTABLISHED_DAYS`` days (detections
    counted only because the bird was known already don't count toward this, nor one a person said
    no to, nor one held back for how likely the bird was), or confirmed by its owner: a yes to one
    of its detections (one moved to it from another bird is that too), or "here" for the whole bird.
    On the list ("listed"): confirmed by its owner, or heard clearly at least once when it was
    likely here (``wrennie.likely``). Counted though unlikely now ("allowed"): confirmed by its owner
    around this time of year (``SEASON_DAYS``), or at any time when the location model knows no
    season for the bird here; being heard, however often and however clearly, does that for no bird.
    Never here ("doubted") is the owner's word, or their no to each recording Review played them; a
    no to one recording says nothing of the bird.
    """
    established: set[int] = set()
    doubted: set[int] = set()
    allowed: set[int] = set()
    listed: set[int] = set()
    confirmed: set[int] = set()
    only = " WHERE species_id = ?" if species_id is not None else ""
    args = () if species_id is None else (species_id,)
    verdicts = _verdicts(con, species_id)
    day = today or _newest_day(con)
    seasonal = _seasonal(con, species_id)
    held = f"({_marked()} AND status = 'unconfirmed')"
    clear = (min_hits, single_hit_conf)
    for sid, clear_days, yes, yes_now, when_likely in con.execute(
        f"SELECT species_id, count(DISTINCT CASE WHEN {_clear()} AND original_species_id IS NULL "
        f"AND NOT {held} THEN local_date END), sum({yes_sql()}), "
        f"sum({yes_sql()} AND {_near('local_date', repr(day.isoformat()))}), "
        f"max(status != 'rejected' AND original_species_id IS NULL AND NOT {_marked()} "
        f"AND ({_clear()} OR instr(flags, '{BIRDNETPI_WORD}') > 0)) "
        f"FROM events{only} GROUP BY species_id",
        (*clear, *clear, *args),
    ):
        word = verdicts.get(sid)
        if word == "not_here":
            continue  # (added below, heard or not)
        if when_likely:
            listed.add(sid)
        if word == "here" or yes:
            established.add(sid)
            confirmed.add(sid)
            if yes_now or sid not in seasonal:
                allowed.add(sid)
            continue
        if clear_days >= ESTABLISHED_DAYS:
            established.add(sid)
    said_here = dict(
        con.execute(
            f"SELECT sv.species_id, {_VERDICT_DAY} FROM species_verdicts sv WHERE sv.verdict = 'here'"
            + (" AND sv.species_id = ?" if species_id is not None else ""),
            args,
        ).fetchall()
    )
    for sid, word in verdicts.items():  # the owner's word on a bird, heard yet or not
        if word == "not_here":
            doubted.add(sid)
        elif word == "here":
            established.add(sid)
            confirmed.add(sid)
            said = said_here.get(sid)
            if sid not in seasonal or (said and near_in_year(dt.date.fromisoformat(said), day)):
                allowed.add(sid)
    dropped = con.execute(
        "SELECT species_id FROM review_birds WHERE outcome = 'dropped'"
        + (" AND species_id = ?" if species_id is not None else ""),
        args,
    )
    doubted |= {r[0] for r in dropped} - confirmed
    return Standing(established, doubted, allowed, (listed | confirmed) - doubted)


def _verdicts(con: sqlite3.Connection, species_id: int | None = None) -> dict[int, str]:
    """The owner's word on whole species ("here", "not_here", "unsure"), by species id."""
    only, args = (" WHERE species_id = ?", (species_id,)) if species_id is not None else ("", ())
    return dict(con.execute(f"SELECT species_id, verdict FROM species_verdicts{only}", args).fetchall())


def sound_alike(con: sqlite3.Connection, species_id: int) -> dict | None:
    """The bird BirdNET may be naming this one in place of (``wrennie.alike``): how often the two
    are named at the same moment (``times``, of ten) and the other's clearest recording, to
    compare with. None when it has none."""
    row = con.execute(
        "SELECT a.like_id, a.share, s.sci_name, s.common_name FROM sound_alikes a "
        "JOIN species s ON s.id = a.like_id WHERE a.species_id = ?",
        (species_id,),
    ).fetchone()
    if row is None:
        return None
    best = con.execute(
        _EVENT_SELECT
        + f""" WHERE e.id = (
            SELECT e2.id FROM events e2 INDEXED BY events_species_conf
            WHERE e2.species_id = ? AND e2.status IN {COUNTED}
              AND EXISTS (SELECT 1 FROM clips c2 WHERE c2.event_id = e2.id)
            ORDER BY e2.max_conf DESC, e2.id DESC LIMIT 1)""",
        (row["like_id"],),
    ).fetchone()
    return {
        "species_id": row["like_id"],
        "sci_name": row["sci_name"],
        "common_name": row["common_name"],
        "share": row["share"],
        "times": max(1, min(10, round(row["share"] * 10))),
        "recording": event_dict(best) if best else None,
    }


def _newest_day(con: sqlite3.Connection) -> dt.date:
    """The day of the station's newest detection (today, for a station that is listening)."""
    newest = con.execute("SELECT max(local_date) FROM events").fetchone()[0]
    return dt.date.fromisoformat(newest) if newest else dt.date.today()
