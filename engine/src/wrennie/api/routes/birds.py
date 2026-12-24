"""The Birds page and each bird's page: the list, a bird's details, favorites, rules and notes;
and which birds the station counts (never, always, only these, and a bird's own threshold)."""

from __future__ import annotations

import sqlite3
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ... import about, guides, jobs, likely, recordings
from ...auth import AuthStore, client_address
from ...models.base import NON_BIRD_CLASSES
from ...store import Repository, reviewing
from ...store import queries as q
from ..context import App, AppContext, Db, Me

DATE = r"^\d{4}-\d{2}-\d{2}$"

router = APIRouter(prefix="/api/v2")


Rule = Literal["auto", "always", "never", "only"]


class PrefsIn(BaseModel):
    favorite: bool | None = None
    alerts: Literal["unusual", "news", "every", "first_of_day", "first_ever", "never"] | None = None
    # Which birds count is the station's business: only an admin may change these two.
    rule: Rule | None = None
    # The bird's own score to count from; null gives it back the station's.
    min_conf: float | None = Field(default=None, ge=0.05, le=0.99)
    # Whether that score holds for what was heard before it was set as well.
    score_past: bool | None = None


class RuleIn(BaseModel):
    sci_name: str = Field(min_length=3, max_length=120)
    rule: Rule | None = None
    min_conf: float | None = Field(default=None, ge=0.05, le=0.99)


class LookUpIn(BaseModel):
    sci_name: str = Field(min_length=3, max_length=120)


class DeleteBirdIn(BaseModel):
    what: Literal["recordings", "everything"]


class NoteIn(BaseModel):
    body: str = Field(min_length=1, max_length=4000)
    local_date: str | None = Field(default=None, pattern=DATE)


def species_exists(con: sqlite3.Connection, species_id: int) -> None:
    if con.execute("SELECT 1 FROM species WHERE id = ?", (species_id,)).fetchone() is None:
        raise HTTPException(404, "No such species")


@router.get("/species")
def species(ctx: App, con: Db, sort: Literal["recent", "count", "name"] = "recent") -> dict:
    out = q.species_list(
        con,
        ctx.tz(),
        ctx.clock(),
        sort=sort,
        night=ctx.night_species(con),
    )

    # Birds heard clearly that aren't on the list: a yes puts them there.
    out["waiting"] = len(reviewing.waiting(con, ctx.evidence))
    return out


@router.get("/birds/heard")
def birds_heard(ctx: App, con: Db, period: Literal["24h", "7d", "30d", "90d", "1y"] = "7d") -> dict:
    """What each bird did in the last day, week, month, quarter or year (the Birds page's period)."""
    return q.birds_heard(con, ctx.tz(), ctx.clock(), period)


@router.post("/birds/lookup")
def look_up(body: LookUpIn, ctx: App, con: Db) -> dict:
    """Open any bird the BirdNET model knows, by its scientific name, heard here or not. A bird the
    station has never heard is given a row of its own: it has no detections, so it is on no list and
    in no count, and its photo and the words about it are fetched like any other bird's. Returns the
    bird's id, which is its page's address."""
    known = con.execute(
        "SELECT id FROM species WHERE sci_name = ? AND kind = 'bird'", (body.sci_name,)
    ).fetchone()
    if known is not None:
        return {"species_id": known["id"], "new": False}
    common = ctx.bird_names().get(body.sci_name)
    if common is None:  # (or one the location model names for this place)
        named = con.execute(
            "SELECT common_name FROM expected_species WHERE sci_name = ? LIMIT 1", (body.sci_name,)
        ).fetchone()
        common = named[0] if named else None
    if common is None or body.sci_name in NON_BIRD_CLASSES:
        raise HTTPException(422, "That isn't a bird BirdNET knows.")
    species_id = Repository(con).ensure_species(body.sci_name, common)
    if ctx.settings.photos:
        jobs.poke(con, "photos", ctx.clock())  # its photo and its words, straight away
    return {"species_id": species_id, "new": True}


