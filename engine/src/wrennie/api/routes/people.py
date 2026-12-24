"""Running the station's accounts (admins only): people, share links, tokens for programs, the log."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ...auth import AuthStore, PasswordRejected, client_address
from ..context import App, Db, Me

router = APIRouter(prefix="/api/v2")

Role = Literal["admin", "member", "viewer"]


class PersonIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    display_name: str | None = Field(default=None, max_length=60)
    role: Role = "viewer"
    password: str = Field(min_length=1, max_length=1024)


class PersonPatch(BaseModel):
    display_name: str | None = Field(default=None, max_length=60)
    role: Role | None = None
    disabled: bool | None = None
    password: str | None = Field(default=None, min_length=1, max_length=1024)


class LinkIn(BaseModel):
    label: str = Field(default="Shared link", max_length=60)
    can_listen: bool = False
    expires_days: int | None = Field(default=None, ge=1, le=3650)


class TokenIn(BaseModel):
    label: str = Field(min_length=1, max_length=60)
    scope: Literal["read", "write"] = "read"


@router.get("/people")
def people(con: Db, identity: Me) -> dict:
    return {"items": AuthStore(con).users(), "you": identity.user_id}


@router.post("/people")
def add_person(body: PersonIn, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    store = AuthStore(con)
    now = ctx.clock()
    try:
        user_id = store.add_user(
            body.name, body.password, role=body.role, display_name=body.display_name, now_ms=now
        )
    except (ValueError, PasswordRejected) as exc:
        raise HTTPException(422, str(exc)) from exc
    store.audit(
        "person_added",
        now_ms=now,
        user_id=identity.user_id,
        address=client_address(request.scope),
        name=(store.user(user_id) or {}).get("display_name") or body.name.strip(),
        role=body.role,
    )
    return {"id": user_id, **(store.user(user_id) or {})}


@router.patch("/people/{user_id}")
def change_person(user_id: int, body: PersonPatch, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    store = AuthStore(con)
    now = ctx.clock()
    try:
        store.update_user(user_id, role=body.role, display_name=body.display_name, disabled=body.disabled)
        if body.password is not None:
            store.set_password(user_id, body.password, now_ms=now)
            store.end_sessions(user_id)
    except KeyError as exc:
        raise HTTPException(404, "No such person") from exc
    except (ValueError, PasswordRejected) as exc:
        raise HTTPException(422, str(exc)) from exc
    changed = [k for k, v in body.model_dump().items() if v is not None]
    store.audit(
        "person_changed",
        now_ms=now,
        user_id=identity.user_id,
        address=client_address(request.scope),
        person=user_id,
        name=(store.user(user_id) or {}).get("display_name"),
        changed=changed,
    )
    ctx.forget_sessions()
    return store.user(user_id) or {}


@router.delete("/people/{user_id}")
def remove_person(user_id: int, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    store = AuthStore(con)
    person = store.user(user_id) or {}
    try:
        store.remove_user(user_id)
    except KeyError as exc:
        raise HTTPException(404, "No such person") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    store.audit(
        "person_removed",
        now_ms=ctx.clock(),
        user_id=identity.user_id,
        address=client_address(request.scope),
        person=user_id,
        name=person.get("display_name"),
    )
    ctx.forget_sessions()
    return {"removed": user_id}


@router.get("/share-links")
def share_links(con: Db) -> dict:
    return {"items": AuthStore(con).share_links()}


@router.post("/share-links")
def add_share_link(body: LinkIn, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    """A new link. Its secret is in the answer once, and never again."""
    store = AuthStore(con)
    now = ctx.clock()
    expires = now + body.expires_days * 86_400_000 if body.expires_days else None
    link_id, secret = store.add_share_link(
        body.label,
        can_listen=body.can_listen,
        created_by=identity.user_id,
        now_ms=now,
        expires_utc_ms=expires,
    )
    store.audit(
        "share_link_added",
        now_ms=now,
        user_id=identity.user_id,
        address=client_address(request.scope),
        link=link_id,
        can_listen=body.can_listen,
    )
    return {"id": link_id, "path": f"/share/{secret}", "expires_utc_ms": expires}


@router.delete("/share-links/{link_id}")
def revoke_share_link(link_id: int, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    store = AuthStore(con)
    if not store.revoke_share_link(link_id, now_ms=ctx.clock()):
        raise HTTPException(404, "No such link")
    store.audit(
        "share_link_removed",
        now_ms=ctx.clock(),
        user_id=identity.user_id,
        address=client_address(request.scope),
        link=link_id,
    )
    ctx.forget_sessions()
    return {"removed": link_id}


@router.get("/tokens")
def tokens(con: Db) -> dict:
    return {"items": AuthStore(con).tokens()}


@router.post("/tokens")
def add_token(body: TokenIn, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    """A token for a program (Home Assistant, a script), acting as you. Shown once, in this answer."""
    if identity.user_id is None:
        raise HTTPException(403, "Only an account can make tokens.")
    store = AuthStore(con)
    token_id, token = store.add_token(identity.user_id, body.label, body.scope, now_ms=ctx.clock())
    store.audit(
        "token_added",
        now_ms=ctx.clock(),
        user_id=identity.user_id,
        address=client_address(request.scope),
        token=token_id,
        scope=body.scope,
    )
    return {"id": token_id, "token": token}


@router.delete("/tokens/{token_id}")
def revoke_token(token_id: int, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    store = AuthStore(con)
    if not store.revoke_token(token_id, now_ms=ctx.clock()):
        raise HTTPException(404, "No such token")
    store.audit(
        "token_removed",
        now_ms=ctx.clock(),
        user_id=identity.user_id,
        address=client_address(request.scope),
        token=token_id,
    )
    ctx.forget_sessions()
    return {"removed": token_id}


@router.get("/audit")
def audit(con: Db, limit: Annotated[int, Query(ge=1, le=500)] = 100) -> dict:
    return {"items": AuthStore(con).audit_log(limit)}
