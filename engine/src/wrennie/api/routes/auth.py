"""Signing in and out: the first account, passwords, share links, and where you're signed in."""

from __future__ import annotations

import logging
import math
import sqlite3

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ...auth import (
    AuthStore,
    Identity,
    PasswordRejected,
    check_code,
    clear_code,
    clear_cookie,
    client_address,
    is_secure,
    session_cookie,
)
from ..context import App, AppContext, Db, Me
from .me import prefs_payload

log = logging.getLogger("wrennie.auth")
router = APIRouter(prefix="/api/v2")


class SetupIn(BaseModel):
    code: str = Field(min_length=4, max_length=20)
    name: str = Field(min_length=1, max_length=60)
    display_name: str | None = Field(default=None, max_length=60)
    password: str = Field(min_length=1, max_length=1024)


class LoginIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    password: str = Field(min_length=1, max_length=1024)


class ShareIn(BaseModel):
    token: str = Field(min_length=10, max_length=100)


class PasswordIn(BaseModel):
    current: str = Field(min_length=1, max_length=1024)
    new: str = Field(min_length=1, max_length=1024)


def me_payload(ctx: AppContext, con: sqlite3.Connection, identity: Identity) -> dict:
    out = {
        **identity.public(),
        "csrf": identity.csrf,
        "setup_needed": not AuthStore(con).has_users(),
        "demo": ctx.settings.demo,
        "station": ctx.settings.station_name,
        # How the app looks and reads: this person's choices over the station's (routes/me.py).
        "appearance": prefs_payload(ctx, con, identity),
    }
    if out["setup_needed"] or identity.at_least("admin"):
        # Wrennie runs the station in place of the BirdNET-Pi on its computer (the installer moved
        # it): setting up is then a matter of an account, and of saying what came over.
        from .moving import taken

        out["moved"] = taken(ctx)
    if (out["setup_needed"] or identity.kind == "user") and ctx.beside.found:
        out["old_app"] = ctx.beside.name  # what the app on this computer that came before is called
    if identity.at_least("admin"):  # whether the setup wizard has been seen through (or needn't be)
        seen = con.execute("SELECT 1 FROM meta WHERE key = 'setup.finished'").fetchone() is not None
        out["setup_finished"] = (
            ctx.settings.demo
            or seen
            or con.execute("SELECT 1 FROM events LIMIT 1").fetchone() is not None  # a station already in use
        )
        # A station that has moved, whose owner hasn't yet been shown what came over with it.
        out["moved_welcome"] = bool(out.get("moved")) and not seen
    return out


def _device(request: Request) -> str:
    """A short description of the browser, for the list of places you're signed in."""
    agent = request.headers.get("user-agent", "")
    for needle, name in (
        ("iPhone", "iPhone"),
        ("iPad", "iPad"),
        ("Android", "Android"),
        ("Macintosh", "Mac"),
        ("Windows", "Windows"),
        ("Linux", "Linux"),
    ):
        if needle in agent:
            browser = next((b for b in ("Edg", "Firefox", "Chrome", "Safari") if b in agent), "")
            label = {"Edg": "Edge"}.get(browser, browser) or "Browser"
            return f"{label} on {name}"
    return "A browser" if agent else "A program"


def _sign_in(
    request: Request,
    response: Response,
    ctx: AppContext,
    con: sqlite3.Connection,
    *,
    user_id: int | None = None,
    share_link_id: int | None = None,
) -> Identity:
    store = AuthStore(con)
    now = ctx.clock()
    token = store.start_session(
        now_ms=now, user_id=user_id, share_link_id=share_link_id, label=_device(request)
    )
    response.headers.append("set-cookie", session_cookie(token, secure=is_secure(request.scope)))
    request.scope["wrennie.new_cookie"] = True
    ctx.forget_sessions()
    identity = store.session_identity(token, now)
    assert identity is not None
    return identity


def _too_many(wait_s: float) -> HTTPException:
    seconds = max(1, math.ceil(wait_s))
    return HTTPException(
        429, f"Too many tries. Wait {seconds} seconds and try again.", headers={"Retry-After": str(seconds)}
    )


@router.get("/auth/me")
def me(ctx: App, con: Db, identity: Me) -> dict:
    """Who you are here (or that you're not signed in), and whether the station still needs setting up."""
    return me_payload(ctx, con, identity)


