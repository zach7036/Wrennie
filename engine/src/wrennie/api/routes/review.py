"""Review: the birds it asks about and what became of each answer, taking an answer back, the answers
given, the birds set aside, spot checks, and each bird's own verdict."""

from __future__ import annotations

import datetime as dt
import sqlite3
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ...auth import AuthStore, Identity, client_address
from ...store import Repository, reviewing
from ...store import queries as q
from ..context import App, AppContext, Db, Me

router = APIRouter(prefix="/api/v2")
Day = Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")]


class ReviewIn(BaseModel):
    event_id: int
    verdict: Literal["yes", "no", "unsure"]
    # Why a "no": it is that bird's sound, but not a wild bird here (a recording, a pet, the TV); it
    # isn't a bird at all; or it is another bird, not said which. (Another bird by name goes to
    # ``/detections/{id}/bird``.)
    reason: Literal["not_wild", "not_bird", "other_bird"] | None = None
    visit: bool = False  # the same answer for the rest of this bird's visit that nobody has decided
    # It answers Review's question about the bird: a no drops this recording and the next clearest
    # is played, and with none left the bird is dropped (``store.reviewing.after_answer``).
    question: bool = False
    request_id: str | None = Field(default=None, max_length=80)


def _resettle(ctx: AppContext, repo: Repository, species: set[int | None]) -> dict[str, int]:
    """A review can change what the station thinks of the whole bird (a first yes, a no). Returns
    how many of the birds' other detections changed with it: counted now ("established",
    "restored") or held back ("doubted", "withdrawn"), as ``Repository.resettle`` names them."""
    changed = dict.fromkeys(q.RESETTLED, 0)
    for species_id in species - {None}:
        for key, n in repo.resettle(species_id, **ctx.settings.detection.evidence).items():
            changed[key] += n
    ctx.reviewed(repo.con)
    return changed


def _birds_of(con: sqlite3.Connection, event_id: int) -> set[int | None]:
    """The birds a detection has to do with: the one it counts for, and the one the model named."""
    row = con.execute(
        "SELECT species_id, original_species_id FROM events WHERE id = ?", (event_id,)
    ).fetchone()
    return set() if row is None else {row["species_id"], row["original_species_id"]}


