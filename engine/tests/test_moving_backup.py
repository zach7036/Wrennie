"""A BirdNET-Pi backup sent whole: the .tar its "Backup data" makes is read as it arrives (never
unpacked blindly), its history comes in, its recordings become the station's own, and its settings
files are handed back to be looked through. Everything in the backups here is this test's own."""

from __future__ import annotations

import io
import shutil
import sqlite3
import tarfile
from collections import namedtuple

import numpy as np
import pytest
import soundfile as sf

from tests.conftest import signed_in
from tests.test_notify import NOW, Station
from wrennie import recordings
from wrennie.api import create_app
from wrennie.importers import oldbackup
from wrennie.importers.birdnetpi import held, import_birdnetpi
from wrennie.importers.settings import MAX_FILE
from wrennie.settings import DataDir
from wrennie.store import connect

SUFFIX = ".mp3" if recordings.mp3_supported() else ".flac"
CONF = 'SITE_NAME="Oak Hill"\nLATITUDE=38.6271\nLONGITUDE=-90.1994\nCONFIDENCE=0.7\nSENSITIVITY=1.25\n'
# What the old station heard: date, time, scientific name, common name, confidence.
HEARD = [
    ("2026-09-27", "06:30:00", "Cardinalis cardinalis", "Northern Cardinal", 0.81),
    ("2026-09-27", "06:30:03", "Cardinalis cardinalis", "Northern Cardinal", 0.93),
    ("2026-09-27", "07:10:00", "Cyanocitta cristata", "Blue Jay", 0.9),
    ("2026-09-28", "05:45:12", "Setophaga caerulescens", "Black-throated Blue Warbler", 0.88),
]


def name_of(row) -> str:
    """The name BirdNET-Pi gives a detection's recording (the time of day, colons and all)."""
    date, time, _, common, conf = row
    return f"{common.replace(' ', '_')}-{round(conf * 100)}-{date}-birdnet-{time}{SUFFIX}"


def where(row) -> str:
    return f"By_Date/{row[0]}/{row[3].replace(' ', '_')}/{name_of(row)}"


def sound(seconds: float = 1.5, seed: int = 0) -> bytes:
    """A real recording: a whistle with some hiss, in the form BirdNET-Pi was set to keep."""
    t = np.arange(int(48000 * seconds)) / 48000
    hiss = np.random.default_rng(seed).normal(0, 0.05, len(t))
    out = io.BytesIO()
    sf.write(
        out,
        (0.2 * np.sin(2 * np.pi * 3000 * t) + hiss).astype("float32"),
        48000,
        format="MP3" if SUFFIX == ".mp3" else "FLAC",
    )
    return out.getvalue()


def old_database(path) -> bytes:
    if path.exists():
        return path.read_bytes()
    con = sqlite3.connect(path)
    con.execute(
        "CREATE TABLE detections (Date DATE, Time TIME, Sci_Name VARCHAR(100) NOT NULL, Com_Name VARCHAR(100) NOT NULL, "
        "Confidence FLOAT, Lat FLOAT, Lon FLOAT, Cutoff FLOAT, Week INT, Sens FLOAT, Overlap FLOAT, "
        "File_Name VARCHAR(100) NOT NULL)"
    )
    con.executemany(
        "INSERT INTO detections (Date, Time, Sci_Name, Com_Name, Confidence, File_Name) VALUES (?, ?, ?, ?, ?, ?)",
        [(*row, name_of(row)) for row in HEARD],
    )
    con.commit()
    con.close()
    return path.read_bytes()


