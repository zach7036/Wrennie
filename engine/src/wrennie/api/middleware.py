"""Middleware that stays out of the way of streams: timing for every API response, compression
for the JSON the app reads (never for live audio, recordings or the event stream), and times and
numbers written the way whoever is asking reads them."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.gzip import DEFAULT_EXCLUDED_CONTENT_TYPES
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .. import fmt

log = logging.getLogger("wrennie.api")

SLOW_MS = 500.0
# Audio, images and the event stream are left as they are: compressing them costs the Pi for nothing.
GZIP_EXCLUDED = (*DEFAULT_EXCLUDED_CONTENT_TYPES, "application/octet-stream")


class ServerTiming:
    """Adds ``Server-Timing: app;dur=…`` (milliseconds to the response's start) to API responses, and
    logs requests slower than ``slow_ms``. A pure ASGI middleware, so streaming responses pass through."""

    def __init__(self, app: ASGIApp, slow_ms: float = SLOW_MS) -> None:
        self.app = app
        self.slow_ms = slow_ms

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()

        async def timed(message: Message) -> None:
            if message["type"] == "http.response.start":
                took = (time.perf_counter() - started) * 1000
                MutableHeaders(scope=message).append("Server-Timing", f"app;dur={took:.1f}")
                if took > self.slow_ms:
                    log.warning("slow request: %s %s took %.0f ms", scope["method"], scope["path"], took)
            await send(message)

        await self.app(scope, receive, timed)


class FormatsMiddleware:
    """Fills in the times and numbers in what the API says (``wrennie.fmt``): the app sends its
    reader's choices with each request (``X-Wrennie-Formats: clock=24;numbers=comma``), and a
    program that doesn't gets the station's own (``defaults``). Only whole JSON answers are
    touched, and only those that carry a token; everything else passes straight through."""

    def __init__(self, app: ASGIApp, defaults: Callable[[], fmt.Formats]) -> None:
        self.app = app
        self.defaults = defaults

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return
        held: Message | None = None  # a JSON answer's start, kept until its body says how long it is

        async def filled(message: Message) -> None:
            nonlocal held
            if message["type"] == "http.response.start":
                kind = Headers(raw=message["headers"]).get("content-type", "")
                if kind.startswith("application/json"):
                    held = message
                    return
            elif message["type"] == "http.response.body" and held is not None:
                start, held = held, None
                body = message.get("body", b"")
                if not message.get("more_body") and b"{{" in body:
                    asked = Headers(scope=scope).get(fmt.HEADER)
                    body = fmt.fill_bytes(body, fmt.from_header(asked, self.defaults()))
                    MutableHeaders(raw=start["headers"])["content-length"] = str(len(body))
                    message = {**message, "body": body}
                await send(start)
            await send(message)

        await self.app(scope, receive, filled)
