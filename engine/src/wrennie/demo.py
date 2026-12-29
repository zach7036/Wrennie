"""A demo station, "Maple Lane", with a year of plausible history and playable clips.

It exists so the app can be built and shown without a microphone. Fifteen eastern-US species
follow real seasons: residents all year, White-throated Sparrows and Red-breasted Nuthatches
in winter, Gray Catbirds in summer, kinglets and Swainson's Thrushes passing through in spring
and fall. Song swells in spring, rain quiets the yard, wind hides birds from the microphone,
and the station itself has two outages. "Today" holds the moments the design prototype shows:
a first-ever bird, a sparrow back for the winter, a nuthatch back after 19 days and a big night
of thrush flight calls. Review has something of everything to ask: a Pileated Woodpecker that
waits for a yes, being less usual here; three birds new to the list to confirm, one of them a
Purple Finch that BirdNET names beside the House Finch day after day; and two birds that were
heard in summer, whose recordings are gone. Two more, unlikely here, are set aside.

The seasons are anchored to the day the demo is created, so the story reads the same whenever
it is seeded (the dates in the comments assume September 28).
"""

from __future__ import annotations

import datetime as dt
import json
import math
import shutil
from dataclasses import dataclass

import numpy as np

from . import __version__, alike, soundcheck
from .auth import AuthStore
from .clips import SOUNDS, ClipStore
from .likely import POSSIBLE, UNLIKELY
from .models.base import ModelInfo
from .settings import DataDir, Detection, Location, Review, Settings
from .songs import SPECIES_PATTERN, render_song
from .store import Repository, connect, migrate
from .store.repo import STANDING_RULES, STANDING_RULES_NOW
from .sun import sun_times
from .timeutil import birdnet_week, local_stamp, now_utc_ms, to_utc_ms, zone

DEMO_LOCATION = Location(latitude=38.63, longitude=-90.2, timezone="America/Chicago")


@dataclass(frozen=True)
class Profile:
    sci: str
    common: str
    presence: float  # chance of being heard on a day when in season
    visits: tuple[int, int]
    dawn_weight: float  # how strongly activity concentrates after sunrise
    night: bool = False
    dawn_start: float = 55.0  # typical first song, minutes after sunrise (negative: before)


PROFILES = [
    Profile("Cardinalis cardinalis", "Northern Cardinal", 0.99, (5, 8), 0.8, dawn_start=-22),
    Profile("Thryothorus ludovicianus", "Carolina Wren", 0.97, (5, 9), 0.5, dawn_start=-8),
    Profile("Cyanocitta cristata", "Blue Jay", 0.92, (3, 7), 0.4),
    Profile("Baeolophus bicolor", "Tufted Titmouse", 0.9, (3, 7), 0.5),
    Profile("Poecile carolinensis", "Carolina Chickadee", 0.88, (3, 6), 0.4),
    Profile("Turdus migratorius", "American Robin", 0.8, (2, 5), 0.9, dawn_start=-34),
    Profile("Spinus tristis", "American Goldfinch", 0.7, (2, 5), 0.3),
    Profile("Haemorhous mexicanus", "House Finch", 0.6, (2, 4), 0.3),
    Profile("Dumetella carolinensis", "Gray Catbird", 0.75, (1, 3), 0.5),
    Profile("Regulus calendula", "Ruby-crowned Kinglet", 0.8, (1, 3), 0.4),
    Profile("Sitta canadensis", "Red-breasted Nuthatch", 0.35, (1, 2), 0.3),
    Profile("Zonotrichia albicollis", "White-throated Sparrow", 0.9, (1, 3), 0.7, dawn_start=-12),
    Profile("Catharus ustulatus", "Swainson’s Thrush", 0.9, (0, 0), 0.0, night=True),
    Profile("Strix varia", "Barred Owl", 0.25, (1, 1), 0.0, night=True),
]
BY_SCI = {p.sci: p for p in PROFILES}

# Rare visitors: (sci, common, days ago, hh, mm, hits, confidence, verified by the user)
RARITIES = [
    ("Melanerpes erythrocephalus", "Red-headed Woodpecker", 219, 9, 12, 6, 0.93, True),
    ("Melanerpes erythrocephalus", "Red-headed Woodpecker", 218, 8, 47, 4, 0.9, True),
    # New to the list, heard on one day and not since: Review offers it to be confirmed.
    ("Contopus cooperi", "Olive-sided Flycatcher", 9, 6, 55, 2, 0.81, False),
]
# The demo station's account (name, password). The station is make-believe, and so is this.
DEMO_LOGIN = ("demo", "maple-lane")

# A first for the station, heard this morning: (sci, common, hh, mm, hits, confidence)
FIRST_EVER = ("Coccothraustes vespertinus", "Evening Grosbeak", 8, 5, 4, 0.91)

# New to the list ten days ago and heard on four days since, each time a few seconds after a House
# Finch: the kind of bird BirdNET may be naming in place of another (``wrennie.alike``), which
# Review asks about as a bird, with its clearest recordings and the House Finch's to compare.
# (sci, common, the bird it is named beside, the days ago, times a day, confidence range)
MIX_UP = ("Haemorhous purpureus", "Purple Finch", "Haemorhous mexicanus", (10, 9, 8, 6), 7, (0.8, 0.95))

