"""Recordings and the detections they belong to: the library, a detection's own page, pinning,
"it's a different bird", deleting (with thirty days to change your mind) and downloads."""

from __future__ import annotations

import unicodedata
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from ... import recordings, soundcheck
from ...audio.files import CODEC_SUFFIX
from ...auth import AuthStore, client_address
from ...clips import ClipStore
from ...models.base import NON_BIRD_CLASSES
from ...store import Repository, library, reviewing
from ...store.queries import COUNTED_ALREADY, RESETTLED
from ..context import App, Db, Me
from .review import question_about, settle_question
from .sound_check import found as what_was_found

DATE = r"^\d{4}-\d{2}-\d{2}$"

router = APIRouter(prefix="/api/v2")


# -- the library ---------------------------------------------------------------------------------


@router.get("/recordings")
def list_recordings(
    ctx: App,
    con: Db,
    species_id: int | None = None,
    first: Annotated[str | None, Query(alias="from", pattern=DATE)] = None,
    last: Annotated[str | None, Query(alias="to", pattern=DATE)] = None,
    min_conf: Annotated[float | None, Query(ge=0, le=1)] = None,
    pinned: bool = False,
    answer: Literal["any", "yes", "no", "waiting", "counted", "not_bird"] = "any",
    sort: Literal["newest", "oldest", "clearest"] = "newest",
    cursor: Annotated[str | None, Query(max_length=60)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 40,
) -> dict:
    """A page of recordings, with the detection each belongs to. The first page also says how many
    match and how much room they take, and which forms they can be downloaded in. ``might_not``
    says of a recording that the sound check thinks it might not be a bird, and what it sounds like."""
    out = library.list_recordings(
        con,
        ctx.tz(),
        species_id=species_id,
        first=first,
        last=last,
        min_conf=min_conf,
        pinned=pinned,
        answer=answer,
        sort=sort,
        cursor=cursor,
        limit=limit,
    )
    labels: dict[int, dict] = {}
    if ctx.settings.sound_check:
        labels = soundcheck.labels(con, [item["id"] for item in out["items"]], ctx.bird_names())
    for item in out["items"]:
        item["might_not"] = labels.get(item["id"])
    if cursor is None:
        out["formats"] = recordings.formats()
        out["all"] = library.totals(con)
        out["sound_check"] = ctx.settings.sound_check
    return out


@router.get("/recordings/birds")
def recordings_by_bird(con: Db) -> dict:
    return {"items": library.recordings_by_bird(con), "all": library.totals(con)}


@router.get("/recordings/days")
def recordings_by_day(
    con: Db,
    before: Annotated[str | None, Query(pattern=DATE)] = None,
    limit: Annotated[int, Query(ge=1, le=366)] = 120,
) -> dict:
    return library.recordings_by_day(con, before=before, limit=limit)


@router.get("/recordings.zip")
def recordings_zip(ctx: App, con: Db, ids: Annotated[str, Query(max_length=8000)]) -> StreamingResponse:
    """Several recordings in one download, as they were saved, with a list of what they are."""
    wanted = [int(x) for x in ids.split(",") if x.strip().isdigit()]
    rows = recordings.zip_rows(con, wanted)
    if not rows:
        raise HTTPException(404, "None of these detections have a recording.")
    return StreamingResponse(
        recordings.zip_stream(ctx.data, rows, ctx.tz()),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="wrennie-recordings.zip"'},
    )


def _sound_file(
    request: Request, recording: Path, file: Path, media_type: str, *, form: str = "", **headers: str
) -> Response:
    """A recording, or ``file``: a copy of it in another ``form``. A browser may keep it, but asks each
    time whether it is still the one at this address: after a backup is restored, the same number can
    be another bird's."""
    try:
        tag = f'"{recordings.identity(recording)}{form}"'
    except OSError as exc:  # (removed this moment)
        raise HTTPException(410, "The recording is no longer on the station.") from exc
    headers |= {"Cache-Control": "private, no-cache", "ETag": tag}
    if tag in request.headers.get("if-none-match", ""):
        return Response(status_code=304, headers=headers)
    return FileResponse(file, media_type=media_type, headers=headers)


@router.get("/sounds/{sound_id}/clip")
def sound_clip(
    sound_id: int,
    request: Request,
    ctx: App,
    con: Db,
    fmt: Annotated[Literal["original", "wav"], Query(alias="format")] = "original",
) -> Response:
    """The recording kept of a sound that isn't a bird (a dog, an engine), as it was saved or as WAV."""
    row = con.execute("SELECT clip_path, clip_codec FROM other_sounds WHERE id = ?", (sound_id,)).fetchone()
    if row is None or not row["clip_path"]:
        raise HTTPException(404, "There’s no recording of this sound.")
    try:
        path = ClipStore(ctx.data.clips).resolve(row["clip_path"], False)
    except ValueError as exc:
        raise HTTPException(404, "There’s no recording of this sound.") from exc
    if not path.exists():
        raise HTTPException(410, "The recording is no longer on the station.")
    try:
        file, media_type = recordings.rendered(ctx.data, path, sound_id, row["clip_codec"], fmt=fmt)
    except recordings.Unavailable as exc:
        raise HTTPException(415, str(exc)) from exc
    return _sound_file(request, path, file, media_type, form=file.suffix if file != path else "")


@router.get("/clips/{event_id}")
def clip(
    event_id: int,
    request: Request,
    ctx: App,
    con: Db,
    fmt: Annotated[Literal["original", "wav", "mp3"], Query(alias="format")] = "original",
    pitch: Annotated[int, Query(ge=-24, le=0)] = 0,
    download: bool = False,
    clip: int | None = None,
) -> Response:
    """A detection's recording: as it was saved, or as WAV or MP3, or ``pitch`` semitones lower at
    the same speed (for ears that have lost the high notes). ``download`` names the file. A
    detection brought in from a BirdNET-Pi can have several recordings: ``clip`` picks one of them
    (as the library lists them); without it, its pinned one or else its first."""
    row = con.execute(
        "SELECT c.path, c.external, c.codec, e.start_utc_ms, e.max_conf, s.common_name FROM clips c "
        "JOIN events e ON e.id = c.event_id JOIN species s ON s.id = e.species_id "
        "WHERE c.event_id = ? AND (?2 IS NULL OR c.id = ?2) ORDER BY c.pinned DESC, c.id LIMIT 1",
        (event_id, clip),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "This event has no clip")
    try:
        path = ClipStore(ctx.data.clips).resolve(row["path"], bool(row["external"]))
    except ValueError as exc:  # a link in BirdNET-Pi's folder now leads somewhere else: not followed
        raise HTTPException(410, "This recording’s file now leads out of BirdNET-Pi’s recordings.") from exc
    if not path.exists():
        raise HTTPException(410, "The recording is no longer on the station")
    try:
        # (Played, it comes in a form a browser can play; downloaded, as it was saved.)
        file, media_type = recordings.rendered(
            ctx.data, path, event_id, row["codec"], fmt=fmt, pitch=pitch, playing=not download
        )
    except recordings.Unavailable as exc:
        raise HTTPException(415, str(exc)) from exc
    headers = {}
    if download:
        suffix = file.suffix or CODEC_SUFFIX.get(row["codec"], "")
        name = recordings.download_name(row, ctx.tz(), suffix)
        if pitch:
            name = name[: -len(suffix)] + "_lowered" + suffix if suffix else name + "_lowered"
        headers["Content-Disposition"] = recordings.attachment(name)
    return _sound_file(request, path, file, media_type, form=f"{pitch}{file.suffix}", **headers)


# -- one detection -------------------------------------------------------------------------------


@router.get("/detections/{event_id}")
def detection(event_id: int, ctx: App, con: Db, identity: Me) -> dict:
    found = library.detection(con, event_id, ctx.tz(), gap_ms=ctx.settings.counting.visit_gap_ms)
    if found is None:
        raise HTTPException(404, "That detection wasn’t found. It may have been deleted.")
    found["formats"] = recordings.formats()
    found["sound_check"] = None
    if ctx.settings.sound_check and identity.at_least("viewer"):
        found["sound_check"] = what_was_found(ctx, con, event_id)
    if not identity.at_least("viewer"):  # a share link's visitor: not what people wrote, nor their names
        found["notes"] = []
        for review in found["reviews"]:
            review["by"] = None
    return found


@router.get("/species/{species_id}/visits")
def species_visits(species_id: int, ctx: App, con: Db) -> dict:
    """A bird's visits over the last week, newest first, each with a recording to play when one was kept."""
    counting = ctx.settings.counting
    items = library.recent_visits(con, species_id, ctx.tz(), ctx.clock(), gap_ms=counting.visit_gap_ms)
    return {"items": items, "days": 7, "gap_minutes": counting.visit_gap_minutes}


class PinIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)
    pinned: bool = True


