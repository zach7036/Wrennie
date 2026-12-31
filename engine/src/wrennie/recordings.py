"""What people can do with recordings and the detections they belong to.

Deleting moves a detection to Recently deleted, where it waits thirty days: its rows leave the
tables everything counts from (``Repository.move_to_deleted``), and the recordings Wrennie made move
to ``<data>/trash/``. A recording that belongs to a BirdNET-Pi is only unlinked; its file is never
touched. Restoring puts everything back; after thirty days the trash job removes what's left.

A recording can be deleted on its own, too (one, several, or all of a bird's): the detection stays
and still counts, and the recording waits in the same place for the same thirty days.

Restoring a backup that has no recordings turns the lists back, not the files. So the files are then
moved to where the restored lists have them (``follow_lists``). One that no list has any more (it was
made and deleted after the backup) is in no full backup and goes with the rest of the trash; until
then, undoing the restore finds it.

Recordings can also be handed out in another form: as MP3 or WAV for other programs, lowered in
pitch for ears that have lost the high notes, or several at once in a ZIP. Converted copies are
kept for a while in ``<data>/cache/clips/`` so a second play is instant, and go when the recording does.
"""

from __future__ import annotations

import contextlib
import csv
import hashlib
import io
import logging
import os
import shutil
import sqlite3
import threading
import time
import unicodedata
import zipfile
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

import numpy as np
import soundfile as sf

from .audio.files import CODEC_MEDIA_TYPE, CODEC_SUFFIX, SUFFIX_MEDIA_TYPE, media_type, opus_supported
from .audio.pitch import LOWEST, lower_pitch
from .clips import ClipStore
from .settings import DataDir
from .store import Repository, connect
from .timeutil import from_utc_ms

TRASH_DAYS = 30
TRASH_MS = TRASH_DAYS * 86_400_000
OTHER_SOUNDS_DAYS = 400  # how long the log of sounds that aren't birds goes back
SOUND_RECORDINGS_DAYS = 30  # how long the recordings of those sounds are kept (their notes stay)
CACHE_DAYS = 14
CACHE_MAX_BYTES = 300 * 1024 * 1024
IDENTITY_CHARS = 16  # how long ``identity`` is: a converted copy has it in its name
ZIP_MAX = 500  # recordings in one download

COMING_BACK = threading.Lock()  # held while files leave the trash, so that none is taken for a leftover

FORMATS = ("original", "wav", "mp3")

log = logging.getLogger("wrennie.recordings")


class Unavailable(Exception):
    """This form of the recording can't be made here (say why, in plain words)."""


# -- deleting and putting back -----------------------------------------------------------------------


def _trash_path(data: DataDir, path: str) -> Path:
    return data.trash / path


def delete(
    data: DataDir,
    con: sqlite3.Connection,
    event_ids: list[int],
    *,
    user_id: int | None,
    now_ms: int,
    **evidence: float,
) -> dict:
    """Move these detections to Recently deleted. Returns how many went and when (the time they
    share, which ``restore`` takes to put them all back). ``evidence`` is what a detection needs
    to count (``settings.detection.evidence``), for settling the birds afresh."""
    repo = Repository(con)
    deleted, species = 0, set()
    for some in repo.in_steps(event_ids):  # (all a common bird was ever heard is a great many)
        moved = repo.move_to_deleted(some, user_id=user_id, now_ms=now_ms)
        _to_trash(data, moved["clips"])
        deleted += moved["events"]
        species |= moved["species"]
    for species_id in species:
        repo.resettle(species_id, **evidence)
    return {"deleted": deleted, "deleted_utc_ms": now_ms}


def _to_trash(data: DataDir, clips: list[tuple[str, bool]]) -> None:
    """Move these recordings' files to the trash folder."""
    store = ClipStore(data.clips)
    for path, external in clips:
        if external:
            continue  # a BirdNET-Pi's own file: unlinked, never moved
        try:
            source = store.resolve(path, False)
            if source.exists():
                target = _trash_path(data, path)
                target.parent.mkdir(parents=True, exist_ok=True)
                source.replace(target)
        except (OSError, ValueError):
            pass  # it is deleted either way; a stray file is cleared with the trash


def delete_bird(
    data: DataDir,
    con: sqlite3.Connection,
    species_id: int,
    *,
    user_id: int | None,
    now_ms: int,
    **evidence: float,
) -> dict:
    """Move every detection of one bird (counted or not, with its recordings) to Recently deleted."""
    ids = [r[0] for r in con.execute("SELECT id FROM events WHERE species_id = ?", (species_id,))]
    return delete(data, con, ids, user_id=user_id, now_ms=now_ms, **evidence)


