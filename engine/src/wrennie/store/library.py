"""Reads for the Recordings library, a detection's own page and Recently deleted.

The library is read from ``clips``, which carries each recording's bird, time, day and confidence
(migration 0009) with an index for every way it is sorted, so a page of fifty is fifty rows read
however long the station has been listening. The detection and the bird are joined to each
recording with ``CROSS JOIN``, which in SQLite fixes the order of the join: recordings first,
down their index, never birds first and a sort (see ``queries.py``).
"""

from __future__ import annotations

import datetime as dt
import sqlite3
from zoneinfo import ZoneInfo

from ..timeutil import day_bounds_utc_ms, from_utc_ms
from .queries import (
    COUNTED,
    COUNTED_ALREADY,
    OPEN_METEO,
    VISIT_GAP_MS,
    _clip_url,
    event_dict,
    group_visits,
    yes_sql,
)

SORTS = ("newest", "oldest", "clearest")
ANSWERS = ("any", "yes", "no", "waiting", "counted", "not_bird")
DELETED_DAYS = 30

_RECORDING_SELECT = """
    SELECT e.*, s.sci_name, s.common_name,
           c.id AS clip_id, c.codec, c.duration_ms, c.pinned, c.bytes, c.sample_rate, c.external
    FROM clips c
    CROSS JOIN events e ON e.id = c.event_id
    CROSS JOIN species s ON s.id = e.species_id
"""


def recording_dict(row: sqlite3.Row) -> dict:
    """An event with its recording's details (size, sample rate, where it came from). It plays
    that very recording: a detection brought in from a BirdNET-Pi can have several."""
    item = event_dict(row)
    item["clip"].update(
        url=f"{_clip_url(row['id'])}?clip={row['clip_id']}",
        bytes=row["bytes"],
        sample_rate=row["sample_rate"],
        from_birdnet_pi=bool(row["external"]),  # the file belongs to a BirdNET-Pi; Wrennie only plays it
    )
    return item


def _filters(
    tz: ZoneInfo,
    *,
    species_id: int | None,
    first: str | None,
    last: str | None,
    min_conf: float | None,
    pinned: bool,
    answer: str,
) -> tuple[list[str], list]:
    where: list[str] = []
    args: list = []
    if species_id is not None:
        where.append("c.species_id = ?")
        args.append(species_id)
    if first:
        where.append("c.start_utc_ms >= ?")
        args.append(day_bounds_utc_ms(dt.date.fromisoformat(first), tz)[0])
    if last:
        where.append("c.start_utc_ms < ?")
        args.append(day_bounds_utc_ms(dt.date.fromisoformat(last), tz)[1])
    if min_conf is not None:
        where.append("c.max_conf >= ?")
        args.append(min_conf)
    if pinned:
        where.append("c.pinned = 1")
    if answer == "yes":
        where.append(yes_sql("e"))
    elif answer == "no":
        where.append(f"e.status = 'rejected' AND instr(e.flags, '{COUNTED_ALREADY}') = 0")
    elif answer == "waiting":
        where.append("e.status = 'unconfirmed'")
    elif answer == "counted":
        where.append("e.status IN ('confirmed', 'verified')")
    elif answer == "not_bird":  # the sound check's labels (wrennie/soundcheck.py), nobody having answered
        where.append(
            "c.event_id IN (SELECT event_id FROM sound_checks WHERE label = 1) "
            "AND e.status NOT IN ('verified', 'rejected')"
        )
    return where, args


