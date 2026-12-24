"""Checklists for eBird, in its Record Format (the 19-column CSV its import tool reads).

eBird asks that every bird on a checklist was identified by a person, so only detections someone
confirmed by listening (``verified`` in Review) are included, never the model's word alone. Each
hour with such a bird becomes a stationary checklist whose duration is the time the station was
really listening that hour. "All observations reported" is No: unconfirmed birds are left out.
"""

from __future__ import annotations

import datetime as dt
import sqlite3
from zoneinfo import ZoneInfo

from . import PRODUCT
from .store.queries import yes_sql
from .timeutil import from_utc_ms

COMMENT = f"Recorded by {PRODUCT}; identified by BirdNET and confirmed by listening."
# The Record Format's columns, in order (the file itself has no header line).
EBIRD_COLUMNS = (
    "Common name",
    "Genus",
    "Species",
    "Number",
    "Species comments",
    "Location name",
    "Latitude",
    "Longitude",
    "Date",
    "Start time",
    "State or province",
    "Country",
    "Protocol",
    "Observers",
    "Minutes",
    "All birds reported",
    "Miles",
    "Acres",
    "Checklist comments",
)
PROTOCOLS = {"stationary": "Stationary", "incidental": "Incidental"}


def ebird_rows(
    con: sqlite3.Connection,
    tz: ZoneInfo,
    *,
    location: str,
    latitude: float | None,
    longitude: float | None,
    first: str | None = None,
    last: str | None = None,
    state: str = "",
    country: str = "",
    protocol: str = "stationary",
    observers: int = 1,
    comments: str = "",
) -> list[list[str]]:
    """One line for each bird in each hour it was confirmed in. ``protocol`` is "stationary" (a
    checklist as long as the station really listened that hour) or "incidental" (no claim about
    how long); a station doesn't travel, so there is no distance. ``comments`` are put before the
    line saying how the birds were identified, which is always there."""
    stationary = protocol != "incidental"
    comment = f"{comments} {COMMENT}".strip()
    where, args = [f"e.status IN ('verified', 'rejected') AND {yes_sql('e')}"], []
    if first:
        where.append("e.local_date >= ?")
        args.append(first)
    if last:
        where.append("e.local_date <= ?")
        args.append(last)
    rows = con.execute(
        "SELECT e.local_date, e.local_hour, e.start_utc_ms, e.max_conf, s.common_name, s.sci_name "
        f"FROM events e CROSS JOIN species s ON s.id = e.species_id WHERE {' AND '.join(where)} AND s.kind = 'bird' "
        "ORDER BY e.local_date, e.local_hour, s.common_name, e.start_utc_ms",
        args,
    ).fetchall()
    # One line per bird per hour: its first confirmed detection that hour.
    seen: dict[tuple[str, int, str], tuple] = {}
    for date, hour, start, conf, common, sci in rows:
        seen.setdefault((date, hour, sci), (start, conf, common))
    out = []
    for (date, hour, sci), (start, conf, common) in seen.items():
        listened = con.execute(
            "SELECT coalesce(sum(seconds), 0) FROM listening_hourly WHERE local_date = ? AND local_hour = ?",
            (date, hour),
        ).fetchone()[0]
        minutes = max(1, min(60, round(listened / 60))) if listened else 60
        genus, _, species = sci.partition(" ")
        heard = from_utc_ms(start, tz).strftime("%H:%M")
        out.append(
            [
                common,
                genus,
                species,
                "X",  # present; a recorder can't count individuals
                f"Heard at {heard}; BirdNET score {conf:.2f}; confirmed by listening.",
                location,
                f"{latitude:.4f}" if latitude is not None else "",
                f"{longitude:.4f}" if longitude is not None else "",
                dt.date.fromisoformat(date).strftime("%m/%d/%Y"),
                f"{hour:02d}:00",
                state,  # state or province: eBird's import asks when it can't tell from the place
                country,
                PROTOCOLS["stationary" if stationary else "incidental"],
                str(observers),
                str(minutes) if stationary else "",
                "N",  # only confirmed birds are here, not everything heard
                "",
                "",
                comment,
            ]
        )
    return out
