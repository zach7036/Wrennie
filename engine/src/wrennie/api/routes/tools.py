"""Looking after the station: what the computer is doing, a check-up with one-press fixes, its
logs, a diagnostics file to send when asking for help, pausing and restarting listening, restarting
or shutting down the computer, setting its clock, and starting over.

Nothing here runs as root. Restarting Wrennie, restarting or shutting down the computer and setting
the clock are asked of a small helper (``wrennie/power.py``) that does only those four things.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import logging
import shutil
import sqlite3
import zipfile
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, Field

from ... import PRODUCT, __version__, checkup, fmt, jobs, logs, power, runtime, startover, system
from ...auth import AuthStore, client_address
from ...config import public_settings, redact
from ...engine import RESTART_KEY
from ...oldapp import named, named_all
from ...store import Repository, schema_version
from ...timeutil import day_bounds_utc_ms, from_utc_ms
from ..context import App, AppContext, Db, Me
from .backups import FULL_LOCK
from .backups import _lock as backup_lock
from .backups import _task as backup_task

log = logging.getLogger("wrennie.backup")
router = APIRouter(prefix="/api/v2")


def _audit(ctx: AppContext, con, request: Request, identity, action: str, **details) -> None:
    AuthStore(con).audit(
        action,
        now_ms=ctx.clock(),
        user_id=identity.user_id,
        address=client_address(request.scope),
        **details,
    )


# -- the computer -------------------------------------------------------------------------------------


@router.get("/system")
def system_info(ctx: App, con: Db) -> dict:
    """What the computer under the station is doing, and its versions as text to copy."""
    details = system.info()
    model = con.execute("SELECT value FROM meta WHERE key = 'engine.status'").fetchone()
    try:
        running = (json.loads(model[0]).get("model") or {}) if model else {}
    except ValueError:
        running = {}
    named = f"{running['name']} {running['version']}" if running.get("name") else None
    details["versions"] = system.version_text(details, schema_version(con), named)
    # Whether the station can restart itself, reboot or shut down (set up by the installer), and
    # what it was last asked to do. ("power" is the Pi's own account of its power supply.)
    details["helper"] = {"available": power.available(), "last": power.last(ctx.data.root)}
    return details


# -- the check-up ---------------------------------------------------------------------------------------


def _checkup(ctx: AppContext, con) -> dict:
    result = checkup.run(
        con,
        ctx.data,
        ctx.settings,
        now_ms=ctx.clock(),
        tz=ctx.tz(),
        power_ready=power.available(),
        beside=ctx.beside.home is not None,
        theirs=ctx.theirs(),
        listens_soon=ctx.listens_soon(),
        works_soon=ctx.runner is not None and ctx.just_started(),
    )
    result["summary"] = checkup.summary(result)
    return named_all(result, ctx.beside.name)


@router.get("/checkup")
def check_up(ctx: App, con: Db) -> dict:
    """Each thing the station depends on, how it is doing, and what to do about it."""
    return _checkup(ctx, con)


class FixIn(BaseModel):
    utc_ms: int | None = None  # for "clock": the time on the device asking


FIXES = (
    "resume",
    "restart-listening",
    "use-microphone",
    "restart-wrennie",
    "weather",
    "photos",
    "backup",
    "clock",
)


@router.post("/checkup/fix/{name}")
def fix(name: str, request: Request, ctx: App, con: Db, identity: Me, body: FixIn | None = None) -> dict:
    """Put one thing right, the way the check-up offered: ``name`` is one of ``FIXES``."""
    if name not in FIXES:
        raise HTTPException(404, "That isn't something the check-up can do.")
    now = ctx.clock()
    if name == "resume":
        ctx.settings = ctx.settings_store.set(pause=None)
        said = "Listening will start again in a few seconds."
    elif name == "use-microphone":
        # In place of a BirdNET-Pi's live stream, once BirdNET-Pi no longer records: never while it
        # does, or the two would fight over the microphone (and BirdNET-Pi would stop recording).
        if system.others_recording():
            raise HTTPException(
                409,
                "BirdNET-Pi or another program is still using the microphone, so Wrennie can’t. Stop "
                "that program first, then try again.",
            )
        current = ctx.settings_store.current()
        stream = any(runtime.birdnet_pi_stream(s) and s.enabled for s in current.sources)
        ctx.settings = ctx.settings_store.set(sources=runtime.with_microphone(current))
        said = "Wrennie will start listening to the microphone in a few seconds." + (
            " BirdNET-Pi’s live stream is turned off. You can turn it back on in Settings → Listening."
            if stream
            else ""
        )
    elif name == "restart-listening":
        Repository(con).bump_meta(RESTART_KEY)
        said = "Every microphone and stream is restarting."
    elif name in ("restart-wrennie", "clock"):
        if not power.available():
            raise HTTPException(
                409, "This station wasn't set up with Wrennie's installer, so it can't do this automatically."
            )
        if name == "clock":
            if body is None or body.utc_ms is None:
                raise HTTPException(422, "The time to set it to is missing.")
            power.ask(ctx.data.root, "clock", utc_ms=body.utc_ms)
            said = (
                "The clock will be set in a few seconds, unless the computer already sets it automatically."
            )
        else:
            power.ask(ctx.data.root, "restart")
            said = "Wrennie is restarting. It will be back in about half a minute."
    elif name == "weather":
        jobs.poke(con, "weather", now)
        jobs.poke(con, "sensors", now)
        said = "The weather will update in a few seconds."
    elif name == "photos":
        jobs.poke(con, "photos", now)
        said = "Photos will start downloading in a few seconds."
    else:
        started = backup_task(ctx).start(ctx.data, ctx.settings.storage.backup_secrets)
        said = "A backup is being made." if started else "A backup is already being made."
    _audit(ctx, con, request, identity, "checkup_fix", fix=name)
    return {"fix": name, "said": named(said, ctx.beside.name)}


# -- logs -----------------------------------------------------------------------------------------------


@router.get("/logs")
def read_logs(
    ctx: App,
    level: Literal["debug", "info", "warning", "error"] = "info",
    q: Annotated[str, Query(max_length=80)] = "",
    limit: Annotated[int, Query(ge=1, le=2000)] = 400,
) -> dict:
    """The station's latest log lines at ``level`` or worse, oldest first; ``q`` keeps those with
    that text in them. These are the lines since Wrennie last started; the file to download has
    the ones from before as well."""
    return {
        "lines": logs.RING.tail(level=level, contains=q, limit=limit),
        "detailed": ctx.settings.detailed_logs,
        "kept": bool(logs.files(ctx.data.logs)),
    }


@router.get("/logs.txt")
def download_logs(ctx: App) -> PlainTextResponse:
    """Everything kept, as one file."""
    stamp = from_utc_ms(ctx.clock(), ctx.tz()).strftime("%Y%m%d-%H%M")
    return PlainTextResponse(
        logs.text(ctx.data.logs),
        headers={"Content-Disposition": f'attachment; filename="wrennie-logs-{stamp}.txt"'},
    )


# -- a diagnostics file ---------------------------------------------------------------------------------


def _shareable_settings(ctx: AppContext) -> dict:
    """The settings without what says where the station is or how to reach anything, and without the
    words its owner wrote (the station's name, its note, its picture's caption: people put their
    street in those): fit to post in a forum when asking for help."""
    body = public_settings(ctx.settings, ctx.settings_store.secrets, applied_revision=None)
    body.pop("applied_revision", None)
    place = body.get("location") or {}
    body["location"] = {"set": place.get("latitude") is not None, "timezone": place.get("timezone")}
    for source in body.get("sources") or []:
        if source.get("url"):
            source["url"] = source["url"].split("://", 1)[0] + "://…"
        source.pop("username", None)
    front = body.get("front_page") or {}
    body["station_name"] = "…" if body.get("station_name") else None
    if front:
        for written in ("note", "caption"):
            front[written] = bool(front.get(written))
        front["camera_url"] = bool(front.get("camera_url"))
        front.pop("camera_username", None)
    assistant = body.get("home_assistant") or {}
    body["home_assistant"] = {
        "set": bool(assistant.get("url")),
        "token_set": bool(assistant.get("token_set")),
    }
    for key in ("web_address", "classic_url"):
        body[key] = bool(body.get(key))
    return body


def _shareable_logs(ctx: AppContext) -> str:
    """The latest lines, without the address of any camera or stream (older lines may name one)."""
    text = "".join(logs.text(ctx.data.logs).splitlines(keepends=True)[-3000:])
    addresses = [s.url for s in ctx.settings.sources if s.url] + [ctx.settings.front_page.camera_url]
    for address in sorted(filter(None, addresses), key=len, reverse=True):
        text = text.replace(address, address.split("://", 1)[0] + "://…")
        # (the host alone, too: it says where on their network, or on the internet, the camera is)
        host = urlsplit(address).hostname
        if host and len(host) > 3 and host not in ("localhost", "127.0.0.1"):
            text = text.replace(host, "…")
    return redact(_unnamed(ctx, text))


def _unnamed(ctx: AppContext, text: str) -> str:
    """``text`` without the station's own name (a short one, or the app's, says nothing of anyone)."""
    name = ctx.settings.station_name.strip()
    return text if len(name) < 4 or name.lower() in PRODUCT.lower() else text.replace(name, "…")


def _unnamed_json(ctx: AppContext, value: object) -> str:
    """The same for what goes out as JSON: only in the words in it, so that a station named "true" or
    "events" leaves a file that can still be read."""

    def without(part: object) -> object:
        if isinstance(part, str):
            return _unnamed(ctx, part)
        if isinstance(part, dict):
            return {k: without(v) for k, v in part.items()}
        return [without(v) for v in part] if isinstance(part, list | tuple) else part

    return json.dumps(without(value), indent=2, ensure_ascii=False)


@router.get("/diagnostics.zip")
def diagnostics(request: Request, ctx: App, con: Db, identity: Me) -> Response:
    """A small file to send when asking for help: versions, the check-up, what the computer is
    doing, the settings and the latest logs. No detections, no recordings, no passwords or
    tokens, and nothing that says where the station is but its time zone."""
    formats = fmt.station_formats(ctx.settings)
    now = ctx.clock()
    details = system.info()
    for private in ("hostname", "addresses"):
        details.pop(private, None)
    result = fmt.fill_deep(_checkup(ctx, con), formats)
    state, engine = checkup.engine_state(con, now)
    usage = shutil.disk_usage(ctx.data.root)
    counts = ctx.counts(con)
    health = {
        "status": state,
        "engine": engine,
        "database": {
            "schema": schema_version(con),
            "detections": counts["events"],
            "recordings": counts["clips"],
            "bytes": ctx.data.db_path.stat().st_size if ctx.data.db_path.exists() else 0,
        },
        "disk": {"total_bytes": usage.total, "free_bytes": usage.free},
        "jobs": [dict(r) for r in con.execute("SELECT * FROM job_state ORDER BY name")],
    }
    lines = [f"[{i['state']:<7}] {i['title']}: {i['text']}" for i in result["items"]]
    about = "\n".join(
        [
            f"{PRODUCT} diagnostics",
            from_utc_ms(now, ctx.tz()).strftime("Made %Y-%m-%d %H:%M (%Z)"),
            "",
            system.version_text(details, schema_version(con)),
            "",
            f"Check-up: {result['summary']}",
            *lines,
            "",
            "This file holds no detections or recordings, no passwords or tokens, and nothing that",
            "says where the station is but its time zone. The station's name, its note and its picture's",
            "caption are left out. Its logs can name birds and the station's microphones.",
        ]
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("about.txt", _unnamed(ctx, about) + "\n")
        bundle.writestr("system.json", json.dumps(details, indent=2))
        bundle.writestr("checkup.json", _unnamed_json(ctx, result))
        bundle.writestr("health.json", _unnamed_json(ctx, fmt.fill_deep(health, formats)))
        bundle.writestr("settings.json", json.dumps(_shareable_settings(ctx), indent=2, ensure_ascii=False))
        bundle.writestr("logs.txt", _shareable_logs(ctx))
    _audit(ctx, con, request, identity, "diagnostics_made")
    stamp = from_utc_ms(now, ctx.tz()).strftime("%Y%m%d-%H%M")
    return Response(
        buffer.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="wrennie-diagnostics-{stamp}.zip"'},
    )


# -- listening: pause, resume, restart ------------------------------------------------------------------


class PauseIn(BaseModel):
    # An hour, until tomorrow (the station's midnight), or until someone starts it again.
    until: Literal["hour", "tomorrow", "resumed"] = Field(alias="for")

    model_config = {"populate_by_name": True}


@router.post("/listening/pause")
def pause(body: PauseIn, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    """Stop capturing for a while. The app, its history and everything already heard carry on."""
    now = ctx.clock()
    if body.until == "hour":
        until = now + 3_600_000
    elif body.until == "tomorrow":
        today = from_utc_ms(now, ctx.tz()).date()
        until = day_bounds_utc_ms(today + dt.timedelta(days=1), ctx.tz())[0]
    else:
        until = None
    ctx.settings = ctx.settings_store.set(pause={"until_utc_ms": until})
    _audit(ctx, con, request, identity, "listening_paused", until_utc_ms=until)
    return {"paused": True, "until_utc_ms": until}


@router.post("/listening/resume")
def resume(request: Request, ctx: App, con: Db, identity: Me) -> dict:
    ctx.settings = ctx.settings_store.set(pause=None)
    _audit(ctx, con, request, identity, "listening_resumed")
    return {"paused": False}


@router.post("/listening/restart")
def restart_listening(request: Request, ctx: App, con: Db, identity: Me) -> dict:
    """Start every microphone and stream afresh (a stuck sound card, a camera that changed)."""
    Repository(con).bump_meta(RESTART_KEY)
    _audit(ctx, con, request, identity, "listening_restarted")
    return {"restarting": True}


# -- the computer's power, and its clock ------------------------------------------------------------------


class PowerIn(BaseModel):
    action: Literal["restart", "reboot", "shutdown"]


@router.post("/power", status_code=202)
def ask_power(body: PowerIn, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    """Restart Wrennie, or restart or shut down the computer it runs on."""
    if not power.available():
        raise HTTPException(
            409, "This station wasn't set up with Wrennie's installer, so it can't do this automatically."
        )
    power.ask(ctx.data.root, body.action)
    _audit(ctx, con, request, identity, f"power_{body.action}")
    return {"asked": body.action}


class ClockIn(BaseModel):
    utc_ms: int = Field(ge=power.EARLIEST_MS, le=power.LATEST_MS)


@router.post("/clock", status_code=202)
def set_clock(body: ClockIn, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    """Set the computer's clock to the time on the device asking. Done only when the computer
    isn't keeping its clock right itself."""
    if not power.available():
        raise HTTPException(
            409, "This station wasn't set up with Wrennie's installer, so it can't do this automatically."
        )
    power.ask(ctx.data.root, "clock", utc_ms=body.utc_ms)
    _audit(ctx, con, request, identity, "clock_set", utc_ms=body.utc_ms)
    return {"asked": "clock"}


