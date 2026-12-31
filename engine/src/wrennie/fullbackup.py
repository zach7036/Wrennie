"""A full backup: everything the station has heard, its recordings included, as one .tar.

It is written straight to whoever is downloading it, piece by piece: nothing as large as a station's
recordings is ever kept a second time on the station's own disk (only the database is copied first,
so that what is sent is one consistent moment). It is read back the same way when it is uploaded to
be restored: each file goes to a folder of its own as it arrives, and is checked there. Only when
all of it is good does it take the staging folder (one that was waiting there stays until then), and
it takes the station's place when someone has said so and Wrennie next starts.

In the file, in this order: ``manifest.json`` (what this is, and the size and SHA-256 of the
database and settings), ``wrennie.db``, ``wrennie.json``, ``secrets.json`` when the station's backups
include them, every file under ``clips/``, ``trash/`` and ``media/``, and last ``recordings.json``:
the size and SHA-256 of each of those files, worked out as they went past, and the names of the
recordings that couldn't be put in whole.

A recording that is missing never stops a restore: one bad file mustn't make a whole backup
useless. But it is always said, before anything is replaced: when a backup is read back, what it
holds is compared with what its own database knows of, so it can't pass for complete. The same goes
for one that is empty, or shorter than the database says it was when it was saved.

Nothing in an uploaded file is trusted. Only plain files with the names above are taken, each is
written inside the staging folder and nowhere else, and every one must match its hash before the
backup is called good.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import itertools
import json
import logging
import os
import shutil
import sqlite3
import tarfile
import tempfile
import time
from collections.abc import Callable, Generator, Iterator
from pathlib import Path

from . import __version__
from .backup import SPARE, BackupError, _sha256, _stamp
from .settings import DataDir

FOLDERS = ("clips", "trash", "media")  # everything a recording, a deleted one or a picture lives in
TOP = ("manifest.json", "wrennie.db", "wrennie.json", "secrets.json", "recordings.json")
ARRIVING = "restore-arriving"  # one that is being uploaded
STAGING = "restore-staging"  # one that arrived whole
READY = "ready.json"
BLOCK = 512
CHUNK = 1 << 20
NAME_MAX = 100  # what a plain tar header holds: Wrennie's own paths are far shorter
SMALL = 4 << 20  # the most a manifest may weigh
# ...and the list of recordings, at about 130 bytes each: two million of them. (It was held to the
# manifest's size once, and a backup of more than 32,500 recordings could be made but not restored.)
LISTED = 256 << 20

log = logging.getLogger("wrennie.backup")


def carried(data: DataDir, database: Path | None = None) -> Iterator[tuple[str, Path]]:
    """Every file a full backup carries besides the database and settings: (its name in the
    backup, where it is), in a steady order.

    The recordings, of birds and of other sounds and in Recently deleted, are the ones the database
    knows (``database``: the copy being sent, so the two agree to the moment; the station's own
    otherwise), not whatever lies in the folders: a recording saved while the backup is on its way
    belongs to the next one, and one that was removed for good belongs to none. Recordings that were
    only ever linked from a BirdNET-Pi beside the station stay where they are. The pictures go as
    they are found.
    """
    source = database or data.db_path
    if source.exists():
        con = sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)
        try:
            paths = [
                (top, path)
                for top, asked in (
                    (
                        "clips",
                        "SELECT path FROM clips WHERE external = 0 "
                        "UNION SELECT clip_path FROM other_sounds WHERE clip_path IS NOT NULL ORDER BY 1",
                    ),
                    (
                        "trash",
                        "SELECT path FROM deleted_clips WHERE external = 0 "
                        "UNION SELECT path FROM deleted_recordings WHERE external = 0 ORDER BY 1",
                    ),
                )
                for (path,) in con.execute(asked)
            ]
        except sqlite3.DatabaseError as exc:
            # (Without the list it would hold no recordings at all, and pass for a small station's.)
            raise BackupError(
                f"The list of recordings couldn't be read, so there is no backup: {exc}."
            ) from exc
        finally:
            con.close()
        for top, path in paths:
            inside = f"{top}/{path}"
            if _wanted(inside):
                yield inside, data.root.joinpath(top, *path.split("/"))
    for here, folders, names in os.walk(data.root / "media"):
        folders.sort()
        for name in sorted(names):
            path = Path(here) / name
            inside = path.relative_to(data.root).as_posix()
            if path.is_symlink() or not path.is_file() or not _wanted(inside) or name.endswith(".part"):
                continue
            yield inside, path


def _hold_sounds(data: DataDir, database: Path, into: Path) -> dict[str, Path]:
    """Second names for the recordings of other sounds, for as long as a full backup takes: (its name in
    the backup, where it is held). Only the clearest few of an hour are kept, so one can give way to
    a clearer one while the backup is on its way. A second name takes no room. Where the disk has
    none, a recording is read where it lies."""
    with contextlib.closing(sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)) as con:
        paths = [r[0] for r in con.execute("SELECT clip_path FROM other_sounds WHERE clip_path IS NOT NULL")]
    held: dict[str, Path] = {}
    into.mkdir()
    for number, path in enumerate(paths):
        name = f"clips/{path}"
        if not _wanted(name):
            continue
        try:
            os.link(data.root.joinpath("clips", *path.split("/")), into / str(number))
        except FileNotFoundError:
            continue
        except OSError:  # (this disk can't do that)
            break
        held[name] = into / str(number)
    return held


def recordings(con: sqlite3.Connection) -> dict:
    """How many recordings a full backup made now would hold, of birds and of other sounds, and how
    large they are; and the same of those that are only linked from a BirdNET-Pi beside the station,
    which it wouldn't."""
    own, own_bytes, linked, linked_bytes = con.execute(
        "SELECT coalesce(sum(external = 0), 0), coalesce(sum(CASE WHEN external = 0 THEN bytes END), 0), "
        "coalesce(sum(external = 1), 0), coalesce(sum(CASE WHEN external = 1 THEN bytes END), 0) FROM clips"
    ).fetchone()
    sounds, sound_bytes = con.execute(
        "SELECT count(*), coalesce(sum(clip_bytes), 0) FROM other_sounds WHERE clip_path IS NOT NULL"
    ).fetchone()
    return {
        "recordings": own + sounds,
        "bytes": own_bytes + sound_bytes,
        "linked": linked,
        "linked_bytes": linked_bytes,
    }


