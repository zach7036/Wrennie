"""Backups of a station: its database (a consistent copy, made with VACUUM INTO while it keeps
listening), its settings and, only if asked, its secrets, in one .tar.gz with a manifest listing
each file's SHA-256.

Kept, newest first: 3 daily, 2 weekly, 2 from before updates, 2 from before migrations, 5 made by
hand and 2 made just before a restore. A backup that won't fit leaves room rather than filling the
disk. Restoring checks every hash and the database's integrity before anything is replaced, and
keeps a backup of what it replaces. From the app, a restore is staged and done when Wrennie next
starts, before anything opens the database.

A restore that can't be done then (there is no room for the copy of what it replaces, say) never
stops the station and never loses the backup: everything already moved is moved back, Wrennie starts
on the station as it was, and why is kept (``restore-problem``) for the Backups page to show, with
what was sent. It is tried again only when asked for: a restart weeks later must not put the station
back to an old day by itself. One cut short by a power cut is finished at the next start.

A station's database, settings or passwords can be damaged (a memory card that is wearing out, a
power cut at the wrong moment), and that is when a backup is needed most. What is damaged can't go
into a backup, so a restore keeps the file as it is (``DAMAGED``) and goes on. If it can't be kept
either, nothing is replaced.

A backup sent from someone's device is checked the same way and kept beside the others (the last
two). Then it is offered (``restore-offered``): the Backups page says what is in it and what it is
missing, and nothing is restored, whenever Wrennie restarts, until someone says so. The full backup,
with the station's recordings, is its own file and its own module (``fullbackup.py``): it is far too
large to keep here.

A backup without passwords leaves the station only those of its own that still fit what the backup
puts in its place (``passwords.py``).
"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import io
import json
import logging
import os
import re
import secrets as tokens
import shutil
import sqlite3
import tarfile
import tempfile
import threading
import time
import zlib
from collections.abc import Callable
from pathlib import Path

from . import __version__, asroot
from .config import SECRETS_FILE
from .settings import DataDir

KEEP = {"daily": 3, "weekly": 2, "update": 2, "migration": 2, "manual": 5, "restore": 2, "upload": 2}
NAME = re.compile(r"^wrennie-(daily|weekly|update|migration|manual|restore|upload)-(\d{8}-\d{6})\.tar\.gz$")
# Copies migrate() makes before changing the schema (plain database files, quickest to put back).
MIGRATION_COPY = re.compile(r"^wrennie-v\d+-\d+\.db$")
PENDING = asroot.RESTORE_PENDING  # (the updater looks for it too)
UNDERWAY = "underway"  # PENDING's second line, once the station's own files are being moved
OFFERED = "restore-offered"  # a backup that was sent and checked, and that nobody has decided on yet
PROBLEM = "restore-problem"  # the restore that couldn't be done at the last start, and why
FULL = "full"  # what PENDING holds when it is the staged full backup that is to be restored
SPARE = 100 * 1024**2
DAMAGED = "wrennie-damaged-"  # damaged files that a restore replaced, as they were, by when that was
DAMAGED_AT = re.compile(rf"^{DAMAGED}(\d{{8}}-\d{{6}})")
DAMAGED_KEPT_S = 30 * 86400
# What SQLite says of a file that isn't whole: malformed, or not a database (and rows its own indexes no
# longer agree with)...
NOT_WHOLE = (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB, sqlite3.SQLITE_CONSTRAINT)
# ...and of one that can't be read off the disk. (Any other trouble with the disk can be the copy's as
# well as the database's: it says nothing of whether the database is whole.)
NOT_READ = (
    sqlite3.SQLITE_IOERR_READ,
    sqlite3.SQLITE_IOERR_SHORT_READ,
    sqlite3.SQLITE_IOERR_DATA,
    sqlite3.SQLITE_IOERR_CORRUPTFS,
)


DECIDING = threading.RLock()  # held while someone's choice is carried out, or another backup takes its place

log = logging.getLogger("wrennie.backup")


class BackupError(RuntimeError):
    """Why a backup or restore didn't happen, in plain words."""


class Damaged(BackupError):
    """There can be no backup of the station's database: it is damaged itself."""

    def __init__(self) -> None:
        super().__init__(
            "Wrennie’s database is damaged, so it can’t be backed up or updated. Restore the newest "
            "backup from before this happened (Settings → Backups)."
        )


class OtherBackup(BackupError):
    """What the person decided on isn't what is waiting any more: nothing was done."""


def _stamp(now_ms: int | None = None) -> str:
    moment = dt.datetime.fromtimestamp((now_ms or time.time() * 1000) / 1000, dt.UTC)
    return moment.strftime("%Y%m%d-%H%M%S")