# -- starting over ----------------------------------------------------------------------------------------


class StartOverIn(BaseModel):
    confirm: str = Field(max_length=40)


@router.get("/start-over")
def start_over_preview(ctx: App, con: Db) -> dict:
    """What starting over would remove, and what has to be typed to do it."""
    return {**startover.what_goes(con, ctx.data), "confirm": startover.CONFIRM, "version": __version__}


@router.post("/start-over")
def start_over(body: StartOverIn, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    """Remove every detection and recording. The station's settings, people, alerts, photos,
    weather and notes stay, and it carries on listening."""
    if body.confirm.strip().lower() != startover.CONFIRM:
        raise HTTPException(422, f"Type “{startover.CONFIRM}” to go ahead.")
    if ctx.importer.running:
        raise HTTPException(409, "History is being brought over right now. Wait for it to finish first.")
    # (Neither kind of backup is under way, and neither begins while this lasts: the recordings of a
    # full one are read until the last moment of its download.)
    downloading = backup_lock(ctx, FULL_LOCK)
    if not downloading.acquire(blocking=False):
        raise HTTPException(
            409,
            "A full backup is still downloading. If you started over now, the recordings that haven’t been "
            "copied yet would be missing from it. Try again after it finishes.",
        )
    try:
        with backup_task(ctx).still() as still:
            if not still:
                raise HTTPException(
                    409,
                    "A backup is still being made. If you started over now, your detections could be missing "
                    "from it. Try again after it finishes.",
                )
            removed = startover.start_over(ctx.data)
    except (sqlite3.Error, OSError) as exc:
        log.exception("starting over didn't work")
        raise HTTPException(
            503, f"Starting over didn’t work, so nothing was deleted. Try again in a few minutes. ({exc})"
        ) from exc
    finally:
        downloading.release()
    ctx.insights_cache.clear()
    ctx.changed(con)
    _audit(ctx, con, request, identity, "started_over", detections=removed["detections"])
    return removed
