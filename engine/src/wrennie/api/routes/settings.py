"""The station's settings: everyone with an account sees a summary; admins change them.

A save carries the revision it started from; if someone else saved in between, it's refused (409)
with the newer settings, so nothing is overwritten unseen. The answer says what the change
affects, and the engine applies it within a couple of seconds (see ``Engine.reload``), reporting the
revision it runs with in its heartbeat.
"""

from __future__ import annotations

import json
import sqlite3

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ... import jobs, logs, weather
from ...auth import AuthStore, client_address
from ...config import WHAT, SettingsRejected, StaleSettings, public_settings
from ...settings import Source
from ...store.repo import INSIGHTS_BASIS, Repository
from ..context import App, AppContext, Db, Me

router = APIRouter(prefix="/api/v2")

# How long the weather's first ask waits while a station is still being set up: its place is given
# on one step and the weather's switch is shown on the next (the app's /setup/choices), so whoever
# turns it off there has had nothing asked about their place.
WEATHER_SETTING_UP_MS = 120_000


class SettingsIn(BaseModel):
    revision: int = Field(ge=0)
    settings: dict


class SourceTestIn(BaseModel):
    source: dict


class SensorsTestIn(BaseModel):
    url: str = Field(max_length=200)
    temperature: str = Field(default="", max_length=120)
    weather: str = Field(default="", max_length=120)
    # None: the token already stored
    token: str | None = Field(default=None, max_length=600)


class CameraTestIn(BaseModel):
    url: str = Field(max_length=300)
    username: str | None = Field(default=None, max_length=120)
    # None: the password already stored
    password: str | None = Field(default=None, max_length=200)


def applied_revision(con: sqlite3.Connection) -> int | None:
    """The settings revision the listening engine last reported running with."""
    row = con.execute("SELECT value FROM meta WHERE key = 'engine.status'").fetchone()
    if row is None:
        return None
    try:
        return json.loads(row[0]).get("settings_revision")
    except ValueError:
        return None


def _moved(ctx: AppContext) -> bool:
    from .moving import taken  # (that module reads this one's)

    return taken(ctx)


def _full(ctx: AppContext, con: sqlite3.Connection) -> dict:
    return public_settings(ctx.settings, ctx.settings_store.secrets, applied_revision=applied_revision(con))


@router.get("/settings")
def settings_view(ctx: App, con: Db, identity: Me) -> dict:
    """Admins get everything they can change (passwords only as whether one is set); everyone else a
    summary without the microphones' devices or the streams' addresses."""
    s = ctx.settings
    if identity.at_least("admin"):
        return _full(ctx, con)
    loc = s.location
    return {
        "station_name": s.station_name,
        "location": {
            "latitude": round(loc.latitude, 2) if loc.latitude is not None else None,
            "longitude": round(loc.longitude, 2) if loc.longitude is not None else None,
            "timezone": loc.timezone,
        },
        "detection": {
            "model": s.detection.model,
            # (BirdNET+ V3.0 whole, or its light build: the Station page says which.)
            "model_size": s.detection.model_size,
            "min_conf": s.detection.min_conf,
            # (What it takes to count, for the detection log to say why a thing did or didn't.)
            "min_hits": s.detection.min_hits,
            "single_hit_conf": s.detection.single_hit_conf,
            "hop_seconds": s.detection.hop_seconds,
            "counts_from": s.detection.counts_from,
            "aside_under": s.detection.aside_under,
            "privacy_threshold": s.detection.privacy_threshold,
            "language": s.detection.language,
        },
        "sources": [{"name": src.name, "kind": src.kind, "enabled": src.enabled} for src in s.sources],
        "storage": {"clip_codec": s.storage.clip_codec},
        "live_audio": s.live_audio,
        "photos": s.photos,
        "weather": s.weather,
        # (No way "back to the old app" once it is stopped and its address is this app's own.)
        "classic_url": None if _moved(ctx) else s.classic_url,
        "appearance": s.appearance.model_dump(mode="json"),
    }


def saved(ctx: AppContext, con: sqlite3.Connection, old, new, effects: list[str], fields: list[str]) -> None:
    """Settings were saved (from Settings, or brought over from BirdNET-Pi): the app's side of it
    applies at once, and whatever now has work to do is told."""
    ctx.settings = new
    if new.front_page != old.front_page or "front_page.camera_credentials" in fields:
        ctx.camera.forget()  # another camera, or another password: nothing kept is of any use
    if new.detailed_logs != old.detailed_logs:
        logs.set_detailed(new.detailed_logs)
    if new.photos and not old.photos:
        jobs.poke(con, "photos", ctx.clock() + 1_000)  # start fetching photos straight away
    # The weather record starts as soon as it can: turned on, or (on as a station comes) the moment
    # the station is given its place, or another one. While a station is still being set up, its
    # owner is shown the switch on the step after the place: the first ask waits for that.
    if new.weather and new.location.is_set and (not old.weather or new.location != old.location):
        due = ctx.clock() + 3_000
        if con.execute("SELECT 1 FROM meta WHERE key = 'setup.finished'").fetchone() is None:
            due = ctx.clock() + WEATHER_SETTING_UP_MS
            weather.wait_until(con, due)  # (the hourly round doesn't come first either)
        jobs.poke(con, "weather", due)
    if new.review.spot_checks and not old.review.spot_checks:
        jobs.poke(con, "spot_checks", ctx.clock() + 3_000)  # yesterday's, so there is something to try
    if "lines" in effects:
        jobs.poke(con, "likely", ctx.clock())  # which birds count changed: what was heard, by it
    if new.review != old.review:
        jobs.poke(con, "snapshot", ctx.clock() + 5_000)  # (Insights say how many checks are waiting)
    if {"location", "names", "counting"} & set(effects):
        # Sunrise, local dates, bird names and what counts as a visit or a rarity run through
        # Insights: work them out again now, not at the next round (the engine renames the birds a
        # moment after a language change).
        if {"location", "counting"} & set(effects):
            Repository(con).bump_meta(INSIGHTS_BASIS)
        jobs.poke(con, "snapshot", ctx.clock() + 5_000)