def delete_recordings(
    data: DataDir,
    con: sqlite3.Connection,
    event_ids: list[int] | None = None,
    *,
    species_id: int | None = None,
    keep_pinned: bool = False,
    user_id: int | None,
    now_ms: int,
) -> dict:
    """Delete recordings on their own: those of these detections, or all of one bird's (its pinned
    ones stay with ``keep_pinned``). The detections stay and still count; the recordings wait in
    Recently deleted. Returns how many went, the room they took and when (``restore_recordings``
    takes that time to put them all back)."""
    moved = Repository(con).move_recordings_to_deleted(
        event_ids, species_id=species_id, keep_pinned=keep_pinned, user_id=user_id, now_ms=now_ms
    )
    _to_trash(data, moved["clips"])
    return {"deleted": moved["recordings"], "bytes": moved["bytes"], "deleted_utc_ms": now_ms}


def restore_recordings(
    data: DataDir,
    con: sqlite3.Connection,
    *,
    deleted_utc_ms: int | None = None,
    species_id: int | None = None,
) -> dict:
    """Put back recordings that were deleted on their own."""
    store = ClipStore(data.clips)
    with COMING_BACK:
        back = Repository(con).restore_recordings(deleted_utc_ms=deleted_utc_ms, species_id=species_id)
        for path, external, fate in back["clips"]:
            if external or fate not in ("back", "gone"):
                continue  # never moved; or its detection is in Recently deleted, and it waits there with it
            try:
                source = _trash_path(data, path)
                if not source.exists():
                    continue
                if fate == "gone":  # its detection was removed for good: so is this
                    source.unlink()
                else:
                    target = store.resolve(path, False)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    source.replace(target)
            except (OSError, ValueError):
                pass
    return {"restored": back["recordings"]}


def purge_recordings(
    data: DataDir,
    con: sqlite3.Connection,
    *,
    before_ms: int | None = None,
    deleted_utc_ms: int | None = None,
    species_id: int | None = None,
) -> dict:
    """Remove recordings deleted on their own for good: those deleted before ``before_ms``, or at
    ``deleted_utc_ms`` (of one bird, with ``species_id``)."""
    gone = Repository(con).purge_recordings(
        before_ms=before_ms, deleted_utc_ms=deleted_utc_ms, species_id=species_id
    )
    return {"removed": gone["recordings"], **_remove_files(data, con, gone["clips"])}


def _remove_files(data: DataDir, con: sqlite3.Connection, clips: list[tuple[str, bool]]) -> dict[str, int]:
    """Remove these recordings' files from the trash for good. Returns the room that freed, and how
    many files are ``stuck``: the disk wouldn't let go of them. (They are in no list any more, and the
    nightly job tries them again: ``purge_leftovers``.)"""
    store = ClipStore(data.clips)
    freed = stuck = 0
    for path, external in clips:
        if external:
            continue
        files = [_trash_path(data, path)]
        if _orphan(con, path):  # a delete cut short left the file where it was
            files.append(store.root / path)
        for file in files:
            try:
                if file.is_file():
                    size = file.stat().st_size
                    file.unlink()
                    freed += size
            except OSError as exc:
                log.warning("a recording couldn't be removed: %s", exc)
                stuck += 1
    forget_copies(data, con)
    return {"freed_bytes": freed, "stuck": stuck}


def restore(data: DataDir, con: sqlite3.Connection, event_ids: list[int], **evidence: float) -> dict:
    """Put deleted detections back, with their recordings, answers and notes."""
    repo = Repository(con)
    store = ClipStore(data.clips)
    restored, species, ids = 0, set(), {}
    for some in repo.in_steps(event_ids):
        with COMING_BACK:
            back = repo.restore_deleted(some)
            for path, moved, external in back["clips"]:
                if external:
                    continue
                try:
                    source = _trash_path(data, path)
                    if source.exists():
                        target = store.resolve(moved or path, False)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        source.replace(target)
                except (OSError, ValueError):
                    pass
        restored += back["events"]
        species |= back["species"]
        ids |= back["ids"]
    for species_id in species:
        repo.resettle(species_id, **evidence)
    return {"restored": restored, "ids": ids}


