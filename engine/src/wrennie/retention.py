"""Keeping recordings from filling the disk, without losing the ones that matter.

Three things can remove a recording, each only when its own setting says so:

- **Tidying** (off until someone has seen what it would remove and turned it on): every recording
  from the last 90 days stays; older ones are thinned to the best few of each bird in each month.
- **A limit per bird** (none unless one is set): each bird keeps its best recordings up to the limit.
- **Making room** (only when the station is set to thin old recordings when the disk is nearly
  full): with less free space than asked for, old recordings are tidied as above, then the months
  are thinned harder, oldest first, until there is room again. Set the other way (the default), a
  nearly full disk removes nothing: the station stops keeping new recordings instead (the engine
  does that; see ``Engine.keeping_recordings``).

"Best" is the same everywhere: confirmed by a person first, then the clearest, then the newest.
Never removed: pinned recordings, ones with a note, recordings that belong to a BirdNET-Pi
(they're only linked), and **each bird's three best of all time**: the three its own page plays
("Best recording", "Runner-up", "Also good"). The highest score isn't always the best to listen
to, and with three kept the one that is has stayed (a station's owner found the runner-up the
better recording more than once). Tidying and making room never touch them. Only a
limit per bird can, because that limit is its owner's own word, and it has its own order (the
ones a person confirmed first). Detections always stay; only their audio goes.
"""

from __future__ import annotations

import datetime as dt
import logging
import shutil
import sqlite3
from zoneinfo import ZoneInfo

from .settings import DataDir, Settings
from .store.queries import COUNTED, UNDER_SCORE, yes_sql
from .timeutil import from_utc_ms

GB = 1024**3
PARTS = ("old", "limit", "room")  # tidying, the limit per bird, making room
ALWAYS_KEPT = 3  # of each bird, its best of all time: the ones its page plays


log = logging.getLogger("wrennie.recordings")


def always_kept(con: sqlite3.Connection, keep: int = ALWAYS_KEPT) -> set[int]:
    """The detections whose recordings always stay: each bird's ``keep`` clearest that count and
    have a recording, as its page picks them (``queries.species_detail``). One held back for its
    score counts for this: it may be counted again, and loses nothing meanwhile."""
    if keep <= 0:
        return set()
    return {
        r[0]
        for r in con.execute(
            f"""
            SELECT id FROM (
                SELECT e.id, row_number() OVER (
                    PARTITION BY e.species_id ORDER BY e.max_conf DESC, e.id DESC) AS place
                FROM events e
                WHERE (e.status IN {COUNTED} OR (e.status = 'unconfirmed' AND instr(e.flags, '{UNDER_SCORE}') > 0))
                  AND EXISTS (SELECT 1 FROM clips c WHERE c.event_id = e.id)
            ) WHERE place <= ?
            """,
            (keep,),
        )
    }


def _candidates(
    con: sqlite3.Connection, *, before: str | None = None, since: str | None = None
) -> list[tuple]:
    """Recordings that may go: (clip id, bytes, species, month, verified, confidence, start,
    detection). With ``before``, those from earlier days; with ``since``, those from that day on."""
    where, args = "", []
    if before is not None:
        where, args = " AND e.local_date < ?", [before]
    elif since is not None:
        where, args = " AND e.local_date >= ?", [since]
    return con.execute(
        f"""
        SELECT c.id, c.bytes, e.species_id, substr(e.local_date, 1, 7), {yes_sql("e")}, e.max_conf,
               e.start_utc_ms, e.id
        FROM clips c JOIN events e ON e.id = c.event_id
        WHERE c.pinned = 0 AND c.external = 0
          AND NOT EXISTS (SELECT 1 FROM notes n WHERE n.event_id = e.id){where}
        """,
        args,
    ).fetchall()


def _best_first(rows: list[tuple]) -> list[tuple]:
    """Confirmed by a person first, then the clearest, then the newest."""
    return sorted(rows, key=lambda r: (r[4], r[5], r[6]), reverse=True)


def _by_month(rows: list[tuple]) -> dict[tuple[int, str], list[tuple]]:
    groups: dict[tuple[int, str], list[tuple]] = {}
    for row in rows:
        groups.setdefault((row[2], row[3]), []).append(row)
    return {key: _best_first(group) for key, group in groups.items()}


