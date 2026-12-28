"""How likely each bird is here, week by week, and what that does to what the station hears.

BirdNET's location model (``models.birdnet3.GeoModel``) gives every bird a number from 0 to 1 for a
place and a week: higher, the more often people there report it then. (The app shows it as 0 to
100. It is not the chance that the bird is there.) The station keeps those numbers for its own
place (``expected_species``), and draws two lines through them (``settings.detection.lines``):

- from ``counts_from`` up, a bird is likely: it counts as soon as it is heard clearly, new or not;
- under ``aside_under`` it is unlikely: what is heard of it is set aside. It isn't counted, asked
  about or told of, however sure the sound was;
- between the two it is possible: it counts if it is on the station's list already (it has counted
  when it was likely, or a person has said yes to it), and otherwise waits for a person's yes.

A bird the location model expects nowhere within reach of the station (``NEAR_KM``) in any week of
the year is not listened for at all (``absent``): no detection, no recording. That is most of the
birds V3.0 can name: the birds of other parts of the world. One from a few states away is still
listened for, and set aside when it is heard: it could wander in.

Which side of the lines a detection falls is written on it (``events.flags``) as it is heard: the
week it was heard in is what matters, not today's. ``look_again`` does the same for everything
heard before, history brought over from BirdNET-Pi included, when the numbers change, and
``Repository.resettle`` then counts or holds back each bird's detections to match. The first line
is for birds new to the list: raising it leaves the ones on the list there, and lowering it counts
what waited between the two.

Some birds the older BirdNET knew as one are several now, and their old name went to only one of
them: "Setophaga petechia" was every Yellow Warbler and is the Mangrove Yellow Warbler of the
tropics now. Which one a station's bird is, is told by which lives there (``lives_here``).
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import math
import sqlite3
import time
from collections.abc import Set as AbstractSet
from typing import TYPE_CHECKING, Literal

from .timeutil import birdnet_week

if TYPE_CHECKING:
    from .settings import DataDir
    from .store import Repository

log = logging.getLogger("wrennie.likely")

Lines = tuple[float, float]  # (counts from, set aside under)

UNLIKELY = "out_of_range"  # the mark on a detection of a bird that was unlikely here that week
POSSIBLE = "less_likely"  # ... and of one that was possible
MARKS = (UNLIKELY, POSSIBLE)
LOOKED = "likely.looked"  # (meta) what everything heard was last gone through with
LIKELY = 0.5  # where the station draws the first line unless told otherwise
MOVED_FROM = 0.1  # a bird split from another takes over its history where it is at least this likely
# Where the location model expects fewer birds than this in a whole year, it knows too little to
# say which birds are never there (open sea, or far from anyone who reports birds).
LEAST_GUIDE = 30
# How far from the station a bird may be expected and still be listened for: about 1,500 miles. A
# bird that lives a few states away can wander in; one of another continent is the wind. (The app
# says the distance in words: Settings → Detection and a bird's own page.)
NEAR_KM = 2400
NEAR_RINGS = 18  # the places asked about lie on this many rings around the station,
NEAR_APART_KM = 145  # about this far from one another (no spot is 60 miles from the nearest),
NEAR_WEEKS = tuple(range(2, 49, 3))  # in sixteen weeks of the year, three apart


def mark(chance: float, lines: Lines) -> str:
    """The mark a detection gets of a bird this likely in the week it was heard ("" for none)."""
    counts_from, aside_under = lines
    if chance < aside_under:
        return UNLIKELY
    return POSSIBLE if chance < counts_from or counts_from >= 1 else ""


def marked(flags: str, now: str) -> str:
    """``flags`` (as ``events`` keeps them) with the mark ``now`` in place of any it had."""
    kept = [f for f in (flags or "").split(",") if f and f not in MARKS]
    return ",".join([now, *kept] if now else kept)


def week_sql(date: str) -> str:
    """SQL for the BirdNET week (1 to 48) of a date column, as ``timeutil.birdnet_week`` has it."""
    month, day = f"CAST(substr({date}, 6, 2) AS INTEGER)", f"CAST(substr({date}, 9, 2) AS INTEGER)"
    return f"(({month} - 1) * 4 + min(3, ({day} - 1) / 7) + 1)"


def known(con: sqlite3.Connection) -> bool:
    """Whether the station has its numbers (it has a place, and the location model has run)."""
    return con.execute("SELECT 1 FROM expected_species LIMIT 1").fetchone() is not None


def chance_on(con: sqlite3.Connection, sci_name: str, day: dt.date) -> float | None:
    """How likely a bird is here in the week ``day`` falls in. None when there is nothing to say:
    the station has no numbers yet, or the location model doesn't know the bird."""
    if con.execute("SELECT 1 FROM placed_species WHERE sci_name = ?", (sci_name,)).fetchone() is None:
        return None
    row = con.execute(
        "SELECT probability FROM expected_species WHERE week = ? AND sci_name = ?",
        (birdnet_week(day), sci_name),
    ).fetchone()
    return row[0] if row else 0.0


