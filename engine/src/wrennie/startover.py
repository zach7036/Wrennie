"""Starting over: every detection and recording the station has, gone, and the room they took
given back at once. The station itself stays as it was set up: its settings and place, the people
who can sign in, where alerts go, each bird's photo and what was decided about it (favourites,
rules, "is this bird here?"), the weather record and the notes.

It can't be undone, so the app offers a backup first and asks for the words to be typed. The
station carries on listening throughout; what it hears afterwards is the start of a new history.
"""

from __future__ import annotations

import shutil
import sqlite3
import time
from pathlib import Path

from .settings import DataDir
from .store import connect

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
# What the station remembers about detections that are no longer there: where alerts had got to.
FORGOTTEN_META = ("notify.cursor",)


def _size(folder) -> int:
    """The bytes under a folder."""
    size = 0
    if folder.is_dir():
        for path in folder.rglob("*"):
            if path.is_file():
                size += path.stat().st_size
    return size


def what_goes(con: sqlite3.Connection, data: DataDir) -> dict:
    """What starting over would remove, to say before it is done. The recordings are the ones
    the station lists (as the Station page counts them); the room is everything in its folders,
    which also holds what waits in Recently deleted and copies made for playing."""
    return {
        "detections": con.execute("SELECT count(*) FROM events").fetchone()[0],
        "recordings": con.execute("SELECT count(*) FROM clips").fetchone()[0],
        "answers": con.execute("SELECT count(*) FROM reviews").fetchone()[0],
        "days": con.execute("SELECT count(DISTINCT local_date) FROM events").fetchone()[0],
        "bytes": _size(data.clips) + _size(data.trash) + _size(data.cache),
    }


def _set_aside(data: DataDir) -> list[Path]:
    """Move the folders of recordings out of the way in one step each, and say what to remove.

    The station is listening while this happens. With its folders moved first, a recording saved
    a moment later lands in a fresh folder and belongs to the new history, and one saved a moment
    before goes with the old: no detection is left pointing at a recording that was removed.
    A folder that can't be moved (a file in it is open, on Windows) is removed where it is."""
    for leftover in data.root.glob("*.removing-*"):  # from a start that was cut short
        shutil.rmtree(leftover, ignore_errors=True)
    stamp = round(time.time() * 1000)
    going = []
    for folder in (data.clips, data.trash, data.cache):
        if not folder.exists():
            continue
        aside = folder.with_name(f"{folder.name}.removing-{stamp}")
        try:
            folder.rename(aside)
        except OSError:
            aside = folder
        going.append(aside)
    return going


def start_over(data: DataDir) -> dict:
    """Remove every detection and recording and give the room back. Returns what was removed."""
    con = connect(data.db_path)
    try:
        before = what_goes(con, data)
        database = data.db_path.stat().st_size if data.db_path.exists() else 0
        going = _set_aside(data)
        # Everything that points at a detection goes with it, so there is nothing for the database
        # to check row by row: with the checks off, each table is emptied in one stroke.
        con.execute("PRAGMA foreign_keys=OFF")
        con.execute("BEGIN IMMEDIATE")
        try:
            for table in TABLES:
                con.execute(f"DELETE FROM {table}")
            con.execute("UPDATE notes SET event_id = NULL WHERE event_id IS NOT NULL")
            con.executemany("DELETE FROM meta WHERE key = ?", [(key,) for key in FORGOTTEN_META])
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
        finally:
            con.execute("PRAGMA foreign_keys=ON")
        for folder in going:
            shutil.rmtree(folder, ignore_errors=True)
        try:
            con.execute("VACUUM")  # hands the database's own room back
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.OperationalError:
            pass  # busy with the engine's writes: the room stays in the file, and new detections fill it
    finally:
        con.close()
    after = data.db_path.stat().st_size if data.db_path.exists() else 0
    before["bytes"] += max(0, database - after)
    return before