@router.post("/auth/setup")
def setup(body: SetupIn, request: Request, response: Response, ctx: App, con: Db) -> dict:
    """Create the station's first account (an admin), with the station's setup code."""
    store = AuthStore(con)
    if store.has_users():
        raise HTTPException(409, "This station is already set up: sign in instead.")
    if (wait := ctx.throttle.wait("setup")) > 0:
        raise _too_many(wait)
    if not check_code(ctx.data.root, body.code):
        ctx.throttle.failed("setup")
        raise HTTPException(
            403, "That isn't this station's setup code. It's the one the installer ended with."
        )
    now = ctx.clock()
    try:
        user_id = store.add_user(
            body.name, body.password, role="admin", display_name=body.display_name, now_ms=now
        )
    except (ValueError, PasswordRejected) as exc:
        raise HTTPException(422, str(exc)) from exc
    clear_code(ctx.data.root)
    store.audit("setup", now_ms=now, user_id=user_id, address=client_address(request.scope))
    identity = _sign_in(request, response, ctx, con, user_id=user_id)
    from .moving import settle_once, taken

    if taken(ctx):
        # A station that has moved: BirdNET-Pi's settings come over now, by themselves, so that it
        # is set up as it was by the time its owner looks. (Whatever goes wrong with that, the
        # account is made: the settings can be looked through in Settings all the same.)
        try:
            settle_once(request, ctx, con, user_id)
        except Exception as exc:
            log.warning("BirdNET-Pi's settings couldn't be brought over as the station was claimed: %s", exc)
    return me_payload(ctx, con, identity)


def _checked(ctx: AppContext, store: AuthStore, keys: tuple[str, ...], name: str, password: str):
    """The account with this name and password, or None: one of a few looked at at a time, and
    slowed down after several wrong ones."""
    with ctx.throttle.place() as free:
        if not free:
            raise _too_many(2)
        if (wait := ctx.throttle.attempt(*keys)) > 0:
            raise _too_many(wait)
        user = store.check_password(name, password)
        if user is not None:
            ctx.throttle.succeeded(*keys)
        return user


@router.post("/auth/login")
def login(body: LoginIn, request: Request, response: Response, ctx: App, con: Db) -> dict:
    keys = (f"name:{body.name.strip().lower()}", f"address:{client_address(request.scope)}")
    store = AuthStore(con)
    user = _checked(ctx, store, keys, body.name, body.password)
    now = ctx.clock()
    if user is None:
        store.audit(
            "sign_in_failed", now_ms=now, address=client_address(request.scope), name=body.name.strip()[:60]
        )
        raise HTTPException(401, "That name and password don't match an account here.")
    store.audit("sign_in", now_ms=now, user_id=user["id"], address=client_address(request.scope))
    return me_payload(ctx, con, _sign_in(request, response, ctx, con, user_id=user["id"]))


@router.post("/auth/logout")
def logout(request: Request, response: Response, ctx: App, con: Db, identity: Me) -> dict:
    if identity.session_id is not None:
        AuthStore(con).end_session(identity.session_id)
    response.headers.append("set-cookie", clear_cookie(secure=is_secure(request.scope)))
    request.scope["wrennie.new_cookie"] = True
    ctx.forget_sessions()
    return {"signed_out": True}


@router.post("/auth/share")
def open_share_link(body: ShareIn, request: Request, response: Response, ctx: App, con: Db) -> dict:
    """Open a share link: its visitor can look around (and listen, if the link allows) without an account."""
    link = AuthStore(con).share_link_for(body.token, ctx.clock())
    if link is None:
        raise HTTPException(404, "This link has expired or been turned off.")
    return me_payload(ctx, con, _sign_in(request, response, ctx, con, share_link_id=link["id"]))


@router.post("/auth/password")
def change_password(body: PasswordIn, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    if identity.user_id is None:
        raise HTTPException(403, "Only an account has a password.")
    store = AuthStore(con)
    user = store.user(identity.user_id)
    keys = (f"password:{identity.user_id}",)  # (apart from signing in: a wrong one here locks nobody out)
    if user is None or _checked(ctx, store, keys, user["name"], body.current) is None:
        raise HTTPException(403, "Your current password doesn't match.")
    now = ctx.clock()
    try:
        store.set_password(identity.user_id, body.new, now_ms=now)
    except PasswordRejected as exc:
        raise HTTPException(422, str(exc)) from exc
    store.end_sessions(identity.user_id, keep=identity.session_id)  # sign out everywhere else
    store.audit(
        "password_changed", now_ms=now, user_id=identity.user_id, address=client_address(request.scope)
    )
    ctx.forget_sessions()
    return {"changed": True}


@router.get("/auth/sessions")
def my_sessions(con: Db, identity: Me) -> dict:
    """Where you're signed in."""
    if identity.user_id is None:
        return {"items": []}
    items = AuthStore(con).sessions(identity.user_id)
    return {"items": [{**s, "current": s["id"] == identity.session_id} for s in items]}


@router.delete("/auth/sessions/{session_id}")
def end_my_session(session_id: int, ctx: App, con: Db, identity: Me) -> dict:
    store = AuthStore(con)
    if identity.user_id is None or session_id not in {s["id"] for s in store.sessions(identity.user_id)}:
        raise HTTPException(404, "No such session")
    store.end_session(session_id)
    ctx.forget_sessions()
    return {"ended": session_id}
