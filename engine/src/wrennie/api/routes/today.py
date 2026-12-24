"""Today, the Journal and the detections behind them: days, events and exports."""

from __future__ import annotations

import csv
import datetime as dt
import io
import sqlite3
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi import Path as PathParam
from fastapi.responses import StreamingResponse

from ...likely import POSSIBLE, UNLIKELY
from ...store import connect, reviewing
from ...store import queries as q
from ...timeutil import from_utc_ms
from ..context import App, AppContext, Db

DATE = r"^\d{4}-\d{2}-\d{2}$"

router = APIRouter(prefix="/api/v2")


@router.get("/now")
def now_view(ctx: App, con: Db) -> dict:
    out = q.now_summary(
        con,
        ctx.tz(),
        ctx.clock(),
        counting=ctx.settings.counting,
        **ctx.where(),  # for the sun's times on the chart of the day
    )
    # How many birds Review asks about: the number beside its name.
    out["review_count"] = reviewing.count(con, ctx.today(), ctx.clock(), ctx.evidence)
    return out


@router.get("/days/{local_date}")
def day(local_date: Annotated[str, PathParam(pattern=DATE)], ctx: App, con: Db) -> dict:
    out = q.day_journal(
        con,
        local_date,
        ctx.tz(),
        gap_ms=ctx.settings.counting.visit_gap_ms,
        sound_names=ctx.bird_names() if ctx.settings.detection.other_sounds else None,
        **ctx.where(),
    )
    out["aside"] = reviewing.aside_on(con, local_date, ctx.evidence)
    return out


@router.get("/days/{local_date}/sounds")
def day_sounds(
    local_date: Annotated[str, PathParam(pattern=DATE)],
    label: Annotated[str, Query(min_length=1, max_length=200)],
    hour: Annotated[int, Query(ge=0, le=23)],
    ctx: App,
    con: Db,
) -> dict:
    """One kind of sound that isn't a bird in one hour of a day: each time it was noted, and the
    recordings kept of it (the clearest few of the hour, for a month)."""
    return q.sounds_in_hour(
        con, local_date, label, hour, ctx.bird_names() if ctx.settings.detection.other_sounds else None
    )


