"""Coming from BirdNET-Pi (admins): what the old station heard, how it was set up and what it
recorded, brought over in whichever way suits where it is.

* the BirdNET-Pi on the same computer, read where it is (``/import/birdnetpi/beside``);
* the backup its own "Backup data" makes, sent whole (``/import/birdnetpi/backup``);
* or its files one at a time: a copy of ``birds.db`` (``/import/birdnetpi``) and its settings
  files (``/import/birdnetpi/settings``).

History is read in the background, with progress in ``GET /import/birdnetpi``. Settings are
proposed: someone looks through what each would become and takes what they want. On a station that
has moved (the installer had Wrennie take over from the BirdNET-Pi on its computer) the ones that
would be offered ticked are taken by themselves, once, as its owner first opens it, and what
became of each is kept to be shown (``/import/birdnetpi/moved``). Nothing of BirdNET-Pi's is
changed, moved or run.

And, when its owner asks: Wrennie taking BirdNET-Pi's place on the computer (its services stopped
and kept from starting, Wrennie on the microphone), or giving it back (``/switch``). The app only
asks; root's helper does it (``wrennie/switch.py``).
"""

from __future__ import annotations

import copy
import ipaddress
import json
import logging
import os
import shutil
import socket
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from ... import runtime, soundcards, switch
from ...auth import AuthStore, client_address
from ...config import SettingsRejected, StaleSettings
from ...importers import oldbackup
from ...importers import settings as moving
from ...importers.birdnetpi import came
from ...importers.job import NotBirdNetPi, check_upload
from ...models import birdnet3
from ...notify.targets import TargetRejected, Targets
from ...oldapp import named_all
from ...settings import Settings
from ...store import Repository, library
from ..context import App, AppContext, Db, Me

log = logging.getLogger("wrennie.import")
router = APIRouter(prefix="/api/v2")

MAX_UPLOAD = 4 * 1024**3  # far larger than any BirdNET-Pi database seen
SPARE = 512 * 1024**2  # left free on the disk after an upload and its import


