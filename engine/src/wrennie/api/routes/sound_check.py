"""The sound check (admins): turning it on; how far it has got; the recordings to mark by ear; and how
it does on the ones marked (wrennie/soundcheck.py). It labels detections that might not be a bird, and
changes nothing that counts."""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import sqlite3
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from ... import jobs, likely, soundcheck
from ...auth import AuthStore, client_address
from ...models import birdnet3
from ...store import Repository
from ...store import queries as q
from ...timeutil import from_utc_ms
from ..context import App, AppContext, Db, Me

router = APIRouter(prefix="/api/v2")

RUNNERS_UP = 3  # other birds offered beside "another bird"
RUNNER_UP_FROM = 0.1  # BirdNET's score, for a bird to be offered as what it was instead


class Turn(BaseModel):
    on: bool


def _named(con: sqlite3.Connection, ctx: AppContext, wanted: set[str]) -> dict[str, str]:
    """Common names for these scientific names: the station's own name for a bird it has heard,
    else the model's in the station's language."""
    names: dict[str, str] = {}
    wanted = {name for name in wanted if name}
    ordered = sorted(wanted)
    for start in range(0, len(ordered), 500):
        chunk = ordered[start : start + 500]
        marks = ", ".join("?" * len(chunk))
        for sci, common in con.execute(
            f"SELECT sci_name, common_name FROM species WHERE sci_name IN ({marks})", chunk
        ):
            if common and common != sci:
                names[sci] = common
    if wanted - names.keys():
        try:
            model = ctx.bird_names()
        except Exception:  # (the model's names can't be read just now: scientific names will do)
            model = {}
        for sci in wanted - names.keys():
            names[sci] = model.get(sci) or sci
    return names


def _top(text: str | None) -> list[tuple[str, float]]:
    try:
        pairs = json.loads(text) if text else []
        return [(str(sci), float(score)) for sci, score in pairs]
    except (ValueError, TypeError):
        return []


def _state(ctx: AppContext, con: sqlite3.Connection) -> dict:
    now = ctx.clock()
    available, why = soundcheck.availability(ctx.settings, ctx.data)
    on = ctx.settings.sound_check
    going = soundcheck.running(con, now) if on else None
    known = soundcheck.facts(con)
    row = con.execute(
        "SELECT count(*) AS checked, coalesce(sum(k.label = 1), 0) AS labelled, "
        f"coalesce(sum(k.label = 1 AND e.status IN {q.COUNTED}), 0) AS labelled_counting "
        "FROM sound_checks k JOIN events e ON e.id = k.event_id WHERE k.bird IS NOT NULL"
    ).fetchone()
    return {
        "available": available,
        "why": why,
        "on": on,
        # A run: ``done`` of ``total`` recordings, and since when. None while there is none.
        "running": going,
        "waiting": soundcheck.how_many_wait(con) if on and available else 0,
        "asked": con.execute("SELECT 1 FROM meta WHERE key = ?", (soundcheck.ASKED,)).fetchone() is not None,
        "error": known.get("error"),
        # What the last run took: seconds a recording, and the most memory it needed.
        "took": {k: known.get(k) for k in soundcheck.TOOK},
        **dict(row),
        "wanted": soundcheck.WANTED,
        "left": soundcheck.left_to_mark(con),
    }


@router.get("/sound-check")
def state(ctx: App, con: Db) -> dict:
    """Whether the check is on, and how many recordings have been checked, labelled and marked."""
    return _state(ctx, con)


def _ask(ctx: AppContext, con: sqlite3.Connection) -> None:
    Repository(con).set_meta(soundcheck.ASKED, "1")
    jobs.poke(con, "sound_check", ctx.clock())