def _header(name: str, size: int, mtime: int) -> bytes:
    info = tarfile.TarInfo(name)
    info.size = size
    info.mtime = mtime
    info.mode = 0o600
    return info.tobuf(format=tarfile.GNU_FORMAT)


def _member(name: str, body: bytes, mtime: int) -> bytes:
    return _header(name, len(body), mtime) + body + b"\0" * (-len(body) % BLOCK)


class Outgoing:
    """A full backup about to be sent: the database is copied when this is made (so there is an
    answer at once if there is no room for that), and ``pieces`` then gives the file itself."""

    def __init__(self, data: DataDir, *, secrets: bool = False, now_ms: int | None = None) -> None:
        from .backup import copied
        from .store import connect, schema_version

        self.data = data
        self.missing: list[str] = []  # recordings that couldn't be put in, or not whole
        self.stamp = _stamp(now_ms)
        self.name = f"wrennie-full-{self.stamp}.tar"
        self._mtime = int((now_ms / 1000) if now_ms else time.time())
        data.backups.mkdir(mode=0o700, parents=True, exist_ok=True)
        size = data.db_path.stat().st_size if data.db_path.exists() else 0
        free = shutil.disk_usage(data.backups).free
        need = int(size * 1.3) + SPARE
        if free < need:
            raise BackupError(
                "Not enough space to get the backup ready: the database is copied first, which needs "
                f"about {need / 1e6:,.0f} MB, and {free / 1e6:,.0f} MB is free."
            )
        self._work = tempfile.TemporaryDirectory(dir=data.backups, prefix=".full-")
        try:
            work = Path(self._work.name)
            copy = work / "wrennie.db"
            con = connect(data.db_path)
            try:
                con.execute("VACUUM INTO ?", (str(copy),))
                schema = schema_version(con)
            finally:
                con.close()
            # (The list of recordings is read here and now: one that can't be is said before the download.)
            self._files = carried(data, copy)
            self._begun = next(self._files, None)
            self._held = _hold_sounds(data, copy, work / "sounds")
            self._first = {"wrennie.db": copy}
            if data.settings_path.exists():
                self._first["wrennie.json"] = copied(data.settings_path, work)
            if secrets and (data.root / "secrets.json").exists():
                self._first["secrets.json"] = copied(data.root / "secrets.json", work)
            settings = (
                json.loads(self._first["wrennie.json"].read_text(encoding="utf-8"))
                if "wrennie.json" in self._first
                else {}
            )
            self.manifest = {
                "wrennie": __version__,
                "schema": schema,
                "kind": "full",
                "created": self.stamp,
                "station": settings.get("station_name"),
                "secrets": "secrets.json" in self._first,
                "files": {
                    name: {"sha256": _sha256(path), "bytes": path.stat().st_size}
                    for name, path in self._first.items()
                },
            }
        except BaseException:
            self._work.cleanup()
            raise

    def pieces(self) -> Generator[bytes]:
        """The .tar, piece by piece. The database's copy is removed when the last piece has gone
        (or when whoever was downloading gives up)."""
        try:
            yield _member("manifest.json", json.dumps(self.manifest, indent=2).encode(), self._mtime)
            for name, path in self._first.items():
                yield from self._file(name, path)
            listed: dict[str, dict] = {}
            for name, path in itertools.chain([self._begun] if self._begun else [], self._files):
                yield from self._file(name, self._held.get(name, path), listed)
            body = json.dumps({"count": len(listed), "files": listed, "missing": self.missing}).encode()
            if self.missing:
                log.warning("%d recordings couldn't be put in the full backup", len(self.missing))
            yield _member("recordings.json", body, self._mtime)
            yield b"\0" * (BLOCK * 2)
        finally:
            self._work.cleanup()

    def _file(self, name: str, path: Path, listed: dict[str, dict] | None = None) -> Iterator[bytes]:
        """One file as it goes into the .tar; its size and hash are noted in ``listed``. A recording
        that is gone, or can't be read to its end, is noted as ``missing``. (A picture, or something in
        Recently deleted, that went since it was found is simply not in the backup.)"""
        try:
            fh = open(path, "rb")  # noqa: SIM115 (closed below, after the last piece)
        except OSError:
            if listed is None:  # (the database or the settings: without them it is no backup)
                raise
            if name.startswith("clips/"):
                self.missing.append(name)
            return
        with fh:
            size = os.fstat(fh.fileno()).st_size
            digest = hashlib.sha256()
            yield _header(name, size, self._mtime)
            left, whole = size, True
            while left:
                try:
                    piece = fh.read(min(CHUNK, left)) if whole else b""
                except OSError:  # (a card with a bad spot in it)
                    piece = b""
                if not piece:
                    # Shorter than it said it was. Its size has gone out already, so the rest goes as
                    # zeros; and it is noted, so that it is never put back as if it were the recording.
                    if listed is None:
                        raise BackupError(f"{name} couldn't be read to its end, so there is no backup.")
                    whole = False
                    piece = b"\0" * min(CHUNK, left)
                left -= len(piece)
                digest.update(piece)
                yield piece
            if size % BLOCK:
                yield b"\0" * (-size % BLOCK)
            if listed is not None:
                listed[name] = {"sha256": digest.hexdigest(), "bytes": size}
                if not whole:
                    self.missing.append(name)

    def discard(self) -> None:
        self._work.cleanup()