def _moment(stamp: str) -> dt.datetime:
    return dt.datetime.strptime(stamp, "%Y%m%d-%H%M%S").replace(tzinfo=dt.UTC)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def listing(data: DataDir) -> list[dict]:
    """The station's backups, newest first."""
    out = []
    if not data.backups.is_dir():
        return out
    for path in data.backups.iterdir():
        match = NAME.match(path.name)
        if match:
            created = _moment(match[2])
            reason = match[1]
        elif MIGRATION_COPY.match(path.name):
            created = dt.datetime.fromtimestamp(path.stat().st_mtime, dt.UTC)
            reason = "migration"
        else:
            continue
        out.append(
            {
                "name": path.name,
                "reason": reason,
                "created_utc_ms": round(created.timestamp() * 1000),
                "bytes": path.stat().st_size,
            }
        )
    return sorted(out, key=lambda b: (b["created_utc_ms"], b["name"]), reverse=True)


def has_passwords(path: Path) -> bool | None:
    """Whether a backup carries the station's passwords, by its own manifest (the first thing in
    it, so this is quick however large the backup is). None when it doesn't say."""
    if not NAME.match(path.name):
        return False  # (a copy of the database alone)
    try:
        with tarfile.open(path, "r:gz") as tar:
            first = tar.next()
            if first is None or first.name != "manifest.json" or not first.isfile() or first.size > 1 << 20:
                return None
            return bool(json.loads(tar.extractfile(first).read()).get("secrets"))
    except (tarfile.TarError, OSError, EOFError, ValueError, AttributeError, zlib.error):
        return None


def prune(data: DataDir, *, using: str | None = None) -> list[str]:
    """Remove backups beyond what's kept for each reason; returns the names removed. One that is to
    be restored stays, however old: at the next start, after a try that failed, or right now
    (``using``)."""
    for path in data.backups.glob(DAMAGED.rstrip("-") + "*"):  # (a month is long enough to look into it)
        # (From when it was replaced, which its name says: the file itself may be from long before. The
        # first of them had no day in their name.)
        named = DAMAGED_AT.match(path.name)
        since = _moment(named[1]).timestamp() if named else path.stat().st_mtime
        if time.time() - since > DAMAGED_KEPT_S:
            path.unlink(missing_ok=True)
    wanted = {using, pending(data), (problem(data) or {}).get("name"), (offered(data) or {}).get("name")}
    removed = []
    seen: dict[str, int] = {}
    for item in listing(data):
        seen[item["reason"]] = seen.get(item["reason"], 0) + 1
        if seen[item["reason"]] > KEEP[item["reason"]] and item["name"] not in wanted:
            (data.backups / item["name"]).unlink(missing_ok=True)
            removed.append(item["name"])
    return removed


def copied(path: Path, folder: Path) -> Path:
    """A copy of a small file (settings, passwords) as it is now, only as readable as it is. What goes
    into a backup is the copy: the file itself may be saved again before its turn comes, and the
    backup would then not be what its own manifest says."""
    return Path(shutil.copy2(path, folder / path.name))


def _held(path: Path) -> dict | None:
    """What a small file (settings, passwords) holds; None when it is damaged and can't be read."""
    try:
        held = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return held if isinstance(held, dict) else None


def _there(path: Path) -> bool:
    """Whether a file is there. Raises BackupError when the disk won't say: it may well be."""
    try:
        path.stat()
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError as exc:
        raise _storage_error(exc) from exc
    return True


def _storage_error(exc: Exception) -> BackupError:
    return BackupError(
        f"The backup couldn’t be made because the station’s storage reported an error ({exc}). "
        "The memory card or drive may be failing."
    )


def _damaged(data: DataDir) -> list[Path]:
    """Which of the station's settings and passwords are there, and can't be read."""
    return [p for p in (data.settings_path, data.root / SECRETS_FILE) if _there(p) and _held(p) is None]


