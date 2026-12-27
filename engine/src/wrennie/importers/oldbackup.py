"""A BirdNET-Pi backup, sent to the station whole: the .tar its "Backup data" tool makes.

One file holds everything a station needs to come over: ``birds.db`` (what it heard),
``birdnet.conf`` and its lists (how it was set up) and ``By_Date/`` (its recordings). It is read
as it arrives, so even a backup of many gigabytes is never held in memory or kept as a second
copy: the database goes where the history import reads it, the settings files are handed back to
whoever sent them (to look through before anything is taken), and the recordings, if wanted, go
to a folder of their own from which the import moves each one it has a detection for.

Nothing in the file is trusted or run. It is read as the plain .tar BirdNET-Pi makes (nothing
is ever decompressed, so a small upload can't unfold into a huge one). Only plain files are read,
each by a name BirdNET-Pi gives one; a recording's path is a day's folder and plain names below it
(three deep, or a few more where a bird's name had a "/" in it), in a form the app can play;
charts, spectrogram pictures and BirdNET-Pi's text log are passed over.
"""

from __future__ import annotations

import queue
import re
import shutil
import tarfile
import threading
from dataclasses import dataclass, field
from pathlib import Path

from ..settings import DataDir
from .birdnetpi import PLAYABLE, held
from .settings import FILES, largest

AUDIO = tuple(PLAYABLE)
DEEPEST = 7  # By_Date, the day, the bird's folder (nested by a "/" in its name) and the recording
MAX_DATABASE = 4 * 1024**3  # far larger than any BirdNET-Pi database seen
SPARE = 512 * 1024**2  # left free on the disk whatever arrives
CHUNK = 1 << 20
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_PART = re.compile(r"[^/\\\x00-\x1f]{1,200}")


class NotABackup(ValueError):
    """Why the file can't be brought in, in words for whoever chose it."""


@dataclass
class Brought:
    """What a BirdNET-Pi backup held."""

    files: dict[str, str] = field(default_factory=dict)  # its settings files, as text
    database: Path | None = None  # its birds.db, where the history import will read it
    recordings: int = 0  # recordings kept for the import to move in
    recordings_bytes: int = 0
    no_room: int = 0  # recordings there wasn't room for
    left_out: int = 0  # recordings in a form the app can't play
    folder: Path | None = None  # where the kept recordings are (holding By_Date/)


class _Pipe:
    """Bytes handed over by the upload and read by tarfile, a megabyte or so at a time: when the
    reader falls behind, the upload waits for it."""

    def __init__(self) -> None:
        self._pieces: queue.Queue[bytes | None] = queue.Queue(maxsize=16)
        self._held = bytearray()
        self._ended = False
        self.stopped = threading.Event()  # the reader has given up: stop waiting on it

    def give(self, piece: bytes | None) -> None:
        while not self.stopped.is_set():
            try:
                self._pieces.put(piece, timeout=0.5)
                return
            except queue.Full:
                continue

    def read(self, size: int = -1) -> bytes:
        while not self._ended and (size < 0 or len(self._held) < size):
            try:
                piece = self._pieces.get(timeout=0.5)
            except queue.Empty:
                if self.stopped.is_set():  # the upload was cut off: there is no more to wait for
                    self._ended = True
                continue
            if piece is None:
                self._ended = True
            else:
                self._held += piece
        if size < 0:
            size = len(self._held)
        out = bytes(self._held[:size])
        del self._held[:size]
        return out


