"""The gate in front of the API: who is asking, and may they?

A pure ASGI middleware, so the live event stream and the microphone stream pass straight through.
It reads the session cookie (or an ``Authorization: Bearer`` token for programs), looks up who that
is, and checks the route's level (``policy.py``). Requests that change something, when made with a
cookie, must carry the session's CSRF token in ``X-CSRF-Token``; and no browser request from another
site may change anything (``Sec-Fetch-Site``).
"""

from __future__ import annotations

import hmac
import json
import time
from collections.abc import Callable
from http.cookies import SimpleCookie

import anyio
from fastapi import HTTPException
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ..store.db import ConnectionPool
from .policy import allows, required
from .store import ANONYMOUS, EXTEND_AFTER_MS, SESSION_MS, AuthStore, Identity

COOKIE = "wrennie_session"
UNSAFE = frozenset({"POST", "PUT", "PATCH", "DELETE"})
CACHE_S = 30.0
OPEN_BYTES = 64 * 1024  # what may be sent to a route open to anyone: a name and a password are far less


def session_cookie(token: str, *, secure: bool, max_age_s: int = SESSION_MS // 1000) -> str:
    cookie = SimpleCookie()
    cookie[COOKIE] = token
    morsel = cookie[COOKIE]
    morsel["path"] = "/"
    morsel["httponly"] = True
    morsel["samesite"] = "Lax"
    morsel["max-age"] = str(max_age_s)
    if secure:
        morsel["secure"] = True
    return morsel.OutputString()


def clear_cookie(*, secure: bool) -> str:
    return session_cookie("", secure=secure, max_age_s=0)


def is_secure(scope: Scope) -> bool:
    return scope.get("scheme") == "https"


def client_address(scope: Scope) -> str | None:
    client = scope.get("client")
    return client[0] if client else None


async def _reply(send: Send, status: int, detail: str) -> None:
    body = json.dumps({"detail": detail}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
        }
    )
    await send({"type": "http.response.body", "body": body})


def _at_most(receive: Receive, most: int) -> Receive:
    """What is sent, refused once it is more than ``most`` bytes. (A body is read whole into memory
    before anyone asks who sent it: a huge one could use up the station's, and stop the listening.)"""
    got = 0

    async def counted() -> Message:
        nonlocal got
        message = await receive()
        got += len(message.get("body", b""))
        if got > most:
            raise HTTPException(413, "That is far more than signing in takes.")
        return message

    return counted


class AuthMiddleware:
    """``cache`` remembers who each token belongs to for half a minute; whoever owns it clears it when
    a session ends or an account changes (``AppContext.forget_sessions``)."""

    def __init__(
        self,
        app: ASGIApp,
        pool: ConnectionPool,
        clock: Callable[[], int],
        cache: dict[str, tuple[float, Identity | None]],
    ) -> None:
        self.app = app
        self.pool = pool
        self.clock = clock
        self._cache = cache

    def _lookup(self, kind: str, token: str) -> Identity | None:
        now = self.clock()
        with self.pool.connection() as con:
            store = AuthStore(con)
            if kind == "bearer":
                return store.token_identity(token, now)
            identity = store.session_identity(token, now)
            if identity is not None and now - (identity.last_used_utc_ms or now) > EXTEND_AFTER_MS:
                store.extend_session(identity.session_id, now)
            return identity

    async def identify(self, scope: Scope) -> Identity:
        headers = Headers(scope=scope)
        auth = headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            kind, token = "bearer", auth[7:].strip()
        else:
            cookie = SimpleCookie()
            try:
                cookie.load(headers.get("cookie", ""))
            except Exception:  # a malformed cookie header: treat as no session
                return ANONYMOUS
            if COOKIE not in cookie or not cookie[COOKIE].value:
                return ANONYMOUS
            kind, token = "cookie", cookie[COOKIE].value
        key = f"{kind}:{token}"
        hit = self._cache.get(key)
        if hit is not None and time.monotonic() - hit[0] < CACHE_S:
            identity = hit[1]
        else:
            identity = await anyio.to_thread.run_sync(self._lookup, kind, token)
            if len(self._cache) > 1000:
                self._cache.clear()
            self._cache[key] = (time.monotonic(), identity)
        return identity or ANONYMOUS

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return
        identity = await self.identify(scope)
        scope["wrennie.identity"] = identity
        scope["wrennie.identify"] = self.identify  # for an answer that goes on for hours to ask again
        method = scope["method"]
        level = required(method, scope["path"])
        if not allows(identity, level):
            if identity.kind == "anonymous":
                await _reply(send, 401, "Sign in to continue.")
            else:
                await _reply(send, 403, "Your account can't do this.")
            return
        if method in UNSAFE:
            if level == "public":
                receive = _at_most(receive, OPEN_BYTES)
            if identity.read_only and level != "public":
                await _reply(send, 403, "This token can only read.")
                return
            headers = Headers(scope=scope)
            if headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
                await _reply(send, 403, "Requests from other sites can't change the station.")
                return
            if identity.via_cookie:
                offered = headers.get("x-csrf-token", "")
                if not identity.csrf or not hmac.compare_digest(offered.encode(), identity.csrf.encode()):
                    await _reply(send, 403, "This page is out of date: reload it and try again.")
                    return
        refresh = (
            identity.via_cookie
            and identity.last_used_utc_ms is not None
            and (self.clock() - identity.last_used_utc_ms > EXTEND_AFTER_MS)
        )
        if not refresh:
            await self.app(scope, receive, send)
            return

        async def with_cookie(message: Message) -> None:
            # The session was extended: send the cookie again so the browser keeps it as long.
            if message["type"] == "http.response.start" and "wrennie.new_cookie" not in scope:
                token = SimpleCookie(Headers(scope=scope).get("cookie", ""))[COOKIE].value
                MutableHeaders(scope=message).append(
                    "set-cookie", session_cookie(token, secure=is_secure(scope))
                )
            await send(message)

        self._cache.clear()
        await self.app(scope, receive, with_cookie)