# Faint calls now and then, never clear enough to count or to ask about. (sci, common, days heard in
# the last 60, confidence range)
FAINT = [("Catharus guttatus", "Hermit Thrush", 9, (0.51, 0.68))]

# Clearly heard, and less usual here than a bird that counts by itself: it waits in Review for a
# yes. (sci, common, (days ago, hh, mm, hits, confidence)s)
WAITING = [
    (
        "Dryocopus pileatus",
        "Pileated Woodpecker",
        [
            (24, 9, 40, 2, 0.78),
            (17, 8, 12, 4, 0.86),
            (11, 10, 5, 2, 0.74),
            (6, 7, 58, 6, 0.93),
            (2, 9, 21, 3, 0.83),
        ],
    ),
]
# The same, months ago, with no recording left: their owner may know they have the bird.
LONG_AGO = [
    (
        "Chordeiles minor",
        "Common Nighthawk",
        [(71, 20, 31, 3, 0.88), (66, 20, 44, 2, 0.81), (63, 20, 25, 4, 0.9), (52, 20, 10, 2, 0.79)],
    ),
    ("Catharus fuscescens", "Veery", [(139, 6, 12, 2, 0.84), (138, 5, 58, 3, 0.87)]),
]
# Unlikely here at this time of year, however sure BirdNET was: set aside.
SET_ASIDE = [
    ("Passerina ciris", "Painted Bunting", [(6, 9, 12, 2, 0.81), (1, 8, 40, 3, 0.9)]),
    ("Limnothlypis swainsonii", "Swainson’s Warbler", [(3, 7, 33, 2, 0.83)]),
]

# A faint visit late yesterday afternoon: (hh, mm, confidence).
FAINT_VISIT = ("Spinus tristis", [(17, 42, 0.61), (17, 44, 0.66), (17, 47, 0.58)])
# Spot checks: this many counted detections picked from each of the last days, at random. Those
# older than two days are answered, and these (days ago, which pick) were found wrong.
SPOT_CHECKS = 3
SPOT_DAYS = 12
SPOT_WRONG = {(5, 0), (9, 1)}

# Past answers in Review, per species: (yes, no). The station's accuracy page reads them.
REVIEW_HISTORY = {
    "Cardinalis cardinalis": (18, 1),
    "Thryothorus ludovicianus": (12, 0),
    "Regulus calendula": (6, 2),
    "Haemorhous mexicanus": (5, 3),
    "Strix varia": (3, 1),
    "Sitta canadensis": (4, 0),
}


def _season(p: Profile, ago: int) -> float:
    """How present a species is ``ago`` days before today: 0 out of season, otherwise a factor."""
    sci = p.sci
    if sci == "Zonotrichia albicollis":  # winters here: back today; last winter Oct 3 to May 2
        return 1.0 if ago == 0 or 149 <= ago <= 360 else 0.0
    if (
        sci == "Regulus calendula"
    ):  # passes through: Sep 24 this fall; Apr 1 to May 8; Sep 26 to Nov 19 last fall
        if ago <= 4 or 143 <= ago <= 180 or 313 <= ago <= 367:
            return 1.0
        return 0.12 if 180 < ago < 313 else 0.0  # a few stay the winter
    if sci == "Sitta canadensis":  # irruptive: last winter Nov 5 to Mar 25; early this year Aug 20 to Sep 9
        return 1.0 if 19 <= ago <= 39 or 187 <= ago <= 327 else 0.0  # today's return is placed below
    if sci == "Dumetella carolinensis":  # summers here: since Apr 28; last year until Oct 4
        return 1.0 if ago <= 153 or 359 <= ago <= 516 else 0.0
    if sci == "Turdus migratorius":  # fewer in the depth of winter
        return 0.4 if 214 <= ago <= 300 else 1.0
    return 1.0


def _thrush_calls(ago: int, rng: np.random.Generator) -> int:
    """Swainson's Thrush flight calls on the night ending ``ago`` days ago: spring and fall passage."""
    for mid, width, peak, first, last in (
        (3, 12, 150, 0, 27),
        (134, 7, 110, 121, 147),
        (368, 10, 130, 355, 390),
    ):
        if first <= ago <= last:
            wave = math.exp(-(((ago - mid) / width) ** 2))
            return int(peak * wave * float(rng.lognormal(0, 0.45)) + rng.integers(4, 18))
    return 0


def _song_level(day: dt.date) -> float:
    """Birds sing most in spring, least in late-summer molt, with a small autumn revival."""
    doy = day.timetuple().tm_yday
    return (
        0.72
        + 0.6 * math.exp(-(((doy - 132) / 36) ** 2))
        - 0.12 * math.exp(-(((doy - 222) / 20) ** 2))
        + 0.12 * math.exp(-(((doy - 275) / 22) ** 2))
    )


@dataclass
class _Hour:
    temp_c: float
    code: int
    wind_ms: float
    is_day: int


