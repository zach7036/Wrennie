"""The full backup: the database, the settings and every recording in one .tar, made as it is
downloaded and read back as it is uploaded. A backup put into another station brings everything
with it; nothing in an uploaded file is trusted; and what is uploaded only takes the station's
place when Wrennie next starts."""

from __future__ import annotations

import datetime as dt
import io
import json
import os
import shutil
import tarfile
from collections import namedtuple

import pytest

from tests.conftest import signed_in
from wrennie import backup, fullbackup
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
    seed_demo(data, days=5, now_ms=NOW)  # with a few recordings
    (data.root / "secrets.json").write_text(json.dumps({"sources": {"Roof": {"password": "hunter2"}}}))
    (data.root / "media").mkdir(exist_ok=True)
    (data.root / "media" / "station-picture.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 40)
    (data.trash / "2026").mkdir(parents=True)
    (data.trash / "2026" / "gone.opus").write_bytes(b"a deleted recording, kept thirty days")
    (data.cache / "copy.mp3").parent.mkdir(parents=True, exist_ok=True)
    (data.cache / "copy.mp3").write_bytes(b"made for playing: never backed up")
    return data


def everything(data: DataDir) -> dict[str, bytes]:
    """Every recording, deleted recording and picture the station holds."""
    return {name: path.read_bytes() for name, path in fullbackup.carried(data)}


def birds(held: dict[str, bytes]) -> int:
    """How many of these are recordings of birds (those of other sounds lie apart)."""
    return sum(n.startswith("clips/") and not n.startswith("clips/sounds/") for n in held)


def count(data: DataDir, table: str = "events") -> int:
    con = connect(data.db_path)
    try:
        return con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    finally:
        con.close()


def whole(data: DataDir, **how) -> bytes:
    return b"".join(fullbackup.Outgoing(data, now_ms=NOW, **how).pieces())


def other(tmp_path, name: str = "elsewhere") -> DataDir:
    data = DataDir(tmp_path / name)
    seed_demo(data, days=2, now_ms=NOW, with_clips=False)
    return data


def test_a_full_backup_is_an_ordinary_tar_with_everything_in_it(station):
    held = everything(station)
    assert any(n.startswith("clips/") for n in held) and "trash/2026/gone.opus" in held
    assert "media/station-picture.png" in held and not any("copy.mp3" in n for n in held)

    out = fullbackup.Outgoing(station, now_ms=NOW)
    assert out.name == "wrennie-full-20260928-134100.tar"
    data = b"".join(out.pieces())
    assert not list(station.backups.glob(".full-*"))  # the database's copy is gone once it is sent

    # Any program that reads tar reads it.
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        names = tar.getnames()
        assert names[0] == "manifest.json" and names[-1] == "recordings.json"
        assert names[1:3] == ["wrennie.db", "wrennie.json"] and "secrets.json" not in names
        manifest = json.loads(tar.extractfile("manifest.json").read())
        listed = json.loads(tar.extractfile("recordings.json").read())
        assert manifest["kind"] == "full" and manifest["station"] == "Maple Lane" and not manifest["secrets"]
        assert set(listed["files"]) == set(held) == set(names[3:-1]) and listed["count"] == len(held)
        for name, body in held.items():
            assert tar.extractfile(name).read() == body
    assert count(station, "clips") == birds(held)
    # A file lying in the folder that the database knows nothing of is not the station's recording.
    (station.clips / "stray.opus").write_bytes(b"left behind by something else")
    assert "clips/stray.opus" not in everything(station)
    # Passwords go only when the station's backups are set to carry them.
    with tarfile.open(fileobj=io.BytesIO(whole(station, secrets=True))) as tar:
        assert "secrets.json" in tar.getnames()


def test_a_full_backup_put_into_another_station_brings_everything(station, tmp_path):
    data = whole(station, secrets=True)
    held, heard = everything(station), count(station)
    there = other(tmp_path)
    (there.clips / "old").mkdir(parents=True)
    (there.clips / "old" / "theirs.opus").write_bytes(b"a recording of the station being replaced")
    assert count(there) != heard

    # It arrives in pieces of any size, and is only staged: the station is as it was.
    incoming = fullbackup.Incoming(there, len(data))
    for at in range(0, len(data), 7919):
        incoming.feed(data[at : at + 7919])
    summary = incoming.finish()
    assert summary["kind"] == "full" and summary["station"] == "Maple Lane" and summary["secrets"]
    assert summary["recordings"] == birds(held)
    assert fullbackup.staged(there) == summary and count(there) != heard
    assert (there.clips / "old" / "theirs.opus").exists()

    # When Wrennie next starts, it takes the station's place: database, settings, passwords, recordings.
    (there.root / backup.PENDING).write_text(backup.FULL, encoding="utf-8")
    con, _ = open_store(there)  # (a helper process opening the store changes nothing)
    con.close()
    assert count(there) != heard and backup.pending(there) == backup.FULL
    con, _ = open_store(there, starting=True)
    con.close()
    assert count(there) == heard and everything(there) == held
    assert there.load().station_name == "Maple Lane"
    assert json.loads((there.root / "secrets.json").read_text())["sources"]["Roof"]["password"] == "hunter2"
    if os.name == "posix":  # (only the station's user can read it, however files are made here)
        assert (there.root / "secrets.json").stat().st_mode & 0o077 == 0
    assert not (there.root / fullbackup.STAGING).exists() and backup.pending(there) is None
    assert not list(there.root.glob("*.removing-*")) and not (there.clips / "old").exists()
    # What it replaced (its database and settings) is kept as a backup of its own.
    assert [b["reason"] for b in backup.listing(there)].count("restore") == 1


# -- a restore that can't be done, or is cut short -----------------------------------------------------


class PowerCut(BaseException):
    """The power goes: nothing after this runs, not even what undoes things."""


def files(data: DataDir) -> dict[str, bytes]:
    """Everything the station is: its settings, passwords, recordings and pictures as they lie
    there, and its database by what it holds."""
    out = {
        p.relative_to(data.root).as_posix(): p.read_bytes()
        for folder in (*fullbackup.FOLDERS, "wrennie.json", "secrets.json")
        for p in [data.root / folder, *(data.root / folder).rglob("*")]
        if p.is_file()
    }
    con = connect(data.db_path)
    try:
        out["wrennie.db"] = repr(
            [
                tuple(r)
                for r in con.execute("SELECT id, species_id, start_utc_ms, status FROM events ORDER BY id")
            ]
        ).encode()
    finally:
        con.close()
    return out


def without_revision(held: dict[str, bytes]) -> dict:
    settings = json.loads(held["wrennie.json"])
    settings.pop("revision")
    return {**held, "wrennie.json": settings}


def test_recordings_of_sounds_that_arent_birds_come_back_too(station, tmp_path):
    con = connect(station.db_path)
    kept = [r[0] for r in con.execute("SELECT clip_path FROM other_sounds WHERE clip_path IS NOT NULL")]
    con.close()
    heard = {path: (station.clips / path).read_bytes() for path in kept}
    assert heard  # (the demo keeps a few: a dog, an engine)
    there = other(tmp_path)
    data = whole(station)
    incoming = fullbackup.Incoming(there, len(data))
    incoming.feed(data)
    assert incoming.finish()["recordings"] == count(station, "clips")  # (birds', as it is said)
    fullbackup.apply(there, now_ms=NOW)
    assert {path: (there.clips / path).read_bytes() for path in kept} == heard


@pytest.fixture(scope="module")
def waiting(tmp_path_factory):
    """A small station with a backup staged on it, of each kind: ``waiting(kind)`` copies it afresh.
    With what it holds now, and what it is to hold."""
    top = tmp_path_factory.mktemp("waiting")
    old = DataDir(top / "old")
    seed_demo(old, days=2, now_ms=NOW)
    (old.root / "secrets.json").write_text('{"sources": {"Roof": {"password": "hunter2"}}}')
    (old.root / "media").mkdir(exist_ok=True)
    (old.root / "media" / "station-picture.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 40)
    now = DataDir(top / "now")
    seed_demo(now, days=1, now_ms=NOW - 40 * 86_400_000, with_clips=False)
    (now.clips / "old").mkdir(parents=True)
    (now.clips / "old" / "theirs.opus").write_bytes(b"a recording of the station being replaced")
    (now.root / "secrets.json").write_text('{"sources": {}}')
    (now.trash / "x").mkdir(parents=True)
    (now.trash / "x" / "gone.opus").write_bytes(b"deleted")
    kinds = {}
    ordinary = backup.make(old, "manual", secrets=True, now_ms=NOW)
    for kind in ("ordinary", "full"):
        data = DataDir(top / kind)
        shutil.copytree(now.root, data.root)
        if kind == "full":
            incoming = fullbackup.Incoming(data)
            incoming.feed(whole(old, secrets=True))
            incoming.finish()
            backup.mark(data, backup.FULL)
            held = files(old)  # (what a full backup carries of it)
            after = {
                **everything(old),
                **{k: held[k] for k in ("wrennie.db", "wrennie.json", "secrets.json")},
            }
        else:
            data.backups.mkdir(parents=True, exist_ok=True)
            shutil.copy(ordinary, data.backups / ordinary.name)
            backup.stage(data, ordinary.name)
            after = {
                **files(data),
                **{k: files(old)[k] for k in ("wrennie.db", "wrennie.json", "secrets.json")},
            }
        kinds[kind] = (data, files(data), without_revision(after))
    copies = iter(range(1000))

    def fresh(kind: str):
        data, before, after = kinds[kind]
        copy = DataDir(top / f"{kind}-{next(copies)}")
        shutil.copytree(data.root, copy.root)
        return copy, before, after

    return fresh


def start(data: DataDir) -> str | None:
    """What Wrennie does first when it starts."""
    return backup.apply_staged(data)


def tidy(data: DataDir) -> bool:
    return not list(data.root.glob("*.removing-*")) and not list(data.root.glob("*.new"))


def breaking(monkeypatch, nth: int, how: BaseException) -> list:
    """The ``nth`` file moved by a restore can't be moved. Returns the moves made, as they are made."""
    real, moves = os.rename, []

    def rename(a, b):
        if len(moves) == nth:
            moves.append(None)
            raise how
        moves.append((a, b))
        return real(a, b)

    monkeypatch.setattr(backup.os, "rename", rename)
    return moves


@pytest.mark.parametrize("kind", ["ordinary", "full"])
def test_a_restore_that_fails_at_any_step_leaves_the_station_as_it_was(waiting, monkeypatch, kind):
    for nth in range(40):
        data, before, after = waiting(kind)
        with monkeypatch.context() as patch:
            moves = breaking(patch, nth, OSError(16, "Device or resource busy"))
            done = start(data)
        if len(moves) <= nth:  # every step has failed once by now, and this time none did
            assert done and without_revision(files(data)) == after and backup.problem(data) is None
            break
        assert done is None and files(data) == before and tidy(data), f"step {nth}"
        assert "Device or resource busy" in backup.problem(data)["message"]
        assert start(data) is None and files(data) == before  # not tried again by itself, however often
        backup.again(data)
        assert backup.problem(data) is None and start(data)
        assert without_revision(files(data)) == after and tidy(data), f"step {nth}, tried again"
        assert backup.pending(data) is None and not (data.root / fullbackup.STAGING).exists()
    assert nth >= (6 if kind == "ordinary" else 9)


@pytest.mark.parametrize("kind", ["ordinary", "full"])
def test_a_power_cut_at_any_step_is_finished_at_the_next_start(waiting, monkeypatch, kind):
    for nth in range(40):
        data, _before, after = waiting(kind)
        with monkeypatch.context() as patch:
            moves = breaking(patch, nth, PowerCut())
            patch.setattr(backup._Swap, "undo", lambda self: None)
            try:
                start(data)
            except PowerCut:
                pass
        if len(moves) <= nth:
            break
        assert start(data), f"step {nth}"
        assert without_revision(files(data)) == after and tidy(data), f"step {nth}"
        assert backup.pending(data) is None and backup.problem(data) is None
        # What it replaced was kept once, before anything was moved: never a half-restored station.
        assert [b["reason"] for b in backup.listing(data)].count("restore") == 1
    assert nth >= (6 if kind == "ordinary" else 9)


def test_without_room_the_station_starts_and_what_was_sent_is_kept(waiting, monkeypatch):
    data, before, after = waiting("full")
    usage = namedtuple("usage", "total used free")
    with monkeypatch.context() as patch:
        patch.setattr(backup.shutil, "disk_usage", lambda _p: usage(10**9, 10**9 - 10**6, 10**6))
        con, _ = open_store(data, starting=True)  # (it used to end here, with the upload deleted next time)
        con.close()
        assert files(data) == before
        app = create_app(data, clock=lambda: NOW, run_jobs=False)
        admin, member = signed_in(app, data), signed_in(app, data, "member")
        said = admin.get("/api/v2/backups").json()
        assert said["restore_pending"] is None and "Not enough space" in said["restore_problem"]["message"]
        assert said["restore_problem"]["name"] == "full" and said["restore_full"]["station"] == "Maple Lane"
        assert member.post("/api/v2/backups/restore/again").status_code == 403
        refused = admin.post("/api/v2/backups/restore/again")
        assert refused.status_code == 422 and "isn’t room on the station" in refused.json()["detail"]
        assert backup.problem(data) and fullbackup.staged(data)
    # Room made: tried again, at the next start, and what the station is by then is what is kept.
    assert admin.post("/api/v2/backups/restore/again").json() == {"staged": "full"}
    said = admin.get("/api/v2/backups").json()
    assert said["restore_problem"] is None and said["restore_pending"] == "full" and said["restore_full"]
    assert admin.post("/api/v2/backups/restore/again").status_code == 422  # nothing more to try


def test_a_restore_that_couldnt_be_done_can_be_let_go(waiting, monkeypatch):
    data, before, _after = waiting("full")
    with monkeypatch.context() as patch:
        breaking(patch, 0, OSError(5, "Input/output error"))
        start(data)
    assert backup.problem(data) and fullbackup.staged(data)
    backup.cancel(data)
    assert backup.problem(data) is None and not (data.root / fullbackup.STAGING).exists()
    assert start(data) is None and files(data) == before


def test_with_no_room_even_for_a_word_the_restore_is_still_known(waiting, monkeypatch):
    data, before, _after = waiting("full")

    def full(self, *_args, **_kwargs):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(backup.Path, "write_text", full)
        assert start(data) is None
    assert files(data) == before and backup.pending(data) is None
    assert backup.problem(data) == {"name": "full", "message": None, "at_utc_ms": None}
    assert start(data) is None and fullbackup.staged(data)  # kept until its owner says


def test_the_room_a_restore_takes_is_asked_for_before_it_is_waited_for(waiting, monkeypatch):
    data, *_ = waiting("ordinary")
    name = backup.pending(data)
    backup.cancel(data)
    size = data.db_path.stat().st_size
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(
        backup.shutil, "disk_usage", lambda _p: usage(10**9, 0, int(size * 1.3) + backup.SPARE - 1)
    )
    with pytest.raises(backup.BackupError, match="There isn’t room on the station to restore that"):
        backup.stage(data, name)
    assert backup.pending(data) is None
    # A full backup's room is asked about before it is sent, with what comes on top of its own size.
    with pytest.raises(backup.BackupError, match="Not enough space for that backup"):
        fullbackup.Incoming(data, 1000)


def test_nothing_in_an_uploaded_file_is_trusted(station, tmp_path):
    good = whole(station)

    def refused(data: bytes, said: str, where: str = "anywhere") -> None:
        there = other(tmp_path, where)
        incoming = fullbackup.Incoming(there, len(data))
        with pytest.raises(backup.BackupError, match=said):
            incoming.feed(data)
            incoming.finish()
        incoming.discard()
        assert not (there.root / fullbackup.STAGING).exists()
        assert not list(tmp_path.glob("escaped*")) and not list(there.root.parent.glob("escaped*"))

    def tar_of(members: list[tuple[str, bytes]], link: str | None = None) -> bytes:
        """A tar of plain files, and after them (if asked) a link out of the station's folder."""
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w", format=tarfile.GNU_FORMAT) as tar:
            for name, body in members:
                info = tarfile.TarInfo(name)
                info.size = len(body)
                tar.addfile(info, io.BytesIO(body))
            if link:
                info = tarfile.TarInfo(link)
                info.type = tarfile.SYMTYPE
                info.linkname = "/etc/passwd"
                tar.addfile(info)
        return out.getvalue()

    manifest = json.dumps({"kind": "full", "schema": 1, "files": {}}).encode()
    # Not a backup at all; a backup that doesn't begin with its manifest; one cut short.
    refused(b"just some bytes that are not a tar at all" * 40, "isn’t a full backup", "a")
    refused(tar_of([("wrennie.db", b"x")]), "doesn’t begin with its manifest", "b")
    refused(good[: len(good) // 2], "whole file didn’t arrive", "c")
    # A file that would land outside the staging folder, by any spelling; a link; an unknown name.
    for n, name in enumerate(
        ("../escaped.txt", "clips/../../escaped.txt", "/escaped.txt", "clips\\..\\escaped", "notes.txt")
    ):
        refused(
            tar_of([("manifest.json", manifest), (name, b"gotcha")]), "holds something it shouldn’t", f"d{n}"
        )
    refused(tar_of([("manifest.json", manifest)], link="clips/link"), "holds something it shouldn’t", "e")
    # One byte of a recording changed on the way.
    with tarfile.open(fileobj=io.BytesIO(good)) as tar:
        victim = next(m for m in tar.getmembers() if m.name.startswith("clips/") and m.size > 10)
    spoiled = bytearray(good)
    spoiled[victim.offset_data + 5] ^= 0xFF
    refused(bytes(spoiled), "is damaged", "f")
    # A backup from a newer Wrennie than this one.
    with tarfile.open(fileobj=io.BytesIO(good)) as tar:
        first = tar.getmember("manifest.json")
        newer = json.loads(tar.extractfile(first).read())
    newer["schema"] = 9999
    body = json.dumps(newer, indent=2).encode()
    rest = good[first.offset_data + (first.size + 511) // 512 * 512 :]
    refused(fullbackup._member("manifest.json", body, 0) + rest, "newer version of Wrennie", "g")
    # And there must be room for it.
    there = other(tmp_path, "h")
    with pytest.raises(backup.BackupError, match="Not enough space"):
        fullbackup.Incoming(there, 10**15)


def test_a_station_with_very_many_recordings_can_be_put_back(station, tmp_path, monkeypatch):
    """The list of recordings has a limit of its own: held to a manifest's four megabytes, a backup of
    more than 32,500 could be made, and was refused at the end of the way back."""
    assert fullbackup.LISTED >= 1_000_000 * 130  # (what a million recordings take in it)
    data = whole(station)
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        manifest, listed = (tar.getmember(n).size for n in ("manifest.json", "recordings.json"))
    assert listed > manifest
    monkeypatch.setattr(fullbackup, "SMALL", manifest)  # the list is over the manifest's limit...
    back = fullbackup.Incoming(other(tmp_path))
    back.feed(data)
    assert back.finish()["kind"] == "full"
    monkeypatch.setattr(fullbackup, "LISTED", listed - 1)  # ...and its own is kept to
    with pytest.raises(fullbackup.BackupError):
        fullbackup.Incoming(other(tmp_path, "third")).feed(data)


def test_the_app_downloads_a_full_backup_and_takes_one_back(station, tmp_path):
    app = create_app(station, clock=lambda: NOW, run_jobs=False)
    admin, member = signed_in(app, station), signed_in(app, station, "member")
    listing = admin.get("/api/v2/backups").json()
    assert (
        listing["full"]["recordings"] > 0 and listing["full"]["bytes"] > 0 and listing["restore_full"] is None
    )
    assert member.get("/api/v2/backups/full.tar").status_code == 403
    sent = admin.get("/api/v2/backups/full.tar")
    assert sent.status_code == 200 and sent.headers["content-type"] == "application/x-tar"
    assert 'filename="wrennie-full-' in sent.headers["content-disposition"]
    held, heard = everything(station), count(station)

    # Into another station, through its app.
    there = other(tmp_path)
    app2 = create_app(there, clock=lambda: NOW, run_jobs=False)
    admin2, member2 = signed_in(app2, there), signed_in(app2, there, "member")
    assert member2.post("/api/v2/backups/upload", content=sent.content).status_code == 403
    refused = admin2.post("/api/v2/backups/upload", content=sent.content[:5000])
    assert refused.status_code == 422 and "whole file didn’t arrive" in refused.json()["detail"]
    assert admin2.get("/api/v2/backups").json()["restore_pending"] is None
    taken = admin2.post("/api/v2/backups/upload", content=sent.content).json()
    assert taken["staged"]["kind"] == "full" and "will be replaced" in taken["message"]
    listing = admin2.get("/api/v2/backups").json()
    assert listing["restore_pending"] == "full" and listing["restore_full"]["station"] == "Maple Lane"
    assert listing["restore_full"]["recordings"] == birds(held)
    assert "restore_staged" in [e["action"] for e in admin2.get("/api/v2/audit").json()["items"]]

    # Thought better of: nothing is restored, and the staged files are gone.
    assert admin2.delete("/api/v2/backups/restore").json() == {"staged": None}
    assert not (there.root / fullbackup.STAGING).exists()
    con, _ = open_store(there, starting=True)
    con.close()
    assert count(there) != heard

    # One of the station's ordinary backups can be sent the same way.
    ordinary = backup.make(station, "manual", now_ms=NOW)
    taken = admin2.post("/api/v2/backups/upload", content=ordinary.read_bytes()).json()
    assert taken["staged"]["kind"] == "backup" and backup.NAME.match(taken["staged"]["name"])
    assert "wrennie-upload-" in taken["staged"]["name"] and "kept as a backup of its own" in taken["message"]
    assert admin2.get("/api/v2/backups").json()["restore_pending"] == taken["staged"]["name"]
    assert admin2.post("/api/v2/backups/upload", content=b"\x1f\x8b not really gzip").status_code == 422
    assert not list(there.backups.glob(".upload*"))
    # (the refused file took the staged one's place in line: nothing is waiting now)
    assert admin2.get("/api/v2/backups").json()["restore_pending"] is None


def test_a_backup_from_a_newer_wrennie_is_refused(station, tmp_path):
    made = backup.make(station, "manual", now_ms=NOW)
    newer = tmp_path / "wrennie-manual-20260928-000000.tar.gz"
    with tarfile.open(made, "r:gz") as src, tarfile.open(newer, "w:gz") as dst:
        for m in src.getmembers():
            body = src.extractfile(m).read()
            if m.name == "manifest.json":
                manifest = json.loads(body)
                manifest["schema"] = 9999
                body = json.dumps(manifest).encode()
                m.size = len(body)
            dst.addfile(m, io.BytesIO(body))
    with pytest.raises(backup.BackupError, match="newer version of Wrennie"):
        backup.check(newer, station)
