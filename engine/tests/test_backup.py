"""Backups: a consistent copy with a checked manifest, kept in sensible numbers, refused when the
disk is short, restored only after every check passes (keeping what it replaces), and a restore
asked for from the app done at the next start."""

from __future__ import annotations

import datetime as dt
import io
import json
import os
import tarfile
import time
from collections import namedtuple

import pytest

from tests.conftest import signed_in
from wrennie import backup
from wrennie.api import create_app
from wrennie.demo import seed_demo
from wrennie.runtime import open_store
from wrennie.settings import DataDir
from wrennie.store import connect
from wrennie.timeutil import to_utc_ms, zone

NOW = to_utc_ms(dt.datetime(2026, 9, 28, 8, 41, tzinfo=zone("America/Chicago")))


@pytest.fixture
def station(tmp_path) -> DataDir:
    data = DataDir(tmp_path / "maple")
    seed_demo(data, days=5, now_ms=NOW, with_clips=False)
    (data.root / "secrets.json").write_text(json.dumps({"sources": {"Roof": {"password": "hunter2"}}}))
    return data


def events(data: DataDir) -> int:
    con = connect(data.db_path)
    try:
        return con.execute("SELECT count(*) FROM events").fetchone()[0]
    finally:
        con.close()


def test_a_backup_holds_what_its_manifest_says(station):
    path = backup.make(station, "manual")
    assert backup.NAME.match(path.name)
    manifest = backup.check(path, station)
    assert set(manifest["files"]) == {"wrennie.db", "wrennie.json"} and manifest["secrets"] is False
    assert manifest["station"] == "Maple Lane" and manifest["schema"] >= 6
    if os.name == "posix":
        assert path.stat().st_mode & 0o077 == 0  # only the station's user can read it
    with_secrets = backup.make(station, "manual", secrets=True, now_ms=NOW + 1000)
    assert "secrets.json" in backup.check(with_secrets, station)["files"]


def test_a_damaged_backup_is_refused(station, tmp_path):
    good = backup.make(station, "manual")
    bad = tmp_path / "wrennie-manual-20260928-000000.tar.gz"
    with tarfile.open(good, "r:gz") as src, tarfile.open(bad, "w:gz") as dst:
        for member in src.getmembers():
            body = src.extractfile(member).read()
            if member.name == "wrennie.db":
                body = body[:-10] + b"\0" * 10  # a flipped tail, as a bad SD card might
            member.size = len(body)
            dst.addfile(member, io.BytesIO(body))
    with pytest.raises(backup.BackupError, match="damaged"):
        backup.check(bad, station)
    with pytest.raises(backup.BackupError):
        backup.check(tmp_path / "missing.tar.gz", station)


def test_restore_puts_the_station_back_and_keeps_what_it_replaced(station):
    count = events(station)
    path = backup.make(station, "manual")
    con = connect(station.db_path)
    con.execute("DELETE FROM events WHERE id % 2 = 0")
    con.close()
    settings = station.load()
    settings.revision = 7
    station.save(settings)
    assert events(station) < count

    replaced = backup.restore(station, path)
    assert events(station) == count
    assert replaced is not None and "restore" in replaced.name
    assert station.load().revision == 8  # past the newer settings, so no page saves over it by mistake
    assert backup.check(replaced, station)["secrets"] is True  # nothing is lost by restoring


def test_backups_are_kept_in_sensible_numbers(station):
    base = NOW
    for i in range(6):
        backup.make(station, "daily", now_ms=base + i * 86_400_000)
    for i in range(4):
        backup.make(station, "weekly", now_ms=base + i * 7 * 86_400_000 + 1000)
    kinds = [b["reason"] for b in backup.listing(station)]
    assert kinds.count("daily") == 3 and kinds.count("weekly") == 2
    # copies made before migrations pile up no more
    for i in range(4):
        copy = station.backups / f"wrennie-v{i + 1}-{1_790_000_000_000 + i}.db"
        copy.write_bytes(b"old")
        os.utime(copy, (time.time() - 1000 + i, time.time() - 1000 + i))
    backup.prune(station)
    assert sorted(p.name for p in station.backups.glob("wrennie-v*.db")) == [
        "wrennie-v3-1790000000002.db",
        "wrennie-v4-1790000000003.db",
    ]


def test_the_backup_being_restored_never_makes_way_for_another(station):
    count = events(station)
    # Two restores have been done, each keeping what it replaced; the first of those is wanted back.
    first = backup.make(station, "restore", now_ms=NOW)
    second = backup.make(station, "restore", now_ms=NOW + 60_000)
    con = connect(station.db_path)
    con.execute("DELETE FROM events")
    con.close()
    replaced = backup.restore(station, first, now_ms=NOW + 120_000)
    assert events(station) == count
    assert first.exists() and second.exists() and replaced.exists()
    backup.prune(station)  # and once it is done, the oldest goes as ever
    assert not first.exists() and second.exists() and replaced.exists()


def test_a_backup_waiting_to_be_restored_is_not_tidied_away(station):
    oldest = backup.make(station, "daily", now_ms=NOW)
    for i in range(1, 3):
        backup.make(station, "daily", now_ms=NOW + i * 86_400_000)
    backup.stage(station, oldest.name)
    backup.make(station, "daily", now_ms=NOW + 3 * 86_400_000)  # tonight's, before anyone restarted
    assert oldest.exists()
    assert backup.apply_staged(station) == oldest.name and backup.problem(station) is None