def list_recordings(
    con: sqlite3.Connection,
    tz: ZoneInfo,
    *,
    species_id: int | None = None,
    first: str | None = None,
    last: str | None = None,
    min_conf: float | None = None,
    pinned: bool = False,
    answer: str = "any",
    sort: str = "newest",
    cursor: str | None = None,
    limit: int = 50,
) -> dict:
    """A page of recordings. ``cursor`` is the last page's ``next``; the first page also says how
    many recordings match and how much room they take."""
    where, args = _filters(
        tz, species_id=species_id, first=first, last=last, min_conf=min_conf, pinned=pinned, answer=answer
    )
    column = "c.max_conf" if sort == "clearest" else "c.start_utc_ms"
    down = sort != "oldest"
    page_where, page_args = list(where), list(args)
    if cursor:
        value, _, clip_id = cursor.partition(":")
        try:
            at = float(value) if sort == "clearest" else int(value)
            after = int(clip_id)
        except ValueError:
            at, after = None, None
        if at is not None:
            op = "<" if down else ">"
            page_where.append(f"({column} {op} ? OR ({column} = ? AND c.id {op} ?))")
            page_args += [at, at, after]
    order = "DESC" if down else "ASC"
    rows = con.execute(
        _RECORDING_SELECT
        + (" WHERE " + " AND ".join(page_where) if page_where else "")
        + f" ORDER BY {column} {order}, c.id {order} LIMIT ?",
        (*page_args, limit + 1),
    ).fetchall()
    more = len(rows) > limit
    rows = rows[:limit]
    out: dict = {"items": [recording_dict(r) for r in rows], "next": None}
    if more:
        last_row = rows[-1]
        key = last_row["max_conf"] if sort == "clearest" else last_row["start_utc_ms"]
        out["next"] = f"{key}:{last_row['clip_id']}"
    if not cursor:
        joined = "clips c JOIN events e ON e.id = c.event_id" if answer != "any" else "clips c"
        total = con.execute(
            f"SELECT count(*), coalesce(sum(c.bytes), 0) FROM {joined}"
            + (" WHERE " + " AND ".join(where) if where else ""),
            args,
        ).fetchone()
        out["total"] = {"recordings": total[0], "bytes": total[1]}
    return out


def recordings_by_bird(con: sqlite3.Connection) -> list[dict]:
    """Every bird with recordings: how many, how much room they take, its clearest and its latest."""
    rows = con.execute(
        "SELECT c.species_id, s.sci_name, s.common_name, count(*) AS recordings, coalesce(sum(c.bytes), 0) AS bytes, "
        "max(c.max_conf) AS best_conf, max(c.start_utc_ms) AS last_utc_ms, sum(c.pinned) AS pinned "
        "FROM clips c JOIN species s ON s.id = c.species_id GROUP BY c.species_id ORDER BY s.common_name"
    ).fetchall()
    return [dict(r) for r in rows]


def recordings_by_day(con: sqlite3.Connection, *, before: str | None = None, limit: int = 120) -> dict:
    """Days with recordings, newest first: how many recordings and how many birds each."""
    rows = con.execute(
        "SELECT local_date, count(*) AS recordings, count(DISTINCT species_id) AS species FROM clips "
        + ("WHERE local_date < ? " if before else "")
        + "GROUP BY local_date ORDER BY local_date DESC LIMIT ?",
        (before, limit + 1) if before else (limit + 1,),
    ).fetchall()
    more = len(rows) > limit
    rows = rows[:limit]
    return {"items": [dict(r) for r in rows], "next": rows[-1]["local_date"] if more else None}


def totals(con: sqlite3.Connection) -> dict:
    row = con.execute(
        "SELECT count(*), coalesce(sum(bytes), 0), coalesce(sum(pinned), 0) FROM clips"
    ).fetchone()
    return {"recordings": row[0], "bytes": row[1], "pinned": row[2]}


# Recordings that play from a BirdNET-Pi's own folder. Few or none at most stations: read from
# their own small index (clips_linked), never by looking through every recording.
LINKED = "SELECT count(*), coalesce(sum(bytes), 0) FROM clips WHERE external = 1"
LINKED_ROWS = (
    "SELECT c.id, c.event_id, c.path, c.duration_ms FROM clips c INDEXED BY clips_linked "
    "WHERE c.external = 1 ORDER BY c.id"
)


def linked(con: sqlite3.Connection) -> tuple[int, int]:
    """How many recordings play from a BirdNET-Pi's own folder, and their size together."""
    row = con.execute(LINKED).fetchone()
    return int(row[0]), int(row[1])


# -- one detection -------------------------------------------------------------------------------