@router.get("/species/{species_id}")
def species_detail(species_id: int, ctx: App, con: Db, identity: Me) -> dict:
    detail = q.species_detail(
        con,
        species_id,
        ctx.tz(),
        ctx.clock(),
        night=ctx.night_species(con),
        gap_ms=ctx.settings.counting.visit_gap_ms,
        evidence=ctx.evidence,
    )
    if detail is None:
        raise HTTPException(404, "No such species")
    if not identity.at_least("viewer"):  # what people wrote is for the station's own people
        detail["notes"] = []
    stats = detail["stats"]
    # First songs and listening days come with the Insights snapshot: one definition everywhere.
    song = None if stats["night"] else ctx.first_songs(con).get(str(species_id))
    effort = ctx.effort(con)
    stats["days_listening"] = effort["listening_days"]
    stats["days_listening_year"] = effort["by_year"].get(detail["today"][:4], 0)
    stats["median_first_song"] = song["clock"] if song else None
    stats["first_song_vs_sunrise_min"] = song["vs_sunrise"] if song else None
    det = ctx.settings.detection
    detail["likely"] = q.likely_here(con, detail["species"]["sci_name"], ctx.today(), det.lines)
    # Field guides elsewhere, the ones the station chose (Settings → Appearance & units).
    sci = detail["species"]["sci_name"]
    detail["links"] = guides.links(
        sci,
        ctx.english_names().get(sci) or (detail["species"]["common_name"] if det.language == "en" else None),
        language=det.language,
        longitude=ctx.settings.location.longitude,
        chosen=ctx.settings.appearance.guides,
    )
    # A few words about the bird, from its Wikipedia article, with their credit (with photos on).
    detail["about"] = about.get(con, species_id) if ctx.settings.photos else None
    # What was heard before by the bird's own score, when it has one (None otherwise).
    detail["own_score"] = q.under_own_score(con, species_id)
    # What the station does unless this bird has a rule of its own.
    detail["station"] = {
        "min_conf": det.min_conf,
        "listening_only": con.execute("SELECT count(*) FROM species_prefs WHERE rule = 'only'").fetchone()[0],
        # The station doesn't listen for it: the location model never expects it here, and its
        # owner has neither confirmed it nor put it on a list of their own.
        "never_expected": det.leaves_out
        and detail["prefs"].get("rule") not in ("always", "only")
        and likely.is_absent(con, sci),
    }
    return detail


def _prefs(con: sqlite3.Connection, species_id: int) -> dict:
    row = con.execute("SELECT * FROM species_prefs WHERE species_id = ?", (species_id,)).fetchone()
    return dict(row) if row else {"species_id": species_id}


def _rule_changed(
    ctx: AppContext, con: sqlite3.Connection, request: Request, identity, species_id: int, fields: dict
) -> None:
    sci = con.execute("SELECT sci_name FROM species WHERE id = ?", (species_id,)).fetchone()[0]
    AuthStore(con).audit(
        "bird_rule_changed",
        now_ms=ctx.clock(),
        user_id=identity.user_id,
        address=client_address(request.scope),
        species=sci,
        **{k: v for k, v in fields.items() if k in ("rule", "min_conf", "score_past")},
    )
    if "rule" in fields:
        jobs.poke(con, "likely", ctx.clock())  # (a bird that always counts does so for what was heard too)


def _set_counting(ctx: AppContext, con: sqlite3.Connection, species_id: int, fields: dict) -> dict:
    """Set a bird's preferences, and where its own score holds for what was heard before as well
    (or did), settle that by what it is now. Returns what changed (``Repository.resettle``)."""
    repo = Repository(con)
    had = _prefs(con, species_id)
    if "min_conf" in fields and fields["min_conf"] is None:
        fields["score_past"] = 0  # (back to the station's score: what was held back for its own counts again)
    if fields.get("score_past") and fields.get("min_conf", had.get("min_conf")) is None:
        raise HTTPException(422, "Give the bird its own score first.")
    if not fields:
        return {}
    repo.set_pref(species_id, **fields)
    if not (
        fields.keys() & {"min_conf", "score_past"} and (had.get("score_past") or fields.get("score_past"))
    ):
        return {}
    changed = repo.resettle(species_id, **ctx.settings.detection.evidence)
    ctx.reviewed(con)  # counts changed: Insights are worked out again soon
    return changed