def year(con: sqlite3.Connection, sci_name: str) -> list[float]:
    """How likely a bird is here in each of the year's 48 weeks (0 where the model gives nothing)."""
    out = [0.0] * 48
    for week, chance in con.execute(
        "SELECT week, probability FROM expected_species WHERE sci_name = ?", (sci_name,)
    ):
        out[week - 1] = chance
    return out


def places_around(latitude: float, longitude: float) -> list[tuple[float, float]]:
    """Places on rings around a station, out to ``NEAR_KM`` and some ``NEAR_APART_KM`` from one
    another: where the location model is asked which birds it expects, to tell the birds of this
    part of the world from the rest. (Worked out on the station, and never sent anywhere.) Close
    enough together that a bird with a small range isn't missed between them: they were 71, with
    spots up to 250 miles from the nearest."""
    lat, lon = math.radians(latitude), math.radians(longitude)
    out = []
    for ring in range(1, NEAR_RINGS + 1):
        km = NEAR_KM * ring / NEAR_RINGS
        far = km / 6371.0
        count = max(6, round(2 * math.pi * km / NEAR_APART_KM))
        for k in range(count):
            bearing = 2 * math.pi * (k + 0.5 * (ring % 2)) / count  # (every other ring half a step round)
            lat2 = math.asin(
                math.sin(lat) * math.cos(far) + math.cos(lat) * math.sin(far) * math.cos(bearing)
            )
            lon2 = lon + math.atan2(
                math.sin(bearing) * math.sin(far) * math.cos(lat),
                math.cos(far) - math.sin(lat) * math.sin(lat2),
            )
            out.append((round(math.degrees(lat2), 3), round((math.degrees(lon2) + 540) % 360 - 180, 3)))
    return out


def absent(con: sqlite3.Connection) -> set[str]:
    """The birds a station doesn't listen for at all, where it leaves such birds out
    (``settings.detection.leaves_out``): those the location model knows, and expects nowhere within
    ``NEAR_KM`` of the station in any week of the year (``near_species`` has the ones it does).

    V3.0 names some twelve thousand birds from all the world, and most of what a station set aside
    was a bird of another continent, heard in the wind or in another bird. (In
    North America: a Tawny Owl, a Common Quail, an Australian Boobook.) They aren't filed; but a
    bird from a few states away, which could wander in, is still to be heard: hence the distance, where
    "never expected at the station itself" would have dropped those as well.

    Not among them: a bird its owner has said yes to (to a detection of it, or "It was here" of the
    bird), which counts however unlikely it is. A bird on a list of the owner's (Always allow,
    Listen only for) is the listener's own to keep (``detect.SpeciesFilter``). Empty until the
    station has worked out which birds are near, and where the location model expects too few
    birds to be a guide."""
    near = {r[0] for r in con.execute("SELECT sci_name FROM near_species")}
    if len(near) < LEAST_GUIDE:
        return set()
    known = {r[0] for r in con.execute("SELECT sci_name FROM placed_species")}
    from .store.queries import CONFIRMED_BIRDS

    vouched = {
        r[0]
        for r in con.execute(
            "SELECT s.sci_name FROM species s WHERE s.id IN "
            "(SELECT species_id FROM species_verdicts WHERE verdict = 'here') OR s.id IN "
            f"({CONFIRMED_BIRDS})"
        )
    }
    return known - near - vouched


def is_absent(con: sqlite3.Connection, sci_name: str) -> bool:
    """Whether one bird is among ``absent``, for its own page. (Most birds anyone opens are
    expected near here, or unknown to the location model: those are told at once, without reading
    the twelve thousand.)"""
    if con.execute("SELECT 1 FROM near_species WHERE sci_name = ?", (sci_name,)).fetchone():
        return False
    if not con.execute("SELECT 1 FROM placed_species WHERE sci_name = ?", (sci_name,)).fetchone():
        return False
    return sci_name in absent(con)


def lives_here(con: sqlite3.Connection) -> dict[str, str]:
    """For birds that were one to BirdNET 2.4 and are several now: the name V3.0 gives the old
    name's bird -> the one of them that lives here, where that is another. Empty until the station
    has its numbers."""
    from .models.birdnet3 import now_called, split

    families = {now_called(old): (now_called(old), *others) for old, others in split().items()}
    names = sorted({name for family in families.values() for name in family})
    best = dict(
        con.execute(
            "SELECT sci_name, max(probability) FROM expected_species WHERE sci_name IN "
            f"({','.join('?' * len(names))}) GROUP BY sci_name",
            names,
        ).fetchall()
    )
    out = {}
    for own, family in families.items():
        here = max(family, key=lambda name: best.get(name, 0.0))
        if here != own and best.get(here, 0.0) >= MOVED_FROM:
            out[own] = here
    return out


