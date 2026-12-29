"""The station itself: who and where it is, how it's doing, and its settings."""

from __future__ import annotations

import datetime as dt
import json
import shutil
import sqlite3

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from ... import __version__, jobs, picture, releases
from ...auth import AuthStore, client_address
from ...checkup import full_as_theirs, on_its_way
from ...notify.delivery import last_sound
from ...runtime import not_listening
from ...store import queries as q
from ...store import schema_version
from ...sun import sun_json
from ...timeutil import from_utc_ms
from ..context import App, AppContext, Db, Me

router = APIRouter(prefix="/api/v2")

# A picture is shown as the kind of picture its bytes are, and as nothing else.
AS_SAID = {"X-Content-Type-Options": "nosniff"}


def _weather_now(con: sqlite3.Connection, moment: dt.datetime) -> dict | None:
    """The weather this hour, or the last hour or two while this one hasn't been fetched. Open-Meteo's
    is its estimate for the hour, not a reading; the station's own sensors (``own``) are readings."""
    for back in range(3):
        t = moment - dt.timedelta(hours=back)
        row = con.execute(
            f"SELECT temp_c, condition_code, is_day, wind_ms, own, {q.OPEN_METEO} FROM weather_hourly "
            "WHERE local_date = ? AND local_hour = ?",
            (t.date().isoformat(), t.hour),
        ).fetchone()
        if row is not None and (row["temp_c"] is not None or row["condition_code"] is not None):
            return {
                "temp_c": row["temp_c"],
                "condition_code": row["condition_code"],
                "is_day": row["is_day"],
                "wind_ms": row["wind_ms"],
                "own": bool(row["own"]),
                "open_meteo": row["open_meteo"],
            }
    return None