class Incoming:
    """A BirdNET-Pi backup as it is uploaded: ``feed`` it the bytes, then ``finish``."""

    def __init__(self, data: DataDir, *, recordings: bool, now_ms: int) -> None:
        self.data = data
        self.want_recordings = recordings
        folder = data.root / "imports"
        folder.mkdir(parents=True, exist_ok=True)
        self._database = folder / f"birdnetpi-{now_ms}.db"
        self._folder = folder / f"recordings-{now_ms}"
        self.brought = Brought()
        self.error: Exception | None = None
        self._pipe = _Pipe()
        self._reader = threading.Thread(target=self._read, name="birdnet-pi-backup", daemon=True)
        self._reader.start()

    def feed(self, piece: bytes) -> None:
        """The next bytes of the file. Raises NotABackup as soon as it is plain it isn't one."""
        if self.error is not None:
            raise self._said()
        self._pipe.give(piece)

    def finish(self) -> Brought:
        """The whole file has arrived: what it held. Raises NotABackup (leaving nothing behind)
        when it wasn't a BirdNET-Pi backup, or held nothing Wrennie can use."""
        self._pipe.give(None)
        self._reader.join()
        if self.error is not None:
            self.discard()
            raise self._said()
        b = self.brought
        if b.database is None and not b.files and not b.recordings:
            self.discard()
            raise NotABackup(
                "That file doesn’t have anything from a BirdNET-Pi backup in it (birds.db, birdnet.conf, "
                "By_Date). Choose the file you made in BirdNET-Pi with System Controls → Backup data."
            )
        return b

    def discard(self) -> None:
        """Remove whatever was written (the upload was cut off, or the file wasn't a backup)."""
        self._pipe.stopped.set()
        self._reader.join(timeout=5)
        self._database.unlink(missing_ok=True)
        self._database.with_suffix(".db.part").unlink(missing_ok=True)
        shutil.rmtree(self._folder, ignore_errors=True)

    def _said(self) -> NotABackup:
        if isinstance(self.error, NotABackup):
            return self.error
        if isinstance(self.error, tarfile.TarError):
            return NotABackup(
                "That file isn’t a BirdNET-Pi backup. To make one, go to Tools → System Controls → "
                "Backup data in BirdNET-Pi. The file’s name will look like backup-20260927T101500.tar."
            )
        return NotABackup(f"The backup couldn’t be written to the station: {self.error}")

    def _read(self) -> None:
        try:
            with tarfile.open(fileobj=self._pipe, mode="r|") as tar:
                for member in tar:
                    if self._pipe.stopped.is_set():
                        return
                    if member.isfile():
                        self._take(tar, member)
        except Exception as exc:  # whatever went wrong, the upload is told (feed and finish raise)
            self.error = exc
            self._pipe.stopped.set()

    def _take(self, tar: tarfile.TarFile, member: tarfile.TarInfo) -> None:
        name = member.name.replace("\\", "/")
        parts = [p for p in name.split("/") if p not in ("", ".")]
        if not parts or ".." in parts or not all(_PART.fullmatch(p) for p in parts):
            return
        b = self.brought
        if len(parts) == 1 and parts[0] in FILES:
            if member.size <= largest(parts[0]):
                b.files[parts[0]] = tar.extractfile(member).read().decode("utf-8-sig", "replace")
        elif parts == ["birds.db"]:
            if member.size > MAX_DATABASE:
                raise NotABackup("Its birds.db file is too large to be a BirdNET-Pi database.")
            if shutil.disk_usage(self.data.root).free < 2 * member.size + SPARE:
                raise NotABackup("There isn’t enough space on the station for BirdNET-Pi’s history.")
            part = self._database.with_suffix(".db.part")
            self._copy(tar, member, part)
            part.replace(self._database)
            b.database = self._database
        elif (
            self.want_recordings
            and 4 <= len(parts) <= DEEPEST
            and parts[0] == "By_Date"
            and _DATE.fullmatch(parts[1])
            and not parts[-1].lower().endswith(".png")
        ):
            if not parts[-1].lower().endswith(AUDIO):
                b.left_out += 1
                return
            if shutil.disk_usage(self.data.root).free < member.size + SPARE:
                b.no_room += 1
                return
            target = self._folder.joinpath(*parts[:2], *(held(p) for p in parts[2:]))
            if self._folder.resolve() not in target.resolve().parents:
                return
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                self._copy(tar, member, target)
            except OSError:
                return  # a name this computer can't hold: that recording stays behind
            b.recordings += 1
            b.recordings_bytes += member.size
            b.folder = self._folder

    @staticmethod
    def _copy(tar: tarfile.TarFile, member: tarfile.TarInfo, target: Path) -> None:
        source = tar.extractfile(member)
        with open(target, "wb") as out:
            while piece := source.read(CHUNK):
                out.write(piece)