@router.post("/recordings/pin")
def pin(body: PinIn, con: Db) -> dict:
    """Pin these detections' recordings (or unpin them): a pinned recording is never tidied away,
    and leads its bird's best recordings."""
    return {"changed": Repository(con).pin_clips(body.ids, body.pinned), "pinned": body.pinned}


# -- it's a different bird -----------------------------------------------------------------------


def _fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c)).lower()


@router.get("/birds/search")
def search_birds(
    ctx: App,
    con: Db,
    q: Annotated[str, Query(max_length=80)] = "",
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> dict:
    """Birds by part of a name: those on the station's list first (``heard_here``), then every other
    bird BirdNET knows. ``detected`` says the station has heard the bird at all: a bird heard but not
    counted is neither on the list nor "not heard here yet"."""
    wanted = _fold(q.strip())
    heard = {
        r["sci_name"]: r
        for r in con.execute(
            "SELECT s.id, s.sci_name, s.common_name, EXISTS (SELECT 1 FROM daily_species d WHERE d.species_id = s.id) "
            "AS counted, EXISTS (SELECT 1 FROM events e WHERE e.species_id = s.id) AS detected "
            "FROM species s WHERE s.kind = 'bird'"
        )
    }
    names = dict(ctx.bird_names())
    # (A bird the location model names for this place is one to find, too.)
    for sci, common in con.execute("SELECT DISTINCT sci_name, common_name FROM expected_species"):
        names.setdefault(sci, common)
    for sci, row in heard.items():
        names[sci] = row["common_name"]
    found = []
    for sci, common in names.items():
        if sci in NON_BIRD_CLASSES:
            continue
        a, b = _fold(common), _fold(sci)
        if not wanted:
            rank = 3
        elif a.startswith(wanted) or b.startswith(wanted):
            rank = 0
        elif f" {wanted}" in f" {a}" or f" {wanted}" in f" {b}" or f"-{wanted}" in a:
            rank = 1
        elif wanted in a or wanted in b:
            rank = 2
        else:
            continue
        row = heard.get(sci)
        counted = bool(row and row["counted"])
        if not wanted and not counted:
            continue  # nothing typed yet: only this station's own birds
        detected = counted or bool(row and row["detected"])
        found.append((not counted, rank, common, sci, row["id"] if row else None, counted, detected))
    found.sort()
    return {
        "items": [
            {
                "species_id": species_id,
                "sci_name": sci,
                "common_name": common,
                "heard_here": counted,
                "detected": detected,
            }
            for _, _, common, sci, species_id, counted, detected in found[:limit]
        ]
    }


class SpeciesIn(BaseModel):
    sci_name: str = Field(min_length=3, max_length=120)
    visit: bool = False  # the same for the rest of this bird's visit that nobody has decided
    question: bool = False  # it answers Review's question about the bird (``routes.review``)
    request_id: str | None = Field(default=None, max_length=80)


@router.post("/events/{event_id}/species")
def change_species(event_id: int, body: SpeciesIn, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    """Say this detection was a different bird. It moves to that bird as one a person identified;
    what the model said is kept, and undoing the answer (``/reviews/{id}/undo``) moves it back."""
    repo = Repository(con)
    event = con.execute(
        "SELECT species_id, original_species_id FROM events WHERE id = ?", (event_id,)
    ).fetchone()
    if event is None:
        raise HTTPException(404, "No such detection")
    known = con.execute("SELECT id, common_name FROM species WHERE sci_name = ?", (body.sci_name,)).fetchone()
    if known is None:
        common = ctx.bird_names().get(body.sci_name)
        if common is None or body.sci_name in NON_BIRD_CLASSES:
            raise HTTPException(422, "That isn't a bird BirdNET knows.")
        species_id = repo.ensure_species(body.sci_name, common)
    else:
        species_id = known["id"]
    model_species = event["original_species_id"] or event["species_id"]
    # Back to what the model said is a plain yes; anything else names the other bird.
    verdict, named = ("yes", None) if species_id == model_species else ("no", species_id)
    question = question_about(ctx, con, event_id) if body.question else None
    members = [event_id]
    if body.visit:
        gap = ctx.settings.counting.visit_gap_ms
        members = [r["id"] for r in reviewing.visit_members(con, event_id, gap)]
    try:
        result = repo.review_visit(
            event_id,
            members,
            verdict,
            request_id=body.request_id,
            species_id=named,
            user_id=identity.user_id,
        )
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    changed, came_to = dict.fromkeys(RESETTLED, 0), None
    if not result.replayed:
        came_to = settle_question(ctx, repo, question, verdict, result.review_id, identity)
        for sid in {event["species_id"], model_species, species_id}:
            for key, n in repo.resettle(sid, **ctx.settings.detection.evidence).items():
                changed[key] += n
        ctx.reviewed(con)
        AuthStore(con).audit(
            "bird_changed",
            now_ms=ctx.clock(),
            user_id=identity.user_id,
            address=client_address(request.scope),
            event=event_id,
            species=body.sci_name,
        )
    return {
        "review_id": result.review_id,
        "event_id": event_id,
        "status": result.status,
        "replayed": result.replayed,
        "question": came_to,
        "species_id": species_id,
        # The bird has a detection of its own at that moment: this one isn't counted beside it.
        "counted_already": con.execute(
            "SELECT instr(flags, ?) > 0 FROM events WHERE id = ?", (COUNTED_ALREADY, event_id)
        ).fetchone()[0]
        == 1,
        "detections": result.count,  # more than one: the whole visit
        # What it did to the other detections of the birds it has to do with (as ``/reviews`` says).
        "changed": changed,
    }


# -- deleting, and putting back ------------------------------------------------------------------


class IdsIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=5000)


class RestoreIn(BaseModel):
    ids: list[int] | None = Field(default=None, max_length=5000)
    # Everything deleted in one go shares its time: give it to put that whole deletion back.
    deleted_utc_ms: int | None = None


class PurgeIn(BaseModel):
    ids: list[int] | None = Field(default=None, max_length=5000)
    everything: bool = False


class RecordingsIn(BaseModel):
    """Recordings deleted on their own: those deleted together (and of one bird, with ``species_id``)."""

    deleted_utc_ms: int
    species_id: int | None = None


@router.post("/detections/delete")
def delete_detections(body: IdsIn, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    """Move detections (with their recordings, answers and notes' links) to Recently deleted, where
    they can be put back for thirty days."""
    out = recordings.delete(
        ctx.data,
        con,
        body.ids,
        user_id=identity.user_id,
        now_ms=ctx.clock(),
        **ctx.settings.detection.evidence,
    )
    if out["deleted"]:
        ctx.changed(con)
        AuthStore(con).audit(
            "detections_deleted",
            now_ms=ctx.clock(),
            user_id=identity.user_id,
            address=client_address(request.scope),
            count=out["deleted"],
        )
    return {**out, "days": recordings.TRASH_DAYS}


@router.post("/recordings/delete")
def delete_recordings(body: IdsIn, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    """Delete these detections' recordings and keep the detections: they still count, and the
    recordings can be put back for thirty days."""
    out = recordings.delete_recordings(ctx.data, con, body.ids, user_id=identity.user_id, now_ms=ctx.clock())
    if out["deleted"]:
        ctx.changed(con)
        AuthStore(con).audit(
            "recordings_deleted",
            now_ms=ctx.clock(),
            user_id=identity.user_id,
            address=client_address(request.scope),
            count=out["deleted"],
        )
    return {**out, "days": recordings.TRASH_DAYS}


@router.post("/deleted/recordings/restore")
def restore_recordings(body: RecordingsIn, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    out = recordings.restore_recordings(
        ctx.data, con, deleted_utc_ms=body.deleted_utc_ms, species_id=body.species_id
    )
    if out["restored"]:
        ctx.changed(con)
        AuthStore(con).audit(
            "recordings_restored",
            now_ms=ctx.clock(),
            user_id=identity.user_id,
            address=client_address(request.scope),
            count=out["restored"],
        )
    return out


@router.post("/deleted/recordings/purge")
def purge_recordings(body: RecordingsIn, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    """Remove recordings deleted on their own for good, now."""
    out = recordings.purge_recordings(
        ctx.data, con, deleted_utc_ms=body.deleted_utc_ms, species_id=body.species_id
    )
    if out["removed"]:
        AuthStore(con).audit(
            "recordings_purged",
            now_ms=ctx.clock(),
            user_id=identity.user_id,
            address=client_address(request.scope),
            count=out["removed"],
        )
    return out


@router.get("/deleted")
def recently_deleted(
    ctx: App,
    con: Db,
    before: Annotated[str | None, Query(max_length=60)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> dict:
    return library.deleted(con, ctx.clock(), limit=limit, before=before)


@router.post("/deleted/restore")
def restore_deleted(body: RestoreIn, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    ids = body.ids
    if ids is None and body.deleted_utc_ms is not None:
        ids = [
            r[0]
            for r in con.execute(
                "SELECT id FROM deleted_events WHERE deleted_utc_ms = ?", (body.deleted_utc_ms,)
            )
        ]
    if not ids:
        raise HTTPException(422, "Choose which deleted detections to restore.")
    out = recordings.restore(ctx.data, con, ids, **ctx.settings.detection.evidence)
    if out["restored"]:
        ctx.changed(con)
        AuthStore(con).audit(
            "detections_restored",
            now_ms=ctx.clock(),
            user_id=identity.user_id,
            address=client_address(request.scope),
            count=out["restored"],
        )
    return {"restored": out["restored"]}


@router.post("/deleted/purge")
def purge_deleted(body: PurgeIn, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    """Remove deleted detections for good, now, without waiting out the thirty days."""
    if body.everything:
        out = recordings.purge(ctx.data, con, before_ms=ctx.clock() + 1)
        alone = recordings.purge_recordings(ctx.data, con, before_ms=ctx.clock() + 1)
        leftovers = recordings.purge_leftovers(ctx.data, con)
        out = {
            "removed": out["removed"],
            "recordings": alone["removed"],
            "freed_bytes": out["freed_bytes"] + alone["freed_bytes"] + leftovers["freed_bytes"],
            "stuck": leftovers["stuck"],  # (looked through last, so all that couldn't be removed is there)
        }
    elif body.ids:
        out = recordings.purge(ctx.data, con, event_ids=body.ids)
    else:
        raise HTTPException(422, "Choose which deleted detections to remove for good.")
    if out["removed"] or out.get("recordings"):
        AuthStore(con).audit(
            "detections_purged",
            now_ms=ctx.clock(),
            user_id=identity.user_id,
            address=client_address(request.scope),
            count=out["removed"],
        )
    return out