@router.post("/sound-check")
def turn(body: Turn, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    """Turn the check on, which starts it, or off. What has been checked, and every answer, stays."""
    if body.on:
        available, why = soundcheck.availability(ctx.settings, ctx.data)
        if not available:
            raise HTTPException(409, why)
    if body.on != ctx.settings.sound_check:
        ctx.settings = ctx.settings_store.set(sound_check=body.on)
    AuthStore(con).audit(
        "sound_check_on" if body.on else "sound_check_off",
        now_ms=ctx.clock(),
        user_id=identity.user_id,
        address=client_address(request.scope),
    )
    if body.on:
        _ask(ctx, con)
    return _state(ctx, con)


@router.post("/sound-check/now", status_code=202)
def check_now(ctx: App, con: Db) -> dict:
    """Check what waits now, instead of within the hour."""
    if not ctx.settings.sound_check:
        raise HTTPException(409, "The sound check is off.")
    _ask(ctx, con)
    return _state(ctx, con)


# -- what was found ----------------------------------------------------------------------------------


def found(ctx: AppContext, con: sqlite3.Connection, event_id: int) -> dict | None:
    """What the check made of one detection, in words. None when it hasn't been checked."""
    row = con.execute(
        "SELECT k.*, e.species_id FROM sound_checks k JOIN events e ON e.id = k.event_id "
        "WHERE k.event_id = ? AND k.bird IS NOT NULL",
        (event_id,),
    ).fetchone()
    if row is None:
        return None
    names = ctx.bird_names()
    why = soundcheck.read_json(row["why"], {})
    reasons = []
    for part in soundcheck.PARTS:
        said = why.get(part)
        if not said:
            continue
        reason: dict = {"part": part, "score": said.get("score")}
        if part == "alike":
            # The recording it is most like, of those its owner said held no bird.
            reason["to"] = said.get("to")
            like = q.get_event(con, reason["to"]) if reason["to"] else None
            reason["like"] = like and {
                k: like[k] for k in ("id", "sci_name", "common_name", "local_date", "start_utc_ms")
            }
        else:
            reason["sound"] = soundcheck.sounds_like({part: said}, names)
        reasons.append(reason)
    return {
        "label": bool(row["label"]),
        "sounds_like": soundcheck.sounds_like(why, names),
        "reasons": reasons,
        # Whether there is a recording of this bird that someone said yes to, to hold it against.
        "real": soundcheck.taught(con, row["species_id"]).get(row["species_id"], (0, 0))[0],
        "bird": row["bird"],
    }


def _others(ctx: AppContext, con: sqlite3.Connection, event: dict) -> list[dict]:
    """The other birds BirdNET heard in a recording, for saying which one it was: only ones that
    could be here."""
    row = con.execute("SELECT birds FROM sound_checks WHERE event_id = ?", (event["id"],)).fetchone()
    day = dt.date.fromisoformat(event["local_date"])
    known, floor = likely.known(con), ctx.settings.detection.lines[1]
    out = []
    for sci, score in _top(row["birds"] if row else None):
        if score < RUNNER_UP_FROM or sci == birdnet3.now_called(event["sci_name"]):
            continue
        listed = con.execute(
            "SELECT 1 FROM daily_species d JOIN species s ON s.id = d.species_id WHERE s.sci_name = ? LIMIT 1",
            (sci,),
        ).fetchone()
        if listed is None and known and (likely.chance_on(con, sci, day) or 0.0) < floor:
            continue
        out.append((sci, score))
        if len(out) == RUNNERS_UP:
            break
    names = _named(con, ctx, {sci for sci, _ in out})
    return [{"sci_name": sci, "common_name": names.get(sci, sci), "score": score} for sci, score in out]


@router.get("/sound-check/next")
def next_to_mark(
    ctx: App, con: Db, skip: Annotated[str, Query(max_length=2000, pattern=r"^[0-9,]*$")] = ""
) -> dict:
    """The next recording to mark by ear: the detection, the other birds BirdNET heard in it, and
    what the check made of it (for showing once it has been answered)."""
    passed = [int(i) for i in skip.split(",") if i]
    ids = soundcheck.to_mark(con, 1, passed)
    if not ids:
        return {"item": None, "left": soundcheck.left_to_mark(con)}
    event = q.get_event(con, ids[0])
    assert event is not None
    return {
        "item": {**event, "others": _others(ctx, con, event), "check": found(ctx, con, ids[0])},
        "left": soundcheck.left_to_mark(con),
    }


@router.get("/sound-check/results")
def results(ctx: App, con: Db) -> dict:
    """Of the recordings marked by ear: how many of the ones that weren't a bird the check would have
    caught, and how many real birds it would have lost. ``lost`` and ``missed`` can be played."""
    out = soundcheck.results(con)

    def playable(ids: list[int]) -> list[dict]:
        items = []
        for event_id in ids[-20:][::-1]:
            event = q.get_event(con, event_id)
            if event is not None:
                items.append({**event, "check": found(ctx, con, event_id)})
        return items

    return {
        **out,
        "wanted": soundcheck.WANTED,
        "without_a_yes": soundcheck.without_a_yes(con),
        "lost": playable(out["lost"]),
        "missed": playable(out["missed"]),
    }


EXPORT = (
    "detection", "date", "time", "bird", "bird_sci", "station_score", "station_windows", "station_status",
    "station_flags", "marked", "marked_as", "birdnet_at_s", "birdnet_bird", "birdnet_other", "birdnet_other_score",
    "birdnet_birds", "label", "why", "print",
)  # fmt: skip


@router.get("/sound-check/results.csv")
def export(ctx: App, con: Db) -> PlainTextResponse:
    """Every recording checked, a line each, to study away from the station: what BirdNET heard,
    what its owner said, and what the check made of it. ``print`` is BirdNET's own description of
    the sound (numbers, not the sound itself), for the ones marked by ear. Nothing of where the
    station is, or of its people."""
    rows = con.execute(
        f"SELECT k.*, e.start_utc_ms, e.local_date, e.max_conf, e.hits, e.status, e.flags, s.sci_name, s.common_name, "
        f"n.common_name AS named, a.said FROM sound_checks k JOIN events e ON e.id = k.event_id "
        "JOIN species s ON s.id = coalesce(e.original_species_id, e.species_id) "
        f"LEFT JOIN (SELECT r.event_id, r.species_id, {soundcheck.SAID_SQL} AS said FROM reviews r "
        f"WHERE r.source != 'visit' AND {q.STANDING}) a ON a.event_id = k.event_id "
        "LEFT JOIN species n ON n.id = a.species_id WHERE k.bird IS NOT NULL ORDER BY e.start_utc_ms, k.event_id"
    ).fetchall()
    tops = {row["event_id"]: _top(row["birds"]) for row in rows}
    names = _named(con, ctx, {sci for top in tops.values() for sci, _ in top})
    tz = ctx.tz()

    def number(value: float | None) -> str:
        return "" if value is None else f"{value:.3f}"

    out = io.StringIO()
    sheet = csv.writer(out, lineterminator="\n")
    sheet.writerow(EXPORT)
    for row in rows:
        sheet.writerow(
            [
                row["event_id"],
                row["local_date"],
                from_utc_ms(row["start_utc_ms"], tz).strftime("%H:%M"),
                row["common_name"],
                row["sci_name"],
                number(row["max_conf"]),
                row["hits"],
                row["status"],
                row["flags"],
                row["said"] or "",
                row["named"] or "",
                f"{row['at_ms'] / 1000:.1f}",
                number(row["bird"]),
                row["other"] or "",
                number(row["other_score"]),
                "; ".join(f"{names.get(sci, sci)} {score:.2f}" for sci, score in tops[row["event_id"]]),
                row["label"],
                " ".join(json.loads(row["why"] or "{}")),
                soundcheck.print_text(row["print"])
                if row["said"] in (soundcheck.BIRD, soundcheck.NOISE)
                else "",
            ]
        )
    return PlainTextResponse(
        out.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="wrennie-sound-check.csv"'},
    )