def _ready(ctx: AppContext, timezone: str | None = None) -> str:
    """The time zone BirdNET-Pi's times are read in (the one asked for, or else the station's), once
    nothing else is being brought in and the station has a place (BirdNET-Pi's times are local ones:
    without the zone they can't be read right)."""
    if ctx.importer.running:
        raise HTTPException(409, "Something is already being brought over. Wait for it to finish.")
    if timezone:
        try:
            ZoneInfo(timezone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise HTTPException(422, f"{timezone} isn’t a time zone Wrennie recognizes.") from exc
        return timezone
    settings = ctx.settings
    if settings.location.timezone == "UTC" and not settings.location.is_set:
        raise HTTPException(
            422,
            "Set the station's location first, so Wrennie knows which time zone BirdNET-Pi's times are in.",
        )
    return settings.location.timezone


def _spare(ctx: AppContext) -> int:
    """What is left free on the disk after bringing something in: the station's own floor, when it
    keeps more than SPARE free (beside a BirdNET-Pi on the same disk the installer raises it, so the
    disk never fills to where BirdNET-Pi starts deleting its oldest recordings)."""
    return max(SPARE, round(ctx.settings.storage.min_free_gb * 1024**3))


def _conf_copy(ctx: AppContext, text: str | None) -> Path | None:
    """BirdNET-Pi's birdnet.conf, put where the history import reads it (it says what model the old
    station ran and how its recordings were cut); removed when the import is done."""
    if not text:
        return None
    folder = ctx.data.root / "imports"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"birdnet-{ctx.clock()}.conf"
    path.write_text(text, encoding="utf-8")
    return path


def _room_for(ctx: AppContext, size: int) -> None:
    free, spare = shutil.disk_usage(ctx.data.root).free, _spare(ctx)
    if free < 2 * size + spare:
        need = (2 * size + spare - free) / 1024**2
        raise HTTPException(
            507, f"The station needs about {need:,.0f} MB more free space to bring this over."
        )


def _noted(ctx: AppContext, request: Request, identity, action: str, **details) -> None:
    with ctx.pool.connection() as con:
        AuthStore(con).audit(
            action,
            now_ms=ctx.clock(),
            user_id=identity.user_id,
            address=client_address(request.scope),
            **details,
        )


# -- what it heard ------------------------------------------------------------------------------------


def _history(ctx: AppContext) -> dict:
    """How bringing the history in stands, with what it says of the app it comes from in the name
    its owner knows it by."""
    return named_all(ctx.importer.state(), ctx.beside.name)


@router.get("/import/birdnetpi")
def import_state(ctx: App) -> dict:
    return _history(ctx)


@router.post("/import/birdnetpi", status_code=202)
async def import_birdnetpi(request: Request, ctx: App, identity: Me, timezone: str | None = None) -> dict:
    """Bring in a BirdNET-Pi station's history: the body is a copy of its ``birds.db``. It is read
    in the background (progress in ``GET /import/birdnetpi``) and deleted afterwards. ``timezone``
    is the one the old station kept its times in, when it isn't the station's."""
    timezone = _ready(ctx, timezone)
    try:
        length = int(request.headers.get("content-length") or 0)
    except ValueError:
        length = 0
    if length <= 0:
        raise HTTPException(411, "Choose the birds.db file to bring over.")
    if length > MAX_UPLOAD:
        raise HTTPException(413, "That file is too large to be a BirdNET-Pi database. Choose birds.db.")
    _room_for(ctx, length)
    folder = ctx.data.root / "imports"
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / f"birdnetpi-{ctx.clock()}.db.part"
    written = 0
    try:
        with open(part, "wb") as out:
            async for chunk in request.stream():
                written += len(chunk)
                if written > length:
                    raise HTTPException(400, "The upload didn’t match the file’s size. Try again.")
                out.write(chunk)
        if written != length:
            raise HTTPException(400, "The upload stopped before it finished. Try again.")
        detections = check_upload(part)
        upload = part.with_suffix("")  # birdnetpi-<ms>.db
        part.replace(upload)
    except NotBirdNetPi as exc:
        part.unlink(missing_ok=True)
        raise HTTPException(422, str(exc)) from exc
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    if not ctx.importer.start(upload, timezone, detections, remove=(upload,)):
        upload.unlink(missing_ok=True)
        raise HTTPException(409, "Something is already being brought over. Wait for it to finish.")
    _noted(ctx, request, identity, "history_import", detections=detections)
    return _history(ctx)


@router.post("/import/birdnetpi/backup", status_code=202)
async def import_backup(
    request: Request, ctx: App, identity: Me, recordings: bool = True, timezone: str | None = None
) -> dict:
    """Bring a BirdNET-Pi station over from the backup its own tool makes (the body is that .tar):
    its history is read in the background as a ``birds.db`` upload is, its recordings (unless
    ``recordings`` is off) become the station's own, and its settings files are handed back to be
    looked through (``POST /import/birdnetpi/settings``) before anything of theirs is taken.
    ``timezone`` is the one the old station kept its times in, when it isn't the station's."""
    timezone = _ready(ctx, timezone)
    incoming = oldbackup.Incoming(ctx.data, recordings=recordings, now_ms=ctx.clock())
    refused: oldbackup.NotABackup | None = None
    try:
        async for chunk in request.stream():
            if chunk and refused is None:
                try:
                    await run_in_threadpool(incoming.feed, chunk)
                except oldbackup.NotABackup as exc:
                    # The rest is let arrive unread: an answer sent while a browser is still
                    # sending is one it never shows.
                    refused = exc
        if refused is not None:
            raise refused
        brought = await run_in_threadpool(incoming.finish)
        detections = check_upload(brought.database) if brought.database is not None else None
    except (oldbackup.NotABackup, NotBirdNetPi) as exc:
        await run_in_threadpool(incoming.discard)
        raise HTTPException(422, str(exc)) from exc
    except ClientDisconnect:
        await run_in_threadpool(incoming.discard)
        raise HTTPException(400, "The upload stopped before it finished.") from None
    except BaseException:
        incoming.discard()  # (not awaited: when the request itself is being cancelled, nothing awaited would run)
        raise
    started = False
    if brought.database is not None:
        conf = _conf_copy(ctx, brought.files.get("birdnet.conf"))
        started = ctx.importer.start(
            brought.database,
            timezone,
            detections,
            clips=brought.folder,
            adopt=True,
            conf=conf,
            remove=tuple(p for p in (brought.database, brought.folder, conf) if p is not None),
        )
        if not started:
            if conf is not None:
                conf.unlink(missing_ok=True)
            await run_in_threadpool(incoming.discard)
            raise HTTPException(409, "Something is already being brought over. Wait for it to finish.")
    elif brought.folder is not None:  # recordings with no history to join
        await run_in_threadpool(shutil.rmtree, brought.folder, True)
    _noted(
        ctx,
        request,
        identity,
        "birdnet_pi_backup",
        detections=detections,
        recordings=brought.recordings if started else 0,
        files=sorted(brought.files),
    )
    return {
        "history": _history(ctx) if started else None,
        "detections": detections,
        "recordings": brought.recordings if started else 0,
        "no_room": brought.no_room,
        "left_out": brought.left_out,
        "files": brought.files,
    }


# -- the BirdNET-Pi on this computer -------------------------------------------------------------------


@router.get("/import/birdnetpi/beside")
def beside(ctx: App, con: Db) -> dict:
    """A BirdNET-Pi on the same computer: what of it can be read from here, and how many recordings
    still play from its own folder (they go when BirdNET-Pi does, unless copies are kept)."""
    there = ctx.beside
    count, size = library.linked(con)
    return {
        "found": there.found,
        "history": there.database is not None,
        "settings": sorted(there.files()),
        "recordings": there.clips is not None,
        "linked": {"count": count, "bytes": size},
        "free_bytes": shutil.disk_usage(ctx.data.root).free,
    }


@router.post("/import/birdnetpi/beside", status_code=202)
def import_beside(request: Request, ctx: App, identity: Me, timezone: str | None = None) -> dict:
    """Bring in the history of the BirdNET-Pi on this computer, read from a copy made while it
    carries on. Its times are read in this computer's own time zone, which it kept them in (or in
    ``timezone``, when one is given). Its recordings are linked where they are: they play here, and
    stay BirdNET-Pi's."""
    asked = timezone
    timezone = _ready(ctx, timezone)
    database = ctx.beside.database
    if database is None:
        raise HTTPException(404, "There’s no BirdNET-Pi on this computer that Wrennie can read.")
    try:
        detections = check_upload(database, live=True)
        # Room for the copy read and the history it makes, and for linking every recording it has
        # (under a kilobyte each in the station's database).
        _room_for(ctx, database.stat().st_size + (detections * 400 if ctx.beside.clips else 0))
    except (NotBirdNetPi, OSError) as exc:
        raise HTTPException(
            422,
            "BirdNET-Pi’s database on this computer couldn’t be read. You can still bring over its history from a copy of birds.db.",
        ) from exc
    # Nothing of BirdNET-Pi's is removed afterwards: only the import's own copies are.
    conf = _conf_copy(ctx, ctx.beside.files().get("birdnet.conf"))
    if not ctx.importer.start(
        database,
        timezone,
        detections,
        clips=ctx.beside.clips,
        snapshot=True,
        conf=conf,
        computer_zone=not asked,
        remove=(conf,) if conf is not None else (),
    ):
        if conf is not None:
            conf.unlink(missing_ok=True)
        raise HTTPException(409, "Something is already being brought over. Wait for it to finish.")
    _noted(ctx, request, identity, "history_import", detections=detections, beside=True)
    return _history(ctx)


@router.post("/import/birdnetpi/keep", status_code=202)
def keep_recordings(request: Request, ctx: App, con: Db, identity: Me) -> dict:
    """Keep copies of the recordings that play from a BirdNET-Pi's own folder, so they stay when
    BirdNET-Pi is gone. BirdNET-Pi's files are only read. Progress is in ``GET /import/birdnetpi``."""
    if ctx.importer.running:
        raise HTTPException(409, "Something is already being brought over. Wait for it to finish.")
    count, size = library.linked(con)
    if not count:
        raise HTTPException(
            409, "There’s nothing to copy. No recordings are playing from BirdNET-Pi’s folder."
        )
    free, spare = shutil.disk_usage(ctx.data.root).free, _spare(ctx)
    if free < size + spare:
        need = (size + spare - free) / 1024**2
        raise HTTPException(
            507, f"The station needs about {need:,.0f} MB more free space to keep copies of them all."
        )
    if not ctx.importer.keep(count):
        raise HTTPException(409, "Something is already being brought over. Wait for it to finish.")
    AuthStore(con).audit(
        "recordings_kept",
        now_ms=ctx.clock(),
        user_id=identity.user_id,
        address=client_address(request.scope),
        recordings=count,
    )
    return _history(ctx)


# -- how it was set up --------------------------------------------------------------------------------


class MovingIn(BaseModel):
    # BirdNET-Pi's files, by the names it gives them (birdnet.conf, apprise.txt, ...), as text.
    files: dict[str, str] = {}
    # Read the files of the BirdNET-Pi on this computer too (any given here are used in their place).
    beside: bool = False
    # Which proposals to take (their keys); only for taking them.
    accept: list[str] = []


def _old_files(body: MovingIn, ctx: AppContext) -> dict[str, str]:
    strangers = sorted(set(body.files) - set(moving.FILES))
    if strangers:
        raise HTTPException(
            422,
            f"{strangers[0]} isn’t one of BirdNET-Pi’s settings files. Wrennie can read these: "
            + ", ".join(moving.FILES)
            + ".",
        )
    if any(len(text) > moving.largest(name) for name, text in body.files.items()):
        raise HTTPException(413, "That file is too large to be one of BirdNET-Pi’s settings files.")
    return {**(ctx.beside.files() if body.beside else {}), **body.files}


def _address(request: Request) -> str | None:
    """Where the person looking opened Wrennie, as an address a link in an alert can lead to: not
    one that only works on this computer."""
    address = str(request.base_url).rstrip("/")
    host = (request.url.hostname or "").strip("[]").lower()
    try:
        local = ipaddress.ip_address(host).is_loopback
    except ValueError:
        local = host == "localhost" or host.endswith(".localhost")
    if local or not host:
        return None
    try:
        return Settings(web_address=address).web_address
    except ValueError:
        return None


def taken(ctx: AppContext) -> bool:
    """Wrennie has taken over from the BirdNET-Pi on this computer, which is stopped."""
    if ctx.beside.home is None:
        return False
    last = switch.last(ctx.data.root)
    return bool(last and last.get("switched"))


def _here(ctx: AppContext, con: sqlite3.Connection, request: Request, body: MovingIn) -> moving.Station:
    """What the station has now, for telling what bringing BirdNET-Pi's settings over would change."""
    prefs = con.execute(
        "SELECT s.sci_name, p.rule, p.alerts, p.alert_listed FROM species_prefs p JOIN species s ON s.id = p.species_id"
    ).fetchall()

    def locked_here(names: list[str]) -> dict[str, tuple[int, bool, int | None]]:
        # (The very recording, where the history brought it in as one of its own; otherwise the
        # detection's.)
        found: dict[str, tuple[int, bool, int | None]] = {}
        for at in range(0, len(names), 400):
            some = names[at : at + 400]
            marks = ",".join("?" * len(some))
            for name, event, pinned, clip in con.execute(
                "SELECT l.file_name, c.event_id, coalesce(max(CASE WHEN c.id = l.clip_id THEN c.pinned END), "
                "min(c.pinned)), max(CASE WHEN c.id = l.clip_id THEN c.id END) FROM legacy_detections l "
                f"JOIN clips c ON c.event_id = l.event_id WHERE l.file_name IN ({marks}) GROUP BY l.file_name",
                some,
            ):
                found[name] = (event, bool(pinned), clip)
        return found

    def names_in(language: str) -> dict[str, str]:
        if language not in birdnet3.LANGUAGES:
            return {}
        if ctx.settings.detection.model != "fake":
            try:
                return birdnet3.common_names(ctx.data.model_dir(ctx.settings), language)
            except (OSError, ValueError):
                return {}
        return ctx.beside.bird_names(language)

    return moving.Station(
        settings=ctx.settings,
        names=ctx.bird_names(),
        languages=birdnet3.LANGUAGES,
        disk_gb=shutil.disk_usage(ctx.data.root).total / 1e9,
        targets=[(t.kind, t.name) for t in Targets(con, ctx.settings_store.secrets).all()],
        rules={r["sci_name"]: r["rule"] for r in prefs},
        told={r["sci_name"]: r["alerts"] for r in prefs},
        listed={r["sci_name"] for r in prefs if r["alert_listed"]},
        here={
            r[0]
            for r in con.execute(
                "SELECT s.sci_name FROM species_verdicts v JOIN species s ON s.id = v.species_id WHERE v.verdict = 'here'"
            )
        },
        locked_here=locked_here,
        beside=ctx.beside.found,
        taken=taken(ctx),
        # (A file from another computer names that one's microphones.)
        same_microphone=(lambda asked, set_to: soundcards.means(asked, set_to, ctx.settings.usb_first))
        if body.beside
        else None,
        name=ctx.beside.name,
        names_in=names_in,
        renamed=birdnet3.renamed(),
        hostname=socket.gethostname(),
        address=_address(request),
        # (What was read where BirdNET-Pi never looked; a file chosen by hand says nothing of where it was.)
        unread=ctx.beside.unread() - set(body.files) if body.beside else frozenset(),
    )


@router.post("/import/birdnetpi/settings")
def review_settings(body: MovingIn, request: Request, ctx: App, con: Db) -> dict:
    """Look through a BirdNET-Pi station's settings (its files, as text, or those of the
    BirdNET-Pi on this computer): what each would become here. Nothing is changed, and nothing of
    BirdNET-Pi's is run."""
    files = _old_files(body, ctx)
    return {
        "proposals": [p.public() for p in moving.plan(files, _here(ctx, con, request, body))],
        "read": sorted(files),
        "missing": [name for name in moving.FILES if name not in files],
    }


@router.post("/import/birdnetpi/settings/apply")
def take_settings(body: MovingIn, request: Request, ctx: App, con: Db, identity: Me):
    """Take some of what looking through BirdNET-Pi's settings proposed (``accept``: their keys).
    Each is taken on its own: one that can't be (a value Wrennie refuses, say) is answered with why,
    and the rest are taken all the same. What each does besides the settings comes first (the birds'
    rules, the birds said to be here, where alerts go, the pins), whole or not at all; then the
    settings of those that held up, in one save as from Settings. (So a proposal never ends up half
    taken: the list of birds to hear about without its birds, say.)"""
    wanted = set(body.accept)
    _, taken, applied, failed = _take(body, request, ctx, con, identity, lambda p: p.key in wanted)
    AuthStore(con).audit(
        "settings_imported",
        now_ms=ctx.clock(),
        user_id=identity.user_id,
        address=client_address(request.scope),
        taken=applied,
        **({"failed": sorted(failed)} if failed else {}),
    )
    return {
        "applied": applied,
        "failed": [{"key": p.key, "title": p.title, "why": failed[p.key]} for p in taken if p.key in failed],
        "revision": ctx.settings.revision,
    }


def _take(body: MovingIn, request: Request, ctx: AppContext, con: sqlite3.Connection, identity, wanted):
    """Take the proposals ``wanted`` says yes to, as ``take_settings`` describes. Returns every
    proposal there was, the ones that were to be taken, the keys of those that were, and why each
    of the others wasn't (by key)."""
    from .settings import saved

    files = _old_files(body, ctx)
    proposals = moving.plan(files, _here(ctx, con, request, body))
    taken = [p for p in proposals if p.kind == "change" and wanted(p)]
    failed: dict[str, str] = {}
    current = ctx.settings.model_dump(mode="json")
    revision = current.pop("revision")

    def settings_of(proposals) -> dict:
        changes = copy.deepcopy(current)
        for p in proposals:
            p.settings(changes)
        return changes

    # The settings each would change, each checked as it joins those before it.
    settling = []
    for p in taken:
        if p.settings is None:
            continue
        try:
            Settings.model_validate({**settings_of([*settling, p]), "revision": revision})
        except ValidationError as exc:
            failed[p.key] = exc.errors()[0]["msg"].removeprefix("Value error, ")
        else:
            settling.append(p)
    if settling and ctx.settings_store.current().revision != revision:
        ctx.settings = ctx.settings_store.current()
        raise HTTPException(409, "Someone else just changed the settings. Look through the list again.")
    after = Settings.model_validate({**settings_of(settling), "revision": revision})
    names = ctx.bird_names()
    targets = Targets(con, ctx.settings_store.secrets)
    for p in taken:
        if p.action is None or p.key in failed:
            continue
        try:  # (a repository of its own each: what one that failed had looked up was undone with it)
            _act(p.action, ctx, con, Repository(con), targets, names, identity, after.detection.evidence)
        except TargetRejected as exc:
            failed[p.key] = str(exc)
        except Exception as exc:  # whatever went wrong with one, the rest are still taken
            log.warning("bringing %s over from BirdNET-Pi failed: %s", p.key, exc)
            failed[p.key] = "That didn’t work. Look through the list and try again."
    settling = [p for p in settling if p.key not in failed]
    if settling:
        try:
            old, new, effects, fields = ctx.settings_store.update(settings_of(settling), revision)
        except StaleSettings:
            ctx.settings = ctx.settings_store.current()
            raise HTTPException(
                409, "Someone else just changed the settings. Look through the list again."
            ) from None
        except SettingsRejected as exc:  # (each held up; the station's own check of them all said no)
            failed.update((p.key, exc.errors[0]["message"] if exc.errors else str(exc)) for p in settling)
        else:
            saved(ctx, con, old, new, effects, fields)
    return proposals, taken, [p.key for p in taken if p.key not in failed], failed


# -- a station that has moved: what came over ----------------------------------------------------------

# (meta) The settings of the BirdNET-Pi on this computer were brought over by themselves: when, and
# what became of each, as it was said then.
SETTLED = "import.birdnetpi.settled"
_SAID = ("key", "group", "title", "old", "new", "note", "href", "here")


def _moved(ctx: AppContext, con: sqlite3.Connection) -> dict:
    row = con.execute("SELECT value FROM meta WHERE key = ?", (SETTLED,)).fetchone()
    try:
        settled = json.loads(row[0]) if row else None
    except ValueError:
        settled = None
    count, size = library.linked(con)
    settings = ctx.settings_store.current()
    ports = [int(p) for p in os.environ.get("WRENNIE_PORTS", "").split(",") if p.isdigit()]
    return {
        "beside": ctx.beside.found,
        "name": ctx.beside.name,
        # Wrennie runs the station, with BirdNET-Pi stopped (the installer's doing, or Settings').
        "moved": taken(ctx),
        "history": came(con),
        "bringing": ctx.importer.running,
        "recordings": {"count": count, "bytes": size},
        "listening": [s.name for s in settings.sources if s.enabled and not runtime.birdnet_pi_stream(s)],
        "model": settings.detection.model,
        "model_ready": runtime.model_problem(settings, ctx.data) is None,
        "port_80": 80 in ports[1:],
        "settled": settled if isinstance(settled, dict) else None,
    }


@router.get("/import/birdnetpi/moved")
def moved(ctx: App, con: Db) -> dict:
    """What has come over from the BirdNET-Pi on this computer: its history and recordings, what
    Wrennie listens to, and (once they were brought over) what became of each of its settings."""
    return _moved(ctx, con)


@router.post("/import/birdnetpi/moved")
def settle(request: Request, ctx: App, con: Db, identity: Me) -> dict:
    """Bring over the settings of the BirdNET-Pi on this computer by themselves: every one that
    looking through them would offer ticked (not what BirdNET-Pi only had because its installer
    did, nor what both would send while it still runs). Done once, as a station that has moved is
    first opened: what became of each is kept, and asking again changes nothing."""
    if not ctx.beside.found:
        raise HTTPException(409, "BirdNET-Pi isn’t on this computer, so there are no settings to bring over.")
    settle_once(request, ctx, con, identity.user_id)
    return _moved(ctx, con)


def settle_once(request: Request, ctx: AppContext, con: sqlite3.Connection, user_id: int) -> None:
    """What ``settle`` does, in the name of ``user_id`` (the one who asked; or, as a station that
    has moved is first opened, the one whose account was just made)."""
    if con.execute("SELECT 1 FROM meta WHERE key = ?", (SETTLED,)).fetchone() is None:
        proposals, _, applied, failed = _take(
            MovingIn(beside=True), request, ctx, con, SimpleNamespace(user_id=user_id), lambda p: p.ticked
        )

        def said(p) -> dict:
            public = p.public()
            return {name: public[name] for name in _SAID}

        record = {
            "at_utc_ms": ctx.clock(),
            # As BirdNET-Pi had them: taken now, or so already (the installer set the place).
            "brought": [said(p) for p in proposals if p.kind == "same" or p.key in applied],
            # Not changed, and theirs to choose: what BirdNET-Pi only had by default.
            "yours": [
                said(p)
                for p in proposals
                if p.kind == "change" and p.key not in applied and p.key not in failed
            ],
            # Not brought over, each with why and where it is set here.
            "left": [said(p) for p in proposals if p.kind == "left"],
            "failed": [{**said(p), "why": failed[p.key]} for p in proposals if p.key in failed],
        }
        con.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            (SETTLED, json.dumps(record)),
        )
        AuthStore(con).audit(
            "settings_imported",
            now_ms=ctx.clock(),
            user_id=user_id,
            address=client_address(request.scope),
            taken=applied,
            by_itself=True,
            **({"failed": sorted(failed)} if failed else {}),
        )