def _picture(ctx: AppContext, now: int) -> dict | None:
    """What the app needs to show the station's picture: its kind, its caption, and a number that
    changes when the picture does (so a browser fetches it again then, and not before)."""
    front = ctx.settings.front_page
    if front.picture == "upload":
        found = picture.uploaded(ctx.data)
        if found is None:
            return None
        return {"kind": "upload", "caption": front.caption, "version": int(found.stat().st_mtime)}
    if front.picture == "camera":
        return {"kind": "camera", "caption": front.caption, "version": now // (picture.FRESH_S * 1000)}
    return None


@router.get("/station")
def station(ctx: App, con: Db) -> dict:
    s = ctx.settings
    now = ctx.clock()
    moment = from_utc_ms(now, ctx.tz())
    today = moment.date()
    return {
        "name": s.station_name,
        "timezone": s.location.timezone,
        "location_set": s.location.is_set,
        "latitude": round(s.location.latitude, 2) if s.location.latitude is not None else None,
        "longitude": round(s.location.longitude, 2) if s.location.longitude is not None else None,
        "now_utc_ms": now,
        "local_date": today.isoformat(),
        "first_listening_date": con.execute("SELECT min(local_date) FROM daily_species").fetchone()[0],
        "moved_on": q.moved_on(con),  # when another model began to name the birds (charts mark it)
        "sun": sun_json(today, s.location.latitude, s.location.longitude, ctx.tz()),
        "version": __version__,
        # What the station adds to its front page (Settings, Station), and the weather this hour.
        "note": s.front_page.note or None,
        "picture": _picture(ctx, now),
        "weather": _weather_now(con, moment),
    }


@router.get("/station/picture")
def station_picture(ctx: App) -> Response:
    """The station's picture: the photo someone uploaded, or the latest still from its camera
    (asked for at most once a minute, by the station, whoever is looking)."""
    front = ctx.settings.front_page
    if front.picture == "upload":
        shown = picture.photo(ctx.data)
        if shown is None:
            raise HTTPException(404, "The station has no picture.")
        return Response(
            shown[0], media_type=shown[1], headers={"Cache-Control": "private, max-age=300", **AS_SAID}
        )
    if front.picture == "camera":
        login = ctx.settings_store.secrets.camera()
        try:
            body, media = ctx.camera.latest(front.camera_url, login.get("username"), login.get("password"))
        except picture.PictureError as exc:
            raise HTTPException(503, str(exc)) from exc
        return Response(body, media_type=media, headers={"Cache-Control": "private, max-age=30", **AS_SAID})
    raise HTTPException(404, "The station has no picture.")


@router.post("/station/picture")
async def upload_picture(request: Request, ctx: App, identity: Me) -> dict:
    """Keep the photo in the body (a JPEG, PNG, WebP or GIF of up to 8 MB) as the station's picture."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > picture.MAX_BYTES:
            raise HTTPException(413, "That picture is larger than 8 MB. Choose a smaller one.")

    def keep() -> dict:
        kept = picture.save_upload(ctx.data, bytes(body))
        front = ctx.settings.front_page.model_dump(mode="json")
        ctx.settings = ctx.settings_store.set(front_page={**front, "picture": "upload"})
        with ctx.pool.connection() as con:
            AuthStore(con).audit(
                "picture_uploaded",
                now_ms=ctx.clock(),
                user_id=identity.user_id,
                address=client_address(request.scope),
                bytes=kept["bytes"],
            )
        return kept

    try:
        kept = await run_in_threadpool(keep)  # writing to an SD card mustn't hold up live sound
    except picture.PictureError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"picture": _picture(ctx, ctx.clock()), **kept}


@router.delete("/station/picture")
def remove_picture(request: Request, ctx: App, con: Db, identity: Me) -> dict:
    """Take the uploaded photo away (the front page goes back to having no picture)."""
    removed = picture.remove_upload(ctx.data)
    if ctx.settings.front_page.picture == "upload":
        front = ctx.settings.front_page.model_dump(mode="json")
        ctx.settings = ctx.settings_store.set(front_page={**front, "picture": "none"})
    if removed:
        AuthStore(con).audit(
            "picture_removed",
            now_ms=ctx.clock(),
            user_id=identity.user_id,
            address=client_address(request.scope),
        )
    return {"removed": removed, "picture": _picture(ctx, ctx.clock())}


@router.get("/health")
def health(ctx: App, con: Db, identity: Me) -> dict:
    """How the station is doing. Anyone may ask whether it's up; the details need an account."""
    engine = con.execute("SELECT value FROM meta WHERE key = 'engine.status'").fetchone()
    engine_status = json.loads(engine["value"]) if engine else None
    usage = shutil.disk_usage(ctx.data.root)
    min_free = int(ctx.settings.storage.min_free_gb * 1024**3)
    # The newest counted detection, found from the time index without reading every row.
    last = con.execute(
        f"SELECT start_utc_ms FROM events WHERE status IN {q.COUNTED} ORDER BY start_utc_ms DESC LIMIT 1"
    ).fetchone()
    last_ms = last[0] if last else None
    counts = ctx.counts(con)
    now = ctx.clock()
    fresh = engine_status is not None and now - engine_status.get("updated_utc_ms", 0) < 60_000
    # What the station is asked to do: hold off (Station, Pause) or listen to nothing (every
    # microphone turned off, or none set up beside a BirdNET-Pi, whose microphone isn't taken). Said
    # from the settings, so it is right before the engine has caught up, and on a station whose
    # engine isn't running at all.
    asked = not_listening(ctx.settings, now, beside=ctx.beside.home is not None)
    pause = (
        {
            "by": asked,
            "until_utc_ms": ctx.settings.pause.until_utc_ms
            if asked == "pause" and ctx.settings.pause is not None
            else None,
        }
        if asked
        else None
    )
    if engine_status is None:
        status = "idle"  # no engine has ever run here
    elif engine_status.get("waiting") and fresh:
        status = "waiting"  # up, but BirdNET can't run yet (its files or runtime are missing)
    elif not engine_status.get("running"):
        status = "stopped"
    elif fresh:
        # Up and well, but capturing nothing on purpose: paused from the app, or every source off.
        status = "paused" if engine_status.get("paused") or pause else "ok"
    else:
        status = "degraded"  # it says it is running but has gone quiet
    # What the pages say in place of a warning: that Wrennie has only just started, or its microphones
    # have, so listening is on its way, and that an update is being installed (so it restarts in a
    # moment, or just did).
    starting = (status in ("stopped", "degraded", "idle") and ctx.listens_soon()) or (
        status == "ok" and on_its_way(engine_status)
    )
    updating = releases.being_installed(ctx.data, con)
    # When a microphone or camera last gave sound (or now, while someone has it paused). The updater
    # asks before and after an update: one that leaves the station without sound is undone.
    on_hold = status == "paused" and asked == "pause"
    heard = now if on_hold else last_sound(engine_status or {})
    if not identity.at_least("viewer"):
        from ...auth import AuthStore

        return {
            "status": status,
            "version": __version__,
            "heard_utc_ms": heard,
            "starting": starting,
            "updating": updating and {k: updating[k] for k in ("version", "stage")},
            "setup_needed": not AuthStore(con).has_users(),
        }
    return {
        "status": status,
        "version": __version__,
        "heard_utc_ms": heard,
        "starting": starting,
        "updating": updating,
        "engine": engine_status,
        "pause": pause,
        "database": {
            "schema_version": schema_version(con),
            "events": counts["events"],
            "last_event_utc_ms": last_ms,  # the last counted detection
            "last_event_local_date": from_utc_ms(last_ms, ctx.tz()).date().isoformat() if last_ms else None,
            "size_bytes": ctx.data.db_path.stat().st_size if ctx.data.db_path.exists() else 0,
        },
        "clips": {"count": counts["clips"], "bytes": counts["clip_bytes"]},
        "disk": {
            "total_bytes": usage.total,
            "free_bytes": usage.free,
            "used_percent": round(100 * (usage.total - usage.free) / usage.total, 1),
            # The room the station keeps free, and what it does when there's less (Settings,
            # Recordings and photos): "stop" keeping new recordings, or "thin" old ones.
            "min_free_bytes": min_free,
            "low": usage.free < min_free,
            # ...and whether that is only how the BirdNET-Pi running this station keeps the disk.
            "theirs": full_as_theirs(usage, min_free, ctx.theirs()),
            "when_full": ctx.settings.storage.when_full,
        },
        "jobs": {
            "running": jobs.active(con, now),
            "items": [dict(r) for r in con.execute("SELECT * FROM job_state ORDER BY name")],
        },
    }