def purge(
    data: DataDir,
    con: sqlite3.Connection,
    *,
    before_ms: int | None = None,
    event_ids: list[int] | None = None,
) -> dict:
    """Remove deleted detections for good (their recordings too): everything deleted before
    ``before_ms``, or just these."""
    gone = Repository(con).purge_deleted(before_ms=before_ms, event_ids=event_ids)
    return {"removed": gone["events"], **_remove_files(data, con, gone["clips"])}


def _orphan(con: sqlite3.Connection, path: str) -> bool:
    """Whether no recording still uses this file (a delete that was cut short can leave one behind)."""
    return (
        con.execute(
            "SELECT 1 FROM clips WHERE path = ?1 UNION ALL SELECT 1 FROM deleted_clips WHERE path = ?1 "
            "UNION ALL SELECT 1 FROM deleted_recordings WHERE path = ?1",
            (path,),
        ).fetchone()
        is None
    )


def follow_lists(data: DataDir) -> dict:
    """After a backup without recordings was restored: put each recording where the restored lists
    have it. One that was deleted since the backup plays again, and one that is in Recently deleted
    again waits there. What is in the trash and in no list waits thirty days from now. Only while
    Wrennie is stopped."""
    from .store import connect

    trashed = _in_trash(data)
    con = connect(data.db_path)
    try:
        deleted = set(_listed(con, "deleted_clips", "deleted_recordings"))
        live = {path for path in _listed(con, "clips") if path in trashed or path in deleted}
    finally:
        con.close()
    back = away = left = 0
    for path, file in trashed.items():
        if path in live:
            back += _move(file, data.clips / path)
        elif path not in deleted:
            left += 1
            try:
                os.utime(file)
            except OSError:
                pass
    for path in deleted - trashed.keys() - live:
        if (data.clips / path).is_file():
            away += _move(data.clips / path, _trash_path(data, path))
    return {"back": back, "away": away, "left": left}


def _in_trash(data: DataDir) -> dict[str, Path]:
    """Every file in the trash, by the path its recording has in the database."""
    return {p.relative_to(data.trash).as_posix(): p for p in data.trash.rglob("*") if p.is_file()}


def _listed(con: sqlite3.Connection, *tables: str) -> Iterator[str]:
    """The recordings of Wrennie's own in these lists (a backup from an older version may lack one)."""
    there = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    for table in tables:
        if table in there:
            for (path,) in con.execute(f"SELECT path FROM {table} WHERE external = 0"):
                yield path


def _move(file: Path, to: Path) -> bool:
    """Move a recording, unless there is one at ``to`` already. Whether it was moved."""
    try:
        if to.exists():
            return False
        to.parent.mkdir(parents=True, exist_ok=True)
        file.replace(to)
        return True
    except OSError:
        return False


def purge_leftovers(data: DataDir, con: sqlite3.Connection, *, before_ms: int | None = None) -> dict:
    """Remove for good what is in the trash and in no list (``follow_lists``): what has waited there
    since before ``before_ms``, or all of it."""
    removed = freed = stuck = 0
    with COMING_BACK:
        waiting = _in_trash(data)
        if waiting:
            # (Looked at before the lists: a file that is being deleted now is in a list already.)
            for path in _listed(con, "deleted_clips", "deleted_recordings", "clips"):
                waiting.pop(path, None)
        for file in waiting.values():
            try:
                stat = file.stat()
                if before_ms is None or stat.st_mtime * 1000 < before_ms:
                    file.unlink()
                    removed, freed = removed + 1, freed + stat.st_size
            except FileNotFoundError:
                pass  # (put back a moment ago, or gone)
            except OSError as exc:
                log.warning("a recording couldn't be removed: %s", exc)
                stuck += 1
    forget_copies(data, con)
    return {"removed": removed, "freed_bytes": freed, "stuck": stuck}