def _act(
    action: tuple,
    ctx: AppContext,
    con: sqlite3.Connection,
    repo: Repository,
    targets: Targets,
    names: dict[str, str],
    identity,
    evidence: dict,
) -> None:
    """Do what one proposal does besides the settings: all of it, or (when something fails part way)
    none of it. ``evidence`` is what a detection needs to count, as the settings will have it."""
    what = action[0]
    if what == "rules":
        _, rule, birds = action
        with repo.transaction():
            for sci in birds:
                repo.set_pref(repo.ensure_species(sci, names.get(sci)), rule=rule)
    elif what == "prefs":
        _, name, value, birds = action
        with repo.transaction():
            for sci in birds:
                repo.set_pref(repo.ensure_species(sci, names.get(sci)), **{name: value})
    elif what == "target":
        _, kind, name, how = action
        with repo.transaction():  # (a target whose secrets couldn't be kept isn't left without them)
            targets.add(kind, name, now_ms=ctx.clock(), **how)
    elif what == "verdict":
        _, verdict, birds = action
        with repo.transaction():
            for sci in birds:
                repo.set_verdict(
                    repo.ensure_species(sci, names.get(sci)),
                    verdict,
                    user_id=identity.user_id,
                    now_ms=ctx.clock(),
                    **evidence,
                )
        ctx.reviewed(con)  # what counts changed: Insights are worked out again soon
    elif what == "pins":
        _, events, recordings = action
        repo.pin_clips(events, True)  # (a detection's recordings, where the very one isn't known)
        repo.pin_recordings(recordings, True)