@router.put("/settings")
def save_settings(body: SettingsIn, request: Request, ctx: App, con: Db, identity: Me):
    try:
        old, new, effects, fields = ctx.settings_store.update(body.settings, body.revision)
    except StaleSettings:
        ctx.settings = ctx.settings_store.current()
        return JSONResponse(
            status_code=409,
            content={
                "detail": "Someone else just changed the settings. Here are the latest ones. Make your change again.",
                "settings": _full(ctx, con),
            },
        )
    except SettingsRejected as exc:
        return JSONResponse(status_code=422, content={"detail": str(exc), "errors": exc.errors})
    saved(ctx, con, old, new, effects, fields)
    AuthStore(con).audit(
        "settings_changed",
        now_ms=ctx.clock(),
        user_id=identity.user_id,
        address=client_address(request.scope),
        revision=new.revision,
        fields=fields,
    )
    return {
        "revision": new.revision,
        "effects": [{"key": e, "text": WHAT[e]} for e in effects],
        "settings": _full(ctx, con),
    }


@router.post("/settings/home-assistant/test")
def test_sensors(body: SensorsTestIn, ctx: App) -> dict:
    """Read the station's own sensors from Home Assistant once, and say what they say (or what's
    wrong, in plain words). Nothing is kept."""
    from ...settings import HomeAssistant

    try:
        ha = HomeAssistant(url=body.url, temperature=body.temperature, weather=body.weather)
    except Exception as exc:
        errors = getattr(exc, "errors", lambda: [])()
        message = (
            errors[0]["msg"].removeprefix("Value error, ")
            if errors
            else "Check the address and the entities."
        )
        return {"ok": False, "message": message}
    token = body.token if body.token is not None else ctx.settings_store.secrets.home_assistant().get("token")
    try:
        reading = weather.read_sensors(
            ctx.sensor_opener, ha.url, token or "", ha.temperature, ha.weather, now_ms=ctx.clock()
        )
    except weather.SensorError as exc:
        return {"ok": False, "message": str(exc)}
    return {"ok": True, "message": f"Home Assistant says: {weather.describe(reading)}.", "reading": reading}


@router.post("/settings/camera/test")
def test_camera(body: CameraTestIn, ctx: App) -> dict:
    """Ask a camera for one still, and say whether it came (or what's wrong, in plain words).
    Nothing is kept. A password typed into the address is used; without one, the one stored."""
    from ... import picture
    from ...config import split_credentials
    from ...settings import FrontPage

    clean, url_user, url_password = split_credentials(body.url)
    try:
        front = FrontPage(picture="camera", camera_url=clean)
    except Exception as exc:
        errors = getattr(exc, "errors", lambda: [])()
        message = errors[0]["msg"].removeprefix("Value error, ") if errors else "Check the camera's address."
        return {"ok": False, "message": message}
    stored = ctx.settings_store.secrets.camera()
    username = body.username or url_user or stored.get("username")
    password = url_password if url_password is not None else body.password
    if password is None:
        password = stored.get("password")
    try:
        data, _media = picture.still(front.camera_url, username, password, ctx.camera.fetcher)
    except picture.PictureError as exc:
        return {"ok": False, "message": str(exc)}
    return {"ok": True, "message": f"The camera sent a picture ({len(data) / 1000:,.0f} KB)."}


@router.get("/settings/microphones")
def microphones(ctx: App) -> dict:
    """The microphones connected to the station's computer, by name, and which of them it listens to
    where none is chosen (None: that can't be told from here)."""
    from ... import soundcards

    def said(card: dict | None) -> dict | None:
        return card and {"device": card["device"], "name": card["name"]}

    return {
        "microphones": [said(card) for card in soundcards.cards()],
        "automatic": said(soundcards.named(ctx.settings.usb_first)),
    }


@router.post("/settings/sources/test")
def test_source(body: SourceTestIn, ctx: App) -> dict:
    """Listen to a microphone or stream for three seconds and say how it sounds. A stream's stored
    password is used unless a new one is given. The microphone Wrennie is listening to already is
    heard through Wrennie: it can't be opened twice."""
    from ... import soundcards
    from ...audio.probe import listen_along, listen_briefly
    from ...config import split_credentials, with_credentials
    from ...runtime import make_source

    raw = dict(body.source)
    username, password = raw.pop("username", None), raw.pop("password", None)
    raw.pop("password_set", None)
    try:
        src = Source.model_validate({"name": raw.get("name") or "Test", **raw})
    except Exception as exc:
        raise HTTPException(422, "Enter the microphone's device name or the stream's address first.") from exc
    if src.kind == "alsa":
        for on in ctx.live() if ctx.live is not None else ():
            if (
                on.device is not None
                and on.opened is not None
                and soundcards.same(src.device, on.device, on.opened, ctx.settings.usb_first)
                and (heard := listen_along(on.ring, on.rate)) is not None
            ):
                return heard.as_dict()
    source = make_source(src, 48000, ctx.settings_store.secrets, usb_first=ctx.settings.usb_first)
    if src.kind == "stream" and (username or password):
        clean, url_user, url_password = split_credentials(src.url)
        source = make_source(src.model_copy(update={"url": clean}), 48000)
        source.command[source.command.index("-i") + 1] = with_credentials(
            clean, username or url_user, password or url_password
        )
    return listen_briefly(source).as_dict()
