"""Live: the microphone as it happens, and new detections as they're stored."""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import hmac
import secrets
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated

import numpy as np
from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from ...audio import mp3
from ...audio.pitch import LOWEST, LivePitch
from ...audio.ring import AudioGone
from ...auth import AuthStore, Identity, client_address
from ...auth.policy import allows
from ...engine import LiveSource
from ..context import App, AppContext, Db, Me

router = APIRouter(prefix="/api/v2")

MP3_LISTENERS = 4  # other apps playing the microphone at once: each costs the station an encoder
ADDRESS = "/api/v2/live/listen.mp3"
ALLOWED_S = 3.0  # how often it is asked again whether whoever is listening still may


def gone(
    request: Request, allowed: Callable[[Identity], Awaitable[bool] | bool], every_s: float | None = None
) -> Callable[[], Awaitable[bool]]:
    """Whether an answer that goes on and on should end: the listener went away, or isn't allowed it
    any more, or Wrennie is stopping (which waits for every answer to end). (Permission used to be looked at only as it began: a share link taken back, an
    account disabled or live sound turned off left whoever was listening already listening on.)"""
    every = ALLOWED_S if every_s is None else every_s
    asked, may = time.monotonic(), True

    async def over() -> bool:
        nonlocal asked, may
        if request.app.state.wrennie.stopping or await request.is_disconnected():
            return True
        if may and time.monotonic() - asked >= every:
            asked = time.monotonic()
            answer = allowed(await request.scope["wrennie.identify"](request.scope))
            may = answer if isinstance(answer, bool) else await answer
        return not may

    return over


def still_there(ctx: AppContext, src: LiveSource) -> bool:
    """Whether this very source is still what the station listens to and shares. One started again
    (Station → Restart listening, a pause, a setting saved) is another, with sound of its own: a
    page left waiting at the old one heard nothing more, and said it was listening."""
    return any(s.ring is src.ring for s in live_sources(ctx))