# -- reading one back -------------------------------------------------------------------------------------


def _wanted(name: str) -> bool:
    """Whether ``name`` is one a full backup may hold: nothing that could land outside the staging
    folder, and nothing Wrennie doesn't write itself."""
    if name in TOP:
        return True
    parts = name.split("/")
    return (
        len(name) <= NAME_MAX
        and len(parts) >= 2
        and parts[0] in FOLDERS
        and all(part not in ("", ".", "..") for part in parts)
        and not any(c in name for c in "\\\0:")
    )


class Incoming:
    """A full backup as it is uploaded. Fed its bytes in whatever pieces they arrive in, it writes
    each file into the staging folder, checks every one, and says what the backup holds."""

    def __init__(self, data: DataDir, expected_bytes: int | None = None) -> None:
        self.data = data
        self.staging = data.root / ARRIVING
        sweep(data)
        free = shutil.disk_usage(data.root).free
        # (With the copy of the station as it is that is made before it is replaced: found out now,
        # not after hours of sending.)
        now = data.db_path.stat().st_size if data.db_path.exists() else 0
        need = (expected_bytes or 0) + int(now * 1.3) + SPARE
        if expected_bytes is not None and free < need:
            waiting = staged(data) is not None
            raise BackupError(
                f"Not enough space for that backup: it needs about {need / 1e6:,.0f} MB "
                f"and {free / 1e6:,.0f} MB is free."
                + (
                    " The backup you uploaded before takes up space too. “Don’t restore” removes it."
                    * waiting
                )
            )
        self.staging.mkdir(parents=True)
        self.received = 0
        self.manifest: dict | None = None
        self._buffer = bytearray()
        self._member: tuple[str, int] | None = None  # the file being read, and how much of it is to come
        self._padding = 0
        self._out = None
        self._digest = None
        self._small: bytearray | None = None  # a manifest or the list of recordings, kept in memory
        self._seen: dict[str, dict] = {}
        self._listed: dict | None = None
        self._ended = False

    def feed(self, piece: bytes) -> None:
        """The next bytes of the file. Raises BackupError as soon as something isn't right."""
        self.received += len(piece)
        if self._ended:
            return  # (some programs pad the end of a tar with more zeros)
        self._buffer += piece
        try:
            self._work()
        except BackupError:
            raise
        except OSError as exc:
            raise BackupError(
                f"The backup couldn’t be written to the station: {exc.strerror or exc}"
            ) from exc

    def _work(self) -> None:
        view = self._buffer
        at = 0
        while True:
            if self._member is not None:
                name, left = self._member
                take = min(left, len(view) - at)
                if take:
                    part = bytes(view[at : at + take])
                    self._digest.update(part)
                    if self._small is not None:
                        self._small += part
                    else:
                        self._out.write(part)
                    at += take
                    left -= take
                self._member = (name, left)
                if left:
                    break
                self._close(name)
            if self._padding:
                skip = min(self._padding, len(view) - at)
                at += skip
                self._padding -= skip
                if self._padding:
                    break
            if len(view) - at < BLOCK:
                break
            block = bytes(view[at : at + BLOCK])
            at += BLOCK
            if block == b"\0" * BLOCK:
                self._ended = True
                at = len(view)
                break
            self._open(block)
        del self._buffer[:at]

    def _open(self, block: bytes) -> None:
        try:
            info = tarfile.TarInfo.frombuf(block, "utf-8", "strict")
        except (tarfile.TarError, UnicodeError) as exc:
            raise BackupError("That file isn’t a full backup made by Wrennie.") from exc
        name = info.name
        # Plain files only: no folders, links or devices, and none of tar's other kinds of file (a
        # sparse one is laid out differently, and Wrennie never writes one).
        plain = info.type in (tarfile.REGTYPE, tarfile.AREGTYPE)
        if not plain or not _wanted(name) or name in self._seen:
            raise BackupError(
                "That file isn’t a full backup made by Wrennie (it holds something it shouldn’t)."
            )
        if self.manifest is None and name != "manifest.json":
            raise BackupError(
                "That file isn’t a full backup made by Wrennie (it doesn’t begin with its manifest)."
            )
        if self._listed is not None:
            raise BackupError("That file isn’t a full backup made by Wrennie (it goes on after its end).")
        small = name in ("manifest.json", "recordings.json")
        if small and info.size > (SMALL if name == "manifest.json" else LISTED):
            raise BackupError("That file isn’t a full backup made by Wrennie.")
        if shutil.disk_usage(self.data.root).free < info.size + SPARE:
            raise BackupError("The station ran out of space for the backup.")
        self._digest = hashlib.sha256()
        self._padding = -info.size % BLOCK
        if small:
            self._small = bytearray()
        else:
            target = self.staging.joinpath(*name.split("/"))
            if self.staging.resolve() not in target.resolve().parents:
                raise BackupError(
                    "That file isn’t a full backup made by Wrennie (it holds something it shouldn’t)."
                )
            target.parent.mkdir(parents=True, exist_ok=True)
            self._out = open(target, "wb")  # noqa: SIM115 (closed when the file has all arrived)
        self._member = (name, info.size)
        self._seen[name] = {"bytes": info.size}

    def _close(self, name: str) -> None:
        self._member = None
        self._seen[name]["sha256"] = self._digest.hexdigest()
        if self._out is not None:
            self._out.close()
            self._out = None
        if self._small is not None:
            body, self._small = bytes(self._small), None
            try:
                value = json.loads(body)
            except ValueError as exc:
                raise BackupError("That file isn’t a full backup made by Wrennie.") from exc
            if not isinstance(value, dict):
                raise BackupError("That file isn’t a full backup made by Wrennie.")
            if name == "manifest.json":
                if value.get("kind") != "full" or not isinstance(value.get("files"), dict):
                    raise BackupError("That file isn’t a full backup made by Wrennie.")
                self.manifest = value
            else:
                self._listed = value

    def finish(self) -> dict:
        """Everything has arrived: check it all, and mark the staging folder ready. Returns what
        the backup holds. Raises BackupError, leaving nothing behind, when it doesn't check out."""
        from .backup import DECIDING, cancel, without_passwords
        from .passwords import readable
        from .store.db import latest_schema

        try:
            if self._out is not None:
                self._out.close()
                self._out = None
            if self._member is not None or not self._ended or self.manifest is None or self._listed is None:
                raise BackupError("The upload stopped before the whole backup arrived.")
            for name, expected in self.manifest["files"].items():
                got = self._seen.get(name)
                if name not in TOP or got is None or got.get("sha256") != expected.get("sha256"):
                    raise BackupError(f"{name} in the backup is missing or damaged.")
            if "wrennie.db" not in self.manifest["files"]:
                raise BackupError("The backup doesn’t include a database.")
            said = set(self.manifest["files"]) | {"manifest.json", "recordings.json"}
            if any(name in TOP and name not in said for name in self._seen):
                raise BackupError(
                    "That file isn’t a full backup made by Wrennie (it holds something it shouldn’t)."
                )
            if "secrets.json" in said and not readable(self.staging / "secrets.json"):
                without_passwords(self.manifest)
                (self.staging / "secrets.json").unlink()
            listed = self._listed.get("files")
            broken = self._listed.get("missing") or []  # (backups made before 1.0.0 don't have it)
            if not isinstance(listed, dict) or not isinstance(broken, list):
                raise BackupError("The backup’s list of recordings can’t be read.")
            carried = {n: v for n, v in self._seen.items() if n not in TOP}
            if set(carried) != set(listed):
                raise BackupError("The backup’s recordings don’t match its own list of them.")
            for name, got in carried.items():
                if got.get("sha256") != listed[name].get("sha256") or got["bytes"] != listed[name].get(
                    "bytes"
                ):
                    raise BackupError(f"{name} in the backup is damaged (its checksum doesn’t match).")
            schema = self.manifest.get("schema")
            if not isinstance(schema, int) or schema > latest_schema():
                raise BackupError(
                    "That backup was made by a newer version of Wrennie than this station runs. "
                    "Update the station first, then restore it."
                )
            con = sqlite3.connect(self.staging / "wrennie.db")
            try:
                result = con.execute("PRAGMA integrity_check").fetchone()[0]
                own, linked = _known(con)
            except sqlite3.DatabaseError as exc:
                raise BackupError("The backup’s database is damaged.") from exc
            finally:
                con.close()
            if result != "ok":
                raise BackupError(f"The backup’s database is damaged ({result}).")
            for name in {n for n in broken if isinstance(n, str)} & set(carried):
                # (Only part of it could be read when the backup was made: the rest is zeros.)
                self.staging.joinpath(*name.split("/")).unlink(missing_ok=True)
                del carried[name]
            whole = {n for n in carried if n.startswith("clips/")}
            # Empty, or shorter than it was when it was saved. (Its hash is right: it was so on the station.)
            damaged = {
                n for n in whole & own.keys() if not carried[n]["bytes"] or carried[n]["bytes"] < own[n]
            }
            summary = {
                "kind": "full",
                "created": self.manifest.get("created"),
                "station": self.manifest.get("station"),
                "wrennie": self.manifest.get("wrennie"),
                "secrets": "secrets.json" in self.manifest["files"],
                "recordings": len(whole - damaged),
                "damaged": len(damaged),
                # Recordings its detections had that it can't bring back: ones it doesn't hold whole, and
                # ones that only played from a BirdNET-Pi's own folder, which isn't here.
                "missing": sum(1 for n in own if n not in carried),
                "linked": sum(1 for path in linked if not os.path.isfile(path)),
                "bytes": self.received,
            }
            (self.staging / READY).write_text(json.dumps(summary), encoding="utf-8")
            with DECIDING:
                cancel(self.data)  # what was waiting to be restored gives way, now that this one is good
                os.rename(self.staging, self.data.root / STAGING)
            return summary
        except BaseException:
            self.discard()
            raise

    def discard(self) -> None:
        if self._out is not None:
            self._out.close()
            self._out = None
        shutil.rmtree(self.staging, ignore_errors=True)


