"""Where alerts go (admins): targets and their wording, a preview and a test message, which birds
anyone is told about, and what was sent lately."""

from __future__ import annotations

import importlib.util
import json
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ... import fmt, system
from ...auth import AuthStore, client_address
from ...config import SecretStore
from ...models.base import NON_BIRD_CLASSES
from ...notify import compose, delivery
from ...notify.channels import ChannelError, apprise_addresses, apprise_unknown, is_apprise_yaml
from ...notify.phones import PHONES
from ...notify.targets import ALERT_FIELDS, GAP_MINUTES, MONITOR_MINUTES, Target, TargetRejected, Targets
from ...store import Repository
from ..context import App, Db, Me

router = APIRouter(prefix="/api/v2/notify")

Kind = Literal["email", "apprise", "mqtt", "webhook", "birdweather", "monitor"]  # (a phone has its own way)
Level = Literal["reports", "unusual", "firsts", "everything"]


class TargetIn(BaseModel):
    """A new place. The choices left out start as the other places have them (``Targets.shared``)."""

    kind: Kind
    name: str = Field(default="", max_length=60)
    level: Level = "unusual"
    daily_summary: bool = False
    weekly_report: bool = False
    quiet_from: str | None = Field(default=None, max_length=5)
    quiet_to: str | None = Field(default=None, max_length=5)
    config: dict = {}
    secret: dict = {}
    test: bool = False  # send it a test at once, and keep it only if that goes


class TargetPatch(BaseModel):
    name: str | None = Field(default=None, max_length=60)
    enabled: bool | None = None
    level: Level | None = None
    daily_summary: bool | None = None
    weekly_report: bool | None = None
    quiet_from: str | None = Field(default=None, max_length=5)
    quiet_to: str | None = Field(default=None, max_length=5)
    config: dict | None = None
    secret: dict | None = None  # per field: None keeps what's stored, "" forgets it


