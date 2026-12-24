"""Birds BirdNET may be naming in place of another.

When one bird's sound is given two names (a Mourning Dove's coo also called a Eurasian
Collared-Dove), the two turn up at the same moment far more often than chance would have it. For
each bird this finds the other bird most often named within half a minute of its detections, and
keeps the pair when that happens often and well beyond the usual.

It is a reason to listen, never a verdict: some birds do keep company, and nothing here changes
what counts. Confidence can't do this job. A bird named wrongly day after day scores as high as a
real one; what gives it away is the company it keeps.
"""

from __future__ import annotations

import sqlite3
from collections import Counter, defaultdict

NEAR_MS = 30_000  # "the same moment": within half a minute
DAYS = 365  # how far back to look, from the newest detection
MIN_EVENTS = 20  # a bird heard on fewer occasions than this says too little
COMMON = 3  # the other bird is heard at least this many times as often: the rare name leans on the common one
# How often the two must turn up together (the share of the bird's detections) and how far beyond
# the usual (that share, over the same for any detection): usually, or less often but far beyond chance.
OFTEN = (0.5, 4.0)
BEYOND = (0.3, 10.0)
UPDATED = "alike.updated_utc_ms"


def tally(
    con: sqlite3.Connection,
) -> tuple[Counter[int], Counter[int], dict[int, Counter[int]], Counter[int], int]:
    """Who is named beside whom: the occasions each bird was heard on (``times``), its detections
    (``heard``), how many of them had each other bird within half a minute (``beside``), how many
    detections of any bird had it near (``usual``), and how many detections there were.

    A detection is one of the short stretches of sound BirdNET names, so an occasion of forty
    weighs forty times an occasion of one. Every detection a person hasn't said no to takes
    part, counted or not: a name BirdNET gives faintly beside another is as telling as one it
    gives clearly."""
    newest = con.execute("SELECT max(start_utc_ms) FROM events").fetchone()[0] or 0
    rows = con.execute(
        "SELECT e.species_id, e.start_utc_ms, e.end_utc_ms, e.hits FROM events e INDEXED BY events_time "
        "CROSS JOIN species s ON s.id = e.species_id "
        "WHERE e.start_utc_ms >= ? AND e.status != 'rejected' AND s.kind = 'bird' ORDER BY e.start_utc_ms",
        (newest - DAYS * 86_400_000,),
    )
    times: Counter[int] = Counter()
    heard: Counter[int] = Counter()
    beside: dict[int, Counter[int]] = defaultdict(Counter)
    usual: Counter[int] = Counter()
    total = 0

    def close(species_id: int, hits: int, others: set[int]) -> None:
        nonlocal total
        total += hits
        times[species_id] += 1
        heard[species_id] += hits
        for other in others:
            beside[species_id][other] += hits
            usual[other] += hits

    # Occasions in the order they began. One stays open while a later one could still begin
    # within half a minute of its end; each open one learns of the others as they come.
    open_: list[tuple[int, int, int, set[int]]] = []  # (ends, species, detections, the other birds near it)
    for species_id, start, end, hits in rows:
        still = []
        for item in open_:
            if item[0] + NEAR_MS < start:
                close(item[1], item[2], item[3])
            else:
                still.append(item)
        mine: set[int] = set()
        for _ends, other, _hits, others in still:
            if other != species_id:
                others.add(species_id)
                mine.add(other)
        still.append((end, species_id, max(1, hits), mine))
        open_ = still
    for _ends, species_id, hits, others in open_:
        close(species_id, hits, others)
    return times, heard, beside, usual, total


def find(con: sqlite3.Connection) -> dict[int, dict]:
    """For each bird that has one, its sound-alike: ``{species_id: {"like_id", "share", "lift",
    "events"}}``, the other bird being the one furthest beyond the usual."""
    times, heard, beside, usual, total = tally(con)
    out: dict[int, dict] = {}
    for species_id, n in heard.items():
        if times[species_id] < MIN_EVENTS:
            continue
        best: tuple[float, float, int] | None = None  # (lift, share, the other bird)
        for other, both in beside[species_id].items():
            if heard[other] < COMMON * n or not usual[other]:
                continue
            share = both / n
            lift = share / (usual[other] / total)
            often = share >= OFTEN[0] and lift >= OFTEN[1]
            beyond = share >= BEYOND[0] and lift >= BEYOND[1]
            if (often or beyond) and (best is None or lift > best[0]):
                best = (lift, share, other)
        if best is not None:
            out[species_id] = {
                "like_id": best[2],
                "share": round(best[1], 4),
                "lift": round(best[0], 2),
                "events": n,
            }
    return out


def refresh(con: sqlite3.Connection, now_ms: int) -> int:
    """Work the sound-alikes out afresh and keep them (``sound_alikes``). Returns how many birds
    have one."""
    pairs = find(con)
    own = not con.in_transaction  # (inside someone's transaction, it is part of theirs)
    if own:
        con.execute("BEGIN IMMEDIATE")
    try:
        con.execute("DELETE FROM sound_alikes")
        con.executemany(
            "INSERT INTO sound_alikes (species_id, like_id, share, lift, events, updated_utc_ms) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [(sid, p["like_id"], p["share"], p["lift"], p["events"], now_ms) for sid, p in pairs.items()],
        )
        con.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            (UPDATED, str(now_ms)),
        )
        if own:
            con.execute("COMMIT")
    except BaseException:
        if own:
            con.execute("ROLLBACK")
        raise
    return len(pairs)


def run(data, now_ms: int | None = None) -> str:
    """The nightly job: look for sound-alikes in the station's last year."""
    import time

    from .store import connect

    con = connect(data.db_path)
    try:
        found = refresh(con, now_ms if now_ms is not None else round(time.time() * 1000))
    finally:
        con.close()
    return (
        f"{found} bird{'' if found == 1 else 's'} may be mixed up with another"
        if found
        else "no sound-alikes found"
    )