def _known(con: sqlite3.Connection) -> tuple[dict[str, int], list[str]]:
    """The recordings a database knows of: its own, by their names in a full backup, with the size each
    had when it was saved (0: not noted); and the paths of those that are only linked from a BirdNET-Pi."""
    own, linked = {}, []
    for path, size, external in con.execute("SELECT path, bytes, external FROM clips"):
        if external:
            linked.append(path)
        else:
            own[f"clips/{path}"] = size or 0
    try:
        sounds = con.execute(
            "SELECT clip_path, clip_bytes FROM other_sounds WHERE clip_path IS NOT NULL"
        ).fetchall()
    except sqlite3.OperationalError:  # (a database from before other sounds were noted)
        sounds = []
    return own | {f"clips/{path}": size or 0 for path, size in sounds}, linked


def shortfall(held: dict) -> list[str]:
    """What a backup that was read back can't bring, in words, for whoever is about to restore it."""
    out = []
    if missing := held.get("missing"):
        one = missing == 1
        out.append(
            f"{missing:,} recording{' is' if one else 's are'} missing from this backup. "
            f"{'Its detection is' if one else 'Their detections are'} in it."
        )
    if damaged := held.get("damaged"):
        out.append(
            f"{damaged:,} recording{' in this backup is damaged. It is' if damaged == 1 else 's in this backup are damaged. They are'} "
            "empty or cut short."
        )
    if linked := held.get("linked"):
        out.append(
            f"{linked:,} recording{' was' if linked == 1 else 's were'} kept in BirdNET-Pi's own folder, "
            "which isn't on this station."
        )
    if not held.get("secrets"):
        out.append(
            "It has no passwords in it. The station keeps its own for cameras and alerts that are the same "
            "in the backup. Any others have to be typed in again."
        )
    return out