def empty_trash(data: DataDir, *, now_ms: int) -> str:
    """The daily job: forget what was deleted more than thirty days ago, old converted copies, the
    recordings of sounds that aren't birds after a month, and their notes after a year."""
    from .store import connect

    con = connect(data.db_path)
    try:
        gone = purge(data, con, before_ms=now_ms - TRASH_MS)
        recordings_gone = purge_recordings(data, con, before_ms=now_ms - TRASH_MS)
        leftovers = purge_leftovers(data, con, before_ms=now_ms - TRASH_MS)
        sound_recordings = forget_sound_recordings(
            data, con, before_ms=now_ms - SOUND_RECORDINGS_DAYS * 86_400_000
        )
        sounds = Repository(con).prune_other_sounds(now_ms - OTHER_SOUNDS_DAYS * 86_400_000)
        forget_copies(data, con)  # (also of what was removed to make room, or gave way to a clearer one)
    finally:
        con.close()
    pruned = prune_cache(data)
    parts = []
    if gone["removed"]:
        parts.append(
            f"{gone['removed']} deleted detections removed for good ({gone['freed_bytes'] / 1e6:,.1f} MB)"
        )
    if recordings_gone["removed"]:
        parts.append(
            f"{recordings_gone['removed']} deleted recordings removed for good "
            f"({recordings_gone['freed_bytes'] / 1e6:,.1f} MB)"
        )
    if leftovers["removed"]:
        parts.append(
            f"{leftovers['removed']} leftover deleted recordings removed for good "
            f"({leftovers['freed_bytes'] / 1e6:,.1f} MB)"
        )
    if pruned:
        parts.append(f"{pruned} converted recordings cleared")
    if sound_recordings["removed"]:
        parts.append(
            f"{sound_recordings['removed']} recordings of other sounds from more than "
            f"{SOUND_RECORDINGS_DAYS} days ago cleared ({sound_recordings['freed_bytes'] / 1e6:,.1f} MB)"
        )
    if sounds:
        parts.append(f"{sounds} old notes of other sounds cleared")
    # (The leftovers are looked through last: what is stuck there is all of it, and is tried again
    # tomorrow.)
    if stuck := leftovers["stuck"] + sound_recordings["stuck"]:
        parts.append(f"{stuck} recordings couldn't be removed from the disk")
    return "; ".join(parts) or "nothing to clear"


def forget_sound_recordings(data: DataDir, con: sqlite3.Connection, *, before_ms: int | None = None) -> dict:
    """Delete the recordings of sounds that aren't birds noted before ``before_ms`` (every one,
    with none). The notes of the sounds stay: only what was recorded goes."""
    store, repo = ClipStore(data.clips), Repository(con)
    freed, gone, stuck = 0, [], 0
    for sound_id, path in repo.sound_recordings(before_ms=before_ms):
        freed += store.remove(path)
        if store.there(path):
            stuck += 1  # (it stays in the list, and is tried again)
        else:
            gone.append(sound_id)
    repo.forget_sound_recordings(gone)
    return {"removed": len(gone), "freed_bytes": freed, "stuck": stuck}


# -- other forms of a recording ----------------------------------------------------------------------


def mp3_supported() -> bool:
    try:
        return "MP3" in sf.available_formats()
    except Exception:
        return False


def formats() -> list[str]:
    """The forms a recording can be downloaded in on this station."""
    return [f for f in FORMATS if f != "mp3" or mp3_supported()]