def detection(
    con: sqlite3.Connection, event_id: int, tz: ZoneInfo, *, gap_ms: int = VISIT_GAP_MS
) -> dict | None:
    """Everything about one detection: what was heard and how surely, its recording, what the model
    first said if someone changed the bird, the answers given, its visit, and the weather then."""
    row = con.execute(
        "SELECT e.*, s.sci_name, s.common_name, c.id AS clip_id, c.codec, c.duration_ms, c.pinned, c.bytes, "
        "c.sample_rate, c.external, c.start_offset_ms, src.name AS source_name, src.kind AS source_kind, "
        "m.name AS model_name, m.version AS model_version "
        "FROM events e JOIN species s ON s.id = e.species_id "
        "JOIN sources src ON src.id = e.source_id JOIN models m ON m.id = e.model_id "
        "LEFT JOIN clips c ON c.id = (SELECT id FROM clips WHERE event_id = e.id ORDER BY pinned DESC, id LIMIT 1) "
        "WHERE e.id = ?",
        (event_id,),
    ).fetchone()
    if row is None:
        return None
    item = event_dict(row)
    if item["clip"] is not None:
        item["clip"].update(
            bytes=row["bytes"],
            sample_rate=row["sample_rate"],
            from_birdnet_pi=bool(row["external"]),
            # Where the detection starts within the recording (recordings begin a little earlier).
            lead_ms=max(0, -(row["start_offset_ms"] or 0)),
        )
    original = None
    if row["original_species_id"]:
        was = con.execute(
            "SELECT id, sci_name, common_name FROM species WHERE id = ?", (row["original_species_id"],)
        ).fetchone()
        if was is not None:
            original = {
                "species_id": was["id"],
                "sci_name": was["sci_name"],
                "common_name": was["common_name"],
            }
    reviews = [
        {
            "id": r["id"],
            "verdict": r["verdict"],
            "species_id": r["species_id"],
            "common_name": r["common_name"],
            "created_utc_ms": r["created_utc_ms"],
            "undone": r["undone_utc_ms"] is not None,
            # why a "no": "not_wild" for a recording, a pet or the TV, "not_bird" for a dog, a gate or
            # the wind, "other_bird" for a bird nobody named
            "reason": r["reason"],
            "visit": r["source"] in ("visit", "import_visit"),  # it followed an answer for its whole visit
            "by": r["answered_by"],
            "from_birdnet_pi": r["source"].startswith("import"),
        }
        for r in con.execute(
            "SELECT r.id, r.verdict, r.species_id, r.created_utc_ms, r.undone_utc_ms, r.source, r.reason, "
            "s.common_name, u.display_name AS answered_by FROM reviews r "
            "LEFT JOIN species s ON s.id = r.species_id LEFT JOIN users u ON u.id = r.user_id "
            "WHERE r.event_id = ? ORDER BY r.id DESC",
            (event_id,),
        )
    ]
    # The visit it belongs to: this bird's detections around it with no gap longer than a visit's.
    reach = max(3_600_000, 6 * gap_ms)
    near = con.execute(
        "SELECT e.id, e.start_utc_ms, e.end_utc_ms, e.max_conf, e.status, "
        "EXISTS (SELECT 1 FROM clips c WHERE c.event_id = e.id) AS has_clip "
        "FROM events e WHERE e.species_id = ? AND e.start_utc_ms BETWEEN ? AND ? ORDER BY e.start_utc_ms, e.id",
        (row["species_id"], row["start_utc_ms"] - reach, row["start_utc_ms"] + reach),
    ).fetchall()
    visit = _visit_around(near, event_id, gap_ms)
    previous = con.execute(
        "SELECT id FROM events WHERE species_id = ? AND (start_utc_ms < ? OR (start_utc_ms = ? AND id < ?)) "
        "ORDER BY start_utc_ms DESC, id DESC LIMIT 1",
        (row["species_id"], row["start_utc_ms"], row["start_utc_ms"], event_id),
    ).fetchone()
    following = con.execute(
        "SELECT id FROM events WHERE species_id = ? AND (start_utc_ms > ? OR (start_utc_ms = ? AND id > ?)) "
        "ORDER BY start_utc_ms, id LIMIT 1",
        (row["species_id"], row["start_utc_ms"], row["start_utc_ms"], event_id),
    ).fetchone()
    counted_in = None
    if COUNTED_ALREADY in item["flags"]:  # moved to a bird that counts at that moment already: by which?
        counted_in = con.execute(
            "SELECT id, start_utc_ms FROM events WHERE species_id = ? AND start_utc_ms BETWEEN ? AND ? "
            f"AND source_id = ? AND status IN {COUNTED} "
            "ORDER BY max(start_utc_ms - ?, ? - end_utc_ms, 0), start_utc_ms, id LIMIT 1",
            (
                row["species_id"],
                row["start_utc_ms"] - reach,
                row["end_utc_ms"] + reach,
                row["source_id"],
                row["end_utc_ms"],
                row["start_utc_ms"],
            ),
        ).fetchone()
    weather = con.execute(
        f"SELECT temp_c, condition_code, is_day, wind_ms, {OPEN_METEO} FROM weather_hourly "
        "WHERE local_date = ? AND local_hour = ?",
        (row["local_date"], row["local_hour"]),
    ).fetchone()
    notes = [
        dict(n)
        for n in con.execute(
            "SELECT id, body, local_date, created_utc_ms FROM notes WHERE event_id = ? ORDER BY created_utc_ms DESC",
            (event_id,),
        )
    ]
    return {
        "event": item,
        "heard": {
            "source": row["source_name"],
            "source_kind": row["source_kind"],
            "model": f"{row['model_name']} {row['model_version']}".strip(),
            "origin": row["origin"],  # live, file, import (from a BirdNET-Pi) or demo
            "seconds": round((row["end_utc_ms"] - row["start_utc_ms"]) / 1000, 1),
            "auto_status": row["auto_status"],  # what the station decided before anyone answered
            "local_hour": row["local_hour"],
        },
        "original": original,
        # The bird's own detection at that moment, which is the one that counts.
        "counted_in": dict(counted_in) if counted_in else None,
        "reviews": reviews,
        "visit": visit,
        "previous_id": previous[0] if previous else None,
        "next_id": following[0] if following else None,
        "weather": dict(weather) if weather else None,
        "notes": notes,
    }