@router.post("/species/{species_id}/prefs")
def set_prefs(species_id: int, body: PrefsIn, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    species_exists(con, species_id)
    fields = {
        k: (int(v) if isinstance(v, bool) else v) for k, v in body.model_dump().items() if v is not None
    }
    if "min_conf" in body.model_fields_set:
        fields["min_conf"] = body.min_conf  # null: back to the station's
    counting = fields.keys() & {"rule", "min_conf", "score_past"}
    if counting and not identity.at_least("admin"):
        raise HTTPException(403, "Which birds the station counts is for an admin to change.")
    changed = _set_counting(ctx, con, species_id, fields)
    if counting:
        _rule_changed(ctx, con, request, identity, species_id, fields)
    return {**_prefs(con, species_id), "changed": changed}


# -- which birds count -------------------------------------------------------------------------------


@router.get("/rules")
def rules(ctx: App, con: Db) -> dict:
    """The birds with a rule of their own: never counted, counted however unlikely they are here, the
    ones listened for when the station listens only for some, and those with their own score
    to count from."""
    out: dict = {"never": [], "always": [], "only": [], "thresholds": []}
    for r in con.execute(
        "SELECT s.id AS species_id, s.sci_name, s.common_name, p.rule, p.min_conf FROM species_prefs p "
        "JOIN species s ON s.id = p.species_id WHERE p.rule != 'auto' OR p.min_conf IS NOT NULL "
        "ORDER BY s.common_name COLLATE NOCASE"
    ):
        bird = {"species_id": r["species_id"], "sci_name": r["sci_name"], "common_name": r["common_name"]}
        if r["rule"] in out:
            out[r["rule"]].append(bird)
        if r["min_conf"] is not None:
            out["thresholds"].append({**bird, "min_conf": r["min_conf"]})
    det = ctx.settings.detection
    return {**out, "min_conf": det.min_conf, "placed": likely.known(con)}


@router.post("/rules")
def set_rule(body: RuleIn, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    """Give a bird a rule or its own score to count from, by its scientific name: any bird BirdNET
    knows, heard here yet or not. ``rule: "auto"`` and ``min_conf: null`` take them back."""
    repo = Repository(con)
    known = con.execute("SELECT id FROM species WHERE sci_name = ?", (body.sci_name,)).fetchone()
    if known is None:
        common = ctx.bird_names().get(body.sci_name)
        if common is None or body.sci_name in NON_BIRD_CLASSES:
            raise HTTPException(422, "That isn't a bird BirdNET knows.")
        species_id = repo.ensure_species(body.sci_name, common)
    else:
        species_id = known["id"]
    fields: dict = {}
    if body.rule is not None:
        fields["rule"] = body.rule
    if "min_conf" in body.model_fields_set:
        fields["min_conf"] = body.min_conf
    if fields:
        _set_counting(ctx, con, species_id, fields)
        _rule_changed(ctx, con, request, identity, species_id, fields)
    return _prefs(con, species_id)


@router.get("/expected")
def expected(ctx: App, con: Db) -> dict:
    """Every bird BirdNET's location model gives a chance here this week, likeliest first: Settings
    shows from it what moving a line would do."""
    counts_from, aside_under = ctx.settings.detection.lines
    return {
        **q.expected_birds(con, ctx.today()),
        "counts_from": counts_from,
        "aside_under": aside_under,
        # How many birds the location model knows, and how many of them it never expects here: the
        # ones a station leaves out altogether (``likely.absent``), whether or not this one does.
        "known": con.execute("SELECT count(*) FROM placed_species").fetchone()[0],
        "never_expected": len(likely.absent(con)),
    }


# -- a bird's data -----------------------------------------------------------------------------------


@router.post("/species/{species_id}/delete")
def delete_bird(
    species_id: int, body: DeleteBirdIn, request: Request, ctx: App, con: Db, identity: Me
) -> dict:
    """Delete a bird's recordings (its pinned ones stay, and so do its detections), or everything
    heard of it. Either way it waits in Recently deleted for thirty days."""
    species_exists(con, species_id)
    if body.what == "recordings":
        out = recordings.delete_recordings(
            ctx.data,
            con,
            species_id=species_id,
            keep_pinned=True,
            user_id=identity.user_id,
            now_ms=ctx.clock(),
        )
        action = "recordings_deleted"
    else:
        out = recordings.delete_bird(
            ctx.data,
            con,
            species_id,
            user_id=identity.user_id,
            now_ms=ctx.clock(),
            **ctx.settings.detection.evidence,
        )
        action = "detections_deleted"
    if out["deleted"]:
        ctx.changed(con)
        AuthStore(con).audit(
            action,
            now_ms=ctx.clock(),
            user_id=identity.user_id,
            address=client_address(request.scope),
            count=out["deleted"],
            species=species_id,
        )
    return {**out, "what": body.what, "days": recordings.TRASH_DAYS}


@router.post("/species/{species_id}/notes")
def add_note(species_id: int, body: NoteIn, ctx: App, con: Db) -> dict:
    species_exists(con, species_id)
    note_id = Repository(con).add_note(
        body.body.strip(), species_id=species_id, local_date=body.local_date, created_utc_ms=ctx.clock()
    )
    return dict(
        con.execute(
            "SELECT id, body, local_date, created_utc_ms FROM notes WHERE id = ?", (note_id,)
        ).fetchone()
    )


@router.delete("/notes/{note_id}")
def delete_note(note_id: int, con: Db) -> dict:
    if con.execute("DELETE FROM notes WHERE id = ?", (note_id,)).rowcount == 0:
        raise HTTPException(404, "No such note")
    return {"deleted": note_id}