def test_no_room_no_backup(station, monkeypatch):
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(backup.shutil, "disk_usage", lambda _p: usage(10**9, 10**9 - 10**6, 10**6))
    with pytest.raises(backup.BackupError, match="Not enough space"):
        backup.make(station, "daily")
    assert not list(station.backups.glob("*.tar.gz"))


def test_a_restore_from_the_app_happens_at_the_next_start(station):
    count = events(station)
    path = backup.make(station, "manual")
    con = connect(station.db_path)
    con.execute("DELETE FROM events")
    con.close()
    backup.stage(station, path.name)
    assert (station.root / backup.PENDING).exists()
    # Nothing but Wrennie itself starting does the restore: not the Insights job's helper process,
    # nor a command run beside the station, each of which opens the store too.
    con, _repo = open_store(station)
    con.close()
    assert (station.root / backup.PENDING).exists() and events(station) != count
    con, _repo = open_store(station, starting=True)  # what wrennie up / serve / run do first
    con.close()
    assert events(station) == count and not (station.root / backup.PENDING).exists()
    with pytest.raises(backup.BackupError):
        backup.stage(station, "../wrennie.db")


def test_backups_in_the_app(station):
    app = create_app(station, clock=lambda: NOW)
    admin, member = signed_in(app, station), signed_in(app, station, "member")
    assert member.get("/api/v2/backups").status_code == 403
    assert admin.post("/api/v2/backups").status_code == 202
    app.state.wrennie.backup_task.wait(60)
    listing = admin.get("/api/v2/backups").json()
    made = listing["task"]["name"]
    assert made and listing["items"][0]["name"] == made and listing["task"]["error"] is None
    download = admin.get(f"/api/v2/backups/{made}")
    assert download.status_code == 200 and download.content[:2] == b"\x1f\x8b"  # gzip
    staged = admin.post(f"/api/v2/backups/{made}/restore").json()
    assert staged["staged"] == made and "Restart Wrennie" in staged["message"]
    assert admin.get("/api/v2/backups").json()["restore_pending"] == made
    assert admin.delete("/api/v2/backups/restore").json() == {"staged": None}
    assert admin.get("/api/v2/backups/not-a-backup.tar.gz").status_code == 404


def test_the_app_says_which_backups_have_passwords_in_them(station):
    """The setting is about the nightly ones and those made by hand: what is made before an update or
    a restore has them all the same, and is downloaded from the same list."""
    backup.make(station, "manual", now_ms=NOW)
    kept = backup.make(station, "update", secrets=True, now_ms=NOW + 1000)
    (station.backups / "wrennie-restore-20260928-010000.tar.gz").write_bytes(b"cut short")
    (station.backups / "wrennie-v6-1.db").write_bytes(b"")
    admin = signed_in(create_app(station, clock=lambda: NOW, run_jobs=False), station)
    got = admin.get("/api/v2/backups").json()
    assert got["secrets"] is False
    assert {i["reason"]: i["secrets"] for i in got["items"]} == {
        "manual": False,
        "update": True,
        "restore": True,  # (it can't be read: better said than not)
        "migration": False,
    }
    with tarfile.open(fileobj=io.BytesIO(admin.get(f"/api/v2/backups/{kept.name}").content)) as tar:
        assert b"hunter2" in tar.extractfile("secrets.json").read()


def test_a_lease_left_by_a_process_that_is_gone_does_not_count(station):
    import subprocess
    import sys

    from wrennie.jobs.runner import LEASE_KEY

    now = round(time.time() * 1000)

    def lease(pid: int) -> None:
        con = connect(station.db_path)
        con.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            (LEASE_KEY, json.dumps({"owner": "elsewhere", "pid": pid, "expires_utc_ms": now + 60_000})),
        )
        con.close()

    lease(os.getppid())
    assert backup.running(station, now)  # a live process holds it: restoring would pull the rug
    # A lease under this process's own number is the last run's (in a container Wrennie is process 1
    # every time): it is nobody else's, and doesn't stop a start from doing a restore.
    lease(os.getpid())
    assert not backup.running(station, now)
    if os.name == "posix":  # elsewhere a process can't be asked about safely, so a lease stands
        finished = subprocess.Popen([sys.executable, "-c", "pass"])
        finished.wait()
        lease(finished.pid)
        assert not backup.running(station, now)  # killed while holding it: nothing is running
    con = connect(station.db_path)
    con.execute("DELETE FROM meta WHERE key = ?", (LEASE_KEY,))
    con.close()


def test_what_a_backup_cut_short_left_is_cleared_by_a_later_one(station):
    """An update restarts Wrennie in the night, and may do so while the nightly backup is made: the copy of
    the database it was packing stayed for good, as large as the database, one for each such night."""
    station.backups.mkdir(mode=0o700, parents=True, exist_ok=True)
    left, now = [], time.time()
    for name, age_h in (("old", 25), ("new", 1)):
        folder, half = station.backups / f".work-{name}", station.backups / f"wrennie-{name}.tar.gz.partial"
        folder.mkdir()
        (folder / "wrennie.db").write_bytes(b"SQLite")
        half.write_bytes(b"half")
        for path in (folder, half):
            os.utime(path, (now - age_h * 3600,) * 2)
        left.append((folder, half))
    made = backup.make(station, "daily", now_ms=NOW)
    assert not any(path.exists() for path in left[0]) and made.exists()
    assert all(path.exists() for path in left[1])  # (another may be under way just now)