def _installed(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


@router.get("/targets")
def targets(ctx: App, con: Db) -> dict:
    from ...notify import push

    return {
        "items": [t.public() for t in Targets(con, SecretStore(ctx.data.root)).all()],
        # which kinds this station can send with (Apprise and MQTT are optional extras)
        "available": {
            "phone": push.available(),
            "email": True,
            "webhook": True,
            "apprise": _installed("apprise"),
            "mqtt": _installed("paho"),
            "birdweather": True,
            "monitor": True,
        },
        "devices": push.devices(con),  # the browsers that get alerts
        "location_set": ctx.settings.location.is_set,
        # What a message can say, for writing one's own; and what the station can add to it.
        "placeholders": [{"name": name, "text": text} for name, text in compose.PLACEHOLDERS],
        "defaults": {"gap_minutes": GAP_MINUTES, "every_minutes": MONITOR_MINUTES},
        "photos": ctx.settings.photos,
        "web_address": ctx.settings.web_address,
    }


class PreviewIn(BaseModel):
    title: str = Field(default="", max_length=compose.TEMPLATE_MAX["title"])
    body: str = Field(default="", max_length=compose.TEMPLATE_MAX["body"])
    many_title: str = Field(default="", max_length=compose.TEMPLATE_MAX["many_title"])
    many_line: str = Field(default="", max_length=compose.TEMPLATE_MAX["many_line"])


@router.post("/preview")
def preview(body: PreviewIn, ctx: App, con: Db) -> dict:
    """How an alert would read in this wording: for one bird (the station's latest, or a stand-in),
    and for a few at once. Nothing is sent. Times and numbers are written the station's way, as
    they will be in the alert."""
    templates = body.model_dump()
    strangers = sorted({name for text in templates.values() for name in compose.unknown(text)})
    sample = compose.sample_item(con)
    context = delivery.context(ctx.settings, con)
    formats = fmt.station_formats(ctx.settings)
    station, tz = ctx.settings.station_name, ctx.tz()
    one = compose.news_message([sample], station, tz, context=context, templates=templates)
    several = compose.news_message(
        [sample, *compose.sample_others(sample)], station, tz, context=context, templates=templates
    )
    return {
        "one": fmt.fill_deep({"title": one["title"], "body": one["body"]}, formats),
        "several": fmt.fill_deep({"title": several["title"], "body": several["body"]}, formats),
        "unknown": strangers,  # placeholders Wrennie doesn't know: a target won't take them
        "bird": sample["common_name"],
        "link": bool(ctx.settings.web_address),
    }


# -- which birds anyone is told about ----------------------------------------------------------------


class AlertBirdIn(BaseModel):
    sci_name: str = Field(min_length=3, max_length=120)
    never: bool | None = None  # never tell anyone about it
    listed: bool | None = None  # on the list, for a station that hears about only some birds


@router.get("/birds")
def alert_birds(ctx: App, con: Db) -> dict:
    """The birds no one is told about, and the birds on the list for a station that hears about
    only some (``settings.alerts.birds`` says which of the two the station goes by)."""
    out: dict = {"mode": ctx.settings.alerts.birds, "never": [], "listed": []}
    for r in con.execute(
        "SELECT s.id AS species_id, s.sci_name, s.common_name, p.alerts, p.alert_listed FROM species_prefs p "
        "JOIN species s ON s.id = p.species_id WHERE p.alerts = 'never' OR p.alert_listed = 1 "
        "ORDER BY s.common_name COLLATE NOCASE"
    ):
        bird = {"species_id": r["species_id"], "sci_name": r["sci_name"], "common_name": r["common_name"]}
        if r["alerts"] == "never":
            out["never"].append(bird)
        if r["alert_listed"]:
            out["listed"].append(bird)
    return out


@router.post("/birds")
def set_alert_bird(body: AlertBirdIn, ctx: App, con: Db) -> dict:
    """Put any bird BirdNET knows on one of the two lists, or take it off, by its scientific name."""
    repo = Repository(con)
    known = con.execute("SELECT id FROM species WHERE sci_name = ?", (body.sci_name,)).fetchone()
    if known is None:
        common = ctx.bird_names().get(body.sci_name)
        if common is None or body.sci_name in NON_BIRD_CLASSES:
            raise HTTPException(422, "That isn't a bird BirdNET knows.")
        species_id = repo.ensure_species(body.sci_name, common)
    else:
        species_id = known["id"]
    fields: dict = {}
    if body.never is not None:
        current = con.execute(
            "SELECT alerts FROM species_prefs WHERE species_id = ?", (species_id,)
        ).fetchone()
        if body.never:
            fields["alerts"] = "never"
        elif current is not None and current[0] == "never":
            fields["alerts"] = "unusual"  # back to when it's news
    if body.listed is not None:
        fields["alert_listed"] = int(body.listed)
    if fields:
        repo.set_pref(species_id, **fields)
    return alert_birds(ctx, con)


@router.post("/targets")
def add_target(body: TargetIn, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    store = Targets(con, SecretStore(ctx.data.root))
    # What isn't chosen here starts as the other places have it.
    start = store.shared(body.kind)
    if {"quiet_from", "quiet_to"} & body.model_fields_set:
        start |= {"quiet_from": body.quiet_from, "quiet_to": body.quiet_to}
    for name in {"level", "daily_summary", "weekly_report"} & body.model_fields_set:
        start[name] = getattr(body, name)
    start["config"] = {**start.get("config", {}), **body.config}
    try:
        target_id = store.add(body.kind, body.name, now_ms=ctx.clock(), secret=body.secret, **start)
    except TargetRejected as exc:
        raise HTTPException(422, str(exc)) from exc
    target = store.get(target_id)
    if body.test:
        # A mistyped password is found out here, where it can be typed again, and not by a place that
        # is on the list and never gets anything.
        tried = _try(target, ctx, con)
        if not tried["ok"]:
            store.remove(target_id)
            raise HTTPException(422, tried["message"])
        target = store.get(target_id)
    _added(target, request, ctx, con, identity.user_id)
    out = {"target": target.public()}
    if target.kind == "webhook":
        out["signing_key"] = target.secret.get("signing_key")  # shown once, for the receiving end
    return out


def _added(target: Target, request: Request, ctx: App, con: Db, user_id: int | None) -> None:
    AuthStore(con).audit(
        "notify_target_added",
        now_ms=ctx.clock(),
        user_id=user_id,
        address=client_address(request.scope),
        name=target.name,
        kind=target.kind,
    )


# -- a phone -----------------------------------------------------------------------------------------


class PhoneIn(BaseModel):
    name: str = Field(default="", max_length=40)
    push: dict  # what its browser answered: {endpoint, p256dh, auth}


@router.post("/phone")
def start_phone(request: Request, ctx: App, identity: Me) -> dict:
    """Begin setting up a phone: a code for it (see ``notify/phones.py``), the key it needs to say
    yes, and where on the network at home it finds the station."""
    from ...notify import push

    if not push.available():
        raise HTTPException(409, "Alerts to phones aren't installed on this station.")
    return {
        "code": ctx.phone_codes.new(identity.user_id),
        "key": push.keys(SecretStore(ctx.data.root))["public"],
        "home": system.home_url(request.scope.get("server")),
    }


@router.get("/phone/{code}")
def phone_state(code: str, ctx: App) -> dict:
    """How a phone's setting up goes, for the page that shows its code."""
    phone = ctx.phone_codes.get(code, watched=True)
    if phone is None:
        return {"state": "gone", "message": None, "target_id": None}
    return {"state": phone.state, "message": phone.message, "target_id": phone.target_id}


@router.post("/phone/{code}")
def finish_phone(code: str, body: PhoneIn, request: Request, ctx: App, con: Db) -> dict:
    """The phone's answer, from the phone itself, where nobody need be signed in: the code says it
    may. It becomes a place alerts go once a test gets through to it."""
    phone = ctx.phone_codes.get(code)
    endpoint = str(body.push.get("endpoint"))
    if phone is None or (phone.state == "done" and phone.endpoint != endpoint):
        raise HTTPException(404, "This code no longer works. Get a new one in Wrennie.")
    if phone.state == "trying":
        raise HTTPException(409, "Your station is already sending this phone a test.")
    phone.state, phone.message = "trying", None
    store = Targets(con, SecretStore(ctx.data.root))
    # A phone that is set up again is still one phone: it is tried, and gets each alert once.
    target = store.phone_at(endpoint)
    new = target is None
    try:
        if new:
            taken, name = {t.name for t in store.all()}, f"My {body.name if body.name in PHONES else 'phone'}"
            names = (name if n == 1 else f"{name} {n}" for n in range(1, len(taken) + 2))
            free = next(n for n in names if n not in taken)
            told = {"push": body.push}
            target = store.get(
                store.add("phone", free, now_ms=ctx.clock(), secret=told, **store.shared("phone"))
            )
        tried = _try(target, ctx, con)
        if not tried["ok"]:
            raise TargetRejected(tried["message"])
    except Exception as exc:
        if new and target is not None:
            store.remove(target.id)
        known = isinstance(exc, TargetRejected)
        phone.state = "failed"
        phone.message = (
            str(exc) if known else "Something went wrong on the station. Check its logs for details."
        )
        if known:
            raise HTTPException(422, phone.message) from exc
        raise
    phone.state, phone.endpoint, phone.target_id = "done", endpoint, target.id
    if new:
        _added(target, request, ctx, con, phone.user_id)
    return {"station": ctx.settings.station_name}


@router.patch("/targets/{target_id}")
def change_target(
    target_id: int, body: TargetPatch, request: Request, ctx: App, con: Db, identity: Me
) -> dict:
    store = Targets(con, SecretStore(ctx.data.root))
    try:
        target = store.update(target_id, body.model_dump(exclude_unset=True))
    except KeyError as exc:
        raise HTTPException(404, "No such target") from exc
    except TargetRejected as exc:
        raise HTTPException(422, str(exc)) from exc
    AuthStore(con).audit(
        "notify_target_changed",
        now_ms=ctx.clock(),
        user_id=identity.user_id,
        address=client_address(request.scope),
        name=target.name,
    )
    return {"target": target.public()}


@router.delete("/targets/{target_id}")
def remove_target(target_id: int, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    store = Targets(con, SecretStore(ctx.data.root))
    target = store.get(target_id)
    if target is None or not store.remove(target_id):
        raise HTTPException(404, "No such target")
    AuthStore(con).audit(
        "notify_target_removed",
        now_ms=ctx.clock(),
        user_id=identity.user_id,
        address=client_address(request.scope),
        name=target.name,
    )
    return {"removed": target_id}


@router.post("/targets/{target_id}/test")
def test_target(target_id: int, ctx: App, con: Db) -> dict:
    """Send a test message now and say whether it went."""
    target = Targets(con, SecretStore(ctx.data.root)).get(target_id)
    if target is None:
        raise HTTPException(404, "No such target")
    return _try(target, ctx, con)


def _try(target, ctx: App, con: Db) -> dict:
    target_id = target.id
    try:
        delivery.send_test(ctx.data, target, ctx.settings.station_name, ctx.tz(), **ctx.notify_channels)
    except ChannelError as exc:
        con.execute("UPDATE notify_targets SET last_error = ? WHERE id = ?", (str(exc)[:300], target_id))
        return {"ok": False, "message": str(exc)}
    # It works: a target paused after failures carries on from here.
    con.execute("UPDATE notify_targets SET last_sent_utc_ms = ? WHERE id = ?", (ctx.clock(), target_id))
    Targets(con, SecretStore(ctx.data.root)).afresh(target_id)
    return {"ok": True, "message": "Sent. Check that it arrived." + _left_out(target)}


def _left_out(target) -> str:
    """For Apprise: what of its addresses was left out of the test (and is of every alert)."""
    if target.kind != "apprise":
        return ""
    text = target.secret.get("urls", "")
    unknown = apprise_unknown(text) or []
    lines = [] if is_apprise_yaml(text) else apprise_addresses(text)[1]
    said = []
    if unknown:
        said.append(f"Apprise doesn’t recognize {', '.join(unknown)}, so nothing goes there")
    if len(lines) == 1:
        said.append(f"“{_shown(lines[0])}” isn’t an address, so it was left out")
    elif lines:
        said.append(f"{len(lines)} lines that aren’t addresses were left out")
    return f" ({'; '.join(said)}.)" if said else ""


def _shown(line: str) -> str:
    """A line someone wrote, as it can be shown back: short, and with nothing after a "://"."""
    line = line.split("://", 1)[0] + "://…" if "://" in line else line
    return line if len(line) <= 40 else line[:39] + "…"


@router.get("/recent")
def recent(con: Db, limit: Annotated[int, Query(ge=1, le=200)] = 30) -> dict:
    """What was sent (or tried) lately, newest first, without anything secret."""
    rows = con.execute(
        "SELECT o.id, o.kind, o.status, o.attempts, o.created_utc_ms, o.sent_utc_ms, o.last_error, o.payload, "
        "t.name, t.kind FROM outbox o JOIN notify_targets t ON t.id = o.target_id "
        "ORDER BY o.created_utc_ms DESC, o.id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    items = []
    for r in rows:
        payload = json.loads(r[7])
        about = payload.get("common_name") or payload.get("title")
        items.append(
            {
                "id": r[0],
                "kind": r[1],
                "status": r[2],
                "attempts": r[3],
                "created_utc_ms": r[4],
                "sent_utc_ms": r[5],
                "error": r[6],
                "about": about,
                "news": payload.get("kind") if r[1] == "news" else None,
                "target": r[8],
                "target_kind": r[9],
            }
        )
    return {"items": items}


class PushIn(BaseModel):
    endpoint: str = Field(min_length=10, max_length=1000, pattern=r"^https://")
    keys: dict[str, str]


class PushOut(BaseModel):
    endpoint: str = Field(min_length=10, max_length=1000)


push_router = APIRouter(prefix="/api/v2/push")


@push_router.get("")
def push_info(ctx: App) -> dict:
    """What a browser needs to ask for alerts: whether the station can send them, and its key."""
    from ...notify import push

    if not push.available():
        return {"available": False, "public_key": None}
    return {"available": True, "public_key": push.keys(SecretStore(ctx.data.root))["public"]}


@push_router.post("/subscriptions")
def push_subscribe(body: PushIn, ctx: App, con: Db, identity: Me) -> dict:
    """This browser wants alerts. The station's "Pop-ups" target (made the first time) sends them."""
    from ...notify import push

    if not body.keys.get("p256dh") or not body.keys.get("auth"):
        raise HTTPException(422, "The browser didn't send its keys.")
    store = Targets(con, SecretStore(ctx.data.root))
    target = next((t for t in store.all() if t.kind == "push"), None)
    if target is None:
        target = store.get(store.add("push", "Pop-ups", now_ms=ctx.clock(), **store.shared("push")))
    elif not push.devices(con):
        # Every browser had been taken off: it is new here again, and what it was set to goes.
        start = store.shared("push")
        if start:
            start["config"] = {**dict.fromkeys(ALERT_FIELDS), **start.get("config", {})}
        if target.level == "reports":  # (no alerts about birds: this browser would never say anything)
            start.setdefault("level", "unusual")
        if start:
            store.update(target.id, start)
    push.subscribe(con, identity.user_id, body.endpoint, body.keys["p256dh"], body.keys["auth"], ctx.clock())
    # (Whatever failed before was another browser's trouble: this one hears from the next alert on.)
    return {"target": store.afresh(target.id).public()}


@push_router.post("/here")
def push_here(body: PushOut, con: Db) -> dict:
    """Whether this browser is one that gets alerts (one opened over plain http can't ask itself)."""
    from ...notify import push

    return {"on": push.known(con, body.endpoint)}


@push_router.post("/unsubscribe")
def push_unsubscribe(body: PushOut, con: Db) -> dict:
    from ...notify import push

    return {"removed": push.unsubscribe(con, body.endpoint)}