async def sound(
    src: LiveSource, cursor: int, disconnected: Callable[[], Awaitable[bool]]
) -> AsyncIterator[np.ndarray]:
    """Audio from ``cursor`` onwards, block by block as it arrives."""
    while not await disconnected():
        if not await asyncio.to_thread(src.ring.wait_for, cursor, 1.0):
            continue
        end = src.ring.end
        try:
            samples = src.ring.read(cursor, end)
        except AudioGone:  # this listener fell a whole buffer behind: jump to now
            cursor = max(src.ring.start, end - src.rate // 2)
            continue
        cursor = end
        yield samples


def _pcm(samples: np.ndarray) -> bytes:
    return (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes()


async def pcm_stream(
    src: LiveSource, cursor: int, disconnected: Callable[[], Awaitable[bool]], pitch: int = 0
) -> AsyncIterator[bytes]:
    """Audio from ``cursor`` onwards as it arrives, as 16-bit little-endian PCM; ``pitch`` semitones
    lower (0 or negative) for ears that have lost the high notes."""
    lower = LivePitch(src.rate, pitch) if pitch else None
    async for samples in sound(src, cursor, disconnected):
        if lower is not None:
            samples = await asyncio.to_thread(lower.process, samples)
            if not len(samples):
                continue
        yield _pcm(samples)


async def mp3_stream(
    src: LiveSource,
    cursor: int,
    disconnected: Callable[[], Awaitable[bool]],
    listening: Callable[[int], None] = lambda change: None,
) -> AsyncIterator[bytes]:
    """The same sound as MP3, encoded as it arrives, for as long as someone is listening.
    ``listening`` is told +1 when the encoder starts and -1 when it stops."""
    listening(1)
    try:
        encoder = mp3.Mp3Stream(src.rate)
        try:
            async for samples in sound(src, cursor, disconnected):
                data = await asyncio.to_thread(encoder.encode, samples)
                if data:
                    yield data
        finally:
            await asyncio.to_thread(encoder.close)  # (it waits for a block still being encoded)
    finally:
        listening(-1)


def live_sources(ctx: AppContext) -> list[LiveSource]:
    return ctx.live() if ctx.live is not None and ctx.settings.live_audio else []


@router.get("/live")
def live_info(ctx: App, identity: Me) -> dict:
    allowed = identity.at_least("viewer") or identity.can_listen
    sources = live_sources(ctx) if allowed else []
    if sources:
        reason = None
    elif not allowed:
        reason = "not_shared"  # a share link that doesn't include listening
    elif not ctx.settings.live_audio:
        reason = "off"  # turned off in the station's settings
    elif ctx.live is None:
        reason = "separate"  # the web server is not running inside the engine
    else:
        reason = "starting"
    return {
        "available": bool(sources),
        "reason": reason,
        "sources": [{"index": i, "name": s.name, "rate": s.rate} for i, s in enumerate(sources)],
    }


@router.get("/live/audio")
async def live_audio(
    request: Request,
    ctx: App,
    source: Annotated[int, Query(ge=0)] = 0,
    preroll: Annotated[float, Query(ge=0, le=55)] = 0.5,
    pitch: Annotated[int, Query(ge=LOWEST, le=0)] = 0,
) -> StreamingResponse:
    """The microphone as it happens: raw 16-bit little-endian mono PCM.

    It starts ``preroll`` seconds back (as far as the buffer allows), so a page can draw
    the recent past at once; ``X-Preroll-Samples`` says how many samples that catch-up is.
    ``pitch`` lowers what is heard by that many semitones (the station does it, so it works in any
    browser); a lowered stream starts at now, with no catch-up.
    """
    sources = live_sources(ctx)
    if source >= len(sources):
        raise HTTPException(404, "Live audio is not available")
    src = sources[source]
    end = src.ring.end
    cursor = end if pitch else max(src.ring.start, end - round(preroll * src.rate))
    return StreamingResponse(
        pcm_stream(
            src,
            cursor,
            gone(request, lambda who: allows(who, "listen") and still_there(ctx, src)),
            pitch,
        ),
        media_type="application/octet-stream",
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
            "X-Sample-Rate": str(src.rate),
            "X-Start-Utc-Ms": str(src.clock(cursor)),
            "X-Preroll-Samples": str(end - cursor),
        },
    )


# -- the microphone in other apps ------------------------------------------------------------------------
#
# VLC, a network speaker or Home Assistant can't sign in, so they are given an address with a key
# in it. The key opens this one stream and nothing else; the station keeps only its hash, so the
# address is shown once, when it is made; making another stops the old one working.


def _key_hash(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _offered_key(request: Request, key: str) -> str:
    """The key in the address, or the password a player sends when it asks for one (any user name)."""
    if key:
        return key
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "basic":
        return ""
    try:
        return base64.b64decode(value, validate=True).decode("utf-8").partition(":")[2]
    except (binascii.Error, UnicodeDecodeError):
        return ""


def _key_opens(ctx: AppContext, offered: str) -> bool:
    kept = ctx.settings_store.secrets.listening().get("key_hash")
    return bool(offered and kept) and hmac.compare_digest(_key_hash(offered), kept)


@router.get("/live/listen.mp3")
async def live_mp3(
    request: Request,
    ctx: App,
    identity: Me,
    source: Annotated[int, Query(ge=0)] = 0,
    key: Annotated[str, Query(max_length=200)] = "",
) -> StreamingResponse:
    """The microphone as an MP3 stream, for an app that plays one (VLC, a speaker, Home Assistant):
    for whoever may listen here, or holds the listening address's key."""
    offered = _offered_key(request, key)
    if not (allows(identity, "listen") or _key_opens(ctx, offered)):
        raise HTTPException(
            401,
            "This address no longer works. Make a new one on the Live page.",
            headers={"WWW-Authenticate": 'Basic realm="Wrennie live sound"'},
        )
    sources = live_sources(ctx)
    if source >= len(sources):
        raise HTTPException(404, "Live audio is not available")
    if not mp3.available():
        raise HTTPException(503, "This station can’t make MP3 because its sound software is too old.")
    if ctx.mp3_listeners >= MP3_LISTENERS:
        raise HTTPException(503, "The station has reached its limit of apps listening at once.")
    src = sources[source]

    def listening(change: int) -> None:
        ctx.mp3_listeners += change

    return StreamingResponse(
        mp3_stream(
            src,
            src.ring.end,
            gone(
                request,
                lambda who: (allows(who, "listen") or _key_opens(ctx, offered)) and still_there(ctx, src),
            ),
            listening,
        ),
        media_type="audio/mpeg",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


def _address_state(ctx: AppContext) -> dict:
    kept = ctx.settings_store.secrets.listening()
    return {
        "on": bool(kept.get("key_hash")),
        "created_utc_ms": kept.get("created_utc_ms"),
        "available": mp3.available(),
        "listening_allowed": ctx.settings.live_audio,
        "listeners": ctx.mp3_listeners,
        "limit": MP3_LISTENERS,
    }


@router.get("/live/address")
def listening_address(ctx: App) -> dict:
    """Whether the station has a listening address for other apps (never the key itself)."""
    return _address_state(ctx)


@router.post("/live/address")
def make_listening_address(request: Request, ctx: App, con: Db, identity: Me) -> dict:
    """Make the listening address (or a new one: the old one stops working). The key is told once."""
    key = secrets.token_urlsafe(24)
    ctx.settings_store.secrets.set_listening({"key_hash": _key_hash(key), "created_utc_ms": ctx.clock()})
    AuthStore(con).audit(
        "listening_address_made",
        now_ms=ctx.clock(),
        user_id=identity.user_id,
        address=client_address(request.scope),
    )
    return {
        **_address_state(ctx),
        "key": key,
        "path": f"{ADDRESS}?key={key}",
        "web_address": ctx.settings.web_address,  # where people reach the station, when it has been told
    }


@router.delete("/live/address")
def remove_listening_address(request: Request, ctx: App, con: Db, identity: Me) -> dict:
    """Turn the listening address off: its key opens nothing any more."""
    had = bool(ctx.settings_store.secrets.listening())
    ctx.settings_store.secrets.set_listening(None)
    if had:
        AuthStore(con).audit(
            "listening_address_removed",
            now_ms=ctx.clock(),
            user_id=identity.user_id,
            address=client_address(request.scope),
        )
    return _address_state(ctx)


@router.get("/stream")
async def stream(
    request: Request, ctx: App, last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None
) -> StreamingResponse:
    """New detections as server-sent events, from one shared reader (see ``livefeed``)."""
    return StreamingResponse(
        ctx.feed.stream(gone(request, lambda who: allows(who, "guest")), last_event_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