def _weather(rng: np.random.Generator, day: dt.date, tz) -> list[_Hour]:
    """A St. Louis-like day: seasonal temperatures, rain on about a quarter of days, spring wind."""
    doy = day.timetuple().tm_yday
    mean = 13.0 + 12.5 * math.sin(2 * math.pi * (doy - 111) / 365) + float(rng.normal(0, 2.5))
    swing = float(rng.uniform(4, 7))
    windy = 1.0 + 0.5 * math.exp(-(((doy - 90) / 40) ** 2))
    rain_day = rng.random() < 0.26
    rain_from = int(rng.integers(0, 24))
    rain_hours = int(rng.integers(2, 8))
    sky = int(rng.choice([0, 0, 1, 1, 2, 3]))
    sun = sun_times(day, DEMO_LOCATION.latitude, DEMO_LOCATION.longitude, tz)
    hours = []
    for hour in range(24):
        warmth = math.cos((hour - 15) / 24 * 2 * math.pi)  # coolest before dawn, warmest mid-afternoon
        temp = mean + swing * warmth
        raining = rain_day and rain_from <= hour < rain_from + rain_hours
        code = (71 if temp < 0.5 else 61) if raining else sky
        middle = dt.datetime.combine(day, dt.time(hour, 30), tzinfo=tz)
        is_day = int(bool(sun.sunrise and sun.sunset and sun.sunrise <= middle < sun.sunset))
        wind = float(rng.gamma(2.0, 1.3)) * windy * (1.4 if raining else 1.0)
        hours.append(_Hour(round(temp, 1), code, round(wind, 1), is_day))
    return hours


