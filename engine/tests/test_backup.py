"""Backups: a consistent copy with a checked manifest, kept in sensible numbers, refused when the
disk is short, restored only after every check passes (keeping what it replaces), and a restore
asked for from the app done at the next start."""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import os
import tarfile
import time
from collections import namedtuple

import pytest

from tests.conftest import signed_in
from wrennie import backup, checkup, cli
from wrennie.api import create_app
from wrennie.config import SecretStore
from wrennie.demo import seed_demo
from wrennie.notify import channels, delivery
from wrennie.notify.targets import Targets
from wrennie.runtime import open_store
from wrennie.settings import DataDir, Source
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


def spoil(data: DataDir, how: str) -> None:
    """Damage the station's database as a failing memory card does: a part of it, or its beginning."""
    with contextlib.closing(connect(data.db_path)) as con:
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    with open(data.db_path, "r+b") as fh:
        if how == "beginning":
            fh.write(b"\x00" * 4096)
        else:
            fh.seek(data.db_path.stat().st_size // 3)
            fh.write(b"\xa5" * 400_000)


@pytest.mark.parametrize("how", ["part", "beginning"])
@pytest.mark.parametrize("by", ["app", "command"])
def test_a_backup_takes_the_place_of_a_damaged_database(station, how, by, capsys):
    path = backup.make(station, "daily")
    had = events(station)
    spoil(station, how)
    damaged = station.db_path.read_bytes()
    with pytest.raises(backup.BackupError, match="Wrennie’s database is damaged"):
        backup.make(station, "update")
    assert backup.running(station) is False
    if by == "command":
        assert cli.main(["backup", "restore", path.name, "--yes", "--data", str(station.root)]) == 0
        assert "kept in wrennie-damaged.db." in capsys.readouterr().out
    else:
        backup.mark(station, path.name)
    con, _ = open_store(station, starting=True)  # Wrennie comes up on what was restored
    con.close()
    assert backup.problem(station) is None and events(station) == had
    kept = station.backups / backup.DAMAGED
    assert kept.read_bytes() == damaged  # (for someone who can mend it)
    backup.prune(station)
    assert kept.exists()
    os.utime(kept, (time.time() - 31 * 86400,) * 2)
    backup.prune(station)
    assert not kept.exists()


def test_who_has_a_damaged_database_open_is_asked_of_the_system(tmp_path):
    database = tmp_path / "wrennie.db"
    database.write_bytes(b"")
    fds = tmp_path / "proc" / "77" / "fd"
    fds.mkdir(parents=True)
    assert not backup._held_open(database, tmp_path / "proc")
    try:
        (fds / "9").symlink_to(database)
    except OSError:
        pytest.skip("no links here without being an administrator")
    assert backup._held_open(database, tmp_path / "proc")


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


def test_a_backup_to_be_restored_is_never_tidied_away(station):
    day = 86_400_000
    made = [backup.make(station, "daily", now_ms=NOW + i * day) for i in range(3)]
    backup.stage(station, made[0].name)  # for the next start, and three more nights go by before it
    for i in range(3, 6):
        backup.make(station, "daily", now_ms=NOW + i * day)
    assert made[0].exists() and not made[1].exists()
    # One that couldn't be restored can be asked for again, so it stays too.
    (station.root / backup.PENDING).unlink()
    (station.root / backup.PROBLEM).write_text(json.dumps({"name": made[0].name}), encoding="utf-8")
    backup.make(station, "daily", now_ms=NOW + 6 * day)
    assert made[0].exists() and backup.again(station) == made[0].name
    # Once it isn't wanted any more it goes like the others.
    backup.cancel(station)
    backup.make(station, "daily", now_ms=NOW + 7 * day)
    assert not made[0].exists() and len(list(station.backups.glob("*-daily-*"))) == 3


@pytest.mark.parametrize("reason", sorted(backup.KEEP))
def test_the_oldest_backup_of_every_kind_can_be_restored(station, reason):
    """Restoring makes a backup of what it replaces, and the tidying after that once removed the
    older of the two made that way: the very one being restored."""
    before = events(station)
    made = [backup.make(station, reason, now_ms=NOW + i * 1000) for i in range(backup.KEEP[reason])]
    con = connect(station.db_path)
    con.execute("DELETE FROM events")
    con.close()
    assert backup.restore(station, made[0], now_ms=NOW + 99_000) is not None
    assert events(station) == before and made[0].exists()


def test_settings_saved_while_a_backup_is_made_leave_it_whole(station, monkeypatch):
    settings = station.load()
    name, real = settings.station_name, backup._sha256

    def then_saved(path):
        digest = real(path)
        settings.station_name = f"{settings.station_name}, renamed"
        station.save(settings)
        (station.root / "secrets.json").write_text(json.dumps({"changed": settings.station_name}))
        return digest

    monkeypatch.setattr(backup, "_sha256", then_saved)
    made = backup.make(station, "manual", secrets=True)
    assert backup.check(made, station)["station"] == name  # as it was when it was begun
    with tarfile.open(made) as tar:
        assert json.loads(tar.extractfile("wrennie.json").read())["station_name"] == name
        assert "Roof" in json.loads(tar.extractfile("secrets.json").read())["sources"]
        if os.name == "posix":  # passwords are as private in it as they are beside it
            assert (
                tar.getmember("secrets.json").mode == (station.root / "secrets.json").stat().st_mode & 0o777
            )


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


# -- passwords, when a backup has none of its own ----------------------------------------------------


def _with_passwords(data: DataDir, now_ms: int = NOW) -> dict:
    """A station with a camera, two streams, Home Assistant and three places alerts go to, each with
    its password. Returns what it keeps for them."""
    settings = data.load()
    settings.sources = [
        Source(name="Roof", kind="stream", url="rtsp://roof.local/audio"),
        Source(name="Pond", kind="stream", url="rtsp://pond.local/audio"),
    ]
    settings.front_page.camera_url = "http://porch.local/still.jpg"
    settings.home_assistant.url = "http://homeassistant.local:8123"
    data.save(settings)
    store = SecretStore(data.root)
    store.save(
        {
            "sources": {n: {"username": "cam", "password": f"{n} password"} for n in ("Roof", "Pond")},
            "camera": {"username": "cam", "password": "porch password"},
            "home_assistant": {"token": "a token"},
            "vapid": {"private": "a key", "public": "its other half"},
            "listening": {"hash": "of a key", "made_utc_ms": now_ms},
        }
    )
    con = connect(data.db_path)
    try:
        con.execute("DELETE FROM notify_targets")
        places = Targets(con, store)
        mail = {"address": "me@example.com", "host": "smtp.example.com", "port": 465}
        places.add("email", "Me", now_ms=now_ms, config=mail, secret={"password": "app password"})
        places.add("webhook", "Lights", now_ms=now_ms + 1, secret={"url": "http://home.local/hook"})
        places.add("apprise", "Chat", now_ms=now_ms + 2, secret={"urls": "json://chat.local/room"})
    finally:
        con.close()
    return store.load()


def test_a_backup_without_passwords_keeps_the_stations_own_where_nothing_changed(station):
    held = _with_passwords(station)
    made = backup.make(station, "manual")
    assert backup.has_passwords(made) is False
    con = connect(station.db_path)
    con.execute("DELETE FROM events")
    con.close()
    before = backup.restore(station, made, now_ms=NOW + 5000)
    assert SecretStore(station.root).load() == held and events(station)
    assert backup.has_passwords(before) is True  # what is kept of the station before has them all


def test_a_password_stays_only_with_what_it_was_typed_in_for(station):
    held = _with_passwords(station)
    made = backup.make(station, "manual")
    # Since then: another place took the last one's number, the mail server changed, a camera was put
    # somewhere else under its old name, and Home Assistant moved.
    store = SecretStore(station.root)
    con = connect(station.db_path)
    try:
        places = Targets(con, store)
        email, webhook, chat = (t.id for t in places.all())
        places.remove(chat)
        new = places.add("apprise", "Someone else", now_ms=NOW + 9000, secret={"urls": "json://other.local"})
        assert new == chat  # (a number is used again)
        places.update(email, {"config": {"host": "smtp.elsewhere.com"}, "secret": {"password": "another"}})
    finally:
        con.close()
    settings = station.load()
    settings.sources[1].url = "rtsp://barn.local/audio"
    settings.home_assistant.url = "http://elsewhere.local:8123"
    station.save(settings)

    backup.restore(station, made, now_ms=NOW + 20_000)
    after = store.load()
    assert set(after["targets"]) == {str(webhook)}
    assert after["targets"][str(webhook)] == held["targets"][str(webhook)]
    assert set(after["sources"]) == {"Roof"} and "home_assistant" not in after
    # Its own keys, and a camera that is where it was, are as they were.
    assert all(after[name] == held[name] for name in ("vapid", "listening", "camera"))
    if os.name == "posix":
        assert store.path.stat().st_mode & 0o077 == 0
    # What it lost is asked for again: nothing is sent there, and the page and the check-up say so.
    con = connect(station.db_path)
    try:
        set_up = {t.name: t.set_up for t in Targets(con, store).all()}
        assert set_up == {"Me": False, "Lights": True, "Chat": False}
        said = checkup._alerts(con, NOW, station)
        assert said["state"] == "look" and said["text"].startswith("Me, Chat: the station doesn’t have")
        con.execute(
            "INSERT INTO outbox (target_id, kind, payload, created_utc_ms, expires_utc_ms, next_attempt_utc_ms, "
            "dedupe_key) SELECT id, 'summary', '{}', ?, ?, ?, 'a' || id FROM notify_targets",
            (NOW, NOW + 3_600_000, NOW),
        )
        sent = []
        delivery.deliver(
            con,
            Targets(con, store).all(),
            NOW,
            zone("America/Chicago"),
            lambda target, *_: sent.append(target.name),
        )
        assert sent == ["Lights"]
        chat_place = Targets(con, store).get(chat)
        with pytest.raises(channels.ChannelError, match="Remove it, then add it again"):
            delivery.send_test(station, chat_place, "Maple Lane", zone("America/Chicago"))
    finally:
        con.close()


def test_another_stations_backup_gets_none_of_this_ones_passwords(station, tmp_path):
    _with_passwords(station)
    made = backup.make(station, "manual")
    there = DataDir(tmp_path / "elsewhere")
    seed_demo(there, days=2, now_ms=NOW - 90 * 86_400_000, with_clips=False)
    held = _with_passwords(there, NOW - 90 * 86_400_000)
    settings = there.load()  # (cameras of the same names, at addresses of its own)
    for source in settings.sources:
        source.url = source.url.replace(".local", ".there")
    settings.front_page.camera_url = "http://porch.there/still.jpg"
    settings.home_assistant.url = "http://assistant.there:8123"
    there.save(settings)
    (there.backups).mkdir(exist_ok=True)
    before = backup.restore(there, made, now_ms=NOW)
    assert there.load().sources[0].url == "rtsp://roof.local/audio"
    assert SecretStore(there.root).load() == {}
    # Its own station's things come back with its own data.
    backup.restore(there, before, now_ms=NOW + 5000)
    assert SecretStore(there.root).load() == held


def test_each_backup_says_whether_it_contains_passwords(station):
    plain = backup.make(station, "daily", now_ms=NOW)
    full = backup.make(station, "update", secrets=True, now_ms=NOW + 1000)
    copy = station.backups / "wrennie-v12-1790000000000.db"
    copy.write_bytes(b"a copy of the database alone")
    odd = station.backups / "wrennie-upload-20260928-000000.tar.gz"
    odd.write_bytes(b"\x1f\x8b not really gzip")
    assert [backup.has_passwords(p) for p in (plain, full, copy, odd)] == [False, True, False, None]
    app = create_app(station, clock=lambda: NOW, run_jobs=False)
    items = signed_in(app, station).get("/api/v2/backups").json()["items"]
    assert {i["name"]: i["passwords"] for i in items} == {
        plain.name: False, full.name: True, copy.name: False, odd.name: None,
    }  # fmt: skip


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