def identity(file: Path) -> str:
    """What tells this very file from any other that has been, or will be, at the same address: after
    a backup is restored, a detection's number can be another bird's."""
    stat = file.stat()
    said = f"{file}|{stat.st_mtime_ns}|{stat.st_size}"
    return hashlib.blake2s(said.encode("utf-8", "surrogatepass"), digest_size=IDENTITY_CHARS // 2).hexdigest()


def _cache_dir(data: DataDir) -> Path:
    return data.cache / "clips"


def rendered(
    data: DataDir,
    source: Path,
    event_id: int,
    codec: str,
    *,
    fmt: str = "original",
    pitch: int = 0,
    playing: bool = False,
) -> tuple[Path, str]:
    """The recording as ``fmt`` (original, wav or mp3), ``pitch`` semitones lower (0 or negative).
    Returns (file, media type). The original, untouched, is the file itself; anything else is made
    once and kept in the cache, under a name that belongs to this very file. ``playing``: an
    original saved in a form browsers can't play (a BirdNET-Pi can save its recordings as AIFF, say)
    comes as WAV."""
    pitch = max(LOWEST, min(0, int(pitch)))
    if fmt not in FORMATS:
        raise Unavailable("Recordings come as they were saved, or as WAV or MP3.")
    if fmt == "mp3" and not mp3_supported():
        raise Unavailable("This station can't make MP3 files. WAV works everywhere.")
    if fmt == "original" and playing and source.suffix.lower() not in SUFFIX_MEDIA_TYPE:
        fmt = "wav"
    if fmt == "original" and pitch == 0:
        return source, media_type(source, codec)
    # A lowered copy in the recording's own format where that can be written, otherwise FLAC.
    if fmt == "original":
        out_codec = codec if codec in ("flac", "wav") or (codec == "opus" and opus_supported()) else "flac"
    else:
        out_codec = fmt
    suffix = ".mp3" if out_codec == "mp3" else CODEC_SUFFIX[out_codec]
    try:
        which = identity(source)
    except OSError as exc:
        raise Unavailable("This recording couldn't be read.") from exc
    target = _cache_dir(data) / f"{event_id}-{which}{f'{pitch}st' if pitch else ''}{suffix}"
    try:
        made = target.stat().st_size > 0
    except OSError:
        made = False
    if not made:
        _render(source, target, out_codec, pitch)
        # (Deleted in the meantime? Then the copy goes as well. Asked of the lists, as the file itself
        # stays where it is when it is a BirdNET-Pi's own; and once the copy has its name, as from there
        # on ``forget_copies`` finds it.)
        with contextlib.closing(connect(data.db_path)) as con:
            still = (event_id, which) in _on_station(data, con, [event_id])
        if not still:
            target.unlink(missing_ok=True)
            raise Unavailable("The recording is no longer on the station.")
    else:
        try:
            target.touch()  # used again: keep it longer
        except OSError:
            pass
    return target, CODEC_MEDIA_TYPE.get(out_codec, "application/octet-stream")


def _render(source: Path, target: Path, codec: str, pitch: int) -> None:
    try:
        samples, rate = sf.read(str(source), dtype="float32", always_2d=True)
    except Exception as exc:
        kind = source.suffix.lstrip(".").upper()
        if kind and source.suffix.lower() not in SUFFIX_MEDIA_TYPE:
            raise Unavailable(
                f"This recording can’t be played here: it was saved as {kind}, a type of sound file Wrennie can’t read. You can still download it."
            ) from exc
        raise Unavailable("This recording couldn't be read.") from exc
    mono = samples.mean(axis=1) if samples.shape[1] > 1 else samples[:, 0]
    if pitch:
        mono = lower_pitch(mono, rate, pitch)
    mono = np.clip(mono, -1.0, 1.0)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".part")
    kind = {
        "wav": ("WAV", "PCM_16"),
        "flac": ("FLAC", "PCM_16"),
        "opus": ("OGG", "OPUS"),
        "mp3": ("MP3", "MPEG_LAYER_III"),
    }[codec]
    try:
        sf.write(str(tmp), mono, rate, format=kind[0], subtype=kind[1])
        tmp.replace(target)
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        raise Unavailable("This recording couldn't be converted.") from exc


def _on_station(data: DataDir, con: sqlite3.Connection, numbers: list[int]) -> set[tuple[int, str]]:
    """The recordings there are of the detections and other sounds with these numbers, each as its
    number and ``identity``."""
    store, there = ClipStore(data.clips), set()
    marks = ",".join("?" * len(numbers))
    for number, path, external in con.execute(
        f"SELECT event_id, path, external FROM clips WHERE event_id IN ({marks}) UNION ALL "
        f"SELECT id, clip_path, 0 FROM other_sounds WHERE clip_path IS NOT NULL AND id IN ({marks})",
        [*numbers, *numbers],
    ):
        try:
            there.add((number, identity(store.resolve(path, bool(external)))))
        except (OSError, ValueError):
            pass
    return there


def forget_copies(data: DataDir, con: sqlite3.Connection) -> int:
    """Remove the converted copies whose recording isn't there any more: one that is removed for good
    is gone in every form. (A copy that is being made right now is ``rendered``'s to look after.)
    Returns how many went."""
    folder = _cache_dir(data)
    if not folder.is_dir():
        return 0
    copies: dict[int, list[tuple[str, Path]]] = {}
    for file in folder.iterdir():
        number, _, rest = file.name.partition("-")
        if number.isascii() and number.isdigit() and file.suffix != ".part":
            copies.setdefault(int(number), []).append((rest[:IDENTITY_CHARS], file))
    removed = 0
    for some in Repository(con).in_steps(list(copies)):
        there = _on_station(data, con, some)
        for number in some:
            for which, file in copies[number]:
                if (number, which) not in there:
                    try:
                        file.unlink()
                        removed += 1
                    except OSError:
                        pass
    return removed


def prune_cache(data: DataDir, *, now: float | None = None) -> int:
    """Clear converted copies nobody has used for two weeks, and the oldest ones beyond the size
    kept. Returns how many files went."""
    folder = _cache_dir(data)
    if not folder.is_dir():
        return 0
    now = now or time.time()
    files = []
    for path in folder.iterdir():
        try:
            stat = path.stat()
        except OSError:
            continue
        if path.is_file():
            files.append((stat.st_mtime, stat.st_size, path))
    files.sort(reverse=True)  # newest first
    kept = 0
    removed = 0
    for mtime, size, path in files:
        kept += size
        if now - mtime > CACHE_DAYS * 86400 or kept > CACHE_MAX_BYTES or path.suffix == ".part":
            try:
                path.unlink()
                removed += 1
            except OSError:
                pass
    return removed