def _day(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        return dt.date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise HTTPException(422, "That isn't a date.") from exc


@router.get("/review/queue")
def review_queue(ctx: App, con: Db, limit: Annotated[int, Query(ge=1, le=50)] = 5) -> dict:
    """What Review asks about (``store.reviewing.questions``): ``items``, each a bird with its
    clearest recording; ``total``, how many birds there are; and ``others``, the birds that wait
    for a yes with nothing lately to play."""
    today, evidence = ctx.today(), ctx.evidence
    asked = reviewing.questions(con, today, ctx.clock(), evidence)
    return {
        "total": len(asked),
        "items": [reviewing.ask(con, question, evidence) for question in asked[:limit]],
        "others": reviewing.without_recording(con, evidence, {question["species_id"] for question in asked}),
    }


def question_about(ctx: AppContext, con: sqlite3.Connection, event_id: int) -> dict | None:
    """The question Review is asking about this detection's bird, as things stand. None when it
    asks nothing about it (someone answered a moment ago, say)."""
    row = con.execute("SELECT species_id FROM events WHERE id = ?", (event_id,)).fetchone()
    if row is None:
        return None
    asked = reviewing.questions(con, ctx.today(), ctx.clock(), ctx.evidence)
    return next((question for question in asked if question["species_id"] == row[0]), None)


def settle_question(
    ctx: AppContext,
    repo: Repository,
    question: dict | None,
    verdict: str,
    review_id: int,
    identity: Identity,
) -> dict | None:
    """What an answer to Review's question came to, for Review to say: ``outcome`` ("confirmed",
    "unsure", "next" or "dropped"), whether the bird counted before it (``counted``), and on how
    many days the bird counts now (``days``). To be called before the bird is settled afresh."""
    if question is None:
        return None
    outcome = reviewing.after_answer(
        repo,
        question["species_id"],
        question,
        verdict,
        review_id=review_id,
        evidence=ctx.evidence,
        user_id=identity.user_id,
        now_ms=ctx.clock(),
    )
    return {
        "species_id": question["species_id"],
        "outcome": outcome,
        "counted": question["kind"] == "new",
    }


def _days_counted(con: sqlite3.Connection, species_id: int) -> int:
    return con.execute("SELECT count(*) FROM daily_species WHERE species_id = ?", (species_id,)).fetchone()[0]


@router.post("/reviews")
def review(body: ReviewIn, ctx: App, con: Db, identity: Me) -> dict:
    if body.reason is not None and body.verdict != "no":
        raise HTTPException(422, "A reason goes with No.")
    repo = Repository(con)
    before = _birds_of(con, body.event_id)
    question = question_about(ctx, con, body.event_id) if body.question else None
    try:
        if body.visit:
            members = reviewing.visit_members(con, body.event_id, ctx.settings.counting.visit_gap_ms)
            result = repo.review_visit(
                body.event_id,
                [r["id"] for r in members],
                body.verdict,
                request_id=body.request_id,
                reason=body.reason,
                user_id=identity.user_id,
            )
        else:
            result = repo.record_review(
                body.event_id,
                body.verdict,
                request_id=body.request_id,
                reason=body.reason,
                user_id=identity.user_id,
            )
    except KeyError as exc:
        raise HTTPException(404, "No such event") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    changed, came_to = dict.fromkeys(q.RESETTLED, 0), None
    if not result.replayed:
        came_to = settle_question(ctx, repo, question, body.verdict, result.review_id, identity)
        changed = _resettle(ctx, repo, before | _birds_of(con, body.event_id))
        if came_to is not None:
            came_to["days"] = _days_counted(con, came_to["species_id"])
    return {
        "review_id": result.review_id,
        "event_id": result.event_id,
        "status": result.status,
        "replayed": result.replayed,
        "detections": result.count,  # more than one: the whole visit
        # What the answer did beyond the detections it was given to: the bird's other detections
        # that count now, or are held back (nothing when the answer was sent before).
        "changed": changed,
        # What it came to for the bird, when it answered Review's question about it.
        "question": came_to,
    }


@router.post("/reviews/{review_id}/undo")
def undo(review_id: int, ctx: App, con: Db) -> dict:
    """Take an answer back (for a whole visit, from the whole visit): each detection falls back to
    the answer before it, or to what the station made of it."""
    repo = Repository(con)
    event = con.execute("SELECT event_id, species_id FROM reviews WHERE id = ?", (review_id,)).fetchone()
    if event is None:
        raise HTTPException(404, "No such review")
    before = _birds_of(con, event["event_id"]) | {event["species_id"]}
    status = repo.undo_review(review_id)
    _resettle(ctx, repo, before | _birds_of(con, event["event_id"]))
    return {"review_id": review_id, "status": status}


@router.delete("/reviews/{review_id}")
def take_back(review_id: int, ctx: App, con: Db) -> dict:
    """Take an answer back for good, however often the detection was answered before: it has no
    answer now, and Review asks again if it still needs a word. (Undo steps back one answer.)"""
    repo = Repository(con)
    review = con.execute(
        "SELECT event_id, species_id, batch FROM reviews WHERE id = ?", (review_id,)
    ).fetchone()
    if review is None:
        raise HTTPException(404, "No such review")
    # Every bird any of those detections has had to do with: named by the model, or by a person.
    birds = {review["species_id"]} | _birds_of(con, review["event_id"])
    birds |= {
        r[0]
        for r in con.execute(
            "SELECT species_id FROM reviews WHERE event_id = ? AND species_id IS NOT NULL",
            (review["event_id"],),
        )
    }
    opened = repo.take_back(review_id)
    _resettle(ctx, repo, birds | _birds_of(con, review["event_id"]))
    return {"review_id": review_id, "detections": opened}


@router.get("/reviews")
def answers(
    con: Db,
    said: Literal["yes", "no", "unsure", "different", "not_wild", "not_bird", "other_bird"] | None = None,
    species_id: int | None = None,
    day: Day = None,
    before: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict:
    """The answers that stand, newest first: which detection, what was said, when and by whom.
    ``day`` keeps to detections heard that day, and adds the birds a person confirmed on it."""
    return reviewing.answers(
        con, said=said, species_id=species_id, day=_day(day), before_id=before, limit=limit
    )


@router.get("/review/answers")
def answered_birds(con: Db) -> dict:
    """The answers given, one line for each bird (``store.reviewing.answered_birds``)."""
    return {"items": reviewing.answered_birds(con)}


# -- set aside -------------------------------------------------------------------------------------


@router.get("/review/aside")
def set_aside(ctx: App, con: Db) -> dict:
    """The birds heard lately that were unlikely here when they were: not counted, and not asked
    about. And the birds dropped since their owner said no to each recording played (``dropped``)."""
    return {
        "items": reviewing.set_aside(con, ctx.today(), ctx.evidence),
        "dropped": reviewing.dropped(con),
        "days": q.PENDING_DAYS,
        "season_days": q.SEASON_DAYS,
    }


@router.post("/review/aside/{species_id}")
def it_was_here(species_id: int, ctx: App, con: Db, identity: Me) -> dict:
    """ "It was here", of a bird that was set aside: its latest detection is a yes, so the bird counts
    from ``SEASON_DAYS`` days before it to as many after. Taken back as any answer is."""
    bird = next(
        (b for b in reviewing.set_aside(con, ctx.today(), ctx.evidence) if b["species_id"] == species_id),
        None,
    )
    if bird is None:
        raise HTTPException(404, "That bird isn’t set aside any more.")
    repo = Repository(con)
    result = repo.record_review(bird["event_id"], "yes", source="aside", user_id=identity.user_id)
    changed = _resettle(ctx, repo, {species_id})
    return {"review_id": result.review_id, "changed": changed, "days": _days_counted(con, species_id)}


# -- birds with nothing left to play ---------------------------------------------------------------


@router.put("/review/left-out/{species_id}")
def leave_out(species_id: int, ctx: App, con: Db, identity: Me) -> dict:
    """ "Leave it out", of a bird that waits for a yes with no recording to play: Review doesn't list
    it again. It isn't counted, as before, and can be said yes to on its own page."""
    if con.execute("SELECT 1 FROM species WHERE id = ?", (species_id,)).fetchone() is None:
        raise HTTPException(404, "No such species")
    Repository(con).settle_question(species_id, "left", user_id=identity.user_id, now_ms=ctx.clock())
    return {"species_id": species_id, "left_out": True}


@router.delete("/review/left-out/{species_id}")
def list_again(species_id: int, con: Db) -> dict:
    """Take that back: the bird is in Review's list again."""
    Repository(con).list_again(species_id)
    return {"species_id": species_id, "left_out": False}


# -- spot checks -----------------------------------------------------------------------------------


@router.get("/review/spot-checks")
def spot_checks(ctx: App, con: Db) -> dict:
    """Counted detections picked at random to listen to, for an owner who wants to know how often the
    station is right: ``per_day`` is how many it picks (0: none), ``waiting`` how many are left."""
    return {
        "per_day": ctx.settings.review.spot_checks,
        "waiting": reviewing.spot_count(con, ctx.today()),
        "items": reviewing.spot_waiting(con, ctx.today()),
    }


# -- a whole bird ----------------------------------------------------------------------------------


class VerdictIn(BaseModel):
    # here: it is on the list, and counts on one clear detection; not_here: nothing of it counts, and
    # nothing is asked of it; unsure: let the recordings decide
    verdict: Literal["here", "not_here", "unsure"]


@router.post("/species/{species_id}/verdict")
def species_verdict(
    species_id: int, body: VerdictIn, request: Request, ctx: App, con: Db, identity: Me
) -> dict:
    """The answer to "Is this bird here?" for a whole species, applied to its history at once."""
    return _set_verdict(species_id, body.verdict, request, ctx, con, identity)


@router.delete("/species/{species_id}/verdict")
def clear_species_verdict(species_id: int, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    """Take the answer back: the recordings decide again, and the bird can be asked about again."""
    return _set_verdict(species_id, None, request, ctx, con, identity)


def _set_verdict(
    species_id: int,
    verdict: str | None,
    request: Request,
    ctx: AppContext,
    con: sqlite3.Connection,
    identity: Identity,
) -> dict:
    if con.execute("SELECT 1 FROM species WHERE id = ?", (species_id,)).fetchone() is None:
        raise HTTPException(404, "No such species")
    changed = Repository(con).set_verdict(
        species_id,
        verdict,
        user_id=identity.user_id,
        now_ms=ctx.clock(),
        **ctx.settings.detection.evidence,
    )
    ctx.reviewed(con)  # counts changed: Insights are worked out again soon
    AuthStore(con).audit(
        "species_verdict",
        now_ms=ctx.clock(),
        user_id=identity.user_id,
        address=client_address(request.scope),
        species=species_id,
        verdict=verdict,
    )
    return {"verdict": verdict, "changed": changed, "days": _days_counted(con, species_id)}