def _visit_around(rows: list[sqlite3.Row], event_id: int, gap_ms: int = VISIT_GAP_MS) -> dict | None:
    """The run of detections around ``event_id`` with no gap longer than ``gap_ms``."""
    index = next((i for i, r in enumerate(rows) if r["id"] == event_id), None)
    if index is None:
        return None
    lo = hi = index
    while lo > 0 and rows[lo]["start_utc_ms"] - rows[lo - 1]["end_utc_ms"] <= gap_ms:
        lo -= 1
    while hi < len(rows) - 1 and rows[hi + 1]["start_utc_ms"] - rows[hi]["end_utc_ms"] <= gap_ms:
        hi += 1
    members = rows[lo : hi + 1]
    return {
        "start_utc_ms": members[0]["start_utc_ms"],
        "end_utc_ms": max(r["end_utc_ms"] for r in members),
        "gap_minutes": gap_ms // 60_000,
        "detections": [
            {
                "id": r["id"],
                "start_utc_ms": r["start_utc_ms"],
                "max_conf": round(r["max_conf"], 4),
                "status": r["status"],
                "clip_url": _clip_url(r["id"]) if r["has_clip"] else None,
            }
            for r in members
        ],
    }


def recent_visits(
    con: sqlite3.Connection,
    species_id: int,
    tz: ZoneInfo,
    now_ms: int,
    *,
    days: int = 7,
    gap_ms: int = VISIT_GAP_MS,
) -> list[dict]:
    """A bird's visits over the last ``days`` days, newest first, each with its best recording to play."""
    today = from_utc_ms(now_ms, tz).date()
    since = day_bounds_utc_ms(today - dt.timedelta(days=days - 1), tz)[0]
    rows = con.execute(
        "SELECT id, start_utc_ms, end_utc_ms, max_conf FROM events WHERE species_id = ? AND start_utc_ms >= ? "
        "AND status IN ('confirmed', 'verified') ORDER BY start_utc_ms",
        (species_id, since),
    ).fetchall()
    with_clips = {
        r[0]
        for r in con.execute(
            "SELECT event_id FROM clips WHERE species_id = ? AND start_utc_ms >= ?", (species_id, since)
        )
    }
    visits = group_visits(rows, gap_ms, clip_ids=with_clips)
    visits.reverse()
    return [
        {
            **v,
            "max_conf": round(v["max_conf"], 4),
            "clip_url": _clip_url(v["clip_event_id"]) if v["clip_event_id"] else None,
        }
        for v in visits[:40]
    ]


