"""FastAPI application.

Read endpoints serve the app's screens; the few write endpoints are POSTs. Live updates use
server-sent events. When given the built web app, the same server hands it out too, so a station is
one process on one port. The routes live in ``routes/``, one module per part of the app, and share an
``AppContext`` (``context.py``). Every API route needs the level of access listed for it
(``wrennie.auth.policy``); signing in is ``routes/auth.py``. While the server runs, it also runs the
station's background jobs (``wrennie.jobs``): Insights snapshots and database upkeep.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as AnyHTTPException
from starlette.middleware.gzip import GZipMiddleware

from .. import PRODUCT, __version__, fmt, jobs
from ..auth import AuthMiddleware, AuthStore, ensure_code
from ..bus import Bus
from ..engine import LiveSource
from ..oldapp import named
from ..settings import DataDir, Settings
from ..timeutil import now_utc_ms
from .context import AppContext
from .livefeed import sse_messages
from .middleware import GZIP_EXCLUDED, FormatsMiddleware, ServerTiming
from .routes import ROUTERS
from .routes.live import pcm_stream

__all__ = ["create_app", "default_web_dir", "pcm_stream", "sse_messages"]

log = logging.getLogger("wrennie")


class _WebAssets(StaticFiles):
    """The web app's build output. File names under ``immutable/`` carry a content hash."""

    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        if response.status_code == 200 and path.replace("\\", "/").startswith("immutable/"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


def default_web_dir() -> Path | None:
    """The built web app next to this source tree (``web/build``), if it has been built."""
    candidate = Path(__file__).resolve().parents[4] / "web" / "build"
    return candidate if (candidate / "index.html").is_file() else None


def create_app(
    data: DataDir,
    *,
    settings: Settings | None = None,
    clock: Callable[[], int] = now_utc_ms,
    web_dir: Path | None = None,
    live: Callable[[], list[LiveSource]] | None = None,
    bus: Bus | None = None,
    run_jobs: bool = True,
) -> FastAPI:
    """The station's app. ``live`` and ``bus`` come from an engine running in the same process
    (``wrennie up``); ``run_jobs`` starts the background jobs with the server (not in tests)."""
    ctx = AppContext(data, settings or data.load(), clock=clock, live=live)
    try:
        with ctx.pool.connection() as con:
            new_station = not AuthStore(con).has_users()
    except sqlite3.OperationalError:  # not migrated yet (the CLI migrates before serving)
        new_station = True
    if new_station:
        # Whoever sets the station up needs this code, which only someone who can see the station's
        # screen or files has: reaching the page isn't enough.
        ctx.setup_code = ensure_code(data.root)
        log.debug("the station has no accounts yet; setup code %s", ctx.setup_code)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        unsubscribe = bus.subscribe(lambda _message: ctx.feed.ring()) if bus is not None else None
        if run_jobs:
            ctx.runner = jobs.Runner(data.db_path, jobs.default_jobs(data), tz=ctx.tz, clock=clock)
            ctx.runner.start()
        try:
            yield
        finally:
            if ctx.runner is not None:
                await asyncio.to_thread(ctx.runner.stop)
                ctx.runner = None
            if unsubscribe is not None:
                unsubscribe()
            await ctx.feed.close()
            ctx.pool.close()

    app = FastAPI(
        title=PRODUCT,
        version=__version__,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.wrennie = ctx

    @app.exception_handler(AnyHTTPException)
    async def by_its_name(request: Request, refused: AnyHTTPException) -> Response:
        # Why something was refused, with the app this station came from called by the name its
        # owner knows ("BirdNET-Pi Enhanced" where it is that one: BirdNET is the model).
        if isinstance(refused.detail, str):
            refused.detail = named(refused.detail, ctx.beside.name)
        return await http_exception_handler(request, refused)

    # Innermost first: who is asking and may they, times and numbers their way, then compression,
    # then timing around it all.
    app.add_middleware(AuthMiddleware, pool=ctx.pool, clock=clock, cache=ctx.sessions)
    app.add_middleware(FormatsMiddleware, defaults=lambda: fmt.station_formats(ctx.settings))
    app.add_middleware(
        GZipMiddleware, minimum_size=1024, compresslevel=5, exclude_content_types=GZIP_EXCLUDED
    )
    app.add_middleware(ServerTiming)
    for router in ROUTERS:
        app.include_router(router)
    if web_dir is not None:
        _serve_web_app(app, web_dir)
    return app


# BirdNET-Pi's own pages, by the names they had (its kiosk and overview, its old tools).
_BIRDNET_PI_PAGES = frozenset(
    ("views.php", "index.php", "overview.php", "spectrogram.php", "play.php", "history.php", "stats.php")
)
STREAM_GONE = (
    "This is Wrennie: BirdNET-Pi’s live stream isn’t here. In Wrennie, Live → Play in other "
    "apps makes an address for VLC, Home Assistant or a speaker.\n"
)


def _birdnet_pi_address(request: Request, path: str) -> Response | None:
    """What BirdNET-Pi's own addresses lead to here, once Wrennie answers where BirdNET-Pi did: a
    detection by its file name (``/?filename=…`` in its alerts, ``/By_Date/…`` for its recordings)
    opens that detection's page; its other pages open the app; its live stream says where it went.
    None for anything that isn't one of BirdNET-Pi's."""
    name = None
    if path == "":
        name = request.query_params.get("filename")
        if not name:
            return None
    elif path.startswith("By_Date/"):
        name = path.rsplit("/", 1)[-1].removesuffix(".png")  # (a recording's spectrogram picture too)
    elif path in _BIRDNET_PI_PAGES:
        return RedirectResponse("/", status_code=302)
    elif path == "stream":
        return PlainTextResponse(named(STREAM_GONE, request.app.state.wrennie.beside.name), status_code=410)
    else:
        return None
    event = None
    if name and len(name) <= 300:
        with request.app.state.wrennie.pool.connection() as con:
            row = con.execute(
                "SELECT event_id FROM legacy_detections WHERE file_name = ?", (name,)
            ).fetchone()
        event = row[0] if row else None
    return RedirectResponse(f"/detections/{event}" if event else "/", status_code=302)


def _serve_web_app(app: FastAPI, web_dir: Path) -> None:
    """Serve the single-page app: hashed assets, static files, and index.html for every app route."""
    root = web_dir.resolve()
    index = root / "index.html"
    if not index.is_file():
        raise FileNotFoundError(f"{index} not found: build the web app first (npm run build in web/)")
    if (root / "_app").is_dir():
        app.mount("/_app", _WebAssets(directory=root / "_app"), name="web-assets")

    @app.get("/{path:path}", include_in_schema=False)
    def web_app(path: str, request: Request) -> Response:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "Not found")
        if (answer := _birdnet_pi_address(request, path)) is not None:
            return answer
        if path:
            candidate = (root / path).resolve()
            if candidate.is_file() and candidate.is_relative_to(root):
                if candidate.suffix == ".webmanifest":
                    return FileResponse(candidate, media_type="application/manifest+json")
                if candidate.name == "service-worker.js":  # so browsers see a new version at once
                    return FileResponse(candidate, headers={"Cache-Control": "no-cache"})
                return FileResponse(candidate)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
