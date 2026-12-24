"""The tip about a bird that is often wrong: give just that bird a higher score.

The BirdNET model takes some noises for birds, and at one station it is often the same few birds
each time (an owl for a hum, say). Most of those score low, so a higher score to count from for
those birds alone stops many of them, while every other bird goes on counting from the station's
own. The setting is on each bird's page; this says that it is there.

It is said once to each admin (the score is theirs to change), when the station has listened for a
few days, or sooner when someone has said no to the same bird a few times: then it names that bird.
A bird that comes to be often wrong later is told of too, once, and no more than one tip a week. It
only says so. Nothing here changes a score, or what is detected or counted.
"""

from __future__ import annotations

import sqlite3

from .store.queries import COUNTED, LISTENED, STANDING

RAISE_TO = 0.80  # the score it suggests
FIRMER = 0.85  # and if that isn't enough
WRONG_FROM = 3  # how many "no" answers make a bird one that is often wrong
NAMED = 3  # the most birds named at once
DAYS = 3  # how many days with birds of its own a station has before the tip is given
DAY_MS = 86_400_000
LATELY_MS = 30 * DAY_MS
APART_MS = 7 * DAY_MS


def often_wrong(con: sqlite3.Connection, now_ms: int, station_score: float) -> list[dict]:
    """The birds people have lately said no to more often than yes, by ear, the most often first:
    only those a higher score would help (most of what was wrong scored under it), and that don't
    have one already. A recording, a pet or the TV was that bird, so it isn't counted as wrong."""
    wrong = "(r.verdict = 'no' AND coalesce(r.reason, '') != 'not_wild')"
    rows = con.execute(
        f"SELECT s.id AS species_id, s.sci_name, s.common_name, sum({wrong}) AS wrong, "
        f"sum({wrong} AND e.max_conf < :to) AS low, sum(r.verdict = 'yes') AS right "
        "FROM reviews r JOIN events e ON e.id = r.event_id "
        "JOIN species s ON s.id = coalesce(e.original_species_id, e.species_id) "
        "LEFT JOIN species_prefs p ON p.species_id = s.id "
        f"WHERE {STANDING} AND {LISTENED} AND r.created_utc_ms >= :since "
        "AND e.origin IN ('live', 'file') AND s.kind = 'bird' "
        "AND coalesce(p.rule, 'auto') != 'never' AND coalesce(p.min_conf, :score) < :to "
        "AND NOT EXISTS (SELECT 1 FROM species_verdicts v WHERE v.species_id = s.id AND v.verdict = 'not_here') "
        "GROUP BY s.id HAVING wrong >= :enough AND wrong > right AND low * 3 >= wrong * 2 "
        "ORDER BY wrong DESC, s.common_name LIMIT :most",
        {
            "to": RAISE_TO,
            "since": now_ms - LATELY_MS,
            "score": station_score,
            "enough": WRONG_FROM,
            "most": NAMED,
        },
    )
    return [{k: row[k] for k in ("species_id", "sci_name", "common_name", "wrong")} for row in rows]


def _has_listened(con: sqlite3.Connection, now_ms: int) -> bool:
    """Whether the station has counted birds of its own on a few days lately."""
    days = con.execute(
        "SELECT count(DISTINCT local_date) FROM events WHERE start_utc_ms >= ? "
        f"AND origin IN ('live', 'file') AND status IN {COUNTED}",
        (now_ms - 14 * DAY_MS,),
    ).fetchone()[0]
    return days >= DAYS


def tip(con: sqlite3.Connection, told: dict, now_ms: int, station_score: float) -> dict:
    """What the tip says now, and whether it is time to give it (``show``) to someone who has been
    ``told`` what :func:`mark` keeps."""
    useful = station_score < RAISE_TO  # (else every bird is held to that already)
    birds = often_wrong(con, now_ms, station_score) if useful else []
    at, named = told.get("at"), set(told.get("birds") or [])
    show = False
    if useful and at is None:
        show = bool(birds) or _has_listened(con, now_ms)
    elif useful and now_ms - at >= APART_MS:
        show = any(b["species_id"] not in named for b in birds)
    return {
        "show": show,
        "useful": useful,
        "score": station_score,
        "raise_to": RAISE_TO,
        "firmer": FIRMER,
        "birds": birds,
    }


def mark(told: dict, birds: list[int], now_ms: int) -> dict:
    """What is kept once the tip has been given: when, and every bird it has named so far."""
    return {"at": now_ms, "birds": sorted({*(told.get("birds") or []), *birds})}
