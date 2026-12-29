"""Your own choices: how the app looks and reads for you (theme, units, clock, numbers).

The station has its defaults (Settings → Appearance & units); whatever you choose here applies to
you alone, wherever you sign in. A share link's visitor has no account to keep choices with, so the
app remembers theirs on the device.
"""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ValidationError

from ... import __version__, fmt, scoretip, whatsnew
from ...auth import AuthStore, Identity
from ...settings import Preferences
from ..context import App, AppContext, Db, Me

router = APIRouter(prefix="/api/v2")


class PrefsIn(BaseModel):
    prefs: dict


class TipSeenIn(BaseModel):
    birds: list[int] = Field(default=[], max_length=scoretip.NAMED)


def own_prefs(con: sqlite3.Connection, identity: Identity) -> dict:
    """What this person has chosen (nothing for a visitor), with anything no longer valid dropped."""
    if identity.user_id is None:
        return {}
    stored = AuthStore(con).prefs(identity.user_id)
    fields = Preferences.model_fields
    out = {}
    for key, value in stored.items():
        if key not in fields:
            continue
        try:
            Preferences.model_validate({key: value})
        except ValidationError:
            continue
        out[key] = value
    return out


def prefs_payload(ctx: AppContext, con: sqlite3.Connection, identity: Identity) -> dict:
    """``prefs`` are yours; ``station`` is what applies where you haven't chosen (None: automatic,
    following your device); ``usual`` is how the station itself writes times and numbers (in
    alerts), and ``place`` the customs of where it is, which it follows for what's automatic."""
    return {
        "prefs": own_prefs(con, identity),
        "station": ctx.settings.appearance.model_dump(mode="json"),
        "usual": fmt.header(fmt.station_formats(ctx.settings)),
        "place": fmt.header(fmt.customs(ctx.settings.location.timezone)),
    }


@router.get("/me/prefs")
def my_prefs(ctx: App, con: Db, identity: Me) -> dict:
    return prefs_payload(ctx, con, identity)


@router.put("/me/prefs")
def save_my_prefs(body: PrefsIn, ctx: App, con: Db, identity: Me) -> dict:
    """Replace your choices with ``prefs``; leave a choice out (or null) to follow the station's."""
    if identity.user_id is None:
        raise HTTPException(403, "Sign in with an account to save your own choices.")
    try:
        prefs = Preferences.model_validate(body.prefs)
    except ValidationError as exc:
        raise HTTPException(422, "That isn't one of the choices.") from exc
    AuthStore(con).set_prefs(identity.user_id, prefs.chosen(), now_ms=ctx.clock())
    return prefs_payload(ctx, con, identity)


@router.get("/me/whatsnew")
def whats_new(ctx: App, con: Db, identity: Me) -> dict:
    """What changed in Wrennie since you were last told: ``unread`` is said once, when you open
    the app after a new version is installed; ``notes`` are every version's, to read again.

    Whoever set the station up is told what Wrennie has to offer as they first open it (``first``):
    all of it, from the first version on. Anyone they add later starts from this version."""
    unread: list[dict] = []
    first = False
    if identity.user_id is not None:
        store = AuthStore(con)
        told = store.told_of(identity.user_id)
        if told is not None:
            unread = whatsnew.since(told)
        elif identity.user_id == store.first_user():
            first, unread = True, whatsnew.so_far()
        else:
            store.set_told_of(identity.user_id, __version__, now_ms=ctx.clock())
    return {"version": __version__, "unread": unread, "first": first, "notes": list(whatsnew.notes())}


@router.post("/me/whatsnew/seen")
def saw_whats_new(ctx: App, con: Db, identity: Me) -> dict:
    """You have read it: it isn't shown again until another version is installed."""
    if identity.user_id is not None:
        AuthStore(con).set_told_of(identity.user_id, __version__, now_ms=ctx.clock())
    return {"version": __version__, "unread": [], "first": False, "notes": list(whatsnew.notes())}


@router.get("/me/score-tip")
def score_tip(ctx: App, con: Db, identity: Me) -> dict:
    """The tip about a bird that is often wrong (give just that bird a higher score), the birds it
    would name, and whether it is time to give it to you (``show``)."""
    told = AuthStore(con).score_tip(identity.user_id) if identity.user_id is not None else {}
    out = scoretip.tip(con, told, ctx.clock(), ctx.settings.detection.min_conf)
    return {**out, "show": out["show"] and identity.user_id is not None}


@router.post("/me/score-tip/seen")
def saw_score_tip(body: TipSeenIn, ctx: App, con: Db, identity: Me) -> dict:
    """You have read it, and which birds it named: it isn't given again for those."""
    if identity.user_id is not None:
        store = AuthStore(con)
        told = scoretip.mark(store.score_tip(identity.user_id), body.birds, ctx.clock())
        store.set_score_tip(identity.user_id, told, now_ms=ctx.clock())
    return {"seen": True}