# -- recently deleted ----------------------------------------------------------------------------


def deleted(con: sqlite3.Connection, now_ms: int, *, limit: int = 100, before: str | None = None) -> dict:
    """Deleted detections that can still be put back, the latest deletions first."""
    where, args = "", []
    if before:
        when, _, event_id = before.partition(":")
        try:
            where = "WHERE (d.deleted_utc_ms < ? OR (d.deleted_utc_ms = ? AND d.id < ?))"
            args = [int(when), int(when), int(event_id)]
        except ValueError:
            where, args = "", []
    rows = con.execute(
        "SELECT d.id, d.deleted_utc_ms, d.species_id, d.start_utc_ms, d.local_date, d.max_conf, d.status, d.origin, "
        "s.sci_name, s.common_name, u.display_name AS deleted_by, "
        "(SELECT count(*) FROM deleted_clips c WHERE c.event_id = d.id) AS clips, "
        "(SELECT coalesce(sum(bytes), 0) FROM deleted_clips c WHERE c.event_id = d.id AND c.external = 0) AS bytes "
        "FROM deleted_events d JOIN species s ON s.id = d.species_id LEFT JOIN users u ON u.id = d.deleted_by "
        f"{where} ORDER BY d.deleted_utc_ms DESC, d.id DESC LIMIT ?",
        (*args, limit + 1),
    ).fetchall()
    more = len(rows) > limit
    rows = rows[:limit]
    day_ms = 86_400_000
    summary = con.execute(
        "SELECT count(*), (SELECT coalesce(sum(bytes), 0) FROM deleted_clips WHERE external = 0) FROM deleted_events"
    ).fetchone()
    # Recordings deleted on their own (their detections are still there): one line for each bird
    # in each deletion, however many recordings that was.
    recordings = [
        {**dict(r), "days_left": max(0, DELETED_DAYS - (now_ms - r["deleted_utc_ms"]) // day_ms)}
        for r in con.execute(
            "SELECT r.deleted_utc_ms, r.species_id, s.sci_name, s.common_name, count(*) AS recordings, "
            "coalesce(sum(CASE WHEN r.external = 0 THEN r.bytes ELSE 0 END), 0) AS bytes, "
            "max(u.display_name) AS deleted_by "
            "FROM deleted_recordings r JOIN species s ON s.id = r.species_id LEFT JOIN users u ON u.id = r.deleted_by "
            "GROUP BY r.deleted_utc_ms, r.species_id ORDER BY r.deleted_utc_ms DESC, s.common_name LIMIT 300"
        )
    ]
    recordings_total = con.execute(
        "SELECT count(*), coalesce(sum(CASE WHEN external = 0 THEN bytes ELSE 0 END), 0) FROM deleted_recordings"
    ).fetchone()
    return {
        "items": [
            {
                **dict(r),
                "max_conf": round(r["max_conf"], 4),
                "days_left": max(0, DELETED_DAYS - (now_ms - r["deleted_utc_ms"]) // day_ms),
            }
            for r in rows
        ],
        "next": f"{rows[-1]['deleted_utc_ms']}:{rows[-1]['id']}" if more else None,
        "recordings": recordings,
        "total": {
            "detections": summary[0],
            "recordings": recordings_total[0],
            "bytes": summary[1] + recordings_total[1],
        },
        "days": DELETED_DAYS,
    }