def move_split_birds(repo: Repository) -> int:
    """Give history brought over from BirdNET-Pi to the bird that lives here, where its old name is
    another's now, so it and what is heard from now on are one bird. Returns how many birds."""
    con = repo.con
    moved = 0
    for own, here in lives_here(con).items():
        row = con.execute(
            "SELECT id FROM species WHERE sci_name = ? AND EXISTS "
            "(SELECT 1 FROM events e WHERE e.species_id = species.id AND e.origin = 'import')",
            (own,),
        ).fetchone()
        name = con.execute(
            "SELECT common_name FROM expected_species WHERE sci_name = ? LIMIT 1", (here,)
        ).fetchone()
        if row is not None and repo.give_history(row[0], here, name[0] if name else None):
            log.info("the history of %s is %s's here", own, here)
            moved += 1
    return moved


def look_again(
    repo: Repository,
    lines: Lines,
    evidence: dict,
    *,
    judge: Literal["all", "history", "waiting"] = "all",
    birds: AbstractSet[int] | None = None,
) -> int:
    """Mark what was heard here by how likely its bird was in the week it was heard, and settle what
    that changes. ``judge`` is what can stop counting for being only possible then: anything (the
    numbers are new), history brought over (it just came), or nothing (the station moved its lines:
    the birds on the list stay, and what waits or is set aside is looked at again). A bird is done
    at a time, so listening and the app carry on meanwhile. ``birds``: only these (all, unless given).
    Returns how many birds changed."""
    con = repo.con
    if not known(con):
        return 0
    changed = move_split_birds(repo)
    chances: dict[str, dict[int, float]] = {}
    for week, sci, chance in con.execute("SELECT week, sci_name, probability FROM expected_species"):
        chances.setdefault(sci, {})[week] = chance
    placed = {r[0] for r in con.execute("SELECT sci_name FROM placed_species")}
    # Birds the station is told to count however unlikely they are.
    always = {
        r[0] for r in con.execute("SELECT species_id FROM species_prefs WHERE rule IN ('always', 'only')")
    }
    owed = repo.unsettled()  # (the station restarted while one was gone through)
    counts_from, aside_under = lines
    first = min(counts_from, LIKELY)  # what went before isn't held to a stricter line than usual
    week = week_sql("local_date")
    for species_id, sci in con.execute(
        "SELECT id, sci_name FROM species WHERE kind = 'bird' ORDER BY id"
    ).fetchall():
        if birds is not None and species_id not in birds | owed:
            continue
        free = species_id in always or sci not in placed
        here = chances.get(sci, {})
        moves = []
        for w, flags, imported in con.execute(
            f"SELECT {week} AS week, flags, origin = 'import' AS imported FROM events "
            "WHERE species_id = ? GROUP BY week, flags, imported",
            (species_id,),
        ).fetchall():
            had = next((f for f in (flags or "").split(",") if f in MARKS), "")
            chance = here.get(w, 0.0)
            now = "" if free else mark(chance, lines)
            if (
                now == POSSIBLE
                and not had
                and not (chance < first and (judge == "all" or (judge == "history" and imported)))
            ):
                now = ""  # it counted when it was heard: it still does
            if now != had:
                moves.append((w, flags, marked(flags, now), bool(imported)))
        if moves or species_id in owed:
            repo.remark(species_id, moves, **evidence)
            changed += 1
    return changed


def run(data: DataDir) -> str:
    """The background job: go through what was heard again when the numbers it was judged by, or the
    station's lines, have changed since the last time."""
    from .jobs.runner import poke
    from .store import Repository, connect
    from .store.repo import INSIGHTS_BASIS, STANDING_RULES, STANDING_RULES_NOW

    settings = data.load()
    con = connect(data.db_path)
    try:
        repo = Repository(con)
        if repo.get_meta(STANDING_RULES) != STANDING_RULES_NOW:  # an earlier version's rules, once
            birds = repo.reapply_standing(**settings.detection.evidence)
            if birds:
                log.info("settled the detections of %d birds by this version's rules", birds)
                poke(con, "snapshot", round(time.time() * 1000))
        days = repo.count_once()
        if days:
            log.info(
                "detections moved to a bird that had its own at that moment count once now: %d days", days
            )
            poke(con, "snapshot", round(time.time() * 1000))
        numbers = repo.get_meta("expected.key")
        if not numbers or not known(con):
            return "the station doesn't know yet which birds are likely here"
        always = [
            r[0]
            for r in con.execute(
                "SELECT species_id FROM species_prefs WHERE rule IN ('always', 'only') ORDER BY species_id"
            )
        ]
        now = {"numbers": numbers, "lines": list(settings.detection.lines), "always": always}
        before = json.loads(repo.get_meta(LOOKED) or "{}")
        if before == now and not repo.unsettled():
            return "nothing has changed"
        began = time.monotonic()
        judge = "waiting" if before.get("numbers") == numbers else "all"
        changed = look_again(repo, settings.detection.lines, settings.detection.evidence, judge=judge)
        repo.set_meta(LOOKED, json.dumps(now))
        if changed:
            repo.bump_meta(INSIGHTS_BASIS)
            poke(con, "snapshot", round(time.time() * 1000))
    finally:
        con.close()
    return f"looked through what was heard in {time.monotonic() - began:.1f} s: {changed} birds changed"
