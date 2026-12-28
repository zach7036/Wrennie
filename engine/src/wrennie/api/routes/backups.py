"""The station's backups (admins): what there is, a backup now, a download, the full backup with
recordings as it is made, a backup sent from someone's device (what it holds is shown before anyone
decides), and a restore that happens when Wrennie next starts."""

from __future__ import annotations

import shutil
import threading
import time
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from ... import backup, fullbackup
from ...auth import AuthStore, client_address
from ..context import App, Db, Me

router = APIRouter(prefix="/api/v2")

FULL_LOCK = "full_backup"  # held while one is downloaded: its recordings are read until the last moment


class BackupTask:
    """One backup at a time, in the background (a large database takes a while to copy)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self.state: dict = {"running": False}

    def start(self, data, secrets: bool) -> bool:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            self.state = {
                "running": True,
                "started_utc_ms": round(time.time() * 1000),
                "name": None,
                "error": None,
            }
            self._thread = threading.Thread(
                target=self._run, args=(data, secrets), name="backup", daemon=True
            )
            self._thread.start()
            return True

    @contextmanager
    def still(self) -> Iterator[bool]:
        """Whether no backup is being made, and none is started for as long as this lasts."""
        with self._lock:
            yield not self.state.get("running")

    def wait(self, timeout: float | None = None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def _run(self, data, secrets: bool) -> None:
        try:
            name, error = backup.make(data, "manual", secrets=secrets).name, None
        except backup.BackupError as exc:
            name, error = None, str(exc)
        except Exception as exc:  # the disk, most likely
            name, error = None, f"The backup couldn't be written: {exc}"
        with self._lock:
            self.state = {**self.state, "running": False, "name": name, "error": error}


def _task(ctx) -> BackupTask:
    task = getattr(ctx, "backup_task", None)
    if task is None:
        task = ctx.backup_task = BackupTask()
    return task


@router.get("/backups")
def backups(ctx: App, con: Db) -> dict:
    data = ctx.data
    pending, held, offered = backup.pending(data), backup.problem(data), backup.offered(data)
    carried = ctx.in_full_backup(con)
    database = data.db_path.stat().st_size if data.db_path.exists() else 0
    return {
        "items": [
            {**item, "passwords": backup.has_passwords(data.backups / item["name"])}
            for item in backup.listing(data)
        ],
        "free_bytes": shutil.disk_usage(data.root).free,
        "secrets": ctx.settings.storage.backup_secrets,
        "task": _task(ctx).state,
        "restore_pending": pending,
        # What the full backup that is waiting to be restored holds (when that is what is waiting).
        "restore_full": fullbackup.staged(data)
        if backup.FULL in (pending, (held or {}).get("name"))
        else None,
        # A backup that was sent and checked out, while nobody has said whether to restore it.
        "restore_offered": offered,
        # The restore that couldn't be done at the last start, and why (the station is as it was).
        "restore_problem": held,
        # About how large a full backup, recordings and all, would be; and the recordings that only
        # play from a BirdNET-Pi's own folder, which it would leave out.
        "full": {
            "bytes": database + carried["bytes"],
            "recordings": carried["recordings"],
            "linked": carried["linked"],
            "linked_bytes": carried["linked_bytes"],
            "downloading": _lock(ctx, FULL_LOCK).locked(),
        },
    }


@router.post("/backups", status_code=202)
def back_up_now(request: Request, ctx: App, con: Db, identity: Me) -> dict:
    if _task(ctx).start(ctx.data, ctx.settings.storage.backup_secrets):
        AuthStore(con).audit(
            "backup_made", now_ms=ctx.clock(), user_id=identity.user_id, address=client_address(request.scope)
        )
    return _task(ctx).state


@router.get("/backups/full.tar")
def download_everything(request: Request, ctx: App, con: Db, identity: Me) -> StreamingResponse:
    """The full backup: the database, the settings and every recording, in one .tar made as it is
    downloaded (only the database is copied first; nothing else is written to the station's disk)."""
    lock = _lock(ctx, FULL_LOCK)
    if not lock.acquire(blocking=False):
        raise HTTPException(409, "A full backup is already being downloaded. Wait for it to finish.")
    out = None

    def over() -> None:
        try:
            if out is not None:
                out.discard()
        finally:
            lock.release()

    try:
        out = fullbackup.Outgoing(ctx.data, secrets=ctx.settings.storage.backup_secrets, now_ms=ctx.clock())
        AuthStore(con).audit(
            "full_backup_downloaded",
            now_ms=ctx.clock(),
            user_id=identity.user_id,
            address=client_address(request.scope),
        )
    except backup.BackupError as exc:
        over()
        raise HTTPException(507, str(exc)) from exc
    except BaseException:  # (nothing is sent: nor may it look as if a download were still going on)
        over()
        raise

    return Download(
        out.pieces(),
        over,
        media_type="application/x-tar",
        headers={"Content-Disposition": f'attachment; filename="{out.name}"', "Cache-Control": "no-store"},
    )


class Download(StreamingResponse):
    """A file made as it is sent. ``over`` is called when it has all gone, or whoever was downloading
    gave up, at any moment: before the first piece too."""

    def __init__(self, pieces: Generator[bytes], over: Callable[[], None], **how) -> None:
        super().__init__(pieces, **how)
        self._pieces, self._over = pieces, over

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            try:
                self._pieces.close()  # (what it had open is closed before the rest is removed)
            finally:
                self._over()


def _lock(ctx, name: str) -> threading.Lock:
    locks = getattr(ctx, "backup_locks", None)
    if locks is None:
        locks = ctx.backup_locks = {}
    return locks.setdefault(name, threading.Lock())


@router.post("/backups/upload")
async def upload(request: Request, ctx: App, identity: Me) -> dict:
    """A backup sent from someone's device (the file itself is the body): one of the station's
    ordinary backups (.tar.gz), or a full backup with recordings (.tar). It is checked as it
    arrives, and then only offered: nothing is restored until ``accept_restore``. One that doesn't
    check out changes nothing, not even what was to be restored before it."""
    lock = _lock(ctx, "upload")
    if not lock.acquire(blocking=False):
        raise HTTPException(409, "Another backup is being sent to the station. Wait for it to finish.")
    data = ctx.data
    part = data.backups / ".upload.part"
    incoming = None
    try:
        length = int(request.headers.get("content-length") or 0) or None
        stream = request.stream()
        first = b""
        async for chunk in stream:
            first += chunk
            if len(first) >= 2:
                break
        if first[:2] == b"\x1f\x8b":  # gzip: one of the station's ordinary backups
            free = shutil.disk_usage(data.root).free
            if length is not None and free < length + backup.SPARE:
                raise backup.BackupError("There isn’t enough space on the station for that backup.")
            data.backups.mkdir(mode=0o700, parents=True, exist_ok=True)
            with open(part, "wb") as out:
                await run_in_threadpool(out.write, first)
                async for chunk in stream:
                    await run_in_threadpool(out.write, chunk)
            name, manifest = await run_in_threadpool(backup.adopt, data, part)
            staged = {
                "kind": "backup",
                "name": name,
                "created": manifest.get("created"),
                "station": manifest.get("station"),
                "secrets": bool(manifest.get("secrets")),
            }
            await run_in_threadpool(backup.cancel, data)  # (what was to be restored before it gives way)
        else:
            incoming = await run_in_threadpool(fullbackup.Incoming, data, length)
            await run_in_threadpool(incoming.feed, first)
            async for chunk in stream:
                await run_in_threadpool(incoming.feed, chunk)
            staged = await run_in_threadpool(incoming.finish)
            incoming = None
            staged = {**staged, "name": backup.FULL}
        staged = await run_in_threadpool(backup.offer, data, staged)
    except backup.BackupError as exc:
        raise HTTPException(422, str(exc)) from exc
    except ClientDisconnect:
        raise HTTPException(400, "The upload stopped before it finished.") from None
    finally:
        if incoming is not None:
            await run_in_threadpool(incoming.discard)
        part.unlink(missing_ok=True)
        lock.release()
    with ctx.pool.connection() as con:
        AuthStore(con).audit(
            "backup_uploaded",
            now_ms=ctx.clock(),
            user_id=identity.user_id,
            address=client_address(request.scope),
            backup=staged["name"],
        )
    return {
        "staged": staged,
        "message": "The backup has been checked. Nothing changes until you choose to restore it.",
    }


@router.get("/backups/{name}")
def download(name: str, ctx: App) -> FileResponse:
    if not backup.NAME.match(name) or not (ctx.data.backups / name).is_file():
        raise HTTPException(404, "No such backup")
    return FileResponse(ctx.data.backups / name, media_type="application/gzip", filename=name)


@router.post("/backups/{name}/restore")
def restore(name: str, request: Request, ctx: App, con: Db, identity: Me) -> dict:
    """Check the backup now; the restore itself happens when Wrennie next starts."""
    try:
        manifest = backup.stage(ctx.data, name)
    except backup.BackupError as exc:
        raise HTTPException(422, str(exc)) from exc
    AuthStore(con).audit(
        "restore_staged",
        now_ms=ctx.clock(),
        user_id=identity.user_id,
        address=client_address(request.scope),
        backup=name,
    )
    return {
        "staged": name,
        "created": manifest.get("created"),
        "message": "The backup is ready. Restart Wrennie to restore it. Your current data will be saved in a new "
        "backup first.",
    }


@router.post("/backups/restore/again")
def restore_again(request: Request, ctx: App, con: Db, identity: Me) -> dict:
    """The restore that couldn't be done at the last start is to be tried at the next one."""
    try:
        name = backup.again(ctx.data)
    except backup.BackupError as exc:
        raise HTTPException(422, str(exc)) from exc
    AuthStore(con).audit(
        "restore_staged",
        now_ms=ctx.clock(),
        user_id=identity.user_id,
        address=client_address(request.scope),
        backup=name,
    )
    return {"staged": name}


class Seen(BaseModel):
    """Which uploaded backup the person was looking at (``restore_offered``'s ``offer_id``)."""

    offer_id: str | None = None


@router.post("/backups/restore/accept")
def accept_restore(request: Request, ctx: App, con: Db, identity: Me, seen: Seen | None = None) -> dict:
    """The backup that was sent is to be restored, now that what it holds has been seen."""
    try:
        name = backup.accept(ctx.data, seen.offer_id if seen else None)
    except backup.OtherBackup as exc:
        raise HTTPException(409, str(exc)) from exc
    except backup.BackupError as exc:
        raise HTTPException(422, str(exc)) from exc
    AuthStore(con).audit(
        "restore_staged",
        now_ms=ctx.clock(),
        user_id=identity.user_id,
        address=client_address(request.scope),
        backup=name,
        uploaded=True,
    )
    return {"staged": name}


@router.delete("/backups/restore")
def cancel_restore(ctx: App, offer_id: str | None = None) -> dict:
    """Don't restore: the backup that was sent (``offer_id``), or the one that waits for a restart."""
    try:
        backup.decline(ctx.data, offer_id)
    except backup.OtherBackup as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"staged": None}


@router.get("/storage/tidy")
def tidy_preview(ctx: App, con: Db) -> dict:
    """What tidying old recordings would remove now (nothing is removed)."""
    from ... import retention

    what = retention.plan(con, ctx.data, ctx.settings, ctx.clock())
    for internal in ("clip_ids", "events", "ids", "sizes"):
        what.pop(internal)
    return what


@router.post("/storage/tidy")
def tidy_now(request: Request, ctx: App, con: Db, identity: Me) -> dict:
    from ... import retention

    note = retention.tidy(ctx.data, now_ms=ctx.clock(), force=True)
    AuthStore(con).audit(
        "recordings_tidied",
        now_ms=ctx.clock(),
        user_id=identity.user_id,
        address=client_address(request.scope),
    )
    return {"message": note}