def download_name(row: sqlite3.Row, tz: ZoneInfo, suffix: str) -> str:
    """A file name that says what it is: ``2026-09-28_064112_Northern-Cardinal_93.opus``."""
    when = from_utc_ms(row["start_utc_ms"], tz)
    bird = "".join(c if c.isalnum() else "-" for c in row["common_name"]).strip("-")
    while "--" in bird:
        bird = bird.replace("--", "-")
    return f"{when:%Y-%m-%d_%H%M%S}_{bird or 'bird'}_{round(row['max_conf'] * 100)}{suffix}"


def attachment(name: str) -> str:
    """The header that names a download. A header holds only plain letters, so a name with others in
    it (Зяблик, 白头鹎, Dzięcioł) is sent the way made for that, beside a plain one for the few
    programs that don't know it."""
    if name.isascii():
        return f'attachment; filename="{name}"'
    plain = "".join(c for c in unicodedata.normalize("NFKD", name) if c.isascii())
    while "__" in plain:
        plain = plain.replace("__", "_bird_")
    return f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(name, safe='')}"


# -- several at once ---------------------------------------------------------------------------------


class _Pipe(io.RawIOBase):
    """Somewhere for zipfile to write that hands the bytes on as they come (it can't seek)."""

    def __init__(self) -> None:
        self._parts: list[bytes] = []
        self._at = 0

    def writable(self) -> bool:
        return True

    def write(self, data) -> int:
        self._parts.append(bytes(data))
        self._at += len(data)
        return len(data)

    def tell(self) -> int:
        return self._at

    def take(self) -> bytes:
        out, self._parts = b"".join(self._parts), []
        return out


def zip_rows(con: sqlite3.Connection, event_ids: list[int]) -> list[sqlite3.Row]:
    """The recordings for these detections (the first ``ZIP_MAX`` of them), oldest first."""
    ids = list(dict.fromkeys(int(i) for i in event_ids))[:ZIP_MAX]
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    return con.execute(
        "SELECT e.id, e.start_utc_ms, e.max_conf, e.status, s.common_name, s.sci_name, c.path, c.external, c.codec "
        "FROM events e JOIN species s ON s.id = e.species_id "
        "JOIN clips c ON c.id = (SELECT id FROM clips WHERE event_id = e.id ORDER BY pinned DESC, id LIMIT 1) "
        f"WHERE e.id IN ({marks}) ORDER BY e.start_utc_ms, e.id",
        ids,
    ).fetchall()


def zip_stream(data: DataDir, rows: list[sqlite3.Row], tz: ZoneInfo) -> Iterator[bytes]:
    """A ZIP of these recordings as they were saved, with a list of what they are
    (recordings.csv). Nothing is compressed again: audio already is."""
    store = ClipStore(data.clips)
    pipe = _Pipe()
    listing = io.StringIO()
    sheet = csv.writer(listing)
    sheet.writerow(["file", "date", "time", "common_name", "scientific_name", "confidence", "status"])
    used: set[str] = set()
    with zipfile.ZipFile(pipe, "w", zipfile.ZIP_STORED) as archive:
        for row in rows:
            try:
                path = store.resolve(row["path"], bool(row["external"]))
            except ValueError:
                continue
            if not path.is_file():
                continue
            suffix = path.suffix or CODEC_SUFFIX.get(row["codec"], "")
            name = download_name(row, tz, suffix)
            if name in used:
                name = f"{name[: -len(suffix)] if suffix else name}_{row['id']}{suffix}"
            used.add(name)
            try:
                archive.write(path, name)
            except OSError:
                continue
            when = from_utc_ms(row["start_utc_ms"], tz)
            sheet.writerow(
                [
                    name,
                    f"{when:%Y-%m-%d}",
                    f"{when:%H:%M:%S}",
                    row["common_name"],
                    row["sci_name"],
                    f"{row['max_conf']:.4f}",
                    row["status"],
                ]
            )
            yield pipe.take()
        archive.writestr("recordings.csv", listing.getvalue())
        yield pipe.take()
    yield pipe.take()


def free_bytes(data: DataDir) -> int:
    return shutil.disk_usage(data.root).free