def _hour(weather: list[_Hour], midnight_ms: int, ms: int) -> _Hour:
    return weather[min(23, max(0, (ms - midnight_ms) // 3_600_000))]


def _activity(w: _Hour) -> float:
    """How much of the usual song survives this hour's weather (and reaches the microphone)."""
    factor = 1.0
    if w.code >= 51:
        factor *= 0.35  # rain: birds sing less, and the patter masks what they do sing
    if w.wind_ms >= 6:
        factor *= 0.6  # wind: the microphone hears less
    if w.temp_c < 0:
        factor *= 0.7
    return factor


def _outages(today: dt.date, tz) -> list[tuple[int, int]]:
    """Two gaps in listening: an ice-storm power cut last winter and a short one this month."""

    def at(ago: int, hh: int) -> int:
        return to_utc_ms(dt.datetime.combine(today - dt.timedelta(days=ago), dt.time(hh), tzinfo=tz))

    return [(at(247, 13), at(245, 10)), (at(12, 13), at(12, 18))]


def seed_demo(
    data: DataDir,
    *,
    days: int = 400,
    now_ms: int | None = None,
    seed: int = 7,
    with_clips: bool = True,
    photos: bool = True,
) -> dict:
    """Create the demo station in ``data``. Refuses to touch a data folder that has real events.
    ``photos``: whether its birds' photos are fetched: on, as any station comes, every time it is
    made (False for tests, which never reach the internet)."""
    now_ms = now_ms or now_utc_ms()
    tz = zone(DEMO_LOCATION.timezone)
    con = connect(data.db_path)
    migrate(con, backup_dir=data.backups)
    repo = Repository(con)
    # Detections from the simulated microphone (``wrennie demo --live``) are demo data too.
    demo_sources = "SELECT id FROM sources WHERE kind = 'demo'"
    real = con.execute(
        f"SELECT count(*) FROM events WHERE origin != 'demo' AND source_id NOT IN ({demo_sources})"
    ).fetchone()[0]
    if real:
        raise RuntimeError("this data folder already holds real detections; use an empty folder for the demo")
    con.execute(f"DELETE FROM events WHERE origin = 'demo' OR source_id IN ({demo_sources})")
    con.execute(f"DELETE FROM listening_hourly WHERE source_id IN ({demo_sources})")
    # (Their recordings go with them: the folder holds nothing else.)
    shutil.rmtree(data.clips / SOUNDS, ignore_errors=True)
    con.execute(f"DELETE FROM other_sounds WHERE source_id IN ({demo_sources})")
    con.execute("DELETE FROM weather_hourly WHERE source = 'demo'")
    # What was said of whole birds went with the detections it was said of: a demo made afresh
    # asks its questions again.
    con.execute("DELETE FROM species_verdicts")
    con.execute("DELETE FROM review_birds")
    # So does what the simulated microphone last said of itself: a station seeded afresh hasn't
    # listened yet, and shouldn't look like one whose engine fell silent.
    con.execute("DELETE FROM meta WHERE key = 'engine.status'")
    # A demo made afresh goes back to how a demo starts, its birds' photos included: they are shown.
    settings = Settings(
        station_name="Maple Lane",
        location=DEMO_LOCATION,
        detection=Detection(model="fake", other_sounds=True),
        review=Review(spot_checks=SPOT_CHECKS),
        photos=photos,
        # Its weather is made up with its birds (they sing to it): the real weather at its place
        # would be written over that, so a demo asks for none.
        weather=False,
        # (Nothing runs in a demo: what the check would have found is made up, like the birds.)
        sound_check=True,
        demo=True,
    )
    data.save(settings)
    # The demo's data is made up, so its account is too: its sign-in page says how to get in.
    auth = AuthStore(con)
    if not auth.has_users():
        owner = auth.add_user(*DEMO_LOGIN, role="admin", display_name="Maple Lane", now_ms=now_ms)
        # (Its owner has had it for months: what Wrennie has to offer isn't news to them.)
        auth.set_told_of(owner, __version__, now_ms=now_ms)

    rng = np.random.default_rng(seed)
    source_id = repo.ensure_source("Demo microphone", "demo")
    model_id = repo.ensure_model(ModelInfo("demo", "1", 48000, 3.0))
    clips = ClipStore(data.clips) if with_clips else None
    today = dt.datetime.fromtimestamp(now_ms / 1000, tz).date()
    outages = _outages(today, tz)
    made = {"events": 0, "clips": 0}
    newest: dict[str, list[tuple[int, str]]] = {}
    by_species: dict[str, list[int]] = {}

    def listening(ms: int) -> bool:
        return ms < now_ms and not any(a <= ms < b for a, b in outages)

    def add(
        sci: str,
        common: str,
        start_ms: int,
        hits: int,
        conf: float,
        status: str = "confirmed",
        flags: str = "",
    ) -> int:
        species_id = repo.ensure_species(sci, common)
        stamp = local_stamp(start_ms, tz)
        length = 3000 + (hits - 1) * 1500
        event_id = repo.insert_event(
            species_id=species_id,
            source_id=source_id,
            model_id=model_id,
            start_ms=start_ms,
            end_ms=start_ms + length,
            stamp=stamp,
            max_conf=round(conf, 4),
            mean_conf=round(max(0.5, conf - rng.uniform(0.02, 0.12)), 4),
            hits=hits,
            best_offset_ms=int(rng.integers(0, max(1, length - 3000) + 1)),
            status=status,
            flags=flags,
            origin="demo",
        )
        made["events"] += 1
        newest.setdefault(sci, []).append((event_id, stamp.local_date))
        if status == "confirmed":
            by_species.setdefault(sci, []).append(event_id)
        return event_id

    with repo.transaction():
        for ago in range(days, -1, -1):
            day = today - dt.timedelta(days=ago)
            weather = _weather(rng, day, tz)
            _store_weather(con, day, weather)
            _store_listening(con, day, source_id, tz, outages, now_ms)
            sun = sun_times(day, DEMO_LOCATION.latitude, DEMO_LOCATION.longitude, tz)
            sunrise = sun.sunrise or dt.datetime.combine(day, dt.time(7), tzinfo=tz)
            sunset = sun.sunset or dt.datetime.combine(day, dt.time(19), tzinfo=tz)
            level = _song_level(day)
            midnight = dt.datetime.combine(day, dt.time(0), tzinfo=tz)
            midnight_ms = to_utc_ms(midnight)

            for p in PROFILES:
                season = _season(p, ago)
                if p.sci == "Catharus ustulatus":  # night flight calls, strongest at the peak of passage
                    calls = _thrush_calls(ago, rng)
                    if ago == 0:  # last night: a big night, well above the rest of the season
                        calls = max(calls * 2.4, 340)
                    for _ in range(int(calls)):
                        start = to_utc_ms(midnight + dt.timedelta(minutes=float(rng.uniform(0, 5.6 * 60))))
                        if listening(start) and rng.random() < _activity(_hour(weather, midnight_ms, start)):
                            add(
                                p.sci,
                                p.common,
                                start,
                                int(rng.integers(1, 3)),
                                float(rng.uniform(0.86, 0.95)),
                            )
                    continue
                if season == 0 or rng.random() > p.presence * season:
                    continue
                if p.sci == "Strix varia":
                    if ago == 0:
                        continue  # today's owl call is a review item, added below
                    start = to_utc_ms(
                        midnight
                        + dt.timedelta(hours=int(rng.integers(1, 5)), minutes=int(rng.integers(0, 60)))
                    )
                    if listening(start):
                        add(p.sci, p.common, start, int(rng.integers(2, 5)), float(rng.uniform(0.8, 0.93)))
                    continue
                n_visits = max(1, round(int(rng.integers(p.visits[0], p.visits[1] + 1)) * level))
                for v in range(n_visits):
                    if v == 0:  # the dawn song: each bird has its own start, relative to sunrise
                        when = sunrise + dt.timedelta(minutes=float(rng.normal(p.dawn_start, 14)))
                    elif rng.random() < p.dawn_weight:
                        when = sunrise + dt.timedelta(minutes=float(rng.normal(55, 55)))
                    else:
                        span = (sunset - sunrise).total_seconds() / 60
                        when = sunrise + dt.timedelta(minutes=float(rng.uniform(0, span)))
                    when = max(
                        sunrise - dt.timedelta(minutes=60), min(when, sunset + dt.timedelta(minutes=20))
                    )
                    if rng.random() > _activity(_hour(weather, midnight_ms, to_utc_ms(when))):
                        continue
                    for k in range(int(rng.integers(1, 5))):
                        start = to_utc_ms(when + dt.timedelta(minutes=k * float(rng.uniform(1.0, 3.5))))
                        if listening(start):
                            add(
                                p.sci,
                                p.common,
                                start,
                                int(rng.integers(2, 12)),
                                float(rng.uniform(0.74, 0.98)),
                            )

        for sci, common, ago, hh, mm, hits, conf, verified in RARITIES:
            if ago <= days:
                moment = to_utc_ms(
                    dt.datetime.combine(today - dt.timedelta(days=ago), dt.time(hh, mm), tzinfo=tz)
                )
                event_id = add(sci, common, moment, hits, conf)
                if verified:
                    repo.record_review(event_id, "yes", source="demo")

        # The moments the prototype shows, placed at their times on "today".
        def at(hh: int, mm: int) -> int:
            return to_utc_ms(dt.datetime.combine(today, dt.time(hh, mm), tzinfo=tz))

        sci, common, hh, mm, hits, conf = FIRST_EVER
        if at(hh, mm) < now_ms:
            add(sci, common, at(hh, mm), hits, conf)
        for sci, hh, mm, hits, conf, status in [
            ("Zonotrichia albicollis", 7, 48, 5, 0.89, "confirmed"),
            ("Sitta canadensis", 7, 56, 3, 0.86, "confirmed"),
            # (Single calls under the score a bird counts from.)
            ("Sitta canadensis", 8, 14, 1, 0.68, "unconfirmed"),
            ("Dumetella carolinensis", 7, 31, 1, 0.64, "unconfirmed"),
            ("Strix varia", 4, 12, 1, 0.58, "unconfirmed"),
            ("Cardinalis cardinalis", 6, 21, 8, 0.96, "confirmed"),
        ]:
            if at(hh, mm) < now_ms:
                add(sci, BY_SCI[sci].common, at(hh, mm), hits, conf, status)

        # Answers from past visits to Review, spread over each species' older detections.
        for sci, (yes, no) in REVIEW_HISTORY.items():
            pool = by_species.get(sci, [])[:-10]
            if len(pool) < yes + no:
                continue
            picks = rng.choice(len(pool), size=yes + no, replace=False)
            for i, pick in enumerate(picks):
                repo.record_review(pool[int(pick)], "yes" if i < yes else "no", source="demo")

        # Last, so every other detection comes out the same as before they were added.
        span = min(days, 60)
        for sci, common, heard, (lo, hi) in FAINT if span >= 1 else []:
            for ago in sorted(rng.choice(np.arange(1, span + 1), size=min(heard, span), replace=False)):
                when = dt.datetime.combine(today - dt.timedelta(days=int(ago)), dt.time(5, 30), tzinfo=tz)
                start = to_utc_ms(when + dt.timedelta(minutes=float(rng.uniform(0, 270))))
                if listening(start):
                    add(sci, common, start, 1, float(rng.uniform(lo, hi)), "unconfirmed", POSSIBLE)

        unheard: list[tuple[int, str, str]] = []  # held back, with a recording to play
        for birds, mark, kept in (
            (WAITING, POSSIBLE, True),
            (LONG_AGO, POSSIBLE, False),
            (SET_ASIDE, UNLIKELY, True),
        ):
            for sci, common, calls in birds:
                for ago, hh, mm, hits, conf in calls:
                    day = today - dt.timedelta(days=ago)
                    start = to_utc_ms(dt.datetime.combine(day, dt.time(hh, mm), tzinfo=tz))
                    if ago <= days and listening(start):
                        event_id = add(sci, common, start, hits, conf, "unconfirmed", mark)
                        if kept:
                            unheard.append((event_id, day.isoformat(), sci))

        _store_expected(repo, today)
        _store_sounds(repo, source_id, today, tz, listening, clips)

    def record(event_id: int, local_date: str, sci: str, pinned: bool = False) -> None:
        """Give a detection its recording (a synthesized song of the bird)."""
        key = SPECIES_PATTERN.get(sci)
        if clips is None or key is None:
            return
        if con.execute("SELECT 1 FROM clips WHERE event_id = ?", (event_id,)).fetchone():
            return
        rel, codec, size, duration = clips.save(event_id, local_date, render_song(key, seed=event_id), 48000)
        repo.add_clip(
            event_id,
            rel,
            codec=codec,
            sample_rate=48000,
            duration_ms=duration,
            size_bytes=size,
            start_offset_ms=-1500,
            pinned=pinned,
        )
        made["clips"] += 1

    for event_id, local_date, sci in unheard:
        record(event_id, local_date, sci)
    silent = {sci for sci, *_ in LONG_AGO}
    for sci, items in newest.items():
        for i, (event_id, local_date) in enumerate(items[-3:] if sci not in silent else []):
            record(event_id, local_date, sci, pinned=(i == 0 and sci == "Cardinalis cardinalis"))

    # After everything else, so every other detection comes out the same as before these were added.
    if days >= 1:
        sci, calls = FAINT_VISIT
        yesterday = today - dt.timedelta(days=1)
        for hh, mm, conf in calls:
            start = to_utc_ms(dt.datetime.combine(yesterday, dt.time(hh, mm), tzinfo=tz))
            if listening(start):
                record(
                    add(sci, BY_SCI[sci].common, start, 1, conf, "unconfirmed"), yesterday.isoformat(), sci
                )
    _store_spot_checks(repo, today, min(days, SPOT_DAYS), now_ms, record)

    # Last of all, and with dice of its own, so nothing above changes: the bird that may be a mix-up.
    sci, common, beside, agos, times, (lo, hi) = MIX_UP
    dice = np.random.default_rng(seed + 101)
    for ago in agos:
        if ago > days:
            continue
        day = today - dt.timedelta(days=ago)
        clearest: tuple[float, int] | None = None
        for n in range(times):
            start = to_utc_ms(dt.datetime.combine(day, dt.time(8 + n, int(dice.integers(0, 50))), tzinfo=tz))
            if not listening(start):
                continue
            if n not in (2, 5):  # (beside the House Finch about seven times in ten)
                add(
                    beside,
                    BY_SCI[beside].common,
                    start,
                    int(dice.integers(3, 8)),
                    float(dice.uniform(0.86, 0.97)),
                )
            conf = float(dice.uniform(lo, hi))
            event_id = add(sci, common, start + 5_000, int(dice.integers(2, 5)), conf)
            if clearest is None or conf > clearest[0]:
                clearest = (conf, event_id)
        if clearest is not None:
            record(clearest[1], day.isoformat(), sci)

    repo.rebuild_rollups()
    alike.refresh(con, now_ms)
    _store_sound_checks(con, now_ms)
    con.close()
    return made


def _store_sound_checks(con, now_ms: int) -> None:
    """What the sound check would have made of the recordings: a bird in most of them, and a dog, an
    engine or a siren in a few that nobody has said yes to."""
    import random

    con.execute("DELETE FROM sound_checks")
    rows = con.execute(
        "SELECT DISTINCT e.id, e.max_conf, e.status, s.sci_name FROM events e JOIN clips c ON c.event_id = e.id "
        "JOIN species s ON s.id = coalesce(e.original_species_id, e.species_id) ORDER BY e.id"
    ).fetchall()
    also = ("Baeolophus bicolor", "Cardinalis cardinalis", "Thryothorus ludovicianus", "Cyanocitta cristata")
    for event_id, conf, status, sci in rows:
        dice = random.Random(event_id)
        heard = {sci: round(conf, 3)}
        for other in dice.sample([name for name in also if name != sci], 2):
            heard[other] = round(conf * dice.uniform(0.15, 0.6), 3)
        birds = sorted(heard.items(), key=lambda b: -b[1])
        if status != "verified" and dice.random() < 0.14:
            other = dice.choice(("Canis familiaris", "Canis familiaris", "Engine", "Siren"))
            score = round(max(0.5, conf) + (1 - max(0.5, conf)) * dice.uniform(0.2, 0.8), 3)
        else:
            other, score = "Canis familiaris", round(dice.uniform(0.0, 0.05), 3)
        con.execute(
            "INSERT INTO sound_checks (event_id, checked_utc_ms, at_ms, bird, other, other_score, birds) "
            "VALUES (?, ?, 0, ?, ?, ?, ?)",
            (event_id, now_ms, round(conf, 3), other, score, json.dumps(birds)),
        )
    soundcheck.relabel(con, now_ms=now_ms, force=True)


def _store_spot_checks(repo: Repository, today: dt.date, days: int, now_ms: int, record) -> None:
    """Spot checks from each of the last ``days`` days: a few of the day's counted detections,
    picked at random and given a recording. The older ones are answered already (nearly all were
    right), so Station accuracy can say how often the station is; the last two days' are still to check."""
    import random

    con = repo.con
    for ago in range(days, 0, -1):
        day = (today - dt.timedelta(days=ago)).isoformat()
        pool = con.execute(
            "SELECT e.id, s.sci_name FROM events e JOIN species s ON s.id = e.species_id "
            "WHERE e.local_date = ? AND e.status = 'confirmed' AND e.origin = 'demo' "
            "AND NOT EXISTS (SELECT 1 FROM reviews r WHERE r.event_id = e.id) ORDER BY e.id",
            (day,),
        ).fetchall()
        pool = [(event_id, sci) for event_id, sci in pool if sci in SPECIES_PATTERN]
        picks = random.Random(1000 + ago).sample(pool, min(SPOT_CHECKS, len(pool)))
        for n, (event_id, sci) in enumerate(picks):
            con.execute(
                "INSERT OR IGNORE INTO spot_checks (event_id, local_date, day_total, picked_utc_ms) "
                "VALUES (?, ?, ?, ?)",
                (event_id, day, len(pool), now_ms),
            )
            record(event_id, day, sci)
            if ago > 2:
                repo.record_review(event_id, "no" if (ago, n) in SPOT_WRONG else "yes", source="demo")


def render_sound(label: str, seed: int = 0, sample_rate: int = 48000, seconds: float = 5.0) -> np.ndarray:
    """A sound that isn't a bird, drawn roughly: a dog's barks, a siren's rise and fall, an engine's
    drone. Enough to tell them apart by ear, for the demo station."""
    rng = np.random.default_rng(seed)
    n = round(seconds * sample_rate)
    t = np.arange(n) / sample_rate
    out = 0.004 * rng.standard_normal(n)
    if label == "Dog":
        for k in range(int(rng.integers(3, 6))):
            at = 0.6 + k * float(rng.uniform(0.55, 0.8))
            length = float(rng.uniform(0.14, 0.22))
            on = (t >= at) & (t < at + length)
            u = (t[on] - at) / length
            pitch = 420 + 260 * np.exp(-5 * u)
            phase = 2 * np.pi * np.cumsum(pitch) / sample_rate
            bark = np.sin(phase) + 0.5 * np.sin(2 * phase) + 0.3 * np.sin(3 * phase)
            out[on] += 0.3 * np.sin(np.pi * u) ** 0.6 * bark * (1 + 0.4 * rng.standard_normal(on.sum()) * 0.3)
    elif label == "Siren":
        pitch = 900 + 350 * np.sin(2 * np.pi * 0.45 * t)
        phase = 2 * np.pi * np.cumsum(pitch) / sample_rate
        swell = np.minimum(1.0, np.minimum(t, seconds - t) / 1.2)
        out += 0.2 * swell * (np.sin(phase) + 0.3 * np.sin(2 * phase))
    else:  # an engine, a mower: a low drone that throbs
        drone = sum(np.sin(2 * np.pi * 62 * h * t + rng.uniform(0, 6)) / h for h in range(1, 9))
        throb = 1 + 0.35 * np.sin(2 * np.pi * 15.5 * t)
        rattle = np.convolve(rng.standard_normal(n), np.ones(24) / 24, mode="same")
        out += 0.09 * throb * drone + 0.25 * rattle
    return np.clip(out, -1.0, 1.0).astype(np.float32)


def _store_sounds(
    repo: Repository, source_id: int, today: dt.date, tz, listening, clips: ClipStore | None = None
) -> None:
    """Sounds that aren't birds, for the last fortnight: a dog down the road morning and evening,
    the odd siren, a mower at the weekend. The clearest three of each kind in each hour keep a
    recording, as on a station that hears them."""
    rng = np.random.default_rng(23)  # its own, so every detection comes out the same as before
    noted: dict[tuple[str, str, int], list[tuple[float, int]]] = {}
    for ago in range(14, -1, -1):
        day = today - dt.timedelta(days=ago)
        heard: list[tuple[str, float]] = [
            ("Dog", float(rng.choice([7.2, 8.1, 17.5, 18.4, 19.1]) + rng.uniform(-0.4, 0.4)))
            for _ in range(int(rng.integers(2, 7)))
        ]
        if rng.random() < 0.35:
            heard.append(("Siren", float(rng.uniform(9, 21))))
        if day.weekday() >= 5:
            heard += [("Engine", 14 + float(rng.uniform(0, 1.2))) for _ in range(int(rng.integers(3, 9)))]
        for label, hour in sorted(heard, key=lambda h: h[1]):
            start = to_utc_ms(dt.datetime.combine(day, dt.time(0), tzinfo=tz) + dt.timedelta(hours=hour))
            length = int(rng.integers(3, 20)) * 1000
            if listening(start):
                stamp = local_stamp(start, tz)
                conf = round(float(rng.uniform(0.75, 0.99)), 3)
                sound_id = repo.add_other_sound(
                    label,
                    source_id=source_id,
                    start_ms=start,
                    end_ms=start + length,
                    stamp=stamp,
                    max_conf=conf,
                    hits=int(rng.integers(2, 8)),
                )
                noted.setdefault((label, stamp.local_date, stamp.local_hour), []).append((conf, sound_id))
    if clips is None:
        return
    for (label, local_date, _hour), heard_then in noted.items():
        for _conf, sound_id in sorted(heard_then, reverse=True)[:3]:
            rel, codec, size, duration = clips.save_sound(
                sound_id, local_date, render_sound(label, seed=sound_id), 48000
            )
            repo.set_sound_recording(sound_id, rel, codec=codec, duration_ms=duration, size_bytes=size)


def _store_weather(con, day: dt.date, hours: list[_Hour]) -> None:
    con.executemany(
        "INSERT OR REPLACE INTO weather_hourly (local_date, local_hour, temp_c, condition_code, is_day, wind_ms, "
        "source) VALUES (?, ?, ?, ?, ?, ?, 'demo')",
        [(day.isoformat(), h, w.temp_c, w.code, w.is_day, w.wind_ms) for h, w in enumerate(hours)],
    )


def _store_listening(
    con, day: dt.date, source_id: int, tz, outages: list[tuple[int, int]], now_ms: int
) -> None:
    """Seconds the demo microphone was listening in each hour: all of it, except outages and the future."""
    rows = []
    for hour in range(24):
        start = to_utc_ms(dt.datetime.combine(day, dt.time(hour), tzinfo=tz))
        end = min(start + 3_600_000, now_ms)
        seconds = max(0, end - start)
        for a, b in outages:
            seconds -= max(0, min(end, b) - max(start, a))
        if seconds > 0:
            rows.append((day.isoformat(), hour, source_id, round(seconds / 1000, 1)))
    con.executemany(
        "INSERT OR REPLACE INTO listening_hourly (local_date, local_hour, source_id, seconds) VALUES (?, ?, ?, ?)",
        rows,
    )


# How often each bird is reported near St. Louis through the year, as BirdNET's location model would
# say it (``wrennie.likely``): its name, its best, and the weeks of the year (BirdNET's 48) it peaks
# in, each with how wide the peak is. A bird without a peak is here all year.
_EVER = ()
EXPECTED = [
    ("Cardinalis cardinalis", "Northern Cardinal", 0.97, _EVER),
    ("Thryothorus ludovicianus", "Carolina Wren", 0.92, _EVER),
    ("Cyanocitta cristata", "Blue Jay", 0.94, _EVER),
    ("Baeolophus bicolor", "Tufted Titmouse", 0.9, _EVER),
    ("Poecile carolinensis", "Carolina Chickadee", 0.9, _EVER),
    ("Turdus migratorius", "American Robin", 0.93, _EVER),
    ("Spinus tristis", "American Goldfinch", 0.88, _EVER),
    ("Haemorhous mexicanus", "House Finch", 0.84, _EVER),
    ("Strix varia", "Barred Owl", 0.58, _EVER),
    ("Melanerpes erythrocephalus", "Red-headed Woodpecker", 0.54, _EVER),
    ("Zonotrichia albicollis", "White-throated Sparrow", 0.94, ((45, 10), (12, 7))),
    ("Regulus calendula", "Ruby-crowned Kinglet", 0.86, ((39, 5), (14, 5))),
    ("Dumetella carolinensis", "Gray Catbird", 0.88, ((19, 6), (31, 9))),
    ("Sitta canadensis", "Red-breasted Nuthatch", 0.72, ((39, 9), (6, 7))),
    ("Catharus ustulatus", "Swainson’s Thrush", 0.84, ((18, 4), (35, 5))),
    ("Haemorhous purpureus", "Purple Finch", 0.64, ((38, 9), (10, 7))),
    ("Contopus cooperi", "Olive-sided Flycatcher", 0.55, ((19, 2), (34, 4))),
    ("Coccothraustes vespertinus", "Evening Grosbeak", 0.56, ((38, 8),)),
    # Not heard here, or not lately: what to listen for.
    ("Junco hyemalis", "Dark-eyed Junco", 0.95, ((45, 9), (4, 9))),
    ("Setophaga coronata", "Yellow-rumped Warbler", 0.87, ((39, 3), (15, 4))),
    ("Passerella iliaca", "Fox Sparrow", 0.63, ((41, 3), (11, 3))),
    ("Certhia americana", "Brown Creeper", 0.66, ((42, 6), (11, 5))),
    ("Dryobates pubescens", "Downy Woodpecker", 0.9, _EVER),
    ("Melanerpes carolinus", "Red-bellied Woodpecker", 0.91, _EVER),
    ("Zenaida macroura", "Mourning Dove", 0.89, _EVER),
    ("Sitta carolinensis", "White-breasted Nuthatch", 0.8, _EVER),
    ("Melospiza melodia", "Song Sparrow", 0.77, _EVER),
    ("Mimus polyglottos", "Northern Mockingbird", 0.67, _EVER),
    ("Pipilo erythrophthalmus", "Eastern Towhee", 0.62, _EVER),
    ("Spizella passerina", "Chipping Sparrow", 0.82, ((24, 11),)),
    ("Troglodytes aedon", "House Wren", 0.78, ((24, 10),)),
    ("Sayornis phoebe", "Eastern Phoebe", 0.7, ((24, 14),)),
    # Less usual: one of these waits for a yes.
    ("Catharus guttatus", "Hermit Thrush", 0.46, ((41, 5), (14, 5))),
    ("Dryocopus pileatus", "Pileated Woodpecker", 0.34, _EVER),
    ("Bombycilla cedrorum", "Cedar Waxwing", 0.42, _EVER),
    ("Chordeiles minor", "Common Nighthawk", 0.45, ((27, 8),)),
    ("Catharus fuscescens", "Veery", 0.36, ((18, 4),)),
    ("Spinus pinus", "Pine Siskin", 0.24, ((44, 8), (8, 8))),
    ("Corvus ossifragus", "Fish Crow", 0.19, _EVER),
    # Unlikely: what is heard of these is set aside.
    ("Passerina ciris", "Painted Bunting", 0.08, ((22, 14),)),
    ("Limnothlypis swainsonii", "Swainson’s Warbler", 0.07, ((20, 14),)),
    ("Antrostomus vociferus", "Eastern Whip-poor-will", 0.09, ((22, 9),)),
    ("Setophaga cerulea", "Cerulean Warbler", 0.07, ((19, 5),)),
    ("Tyto alba", "Barn Owl", 0.04, _EVER),
    ("Loxia curvirostra", "Red Crossbill", 0.03, _EVER),
]
STORY_WEEK = birdnet_week(dt.date(2026, 9, 28))  # the week "today" is, as the table above has it


def _expected(best: float, peaks: tuple[tuple[int, int], ...], week: int) -> float:
    """How likely a bird is here in one of the year's 48 weeks."""
    if not peaks:
        return best * (0.96 + 0.04 * math.cos((week - 18) / 48 * 2 * math.pi))
    away = [(min(abs(week - middle), 48 - abs(week - middle)) / width) ** 2 for middle, width in peaks]
    return best * max(math.exp(-a) for a in away)


def _store_expected(repo: Repository, today: dt.date) -> None:
    shift = birdnet_week(today) - STORY_WEEK  # (the story reads the same whatever today's date is)
    rows = []
    for sci, common, best, peaks in EXPECTED:
        for week in range(1, 49):
            chance = round(_expected(best, peaks, week), 3)
            if chance >= 0.01:
                rows.append(((week - 1 + shift) % 48 + 1, sci, common, chance))
    repo.replace_expected(rows)
    repo.set_meta("expected.key", "demo")
    # The demo's birds stand as they are made up here: nothing in it is from an earlier version of
    # Wrennie, to be settled afresh by this one's rules when the station starts.
    repo.set_meta(STANDING_RULES, STANDING_RULES_NOW)