def backup(tmp_path, *, style=tarfile.GNU_FORMAT, squeezed="", database=True, seconds=1.5) -> bytes:
    """A backup as BirdNET-Pi's tool lays one out, with some things in it no backup should have."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode=f"w:{squeezed}", format=style) as tar:

        def add(name: str, body: bytes = b"", kind: bytes = tarfile.REGTYPE, link: str = "") -> None:
            info = tarfile.TarInfo(name)
            info.type, info.linkname, info.mode = kind, link, 0o644
            info.size = len(body) if kind == tarfile.REGTYPE else 0
            tar.addfile(info, io.BytesIO(body) if kind == tarfile.REGTYPE else None)

        add("apprise.txt", b"ntfy://oakhill-birds\n")
        add("disk_check_exclude.txt", (where(HEARD[3]) + "\n").encode())
        add("exclude_species_list.txt", b"Corvus brachyrhynchos_American Crow\n")
        add("birdnet.conf", CONF.encode())
        if database:
            add("birds.db", old_database(tmp_path / "old-birds.db"))
        add("BirdDB.txt", b"Date;Time;Sci_Name;Com_Name;Confidence\n")
        add("Charts", kind=tarfile.DIRTYPE)
        add("Charts/Combo-2026-09-27.png", b"\x89PNG not really")
        add("By_Date", kind=tarfile.DIRTYPE)
        for n, row in enumerate(HEARD):
            add(where(row), sound(seconds, n))
            add(where(row) + ".png", b"\x89PNG its spectrogram")
        add(
            "By_Date/2026-09-27/Stray_Bird/Stray_Bird-70-2026-09-27-birdnet-11:11:11" + SUFFIX,
            sound(seconds, 9),
        )
        # What no backup of BirdNET-Pi's holds, and nothing here may follow:
        add("By_Date/2026-09-27/Blue_Jay/link" + SUFFIX, kind=tarfile.SYMTYPE, link="/etc/passwd")
        add("By_Date/2026-09-27/Blue_Jay/hard" + SUFFIX, kind=tarfile.LNKTYPE, link="birds.db")
        add("../outside" + SUFFIX, b"outside")
        add("By_Date/2026-09-27/../../../escaped" + SUFFIX, b"escaped")
        add("/tmp/absolute/birds.db", b"not that one")
        add("older/birds.db", b"nor that one")
        add("By_Date/2026-09-27/Blue_Jay/a/b/c/deeper/still" + SUFFIX, b"too deep")
        add("By_Date/not-a-day/Blue_Jay/x" + SUFFIX, b"no such day")
        add("body.txt", b"x" * (MAX_FILE + 1))  # far larger than any settings file
        add("wrennie.json", b"{}")  # not one of BirdNET-Pi's
    return out.getvalue()


def fed(data: DataDir, blob: bytes, *, recordings: bool = True, piece: int = 7001) -> oldbackup.Brought:
    incoming = oldbackup.Incoming(data, recordings=recordings, now_ms=NOW)
    for at in range(0, len(blob), piece):
        incoming.feed(blob[at : at + piece])
    return incoming.finish()


def left_in(folder) -> list[str]:
    return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []


@pytest.mark.parametrize("style", [tarfile.GNU_FORMAT, tarfile.PAX_FORMAT])
def test_the_backup_is_read_as_it_arrives(tmp_path, style):
    data = DataDir(tmp_path / "station")
    brought = fed(data, backup(tmp_path, style=style))
    # Its settings files come back as text, to be looked through; nothing else of its files does.
    assert sorted(brought.files) == [
        "apprise.txt",
        "birdnet.conf",
        "disk_check_exclude.txt",
        "exclude_species_list.txt",
    ]
    assert brought.files["birdnet.conf"] == CONF
    # Its history is where the import reads it...
    assert brought.database.parent == data.root / "imports" and brought.database.suffix == ".db"
    old = sqlite3.connect(brought.database)
    assert old.execute("SELECT count(*) FROM detections").fetchone()[0] == len(HEARD)
    old.close()
    # ...and its recordings (not their pictures, the charts or the text log) wait in a folder of their own.
    assert brought.recordings == len(HEARD) + 1 and brought.no_room == 0
    kept = sorted(p.relative_to(brought.folder).as_posix() for p in brought.folder.rglob("*") if p.is_file())
    assert kept == sorted(
        [f"By_Date/{r[0]}/{r[3].replace(' ', '_')}/{held(name_of(r))}" for r in HEARD]
        + [f"By_Date/2026-09-27/Stray_Bird/{held('Stray_Bird-70-2026-09-27-birdnet-11:11:11' + SUFFIX)}"]
    )
    assert len(where(HEARD[3])) > 100  # (a name longer than a plain tar header holds came through whole)
    assert (brought.folder / "By_Date" / "2026-09-28").is_dir()
    assert brought.recordings_bytes == sum(p.stat().st_size for p in brought.folder.rglob("*") if p.is_file())
    # Nothing was written anywhere but the station's own imports folder.
    assert left_in(tmp_path) == ["old-birds.db", "station"] and left_in(data.root) == ["imports"]
    assert len(left_in(data.root / "imports")) == 2


def test_recordings_are_only_kept_when_wanted_and_when_there_is_room(tmp_path, monkeypatch):
    data = DataDir(tmp_path / "station")
    blob = backup(tmp_path, seconds=4)
    brought = fed(data, blob, recordings=False)
    assert brought.recordings == 0 and brought.folder is None and brought.database.is_file()
    assert left_in(data.root / "imports") == [brought.database.name]
    brought.database.unlink()

    # A disk with room for the history and no more: the history comes, the recordings are counted.
    size = len((tmp_path / "old-birds.db").read_bytes())
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda _path: usage(10**12, 0, oldbackup.SPARE + 2 * size))
    assert len(sound(4)) > 2 * size
    brought = fed(data, blob)
    assert brought.database.is_file() and brought.recordings == 0 and brought.no_room == len(HEARD) + 1
    assert brought.folder is None
    brought.database.unlink()

    # A disk without room for the history: it is refused in words, and nothing is left behind.
    monkeypatch.setattr(shutil, "disk_usage", lambda _path: usage(10**12, 0, oldbackup.SPARE))
    with pytest.raises(oldbackup.NotABackup, match="room"):
        fed(data, blob)
    assert left_in(data.root / "imports") == []


def test_what_is_not_a_backup_leaves_nothing_behind(tmp_path):
    data = DataDir(tmp_path / "station")
    with pytest.raises(oldbackup.NotABackup, match="isn’t a backup made by BirdNET-Pi"):
        fed(data, b"hello, not a backup " * 4000)
    with pytest.raises(oldbackup.NotABackup, match="isn’t a backup made by BirdNET-Pi"):
        fed(data, b"")
    # BirdNET-Pi's backup is a plain .tar, and only that is read: nothing is ever decompressed.
    with pytest.raises(oldbackup.NotABackup, match="isn’t a backup made by BirdNET-Pi"):
        fed(data, backup(tmp_path, squeezed="gz"))
    assert left_in(data.root / "imports") == []
    # A tar of something else entirely.
    other = io.BytesIO()
    with tarfile.open(fileobj=other, mode="w") as tar:
        info = tarfile.TarInfo("holiday/notes.txt")
        info.size = 5
        tar.addfile(info, io.BytesIO(b"hello"))
    with pytest.raises(oldbackup.NotABackup, match="holds none of what a BirdNET-Pi backup does"):
        fed(data, other.getvalue())
    # An upload cut off half way: what had arrived is removed, and nothing is left waiting on it.
    blob = backup(tmp_path)
    incoming = oldbackup.Incoming(data, recordings=True, now_ms=NOW)
    for at in range(0, len(blob) // 2, 4096):
        incoming.feed(blob[at : at + 4096])
    incoming.discard()
    assert not incoming._reader.is_alive()
    assert left_in(data.root / "imports") == []


def clips_of(data: DataDir) -> list[sqlite3.Row]:
    con = connect(data.db_path)
    try:
        return con.execute(
            "SELECT c.*, s.sci_name FROM clips c JOIN species s ON s.id = c.species_id ORDER BY s.sci_name"
        ).fetchall()
    finally:
        con.close()


def sent(app, admin, blob: bytes, query: str = "") -> dict:
    """Send a backup and wait for its history to be read in: (what the upload said, how the import went)."""
    said = admin.post(f"/api/v2/import/birdnetpi/backup{query}", content=blob)
    assert said.status_code == 202, said.text
    app.state.wrennie.importer.wait(120)
    state = admin.get("/api/v2/import/birdnetpi").json()
    assert state["phase"] == "done" and state["error"] is None, state
    return {**said.json(), "report": state["report"]}


def test_a_whole_station_comes_over_from_its_backup(tmp_path):
    s = Station(tmp_path)
    s.con.close()
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    admin, member = signed_in(app, s.data), signed_in(app, s.data, "member")
    imports = s.data.root / "imports"
    blob = backup(tmp_path)

    assert member.post("/api/v2/import/birdnetpi/backup", content=blob).status_code == 403
    # (However large: once it is plain the file isn't a backup, the rest arrives unread, and the
    # answer comes when it has.)
    wrong = admin.post("/api/v2/import/birdnetpi/backup", content=b"hello, not a backup " * 400_000)
    assert wrong.status_code == 422 and "BirdNET-Pi" in wrong.json()["detail"] and left_in(imports) == []
    app.state.wrennie.importer._state["running"] = True
    assert admin.post("/api/v2/import/birdnetpi/backup", content=blob).status_code == 409
    app.state.wrennie.importer._state["running"] = False

    out = sent(app, admin, blob)
    assert out["history"]["running"] and out["detections"] == len(HEARD)
    assert out["recordings"] == len(HEARD) + 1 and out["no_room"] == 0
    assert out["files"]["birdnet.conf"] == CONF and "birds.db" not in out["files"]
    # Every recording of every event is the station's own now: under its event's number (and its
    # own, after the first), played like any other. The one that plays, the event's clearest, is
    # read for its real length. What had no detection (and the upload itself) is gone.
    assert out["report"]["events"] == 3 and out["report"]["clips_linked"] == 4
    clips = clips_of(s.data)
    assert [c["sci_name"] for c in clips] == [
        "Cardinalis cardinalis",
        "Cardinalis cardinalis",
        "Cyanocitta cristata",
        "Setophaga caerulescens",
    ]
    for clip in clips:
        day, first = (
            clip["local_date"],
            clip["id"] == min(c["id"] for c in clips if c["event_id"] == clip["event_id"]),
        )
        name = f"{clip['event_id']}" if first else f"{clip['event_id']}-{clip['id']}"
        assert clip["external"] == 0 and clip["codec"] == SUFFIX[1:]
        assert clip["path"] == f"{day[:4]}/{day[5:7]}/{day[8:]}/{name}{SUFFIX}"
        assert clip["sample_rate"] == 48000 and (1400 <= clip["duration_ms"] <= 1800 if first else True)
        assert (s.data.clips / clip["path"]).stat().st_size == clip["bytes"]
    assert left_in(imports) == [] and len([p for p in s.data.clips.rglob("*") if p.is_file()]) == 4
    cardinal, other = sorted(
        (c for c in clips if c["sci_name"] == "Cardinalis cardinalis"), key=lambda c: c["id"]
    )
    # The clearer of the event's two chunks, three seconds in, begins a second and a half before it
    # (as BirdNET-Pi cut it); the other begins before the event does.
    assert (cardinal["start_offset_ms"], other["start_offset_ms"]) == (1500, -1500)
    played = admin.get(f"/api/v2/clips/{cardinal['event_id']}")
    assert played.status_code == 200 and played.content == sound(1.5, 1)
    assert played.headers["content-type"] == ("audio/mpeg" if SUFFIX == ".mp3" else "audio/flac")
    assert admin.get(f"/api/v2/clips/{cardinal['event_id']}?clip={other['id']}").content == sound(1.5, 0)
    assert "birdnet_pi_backup" in [e["action"] for e in admin.get("/api/v2/audit").json()["items"]]

    # Its settings files, as the upload handed them back, are looked through like any others: the
    # recording that was locked on BirdNET-Pi can be pinned here now that it has come.
    review = admin.post("/api/v2/import/birdnetpi/settings", json={"files": out["files"]}).json()
    proposals = {p["key"]: p for p in review["proposals"]}
    assert proposals["pins"]["kind"] == "change" and "whitelist_species_list.txt" in review["missing"]
    taken = admin.post(
        "/api/v2/import/birdnetpi/settings/apply", json={"files": out["files"], "accept": ["pins"]}
    )
    assert taken.json()["applied"] == ["pins"]
    assert [c["pinned"] for c in clips_of(s.data)] == [0, 0, 0, 1]

    # Sent again, it adds nothing: no second event, no second recording, nothing left lying about.
    again = sent(app, admin, blob)
    assert again["report"]["events"] == 0 and again["report"]["already_imported"] == 3
    assert again["report"]["clips_linked"] == 0 and len(clips_of(s.data)) == 4
    assert left_in(imports) == [] and len([p for p in s.data.clips.rglob("*") if p.is_file()]) == 4

    # A recording deleted here stays deleted when the backup comes again.
    jay = next(c["event_id"] for c in clips if c["sci_name"] == "Cyanocitta cristata")
    assert admin.post("/api/v2/recordings/delete", json={"ids": [jay]}).json()["deleted"] == 1
    once_more = sent(app, admin, blob)
    assert once_more["report"]["clips_linked"] == 0
    assert [c["sci_name"] for c in clips_of(s.data)] == [
        "Cardinalis cardinalis",
        "Cardinalis cardinalis",
        "Setophaga caerulescens",
    ]


def test_recordings_can_follow_history_that_came_first(tmp_path):
    s = Station(tmp_path)
    s.con.close()
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    admin = signed_in(app, s.data)
    blob = backup(tmp_path)

    first = sent(app, admin, blob, "?recordings=false")
    assert first["recordings"] == 0 and first["report"]["events"] == 3 and clips_of(s.data) == []
    assert left_in(s.data.root / "imports") == []
    # Settings alone (a backup's files without its birds.db) start no import.
    only = admin.post("/api/v2/import/birdnetpi/backup", content=backup(tmp_path, database=False))
    assert only.status_code == 202 and only.json()["history"] is None and only.json()["recordings"] == 0
    assert (
        only.json()["files"]["apprise.txt"].startswith("ntfy://") and left_in(s.data.root / "imports") == []
    )
    # The same backup, with its recordings this time: each joins the event that is already here.
    second = sent(app, admin, blob)
    assert second["report"]["events"] == 0 and second["report"]["already_imported"] == 3
    assert second["report"]["clips_linked"] == 4 and len(clips_of(s.data)) == 4


def test_names_in_the_old_database_cannot_reach_outside_its_recordings(repo, data, tmp_path):
    """The old database says what each recording is called. Whatever it says, only a file inside
    BirdNET-Pi's recordings is ever linked, and nothing else is ever moved."""
    theirs = tmp_path / "Extracted"
    (theirs / "By_Date" / "2026-09-27" / "Blue_Jay").mkdir(parents=True)
    inside = theirs / "secret.txt"  # beside By_Date, not in it
    outside = tmp_path / "elsewhere.txt"
    inside.write_text("not a recording", encoding="utf-8")
    outside.write_text("nor this", encoding="utf-8")
    old = tmp_path / "birds.db"
    con = sqlite3.connect(old)
    con.execute(
        "CREATE TABLE detections (Date DATE, Time TIME, Sci_Name TEXT, Com_Name TEXT, Confidence FLOAT, File_Name TEXT)"
    )
    con.executemany(
        "INSERT INTO detections VALUES (?, ?, ?, ?, ?, ?)",
        [
            ("2026-09-27", "07:10:00", "Cyanocitta cristata", "Blue Jay", 0.9, "../../../secret.txt"),
            ("2026-09-27", "08:10:00", "Strix varia", "Barred Owl", 0.9, str(outside)),
            ("2026-09-27", "09:10:00", "Turdus migratorius", "..", 0.9, "../secret.txt"),
        ],
    )
    con.commit()
    con.close()
    for adopt in (None, data.clips):
        report = import_birdnetpi(old, repo, "America/Chicago", clips_root=theirs, adopt=adopt)
        assert report.clips_linked == 0 and report.clips_missing == 3
        assert repo.con.execute("SELECT count(*) FROM clips").fetchone()[0] == 0
        assert inside.read_text(encoding="utf-8") == "not a recording"
        assert outside.read_text(encoding="utf-8") == "nor this"