# -- taking BirdNET-Pi's place, and going back ---------------------------------------------------------

# How long a switch may be under way before the app stops saying so (its service gives up after
# fifteen minutes).
SWITCH_UNDER_WAY_MS = 20 * 60_000


class SwitchIn(BaseModel):
    action: Literal["over", "back"]
    microphone: str | None = Field(default=None, max_length=100)


def _switch_state(ctx: AppContext) -> dict:
    """Where the station stands with the BirdNET-Pi beside it, and what it could listen to in
    BirdNET-Pi's place."""
    there = ctx.beside.home is not None
    last = switch.last(ctx.data.root)
    asked = (ctx.data.root / switch.REQUEST).exists()
    under_way = asked or bool(
        last and last.get("working") and ctx.clock() - (last.get("at_utc_ms") or 0) < SWITCH_UNDER_WAY_MS
    )
    switched = bool(last and last.get("switched"))
    settings = ctx.settings_store.current()
    own = [s.name for s in settings.sources if s.enabled and not runtime.birdnet_pi_stream(s)]
    ports = [int(p) for p in os.environ.get("WRENNIE_PORTS", "").split(",") if p.isdigit()]
    return {
        "beside": there,
        "available": switch.available(),
        "switched": switched,
        "under_way": under_way,
        # (Taking over is refused once it has been done, so what is under way is the other.)
        "doing": ("back" if switched else "over") if under_way else None,
        # (None of them is opened to list them: BirdNET-Pi's recording carries on.)
        "microphones": switch.microphones() if there and not switched and not under_way else [],
        "own": own,
        # (What names the birds once Wrennie has taken over: BirdNET still, the card says.)
        "model": settings.detection.model,
        # (How it went, in the helper's own words: the old app by the name its owner knows.)
        "last": None
        if last is None or last.get("working")
        else named_all(
            {k: last.get(k) for k in ("action", "ok", "message", "steps", "at_utc_ms")}, ctx.beside.name
        ),
        # Its own port, and whether it answers on port 80 as well (where BirdNET-Pi's pages were).
        "port": ports[0] if ports else None,
        "port_80": 80 in ports[1:],
        # Its name on the home network, as the installer says it: what the app says to someone who has
        # Wrennie open at an address that is passed on to it (Tailscale's), which never leads to BirdNET-Pi.
        "home": f"{socket.gethostname().split('.')[0]}.local",
    }