def make(
    data: DataDir,
    reason: str = "manual",
    *,
    secrets: bool = False,
    now_ms: int | None = None,
    using: str | None = None,
    without: list[Path] | None = None,
) -> Path:
    """Back the station up now. Raises BackupError when there isn't room (``Damaged`` when what is
    to be backed up is itself damaged). ``using`` is a backup that is being restored, which the
    tidying afterwards leaves alone. The one made before a restore leaves out the settings and
    passwords in ``without``: ``keep_what_was`` found them damaged, and keeps them as they are. (They
    aren't looked at again here: a disk that fails now and then may say something else the second
    time, and a file that each of the two leaves to the other is kept by neither.)"""
    from .store import connect, schema_version

    if reason not in KEEP:
        raise BackupError(f"unknown kind of backup: {reason}")
    data.backups.mkdir(mode=0o700, parents=True, exist_ok=True)
    size = data.db_path.stat().st_size if data.db_path.exists() else 0
    wal = data.db_path.with_name(data.db_path.name + "-wal")
    size += wal.stat().st_size if wal.exists() else 0
    free = shutil.disk_usage(data.backups).free
    need = int(size * 1.3) + SPARE
    if free < need:
        raise BackupError(
            f"Not enough space for a backup: it needs about {need / 1e6:,.0f} MB and {free / 1e6:,.0f} MB is free."
        )
    moment = now_ms or time.time() * 1000
    with tempfile.TemporaryDirectory(dir=data.backups, prefix=".work-") as work:
        work_dir = Path(work)
        copy = work_dir / "wrennie.db"
        try:
            con = connect(data.db_path)
            try:
                con.execute("VACUUM INTO ?", (str(copy),))
                schema = schema_version(con)
            finally:
                con.close()
        except sqlite3.DatabaseError as exc:
            code = getattr(exc, "sqlite_errorcode", None) or 0
            if code & 0xFF in NOT_WHOLE or code in NOT_READ:
                log.error("the database is damaged: %s", exc)
                raise Damaged from exc
            if code & 0xFF == sqlite3.SQLITE_IOERR:
                raise _storage_error(exc) from exc
            raise
        files = {"wrennie.db": copy}
        left_out = _damaged(data) if without is None else without
        if data.settings_path in left_out and reason != "restore":
            raise BackupError(
                "Wrennie’s settings file is damaged, so it can’t be backed up or updated. Restore the newest "
                "backup from before this happened (Settings → Backups)."
            )
        secrets_file = data.root / SECRETS_FILE
        try:
            if _there(data.settings_path) and data.settings_path not in left_out:
                files["wrennie.json"] = copied(data.settings_path, work_dir)
            if secrets and _there(secrets_file) and (reason != "restore" or secrets_file not in left_out):
                files["secrets.json"] = copied(secrets_file, work_dir)
        except OSError as exc:
            raise _storage_error(exc) from exc
        target, partial, stamp = _reserve(data, reason, moment)
        manifest = {
            "wrennie": __version__,
            "schema": schema,
            "reason": reason,
            "created": stamp,
            "station": (_held(files["wrennie.json"]) or {}).get("station_name")
            if "wrennie.json" in files
            else None,
            "secrets": "secrets.json" in files,
            "files": {
                name: {"sha256": _sha256(path), "bytes": path.stat().st_size} for name, path in files.items()
            },
        }
        try:
            with tarfile.open(partial, "w:gz", compresslevel=6) as tar:
                body = json.dumps(manifest, indent=2).encode()
                info = tarfile.TarInfo("manifest.json")
                info.size = len(body)
                info.mtime = int(time.time())
                tar.addfile(info, io.BytesIO(body))
                for name, path in files.items():
                    tar.add(path, arcname=name)
            os.replace(partial, target)
        except BaseException:
            with contextlib.suppress(OSError):
                partial.unlink(missing_ok=True)
            raise
    prune(data, using=using)
    return target


