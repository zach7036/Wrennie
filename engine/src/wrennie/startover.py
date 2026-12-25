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
# ...and of what came over with a BirdNET-Pi's history (``importers.birdnetpi.CAME``), what went with it.
CAME = "import.birdnetpi.came"
CAME_AND_WENT = ("reviews", "named", "pinned")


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


def _set_aside(data: DataDir) -> list[tuple[Path, Path]]:
    """Move the folders of recordings out of the way in one step each: where each was, and what to
    remove.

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
        going.append((folder, aside))
    return going


def _put_back(going: list[tuple[Path, Path]]) -> None:
    """Nothing was removed after all: the recordings go back where they were, beside any the station
    has saved meanwhile."""
    for folder, aside in going:
        if aside == folder:
            continue
        try:
            aside.rename(folder)
            continue
        except OSError:
            pass  # there is a new folder in its place already: one recording at a time, then
        for path in [p for p in aside.rglob("*") if p.is_file()]:
            target = folder / path.relative_to(aside)
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists():
                path.rename(target)
        shutil.rmtree(aside, ignore_errors=True)


def start_over(data: DataDir) -> dict:
    """Remove every detection and recording and give the room back. Returns what was removed. When
    the detections can't be removed (the database is taken, or the disk is full), nothing is."""
    con = connect(data.db_path)
    try:
        before = what_goes(con, data)
        database = data.db_path.stat().st_size if data.db_path.exists() else 0
        going = _set_aside(data)
        # Everything that points at a detection goes with it, so there is nothing for the database
        # to check row by row: with the checks off, each table is emptied in one stroke.
        con.execute("PRAGMA foreign_keys=OFF")
        try:
            con.execute("BEGIN IMMEDIATE")
            for table in TABLES:
                con.execute(f"DELETE FROM {table}")
            con.execute("UPDATE notes SET event_id = NULL WHERE event_id IS NOT NULL")
            con.executemany("DELETE FROM meta WHERE key = ?", [(key,) for key in FORGOTTEN_META])
            con.execute(
                f"UPDATE meta SET value = json_remove(value, {', '.join('?' * len(CAME_AND_WENT))}) "
                "WHERE key = ? AND json_valid(value)",
                (*(f"$.{name}" for name in CAME_AND_WENT), CAME),
            )
            con.execute("COMMIT")
        except BaseException:
            if con.in_transaction:
                con.execute("ROLLBACK")
            _put_back(going)
            raise
        finally:
            con.execute("PRAGMA foreign_keys=ON")
        for _, aside in going:
            shutil.rmtree(aside, ignore_errors=True)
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