def plan(
    con: sqlite3.Connection, data: DataDir, settings: Settings, now_ms: int, *, free_bytes: int | None = None
) -> dict:
    """What tidying, the limit per bird and making room would each remove now, without removing
    anything. ``parts`` says how much each accounts for (a recording both tidying and the limit
    would remove is in both); ``ids`` says which, ``clip_ids`` is all of them, and ``events`` whose each is."""
    store = settings.storage
    today = from_utc_ms(now_ms, ZoneInfo(settings.location.timezone)).date()
    before = (today - dt.timedelta(days=store.keep_all_days)).isoformat()
    free = shutil.disk_usage(data.root).free if free_bytes is None else free_bytes
    want = int(store.min_free_gb * GB)
    low = free < want  # short of room right now
    making_room = low and store.when_full == "thin"

    remove: dict[int, int] = {}
    events: dict[int, int] = {}
    ids: dict[str, list[int]] = {part: [] for part in PARTS}

    # Each bird's best of all time stay through tidying and making room. They count among a
    # month's best few like any other: a month keeps no more for holding one. (A limit per bird is
    # its owner's own word on how many, and goes by its own order.)
    kept = always_kept(con)

    def take(row: tuple, part: str) -> None:
        if part != "limit" and row[7] in kept:
            return
        remove[row[0]] = row[1]
        events[row[0]] = row[7]
        ids[part].append(row[0])

    # Tidying: beyond the best few of each bird in each month, among recordings older than the
    # days everything is kept for.
    old = _by_month(_candidates(con, before=before))
    for rows in old.values():
        for row in rows[store.keep_best :]:
            take(row, "old")

    recent: dict[tuple[int, str], list[tuple]] = {}
    if store.max_per_bird is not None or making_room:
        recent = _by_month(_candidates(con, since=before))

    # The limit per bird: its pinned and noted recordings count toward it and always stay; of
    # the rest, the best stay. (Worked out on its own: tidying may be off while a limit is set.)
    if store.max_per_bird is not None:
        protected = dict(
            con.execute(
                "SELECT c.species_id, count(*) FROM clips c WHERE c.external = 0 AND (c.pinned = 1 OR EXISTS "
                "(SELECT 1 FROM notes n WHERE n.event_id = c.event_id)) GROUP BY c.species_id"
            ).fetchall()
        )
        per_bird: dict[int, list[tuple]] = {}
        for groups in (old, recent):
            for (species_id, _month), rows in groups.items():
                per_bird.setdefault(species_id, []).extend(rows)
        for species_id, rows in per_bird.items():
            room = max(0, store.max_per_bird - protected.get(species_id, 0))
            for row in _best_first(rows)[room:]:
                take(row, "limit")

    # Making room: the oldest months down to one recording of each bird, then the recent months
    # down to the best few, then those to one each, stopping as soon as there is room (and a
    # little to spare, so it isn't needed again five minutes later).
    if making_room:
        target = want + min(want // 4, GB // 2)

        def enough() -> bool:
            return free + sum(remove.values()) >= target

        steps = [(old, 1), (recent, store.keep_best), (recent, 1)]
        for groups, keep in steps:
            for _key, rows in sorted(groups.items(), key=lambda kv: kv[0][1]):
                left = [r for r in rows if r[0] not in remove]
                for row in left[keep:]:
                    if enough():
                        break
                    take(row, "room")
            if enough():
                break

    size = {part: sum(remove[i] for i in ids[part]) for part in PARTS}
    freed = sum(remove.values())
    return {
        "enabled": store.tidy,
        "keep_all_days": store.keep_all_days,
        "keep_best": store.keep_best,
        "min_free_gb": store.min_free_gb,
        "max_per_bird": store.max_per_bird,
        "when_full": store.when_full,
        "remove_count": len(remove),
        "remove_bytes": freed,
        "free_bytes": free,
        "low": low,  # less free space than asked for, right now
        "short": free + freed < want,  # ...and still, even after all of this
        "parts": {part: {"count": len(ids[part]), "bytes": size[part]} for part in PARTS},
        "ids": ids,
        "sizes": remove,
        "clip_ids": sorted(remove),
        "events": events,
    }


def _remove(con: sqlite3.Connection, data: DataDir, chosen: dict[int, int]) -> set[int]:
    """Remove these recordings (``{number: its detection}``) and say which went. Working out what may go
    takes a while on a long history. One that has been pinned or noted since then stays, and so does
    one that isn't what it was (its detection was deleted, and the number is another's)."""
    marks = ",".join("?" * len(chosen))
    con.execute("BEGIN IMMEDIATE")
    try:
        rows = con.execute(
            f"SELECT c.id, c.event_id, c.path FROM clips c WHERE c.id IN ({marks}) AND c.pinned = 0 "
            "AND c.external = 0 AND NOT EXISTS (SELECT 1 FROM notes n WHERE n.event_id = c.event_id)",
            list(chosen),
        ).fetchall()
        going = {number: path for number, event_id, path in rows if chosen[number] == event_id}
        for number, path in list(going.items()):
            try:
                (data.clips / path).unlink(missing_ok=True)
            except OSError as exc:  # (one that can't go stays in the list, and stops none of the others)
                log.warning("a recording couldn't be removed: %s", exc)
                del going[number]
        con.execute(f"DELETE FROM clips WHERE id IN ({','.join('?' * len(going))})", list(going))
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return set(going)


def tidy(data: DataDir, *, now_ms: int, force: bool = False) -> str:
    """Remove what ``plan`` says, each part only when its setting is on: tidying when it's turned on
    (or ``force``, or room is being made), the limit per bird when one is set, making room when
    the disk is short and the station is set to thin."""
    from .store import connect

    settings = data.load()
    store = settings.storage
    con = connect(data.db_path)
    try:
        what = plan(con, data, settings, now_ms)
        making_room = what["low"] and store.when_full == "thin"
        parts = [
            part
            for part, on in (
                ("old", store.tidy or force or making_room),
                ("limit", store.max_per_bird is not None),
                ("room", making_room),
            )
            if on
        ]
        if not parts:
            return "tidying old recordings is off"
        ids = sorted({i for part in parts for i in what["ids"][part]})
        removed: set[int] = set()
        for start in range(0, len(ids), 100):  # (a detection waits to be saved meanwhile: not for long)
            removed |= _remove(con, data, {i: what["events"][i] for i in ids[start : start + 100]})
    finally:
        con.close()
    if not removed:
        return "nothing to tidy"
    size = sum(what["sizes"][i] for i in removed)
    counts = {part: len(removed.intersection(what["ids"][part])) for part in parts}
    if set(parts) == {"old"} or (counts.get("limit", 0) == 0 and counts.get("room", 0) == 0):
        note = f"removed {len(removed)} old recordings ({size / 1e6:,.0f} MB)"
    else:
        why = [
            text.format(n=counts[part])
            for part, text in (
                ("old", "{n} old"),
                ("limit", "{n} over the limit per bird"),
                ("room", "{n} to make room"),
            )
            if counts.get(part)
        ]
        note = f"removed {len(removed)} recordings ({size / 1e6:,.0f} MB): {', '.join(why)}"
    if what["short"]:
        note += "; the disk is still short of the free space asked for"
    return note


def watch(data: DataDir, *, now_ms: int) -> str:
    """Every few minutes: is the disk short of room? If it is and the station is set to thin old
    recordings, make room now rather than tonight. (Set to stop keeping new recordings instead,
    nothing is removed; the engine holds off until there is room again.)"""
    settings = data.load()
    store = settings.storage
    free = shutil.disk_usage(data.root).free
    if free >= int(store.min_free_gb * GB):
        return f"{free / GB:,.1f} GB free"
    if store.when_full != "thin":
        return f"only {free / GB:,.1f} GB free: new recordings aren't being kept until there is more room"
    note = tidy(data, now_ms=now_ms)
    if note == "nothing to tidy":
        return f"only {free / GB:,.1f} GB free, and no recording left that may be removed"
    return f"only {free / GB:,.1f} GB free: {note}"
