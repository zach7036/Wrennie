"""Starting over: every detection and recording the station has, gone, and the room they took
given back at once. The station itself stays as it was set up: its settings and place, the people
who can sign in, where alerts go, each bird's photo and what was decided about it (favourites,
rules, "is this bird here?"), the weather record and the notes.

It can't be undone, so the app offers a backup first and asks for the words to be typed. It is all
or nothing: if the detections can't be removed, the recordings go back where they were. The station
carries on listening throughout; what it hears afterwards is the start of a new history.
"""

from __future__ import annotations

import logging
import shutil
import sqlite3
import time
from pathlib import Path

from .settings import DataDir
from .store import connect
from .store.repo import note_highest

log = logging.getLogger("wrennie.backup")

CONFIRM = "start over"  # what has to be typed

# What a detection leaves behind, in an order that never leaves one pointing at nothing.
TABLES = (
    "sound_checks",
    "review_birds",
    "spot_checks",
    "sound_alikes",
    "reviews",
    "clips",
    "legacy_detections",
    "events",
    "deleted_note_links",
    "deleted_reviews",
    "deleted_clips",
    "deleted_events",
    "deleted_legacy",
    "deleted_recordings",
    "daily_species",
    "hourly_species",
    "listening_hourly",
    "other_sounds",
    "insights_snapshots",
    "outbox",
)
ASIDE = "starting-over"  # what a folder of recordings is called while its station starts over
EMPTIED = "startover.emptied"  # the last one that was done: its folders are to be removed, not put back


def _size(folder) -> int:
    """The bytes under a folder."""
    size = 0
    if folder.is_dir():
        for path in folder.rglob("*"):
            if path.is_file():
                size += path.stat().st_size
    return size


def what_goes(con: sqlite3.Connection, data: DataDir) -> dict:
    """What starting over would remove, to say before it is done: the detections and their recordings,
    the recordings of other sounds, and what waits in Recently deleted. Recordings that only play from
    a BirdNET-Pi's own folder (``linked``) are its files, and stay there. The room is everything in the
    station's folders, which also hold copies made for playing."""

    def count(what: str) -> int:
        return con.execute(f"SELECT count(*) FROM {what}").fetchone()[0]

    return {
        "detections": count("events"),
        "recordings": count("clips WHERE external = 0"),
        "other_recordings": count("other_sounds WHERE clip_path IS NOT NULL"),
        "linked": count("clips WHERE external = 1"),
        "deleted": count("deleted_events") + count("deleted_recordings"),
        "answers": count("reviews"),
        "days": con.execute("SELECT count(DISTINCT local_date) FROM events").fetchone()[0],
        "bytes": _size(data.clips) + _size(data.trash) + _size(data.cache),
    }


def _set_aside(data: DataDir) -> list[Path]:
    """Move the folders of recordings out of the way in one step each, and say what to remove.

    The station is listening while this happens. The database is held meanwhile, so a detection and
    its recording are saved either before (both go) or after (both belong to the new history).
    A folder that can't be moved (a file in it is open, on Windows) is removed where it is."""
    stamp = round(time.time() * 1000)
    going = []
    for folder in (data.clips, data.trash, data.cache):
        if not folder.exists():
            continue
        aside = folder.with_name(f"{folder.name}.{ASIDE}-{stamp}")
        try:
            folder.rename(aside)
        except OSError:
            aside = folder
        going.append(aside)
    return going


def _put_back(asides: list[Path]) -> None:
    """Folders that were set aside go back where they were. What the station has saved in the fresh
    ones meanwhile stays there, beside it. One that can't be moved now is tried again when Wrennie
    next starts: nothing is removed."""
    for aside in asides:
        folder = aside.with_name(aside.name.partition(f".{ASIDE}-")[0])
        try:
            if not folder.exists():
                aside.rename(folder)
                continue
            for path in [p for p in aside.rglob("*") if p.is_file()]:
                at = folder / path.relative_to(aside)
                if not at.exists():
                    at.parent.mkdir(parents=True, exist_ok=True)
                    path.rename(at)
            shutil.rmtree(aside)
        except OSError as exc:
            log.warning("%s couldn't be put back: %s", aside.name, exc)


def settle(con: sqlite3.Connection, data: DataDir) -> None:
    """Finish a start that a power cut stopped part of the way: what it had moved out of the way is
    removed when its detections are gone, and goes back when they are not."""
    left = sorted(data.root.glob(f"*.{ASIDE}-*"))
    if not left:
        return
    done = con.execute("SELECT value FROM meta WHERE key = ?", (EMPTIED,)).fetchone()
    emptied = [aside for aside in left if done and aside.name.endswith(f".{ASIDE}-{done[0]}")]
    for aside in emptied:
        shutil.rmtree(aside, ignore_errors=True)
    _put_back([aside for aside in left if aside not in emptied])


def start_over(data: DataDir) -> dict:
    """Remove every detection and recording and give the room back. Returns what was removed."""
    con = connect(data.db_path)
    try:
        settle(con, data)
        before = what_goes(con, data)
        database = data.db_path.stat().st_size if data.db_path.exists() else 0
        going: list[Path] = []
        stuck = 0
        try:
            # Everything that points at a detection goes with it, so there is nothing for the database
            # to check row by row: with the checks off, each table is emptied in one stroke.
            con.execute("PRAGMA foreign_keys=OFF")
            con.execute("BEGIN IMMEDIATE")  # (before the recordings: nothing is saved in between)
            going = _set_aside(data)
            note_highest(con)  # (numbers carry on, for alerts and for the pages someone has open)
            for table in TABLES:
                con.execute(f"DELETE FROM {table}")
            con.execute("UPDATE notes SET event_id = NULL WHERE event_id IS NOT NULL")
            stamps = {f.name.rpartition("-")[2] for f in going if f".{ASIDE}-" in f.name}
            con.executemany(
                "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                [(EMPTIED, stamp) for stamp in stamps],
            )
            con.execute("COMMIT")
        except BaseException:
            # Every detection is still there, and so are its recordings.
            _put_back([folder for folder in going if f".{ASIDE}-" in folder.name])
            if con.in_transaction:
                con.execute("ROLLBACK")
            raise
        finally:
            con.execute("PRAGMA foreign_keys=ON")
        for folder in going:
            shutil.rmtree(folder, ignore_errors=True)
            # (What the disk wouldn't let go of took no room off it. It is tried again at the next start.)
            left = _size(folder)
            if left:
                log.warning("%s couldn't be removed whole: %d bytes are left", folder.name, left)
            before["bytes"] = max(0, before["bytes"] - left)
            stuck += left
        try:
            con.execute("VACUUM")  # hands the database's own room back
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.OperationalError:
            pass  # busy with the engine's writes: the room stays in the file, and new detections fill it
    finally:
        con.close()
    after = data.db_path.stat().st_size if data.db_path.exists() else 0
    before["bytes"] += max(0, database - after)
    return {**before, "stuck_bytes": stuck}
