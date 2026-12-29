"""The station's software (admins): its version and, on a station installed by install.sh, asking
for an update. The app never runs anything as root: it leaves a request that the station's
wrennie-update service picks up (wrennie/update.py)."""

from __future__ import annotations

import json
import os
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, StringConstraints

from ... import __version__, releases
from ...auth import AuthStore, client_address
from ...update import RESTORE_WAITS, restore_waits
from ..context import App, AppContext, Db, Me

router = APIRouter(prefix="/api/v2")

Version = Annotated[str, StringConstraints(pattern=r"^(latest|\d+\.\d+\.\d+)$")]


class UpdateIn(BaseModel):
    version: Version = Field(default="latest")


def _installed() -> bool:
    return bool(os.environ.get("WRENNIE_INSTALL_ROOT"))


def _state(ctx: AppContext, con) -> dict:
    status_file = ctx.data.root / "update-status.json"
    try:
        status = json.loads(status_file.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        status = None
    latest = releases.state(con)
    return {
        "version": __version__,
        "installed": _installed(),  # set up by install.sh, so it can update itself
        "requested": (ctx.data.root / "update-request").exists(),
        "status": status,
        "updating": releases.being_installed(ctx.data, con),
        # What the last look for a newer version found (releases.state), and what the station is
        # asked to do about one.
        "latest": latest,
        "check": ctx.settings.updates.check,
        "automatic": ctx.settings.updates.automatic,
        # Whether that version was tried here and didn't work: it isn't installed again on its own.
        "failed_here": releases.failed_here(ctx.data, latest.get("version") or ""),
        # It came out less than a day ago: it isn't installed unasked before then.
        "held": releases.held(latest, ctx.clock()),
        # A backup is waiting to be restored at the next start: no update until that is done or canceled.
        "restore_waits": restore_waits(ctx.data.root),
    }


@router.get("/update")
def update_state(ctx: App, con: Db) -> dict:
    return _state(ctx, con)


@router.post("/update/check")
def check_now(ctx: App, con: Db) -> dict:
    """Look for a newer version now (whatever the daily look is set to)."""
    releases.check(con, now_ms=ctx.clock(), opener=ctx.release_opener)
    return _state(ctx, con)


@router.post("/update", status_code=202)
def request_update(body: UpdateIn, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    if not _installed():
        raise HTTPException(
            409, "This station wasn't set up with Wrennie's installer, so it can't update itself."
        )
    if restore_waits(ctx.data.root):
        raise HTTPException(409, RESTORE_WAITS)
    (ctx.data.root / "update-request").write_text(json.dumps({"version": body.version}), encoding="utf-8")
    AuthStore(con).audit(
        "update_requested",
        now_ms=ctx.clock(),
        user_id=identity.user_id,
        address=client_address(request.scope),
        version=body.version,
    )
    return _state(ctx, con)