def staged(data: DataDir) -> dict | None:
    """What the staged full backup holds, when there is one that checked out."""
    try:
        return json.loads((data.root / STAGING / READY).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def discard(data: DataDir) -> None:
    shutil.rmtree(data.root / STAGING, ignore_errors=True)


def sweep(data: DataDir) -> None:
    """Remove what an upload that didn't finish left."""
    shutil.rmtree(data.root / ARRIVING, ignore_errors=True)


def apply(
    data: DataDir,
    *,
    now_ms: int | None = None,
    resumed: bool = False,
    moving: Callable[[], None] = lambda: None,
) -> Path | None:
    """Put the staged full backup in the station's place. Only while Wrennie is stopped. Returns
    the backup made of the database and settings it replaced (their recordings are not kept: a
    disk rarely has room for both). When it can't be done the station is as it was, and what was
    staged stays. ``moving`` and ``resumed`` are as in ``backup.restore``: of one that was cut short,
    what is still in the staging folder is what is still to be moved."""
    from .backup import keep_what_was, put_back

    staging = data.root / STAGING
    held = staged(data)
    if held is None:
        discard(data)
        return None
    before = None
    if not resumed:
        before = keep_what_was(data, now_ms=now_ms)
        for folder in FOLDERS:  # (one the backup has nothing in is empty on the station after it)
            (staging / folder).mkdir(exist_ok=True)
    names = [n for n in ("wrennie.db", "wrennie.json", "secrets.json") if (staging / n).exists()]
    # (Whether it has passwords is what it said when it was read: of one cut short, they may be in
    # their place already.)
    put_back(data, staging, names, passwords=bool(held.get("secrets")), folders=FOLDERS, moving=moving)
    # Copies made for playing: of recordings that are no longer the station's.
    shutil.rmtree(data.cache, ignore_errors=True)
    discard(data)
    return before


def read_all(data: DataDir, source: io.BufferedIOBase) -> dict:
    """Read a whole full backup from ``source`` (the command line's way in)."""
    incoming = Incoming(data)
    try:
        while piece := source.read(CHUNK):
            incoming.feed(piece)
    except BaseException:
        incoming.discard()
        raise
    return incoming.finish()