def _reserve(data: DataDir, reason: str, moment: float) -> tuple[Path, Path, str]:
    """A name for a new backup that no other one has, and never takes the place of one: (its file,
    the file it is written to first, the moment in its name). Two made in the same second (by the app
    and by the updater, say) are a second apart by name. The whole database will be in there: only
    the station's own user may read it."""
    # (After those made a moment ago, too, and never in a gap between them: the newest stay, by name.)
    names = (NAME.match(path.name) for path in data.backups.glob(f"wrennie-{reason}-*.tar.gz"))
    made = [_moment(name[2]).timestamp() * 1000 for name in names if name]
    moment = max([moment, *(m + 1000 for m in made if moment - 1000 < m < moment + 60_000)])
    while True:
        stamp = _stamp(moment)
        target = data.backups / f"wrennie-{reason}-{stamp}.tar.gz"
        partial = target.with_name(target.name + ".partial")
        with contextlib.suppress(FileExistsError):
            os.close(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
            if not target.exists():
                return target, partial, stamp
            partial.unlink(missing_ok=True)
        moment += 1000


def check(path: Path, data: DataDir) -> dict:
    """The backup's manifest, after checking every file against it and the database's integrity. (The
    database is unpacked for that beside the station's backups, on its disk: the system's own folder
    for such things is kept in memory on newer systems, and a large database would fill it.)"""
    from .passwords import readable
    from .store.db import latest_schema

    if not path.is_file():
        raise BackupError("That backup isn't there.")
    data.backups.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        with (
            tarfile.open(path, "r:gz") as tar,
            tempfile.TemporaryDirectory(dir=data.backups, prefix=".work-") as work,
        ):
            names = tar.getnames()
            if "manifest.json" not in names:
                raise BackupError("That file isn't a Wrennie backup (it has no manifest).")
            manifest = json.loads(tar.extractfile("manifest.json").read())
            for name, expected in manifest.get("files", {}).items():
                if name not in names or "/" in name or name.startswith("."):
                    raise BackupError(f"The backup is missing {name}.")
                member = tar.getmember(name)
                if not member.isfile():
                    raise BackupError(f"{name} in the backup isn't a file.")
                digest = hashlib.sha256()
                with tar.extractfile(member) as fh:
                    while chunk := fh.read(1 << 20):
                        digest.update(chunk)
                if digest.hexdigest() != expected["sha256"]:
                    raise BackupError(f"{name} in the backup is damaged (its checksum doesn't match).")
            if "wrennie.db" not in manifest.get("files", {}):
                raise BackupError("The backup doesn't include a database.")
            need, free = tar.getmember("wrennie.db").size + SPARE, shutil.disk_usage(work).free
            if free < need:
                raise BackupError(
                    f"Not enough space to check that backup: it needs about {need / 1e6:,.0f} MB "
                    f"and {free / 1e6:,.0f} MB is free."
                )
            if "secrets.json" in manifest["files"]:
                tar.extract("secrets.json", work, filter="data")
                if not readable(Path(work) / "secrets.json"):
                    without_passwords(manifest)
            tar.extract("wrennie.db", work, filter="data")
            con = sqlite3.connect(Path(work) / "wrennie.db")
            try:
                result = con.execute("PRAGMA integrity_check").fetchone()[0]
            finally:
                con.close()
            if result != "ok":
                raise BackupError(f"The backup's database is damaged ({result}).")
    except (tarfile.TarError, OSError, ValueError, KeyError) as exc:
        raise BackupError(f"That backup can't be read: {exc}") from exc
    schema = manifest.get("schema")
    if isinstance(schema, int) and schema > latest_schema():
        raise BackupError(
            "That backup was made by a newer version of Wrennie than this station runs. "
            "Update the station first, then restore it."
        )
    return manifest


def without_passwords(manifest: dict) -> None:
    """The passwords in a backup are damaged (they were on the station it was made on): it is restored
    as one that has none. Everything else in it is whole."""
    log.warning("the passwords in the backup are damaged: they are left out")
    del manifest["files"]["secrets.json"]
    manifest["secrets"] = False


def running(data: DataDir, now_ms: int | None = None) -> bool:
    """Whether a Wrennie process seems to be using the station right now: its job lease is fresh, and
    the process holding it is still alive (a lease left behind by a process that was killed, say
    when an update is undone, doesn't count)."""
    from .jobs import active
    from .jobs.runner import LEASE_KEY
    from .store import connect

    if not data.db_path.exists():
        return False
    try:
        con = connect(data.db_path)
    except sqlite3.DatabaseError:  # (a damaged one says nothing of who uses it)
        return _held_open(data.db_path)
    try:
        if not active(con, now_ms if now_ms is not None else round(time.time() * 1000)):
            return False
        row = con.execute("SELECT value FROM meta WHERE key = ?", (LEASE_KEY,)).fetchone()
        pid = json.loads(row[0]).get("pid") if row else None
        if pid == os.getpid():
            return False  # the last run's lease, under the number this process has now (in a container, always 1)
        return not isinstance(pid, int) or _alive(pid)
    except sqlite3.DatabaseError:
        return _held_open(data.db_path)
    except (ValueError, AttributeError):
        return False
    finally:
        con.close()


def _held_open(path: Path, proc: Path = Path("/proc")) -> bool:
    """Whether another process has this file open, where the system tells (Linux does)."""
    wanted = os.path.realpath(path)
    for process in proc.glob("[0-9]*"):
        if process.name == str(os.getpid()):
            continue
        try:
            if any(os.readlink(fd) == wanted for fd in (process / "fd").iterdir()):
                return True
        except OSError:
            continue  # it has ended, or is someone else's
    return False


def _alive(pid: int) -> bool:
    """Whether process ``pid`` exists (always True where that can't be asked safely)."""
    if os.name != "posix":
        return True  # on Windows, os.kill would end the process rather than ask about it
    try:
        os.kill(pid, 0)  # signal 0: only checks
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # alive, and someone else's
    return True


def keep_what_was(data: DataDir, *, now_ms: int | None = None, using: str | None = None) -> Path | None:
    """What a restore is about to replace: a backup of it, with whatever is damaged kept beside it as
    the file it is. (No backup can be made of a database that is damaged or gone: all there is of the
    station is kept that way then.) Returns the backup, or the first of those files; None for an empty
    station. Raises BackupError when something can't be kept, for want of room or whatever else, and
    nothing is replaced then."""
    wal = data.db_path.with_name(data.db_path.name + "-wal")
    everything = [data.db_path, wal, data.settings_path, data.root / SECRETS_FILE]
    if not _there(data.db_path):
        return _keep_as_it_is(data, everything, now_ms)
    damaged = _damaged(data)
    try:
        kept = make(data, "restore", secrets=True, now_ms=now_ms, using=using, without=damaged)
    except Damaged:
        return _keep_as_it_is(data, everything, now_ms)
    if damaged:
        _keep_as_it_is(data, damaged, now_ms)
    return kept


def _keep_as_it_is(data: DataDir, files: list[Path], now_ms: int | None) -> Path | None:
    """Keep those of these files that are there among the backups, damaged as they may be, under names
    of their own that say when. Returns the first, if there is any. Each is a second name for the same
    file, which takes no room and no reading of a disk that may be failing (``put_back`` then only
    takes the first name away), or a copy where the disk can't do that."""
    files = [file for file in files if _there(file)]
    if not files:
        return None
    data.backups.mkdir(mode=0o700, parents=True, exist_ok=True)
    _forget_earlier_try(data)
    moment = now_ms or time.time() * 1000
    while any(data.backups.glob(f"{DAMAGED}{_stamp(moment)}*")):
        moment += 1000
    made: list[Path] = []
    try:
        for file in files:
            rest = file.name.removeprefix("wrennie")  # (.db, .db-wal, .json, and -secrets.json)
            to = data.backups / (DAMAGED + _stamp(moment) + (rest if rest[0] == "." else f"-{rest}"))
            made.append(to)
            try:
                os.link(file, to)
            except OSError:
                shutil.copy2(file, to)
            log.warning("%s is kept as it is, in %s", file.name, to.name)
    except OSError as exc:
        for to in made:
            to.unlink(missing_ok=True)
        raise BackupError(
            "Wrennie’s current data is damaged, and a copy of it couldn’t be saved first, so nothing was "
            f"changed ({exc.strerror or exc}). The memory card or drive may be failing."
        ) from exc
    return made[0]


def _forget_earlier_try(data: DataDir) -> None:
    """A restore that couldn't be done, tried again, keeps the same database again: once is enough."""
    for kept in data.backups.glob(f"{DAMAGED}*.db"):
        try:
            if data.db_path.exists() and os.path.samefile(kept, data.db_path):
                for path in data.backups.glob(kept.name.removesuffix(".db") + "*"):
                    path.unlink(missing_ok=True)
        except OSError as exc:
            log.warning("%s couldn't be looked at: %s", kept.name, exc)


def restore(
    data: DataDir,
    path: Path,
    *,
    now_ms: int | None = None,
    resumed: bool = False,
    moving: Callable[[], None] = lambda: None,
) -> Path | None:
    """Put the station back as it was in ``path``. Only while Wrennie is stopped. Returns what was
    replaced (``keep_what_was``; None for an empty station). ``moving`` is called just before the
    station's own files are touched; ``resumed`` finishes one that was cut short after that, whose
    copy of what it replaces is made already."""
    manifest = check(path, data)
    before = None if resumed else keep_what_was(data, now_ms=now_ms, using=path.name)
    with tarfile.open(path, "r:gz") as tar, tempfile.TemporaryDirectory(dir=data.root) as work:
        for name in manifest["files"]:
            tar.extract(name, work, filter="data")
        names = list(manifest["files"])
        put_back(data, Path(work), names, passwords="secrets.json" in names, moving=moving)
    # (The backup turned back which recordings there are and which are deleted: their files follow.)
    try:
        from .recordings import follow_lists

        log.info("the recordings follow the restored backup: %s", follow_lists(data))
    except Exception:  # (the restore is done, whatever becomes of the files)
        log.exception("the recordings couldn't be put where the restored backup has them")
    return before


class _Swap:
    """Files and folders put in the station's place by renaming them, so that it can all be undone."""

    def __init__(self) -> None:
        self._stamp = round(time.time() * 1000)
        self._moved: list[tuple[Path, Path]] = []
        self._aside: list[Path] = []

    def _move(self, path: Path, to: Path) -> None:
        os.rename(path, to)
        self._moved.append((path, to))

    def away(self, at: Path) -> None:
        """What is at ``at`` is put aside, until ``done``."""
        if os.path.lexists(at):
            aside = at.with_name(f"{at.name}.removing-{self._stamp}")
            self._move(at, aside)
            self._aside.append(aside)

    def put(self, new: Path, at: Path) -> None:
        self.away(at)
        self._move(new, at)

    def over(self, new: Path, at: Path) -> None:
        """``new`` takes the place of the file at ``at`` in one step: there is no moment without one."""
        aside = at.with_name(f"{at.name}.removing-{self._stamp}")
        shutil.copy2(at, aside)
        self._aside.append(aside)
        self._moved.append((at, aside))
        os.replace(new, at)

    def undo(self) -> None:
        for path, to in reversed(self._moved):
            os.replace(to, path)

    def done(self, data: DataDir) -> None:
        """Nothing is to be undone any more: remove what was put aside, now or by one cut short."""
        for old in {*self._aside, *(p for p in data.root.glob("*.removing-*"))}:
            if old.is_dir() and not old.is_symlink():
                shutil.rmtree(old, ignore_errors=True)
                continue
            try:
                old.unlink(missing_ok=True)
            except OSError as exc:  # (the restore is done: something left over doesn't undo that)
                log.warning("%s couldn't be removed: %s", old, exc)


def put_back(
    data: DataDir,
    work: Path,
    names: list[str],
    *,
    passwords: bool,
    folders: tuple[str, ...] = (),
    moving: Callable[[], None] = lambda: None,
) -> None:
    """Put a backup's database, settings, secrets and folders (those of ``names`` and ``folders``
    that are in ``work``) in the station's place: all of them, or none. Whatever goes wrong, what
    was moved is moved back and the station is as it was. ``passwords``: whether the backup has its
    own. Without them, the station keeps the ones it has that still fit. Whoever was removed since
    the backup was made stays removed (``auth.access``)."""
    from .auth.access import keep_taken_away

    fits = None if passwords else _passwords_to_keep(data, work)
    ready = None
    if "wrennie.json" in names and (work / "wrennie.json").exists():
        restored = json.loads((work / "wrennie.json").read_text(encoding="utf-8"))
        ready = work / "wrennie.json.ready"  # (written before anything moves: a full disk shows here)
        if data.settings_path.exists():  # so an open Settings page sees the change, not a stale save
            current = _held(data.settings_path) or {}  # (damaged ones say nothing)
            restored["revision"] = max(_revision(current), _revision(restored)) + 1
        ready.write_text(json.dumps(restored, indent=2) + "\n", encoding="utf-8")
        if data.settings_path.exists():
            shutil.copymode(data.settings_path, ready)
    keep_taken_away(data.db_path, work / "wrennie.db")
    moving()
    swap = _Swap()
    try:
        if fits is not None:
            # First of all: which of them fit is found from the station's own database, so one that is
            # cut short by a power cut has either done this already, or can still tell.
            swap.over(fits, data.root / "secrets.json")
        for folder in folders:
            if (work / folder).exists():
                swap.put(work / folder, data.root / folder)
        if (work / "wrennie.db").exists():
            for suffix in ("-wal", "-shm"):
                swap.away(data.db_path.with_name(data.db_path.name + suffix))
            swap.put(work / "wrennie.db", data.db_path)
        if ready is not None:
            swap.put(ready, data.settings_path)
        if "secrets.json" in names and (work / "secrets.json").exists():
            swap.put(work / "secrets.json", data.root / "secrets.json")
    except BaseException:
        swap.undo()
        raise
    swap.done(data)


def _revision(settings: dict) -> int:
    """How often these settings were saved (0 when what they say can't be right)."""
    said = settings.get("revision")
    return said if isinstance(said, int) and said > 0 else 0


def _passwords_to_keep(data: DataDir, work: Path) -> Path | None:
    """A new ``secrets.json``, ready in ``work``, without the passwords that don't belong to anything
    in the backup there. None when there is nothing to leave out, or it is done already."""
    from .config import SecretStore
    from .passwords import fitting

    if not (work / "wrennie.db").exists():
        return None  # (a restore that a power cut stopped, past that point)
    have, keep = fitting(data, work / "wrennie.db", work / "wrennie.json")
    if keep == have:
        return None
    ready = SecretStore(work / "passwords")
    ready.save(keep)
    log.info("the backup has no passwords: the station keeps only those of its own that still fit")
    return ready.path


def adopt(data: DataDir, uploaded: Path, *, now_ms: int | None = None) -> tuple[str, dict]:
    """Take a backup file that was sent to the station: check it, and keep it beside the station's
    own backups. Returns (its name there, its manifest). The file is removed if it doesn't check out."""
    try:
        manifest = check(uploaded, data)
    except BackupError:
        uploaded.unlink(missing_ok=True)
        raise
    target, partial, _ = _reserve(data, "upload", now_ms or time.time() * 1000)
    os.replace(uploaded, target)
    partial.unlink(missing_ok=True)
    name = target.name
    prune(data)
    return name, manifest


def room_to_restore(data: DataDir, incoming: int = 0) -> None:
    """Raise BackupError unless there is room for a restore: the copy of the station as it is, made
    first (``make``), and ``incoming`` bytes of what is still to be unpacked beside it."""
    size = data.db_path.stat().st_size if data.db_path.exists() else 0
    # (The copy needs the database's size again while it is made, and about a third of it after.)
    need = max(int(size * 1.3), int(size * 0.35) + incoming) + SPARE
    free = shutil.disk_usage(data.root).free
    if free < need:
        raise BackupError(
            "Not enough space to restore that backup. A copy of your current data is saved first, which "
            f"needs about {need / 1e6:,.0f} MB, and {free / 1e6:,.0f} MB is free."
        )


def _not_updating(data: DataDir) -> None:
    """Raise BackupError while Wrennie is being updated: the update restarts it, and an update that
    doesn't work goes back to the database it began with. A restore done in between would be half
    undone."""
    from .releases import underway

    if underway(data):
        raise BackupError(
            "Wrennie is being updated, so nothing was changed. You can restore this backup when the update "
            "is finished, in a few minutes."
        )


def stage(data: DataDir, name: str) -> dict:
    """From the app: check a backup and mark it to be restored when Wrennie next starts."""
    if not NAME.match(name):
        raise BackupError("That isn't one of the station's backups.")
    _not_updating(data)
    from . import fullbackup

    manifest = check(data.backups / name, data)
    room_to_restore(data, int(manifest["files"]["wrennie.db"].get("bytes") or 0))
    mark(data, name)
    fullbackup.discard(data)  # (one that was sent gives way to this one: it is large)
    return manifest


def offer(data: DataDir, held: dict) -> dict:
    """A backup that was sent has checked out: what it holds (``held``, with its ``name``) waits for
    someone to decide. Whatever was to be restored before it gives way. Returns it with its
    ``offer_id``: a decision is about the very backup the person saw, not one sent since."""
    held = {**held, "offer_id": tokens.token_hex(8)}
    with DECIDING:
        for marker in (PENDING, PROBLEM):
            (data.root / marker).unlink(missing_ok=True)
        temp = data.root / (OFFERED + ".new")
        temp.write_text(json.dumps(held), encoding="utf-8")
        os.replace(temp, data.root / OFFERED)
    return held


def offered(data: DataDir) -> dict | None:
    """What the backup that was sent holds, while nobody has said whether to restore it."""
    from . import fullbackup

    try:
        held = json.loads((data.root / OFFERED).read_text(encoding="utf-8"))
        name = held["name"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    there = fullbackup.staged(data) if name == FULL else NAME.match(name) and (data.backups / name).is_file()
    return held if there else None


def accept(data: DataDir, offer_id: str | None) -> str:
    """Restore the backup that was sent, the one known by ``offer_id``, when Wrennie next starts.
    Returns its name."""
    with DECIDING:
        held = offered(data)
        if held is None and pending(data):
            raise OtherBackup(
                "Another restore has been chosen since you opened this page. Check the details above."
            )
        if held is None:
            raise BackupError("The backup you uploaded is no longer on the station. Upload it again.")
        _still(held, offer_id)
        if held["name"] == FULL:
            _not_updating(data)
            room_to_restore(data)  # (what it holds is on the disk already)
            mark(data, FULL)
        else:
            stage(data, held["name"])
    return held["name"]


def decline(data: DataDir, offer_id: str | None) -> None:
    """Don't restore after all: the backup that was sent, known by ``offer_id``, or (with none) whatever
    was to be restored."""
    with DECIDING:
        held = offered(data)
        if held is not None and offer_id is not None:
            _still(held, offer_id)
        elif offer_id is not None and (pending(data) or problem(data)):
            raise OtherBackup(
                "Another restore has been chosen since you opened this page. It hasn’t been canceled. "
                "Check the details above."
            )
        cancel(data)


def _still(held: dict, offer_id: str | None) -> None:
    """Raise OtherBackup unless ``held`` is the backup the person was looking at."""
    if held.get("offer_id") != offer_id:
        raise OtherBackup(
            "A different backup has been uploaded since you opened this page, so nothing was changed. "
            "Check the details below, then choose again."
        )


def mark(data: DataDir, name: str, *, underway: bool = False) -> None:
    """Have ``name`` (a backup's, or ``FULL``) restored when Wrennie next starts; ``underway`` once
    that has begun to move the station's own files."""
    temp = data.root / (PENDING + ".new")
    temp.write_text(name + (f"\n{UNDERWAY}" if underway else ""), encoding="utf-8")
    os.replace(temp, data.root / PENDING)
    for marker in (PROBLEM, OFFERED):
        (data.root / marker).unlink(missing_ok=True)


def again(data: DataDir) -> str:
    """Have the restore that couldn't be done tried once more at the next start. Returns its name."""
    from . import fullbackup

    with DECIDING:
        held = problem(data)
        if held is None:
            raise BackupError("No restore is waiting to be tried again.")
        if held["name"] == FULL:
            if fullbackup.staged(data) is None:
                raise BackupError("The backup you uploaded is no longer on the station. Upload it again.")
            _not_updating(data)
            room_to_restore(data)  # (what it holds is on the disk already)
            mark(data, FULL)
        else:
            stage(data, held["name"])
    return held["name"]


def problem(data: DataDir) -> dict | None:
    """The restore that couldn't be done when Wrennie last started: its ``name``, why
    (``message``) and when (``at_utc_ms``). None when there is none."""
    try:
        text = (data.root / PROBLEM).read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        held = json.loads(text)
        return {k: held.get(k) for k in ("name", "message", "at_utc_ms")}
    except (ValueError, AttributeError):  # (there was no room even to write down why)
        name = (text.splitlines() or [""])[0].strip()
        return {"name": name, "message": None, "at_utc_ms": None} if name else None


def pending(data: DataDir) -> str | None:
    """What is to be restored when Wrennie next starts: a backup's name, ``FULL``, or nothing."""
    return (_marked(data) or [None])[0]


def _marked(data: DataDir) -> list[str]:
    try:
        return (data.root / PENDING).read_text(encoding="utf-8").split()
    except OSError:
        return []


def cancel(data: DataDir) -> None:
    """Don't restore after all (a staged full backup is removed: it is large)."""
    from . import fullbackup

    for marker in (PENDING, PROBLEM, OFFERED):
        (data.root / marker).unlink(missing_ok=True)
    fullbackup.discard(data)


def apply_staged(data: DataDir) -> str | None:
    """At start, before the database is opened: do a restore the app asked for."""
    from . import fullbackup

    fullbackup.sweep(data)  # what an upload that was cut short left behind
    name = pending(data)
    if name is None:
        if FULL not in [(held or {}).get("name") for held in (problem(data), offered(data))]:
            fullbackup.discard(data)
        return None
    resumed = UNDERWAY in _marked(data)[1:]

    def moving() -> None:
        mark(data, name, underway=True)

    try:
        if name == FULL:
            fullbackup.apply(data, resumed=resumed, moving=moving)
        elif NAME.match(name):
            restore(data, data.backups / name, resumed=resumed, moving=moving)
        else:
            (data.root / PENDING).unlink()
            return None
    except Exception as exc:  # whatever it is, a station that listens is worth more than a restore
        log.exception("the restore of %s couldn't be done", name)
        _hold(data, name, exc, resumed)
        return None
    (data.root / PENDING).unlink(missing_ok=True)
    return "the full backup" if name == FULL else name


def _hold(data: DataDir, name: str, exc: Exception, resumed: bool) -> None:
    """Keep why a restore couldn't be done, for the Backups page. (One that a power cut had left
    part of the way through stays marked: finishing it is the only way to a whole station.)"""
    if isinstance(exc, BackupError):
        why = str(exc)
    elif isinstance(exc, OSError):
        why = f"The backup couldn’t be put in the station’s place ({exc.strerror or exc})."
    else:
        why = f"Something went wrong that wasn’t expected ({type(exc).__name__}: {exc})."
    marker, held = data.root / PENDING, data.root / PROBLEM
    try:
        if not resumed:
            os.replace(marker, held)  # (a rename needs no room: with none left, the name at least is kept)
        temp = data.root / (PROBLEM + ".new")
        temp.write_text(
            json.dumps({"name": name, "message": why[:500], "at_utc_ms": round(time.time() * 1000)}),
            encoding="utf-8",
        )
        os.replace(temp, held)
    except OSError as again_exc:
        log.warning("why the restore couldn't be done wasn't written down: %s", again_exc)
