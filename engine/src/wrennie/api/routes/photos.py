"""Birds' photos: their credits for the app, the files themselves, and "Wrong photo?"."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ... import photos
from ..context import App, Db
from .birds import species_exists

router = APIRouter(prefix="/api/v2")

MEDIA = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}


class PhotoChoice(BaseModel):
    # another: the next photo of the bird; drawing: show it with no photo (the word is from when a
    # drawing stood in); photo: back to photos
    action: Literal["another", "drawing", "photo"]


@router.get("/photos")
def gallery(ctx: App, con: Db) -> dict:
    """Every bird's photo and its credit, by scientific name, and the birds whose photo is still
    to be looked for (both empty while photos are off)."""
    on = ctx.settings.photos
    return {
        "enabled": on,
        "items": photos.gallery(con) if on else {},
        "waiting": photos.waiting(con) if on else [],
    }


@router.get("/species/{species_id}/photo")
def photo(species_id: int, ctx: App, con: Db, size: Literal["small", "large"] = "large") -> FileResponse:
    path = photos.photo_file(con, ctx.data, species_id, size) if ctx.settings.photos else None
    if path is None:
        raise HTTPException(404, "No photo of this bird")
    # Addresses carry the photo's version (?v=), so a browser may keep it as long as it likes.
    return FileResponse(
        path,
        media_type=MEDIA.get(path.suffix, "application/octet-stream"),
        headers={"Cache-Control": "public, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"},
    )


@router.post("/species/{species_id}/photo")
def choose_photo(species_id: int, body: PhotoChoice, ctx: App, con: Db) -> dict:
    """For "Wrong photo?": show another photo of the bird, or none, or photos again."""
    if not ctx.settings.photos:
        raise HTTPException(
            409, "Photos are off. An admin can turn them on in Settings → Recordings & photos."
        )
    species_exists(con, species_id)
    before = con.execute("SELECT title FROM photos WHERE species_id = ?", (species_id,)).fetchone()
    try:
        status = photos.choose(con, ctx.data, species_id, body.action, opener=ctx.photo_opener)
    except Exception as exc:
        raise HTTPException(502, "Wikipedia couldn't be reached just now. Try again in a moment.") from exc
    after = con.execute("SELECT title FROM photos WHERE species_id = ?", (species_id,)).fetchone()
    sci = con.execute("SELECT sci_name FROM species WHERE id = ?", (species_id,)).fetchone()[0]
    return {
        "status": status,
        # "another" found nothing new: the bird has just the one free photo
        "same": body.action == "another"
        and before is not None
        and after is not None
        and before[0] == after[0],
        "photo": photos.gallery(con).get(sci),
    }