@router.get("/switch")
def switch_where(ctx: App) -> dict:
    return _switch_state(ctx)


@router.post("/switch", status_code=202)
def switch_ask(body: SwitchIn, request: Request, ctx: App, identity: Me) -> dict:
    """Take BirdNET-Pi's place on this computer, or give it back. Root's helper does it
    (``wrennie/switch.py``), and leaves word of how it went for ``GET /switch``."""
    state = _switch_state(ctx)
    if not state["beside"]:
        raise HTTPException(409, "BirdNET-Pi isn’t on this computer, so there’s nothing to switch from.")
    if not state["available"]:
        raise HTTPException(
            409, "This station wasn’t set up with Wrennie’s installer, so it can’t do this automatically."
        )
    if state["under_way"]:
        raise HTTPException(409, "That’s already in progress. Give it a few minutes.")
    microphone = (body.microphone or "").strip() or None
    if body.action == "over":
        if state["switched"]:
            raise HTTPException(409, "Wrennie has already taken over from BirdNET-Pi.")
        try:
            if microphone is None:  # its own cameras and streams, when it has any
                switch.listen_to(ctx.data, "own", check=True)
            switch.ask(ctx.data.root, "over", microphone=microphone)
        except switch.Refused as exc:
            raise HTTPException(422, str(exc)) from exc
    else:
        if not state["switched"]:
            raise HTTPException(409, "BirdNET-Pi is already running, so there’s nothing to go back from.")
        switch.ask(ctx.data.root, "back")
    _noted(
        ctx, request, identity, f"switch_{body.action}", **({"microphone": microphone} if microphone else {})
    )
    return {"asked": body.action}