@router.get("/events")
def events(
    con: Db,
    species_id: int | None = None,
    date: Annotated[str | None, Query(pattern=DATE)] = None,
    status: Literal["confirmed", "unconfirmed", "verified", "rejected"] | None = None,
    feed: bool = False,
    counted: bool = False,
    held: bool = False,
    from_ms: int | None = None,
    to_ms: int | None = None,
    before_ms: int | None = None,
    before_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict:
    return q.list_events(
        con,
        species_id=species_id,
        local_date=date,
        status=status,
        feed=feed,
        counted=counted,
        held=held,
        from_ms=from_ms,
        to_ms=to_ms,
        before_ms=before_ms,
        before_id=before_id,
        limit=limit,
    )


@router.get("/events/{event_id}")
def event(event_id: int, con: Db) -> dict:
    found = q.get_event(con, event_id)
    if found is None:
        raise HTTPException(404, "No such event")
    return found


@router.get("/export/detections.csv")
def export_detections(
    ctx: App,
    species: str = "",
    first: Annotated[str | None, Query(alias="from", pattern=DATE)] = None,
    last: Annotated[str | None, Query(alias="to", pattern=DATE)] = None,
) -> StreamingResponse:
    """Every detection in the range, one row each, with its status (rejected ones included, marked)
    and, of one that doesn't count, why not: for an owner's own work on what the station gets wrong."""
    ids = [int(x) for x in species.split(",") if x.strip().isdigit()] if species else []
    where_sql, args = ["1 = 1"], []
    if first:
        where_sql.append("e.local_date >= ?")
        args.append(first)
    if last:
        where_sql.append("e.local_date <= ?")
        args.append(last)
    if ids:
        where_sql.append(f"e.species_id IN ({','.join('?' * len(ids))})")
        args += ids
    zone_ = ctx.tz()

    def rows():
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(
            [
                "date",
                "time",
                "common_name",
                "scientific_name",
                "confidence",
                "status",
                "hits",
                "seconds",
                "not_counted_because",
            ]
        )
        clear = ctx.evidence.clear
        export_con = connect(ctx.data.db_path)
        try:
            for r in export_con.execute(
                "SELECT e.local_date, e.start_utc_ms, e.end_utc_ms, s.common_name, s.sci_name, e.max_conf, e.status, "
                f"e.hits, e.flags FROM events e CROSS JOIN species s ON s.id = e.species_id WHERE {' AND '.join(where_sql)} "
                "ORDER BY e.start_utc_ms",
                args,
            ):
                stamp = from_utc_ms(r[1], zone_)
                writer.writerow(
                    [
                        r[0],
                        stamp.strftime("%H:%M:%S"),
                        r[3],
                        r[4],
                        f"{r[5]:.4f}",
                        r[6],
                        r[7],
                        round((r[2] - r[1]) / 1000, 1),
                        _not_counted(r[6], r[8] or "", r[7], r[5], clear),
                    ]
                )
                if out.tell() > 64_000:
                    yield out.getvalue()
                    out.seek(0)
                    out.truncate()
            yield out.getvalue()
        finally:
            export_con.close()

    return StreamingResponse(
        rows(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="wrennie-detections.csv"'},
    )


def _not_counted(status: str, marks: str, hits: int, conf: float, clear: tuple[int, float]) -> str:
    """Why a detection doesn't count, in a few words ("" of one that does)."""
    if status in ("confirmed", "verified"):
        return ""
    if q.COUNTED_ALREADY in marks:
        return "counted already: the bird has its own detection then"
    if status == "rejected":
        return "not a wild bird" if "not_wild" in marks else "you said no"
    if "doubted" in marks:
        return "this bird is left out"
    if UNLIKELY in marks:
        return "set aside: unlikely here that week"
    if POSSIBLE in marks and (hits >= clear[0] or conf >= clear[1] or q.BIRDNETPI_WORD in marks):
        return "waits for your yes"
    return "heard faintly"


def _ebird(
    ctx: AppContext,
    con: sqlite3.Connection,
    first: str | None,
    last: str | None,
    location: str,
    state: str,
    country: str,
    protocol: str,
    observers: int,
    comments: str,
) -> list[list[str]]:
    from ...export import ebird_rows

    loc = ctx.settings.location
    return ebird_rows(
        con,
        ctx.tz(),
        location=" ".join(location.split()) or ctx.settings.station_name,
        latitude=loc.latitude,
        longitude=loc.longitude,
        first=first,
        last=last,
        state=state.upper(),
        country=country.upper(),
        protocol=protocol,
        observers=observers,
        comments=" ".join(comments.split()),
    )


# What a checklist says of itself, as someone exporting chooses (the Explore page's eBird dialog).
EbirdLocation = Annotated[str, Query(max_length=120)]
EbirdState = Annotated[str, Query(pattern=r"^[A-Za-z0-9]{0,3}$")]
EbirdCountry = Annotated[str, Query(pattern=r"^([A-Za-z]{2})?$")]
EbirdObservers = Annotated[int, Query(ge=1, le=99)]
EbirdComments = Annotated[str, Query(max_length=400)]


@router.get("/export/ebird")
def preview_ebird(
    ctx: App,
    con: Db,
    first: Annotated[str | None, Query(alias="from", pattern=DATE)] = None,
    last: Annotated[str | None, Query(alias="to", pattern=DATE)] = None,
    location: EbirdLocation = "",
    state: EbirdState = "",
    country: EbirdCountry = "",
    protocol: Literal["stationary", "incidental"] = "stationary",
    observers: EbirdObservers = 1,
    comments: EbirdComments = "",
) -> dict:
    """What the eBird file would hold, before it is downloaded: how much, and its first lines."""
    from ...export import EBIRD_COLUMNS

    rows = _ebird(ctx, con, first, last, location, state, country, protocol, observers, comments)
    dates = sorted({dt.datetime.strptime(r[8], "%m/%d/%Y").date().isoformat() for r in rows})
    return {
        "columns": list(EBIRD_COLUMNS),
        "lines": len(rows),
        "checklists": len({(r[8], r[9]) for r in rows}),
        "birds": len({(r[1], r[2]) for r in rows}),
        "first_date": dates[0] if dates else None,
        "last_date": dates[-1] if dates else None,
        "rows": rows[:6],
    }


@router.get("/export/ebird.csv")
def export_ebird(
    ctx: App,
    con: Db,
    first: Annotated[str | None, Query(alias="from", pattern=DATE)] = None,
    last: Annotated[str | None, Query(alias="to", pattern=DATE)] = None,
    location: EbirdLocation = "",
    state: EbirdState = "",
    country: EbirdCountry = "",
    protocol: Literal["stationary", "incidental"] = "stationary",
    observers: EbirdObservers = 1,
    comments: EbirdComments = "",
) -> StreamingResponse:
    """Birds you've confirmed, as hourly checklists in eBird's Record Format."""
    rows = _ebird(ctx, con, first, last, location, state, country, protocol, observers, comments)
    out = io.StringIO()
    csv.writer(out).writerows(rows)  # eBird's format has no header line
    return StreamingResponse(
        iter([out.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="wrennie-ebird.csv"'},
    )
