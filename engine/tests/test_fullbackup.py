"""The full backup: the database, the settings and every recording in one .tar, made as it is
downloaded and read back as it is uploaded. A backup put into another station brings everything
with it; nothing in an uploaded file is trusted; and what is uploaded only takes the station's
place when someone has seen what it holds and said so, and Wrennie next starts."""

from __future__ import annotations

import asyncio
import datetime as dt
import io
import json
import os
import shutil
import sqlite3
import tarfile
import time
from collections import namedtuple
from pathlib import Path

import pytest

from tests.conftest import signed_in
from wrennie import backup, cli, fullbackup, startover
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
    con = connect(data.db_path)
    con.execute(
        "INSERT INTO deleted_recordings (event_id, species_id, deleted_utc_ms, path, codec, sample_rate, "
        "duration_ms, bytes, start_offset_ms, created_utc_ms) "
        "SELECT id, species_id, ?, '2026/gone.opus', 'opus', 48000, 6000, 37, 0, ? FROM events LIMIT 1",
        (NOW, NOW),
    )
    con.close()
    (data.cache / "copy.mp3").parent.mkdir(parents=True, exist_ok=True)
    (data.cache / "copy.mp3").write_bytes(b"made for playing: never backed up")
    return data


def everything(data: DataDir) -> dict[str, bytes]:
    """Every recording, deleted recording and picture the station holds."""
    return {name: path.read_bytes() for name, path in fullbackup.carried(data)}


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
    birds = {n for n in held if n.startswith("clips/") and not n.startswith("clips/sounds/")}
    assert count(station, "clips") == len(birds)
    # Recordings of other sounds go with it: found in their folder here, not by what the backup says.
    sounds = {p.relative_to(station.root).as_posix() for p in (station.clips / "sounds").rglob("*.*")}
    assert sounds and sounds == {n for n in held if n.startswith("clips/sounds/")}
    # A file lying in the folder that the database knows nothing of is not the station's recording.
    (station.clips / "stray.opus").write_bytes(b"left behind by something else")
    assert "clips/stray.opus" not in everything(station)
    # Nor is one in the trash that Recently deleted knows nothing of.
    (station.trash / "stray.opus").write_bytes(b"removed for good, as far as anyone can see")
    assert "trash/stray.opus" not in everything(station) and "trash/2026/gone.opus" in everything(station)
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
    assert summary["recordings"] == sum(n.startswith("clips/") for n in held)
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
    assert not (there.root / fullbackup.STAGING).exists() and backup.pending(there) is None
    assert not list(there.root.glob("*.removing-*")) and not (there.clips / "old").exists()
    # What it replaced (its database and settings) is kept as a backup of its own.
    assert [b["reason"] for b in backup.listing(there)].count("restore") == 1


def test_settings_saved_while_a_full_backup_downloads_leave_it_whole(station, tmp_path):
    out = fullbackup.Outgoing(station, secrets=True, now_ms=NOW)
    settings = station.load()
    settings.station_name = "Renamed meanwhile"
    station.save(settings)
    (station.root / "secrets.json").write_text("{}")
    there = other(tmp_path)
    fullbackup.read_all(there, io.BytesIO(b"".join(out.pieces())))
    fullbackup.apply(there)
    assert there.load().station_name == "Maple Lane"
    assert json.loads((there.root / "secrets.json").read_text())["sources"]["Roof"]["password"] == "hunter2"
    assert not list(station.backups.glob(".full-*"))


def test_the_page_counts_what_a_full_backup_holds_and_what_it_leaves_out(station):
    held = sum(n.startswith("clips/") for n in everything(station))
    size = sum(len(body) for n, body in everything(station).items() if n.startswith("clips/"))
    con = connect(station.db_path)
    try:
        assert fullbackup.recordings(con) == {
            "recordings": held, "bytes": size, "linked": 0, "linked_bytes": 0,
        }  # fmt: skip
        # Two of them only play from the folder of the BirdNET-Pi they came from.
        con.execute("UPDATE clips SET external = 1, bytes = 1000 WHERE id IN (SELECT id FROM clips LIMIT 2)")
        now = fullbackup.recordings(con)
        assert (now["recordings"], now["linked"], now["linked_bytes"]) == (held - 2, 2, 2000)
    finally:
        con.close()
    assert sum(n.startswith("clips/") for n in everything(station)) == held - 2
    full = signed_in(create_app(station, clock=lambda: NOW, run_jobs=False), station).get("/api/v2/backups")
    assert (full.json()["full"]["recordings"], full.json()["full"]["linked"]) == (held - 2, 2)


# -- a restore that can't be done, or is cut short -----------------------------------------------------


KINDS = ["ordinary", "full", "ordinary, without passwords", "full, without passwords"]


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
    (now.root / "secrets.json").write_text(
        json.dumps(
            {"sources": {"Roof": {"password": "its own"}}, "targets": {"1": {"url": "http://its.own"}}}
        )
    )
    (now.trash / "x").mkdir(parents=True)
    (now.trash / "x" / "gone.opus").write_bytes(b"deleted")
    kinds = {}
    for kind in KINDS:
        data = DataDir(top / kind)
        shutil.copytree(now.root, data.root)
        has = not kind.endswith("without passwords")
        if kind.startswith("full"):
            incoming = fullbackup.Incoming(data)
            incoming.feed(whole(old, secrets=has))
            incoming.finish()
            backup.mark(data, backup.FULL)
            held = files(old)  # (what a full backup carries of it)
            after = {
                **everything(old),
                **{k: held[k] for k in ("wrennie.db", "wrennie.json", "secrets.json")},
            }
        else:
            data.backups.mkdir(parents=True, exist_ok=True)
            ordinary = backup.make(old, "manual", secrets=has, now_ms=NOW)
            shutil.move(ordinary, data.backups / ordinary.name)
            backup.stage(data, ordinary.name)
            after = {
                **files(data),
                **{k: files(old)[k] for k in ("wrennie.db", "wrennie.json", "secrets.json")},
            }
        if not has:  # (none of what this station has belongs to anything in that one's backup)
            after["secrets.json"] = f"{{}}{os.linesep}".encode()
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
    real_over = backup._Swap.over

    def over(self, new, at):  # (the passwords that still fit, put in place of the ones there are)
        if len(moves) == nth:
            moves.append(None)
            raise how
        moves.append((new, at))
        return real_over(self, new, at)

    def rename(a, b):
        if len(moves) == nth:
            moves.append(None)
            raise how
        moves.append((a, b))
        return real(a, b)

    monkeypatch.setattr(backup.os, "rename", rename)
    monkeypatch.setattr(backup._Swap, "over", over)
    return moves


@pytest.mark.parametrize("kind", KINDS)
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
    assert nth >= (4 if kind.startswith("ordinary") else 7)


@pytest.mark.parametrize("kind", KINDS)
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
        time.sleep(0.02)  # (no computer is off and on again within one tick of Windows' clock)
        assert start(data), f"step {nth}"
        assert without_revision(files(data)) == after and tidy(data), f"step {nth}"
        assert backup.pending(data) is None and backup.problem(data) is None
        # What it replaced was kept once, before anything was moved: never a half-restored station.
        assert [b["reason"] for b in backup.listing(data)].count("restore") == 1
    assert nth >= (4 if kind.startswith("ordinary") else 7)


def test_a_power_cut_in_the_middle_of_putting_passwords_away(waiting, monkeypatch):
    """Between copying the station's passwords aside and putting the ones that fit in their place."""
    data, _before, after = waiting("full, without passwords")
    real = os.replace

    def cut(a, b):
        if str(b).endswith("secrets.json") and "passwords" in str(a):
            raise PowerCut
        return real(a, b)

    with monkeypatch.context() as patch:
        patch.setattr(backup.os, "replace", cut)
        patch.setattr(backup._Swap, "undo", lambda self: None)
        with pytest.raises(PowerCut):
            start(data)
    assert json.loads((data.root / "secrets.json").read_text())["targets"]  # (still there, whole)
    assert start(data) and without_revision(files(data)) == after and tidy(data)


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
        assert (
            refused.status_code == 422
            and "Not enough space to restore that backup" in refused.json()["detail"]
        )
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
    with pytest.raises(backup.BackupError, match="Not enough space to restore that backup"):
        backup.stage(data, name)
    assert backup.pending(data) is None
    # A full backup's room is asked about before it is sent, with what comes on top of its own size.
    with pytest.raises(backup.BackupError, match="Not enough space for that backup"):
        fullbackup.Incoming(data, 1000)


# -- recordings a backup couldn't take -----------------------------------------------------------------


def _missing(data: bytes) -> list[str]:
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        return json.loads(tar.extractfile("recordings.json").read())["missing"]


def test_a_recording_that_couldnt_go_in_is_listed_and_said_before_restoring(
    station, tmp_path, monkeypatch, capsys
):
    birds = sorted(n for n in everything(station) if n.startswith("clips/"))
    gone, short, bad, *rest = birds
    held = everything(station)
    assert _missing(whole(station)) == []
    (station.root / gone).unlink()  # one is gone,
    real_open = open

    class Spoiled(io.BytesIO):
        """A file that ends early, or whose second read fails, as one on a worn SD card does."""

        def __init__(self, body: bytes, name: str) -> None:
            super().__init__(body[: len(body) // 2] if name == short else body)
            self.name_, self.reads = name, 0
            self.file = real_open(station.root / name, "rb")

        def fileno(self):
            return self.file.fileno()

        def read(self, n=-1):
            self.reads += 1
            if self.name_ == bad and self.reads > 1:
                raise OSError(5, "Input/output error")
            return super().read(min(n, 100))

        def close(self):
            self.file.close()
            super().close()

    def opening(path, mode="r", *args, **kwargs):
        name = (
            Path(path).relative_to(station.root).as_posix() if Path(path).is_relative_to(station.root) else ""
        )
        if name in (short, bad) and mode == "rb":  # one is shorter than it said, and one can't be read
            return Spoiled(held[name], name)
        return real_open(path, mode, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(fullbackup, "open", opening, raising=False)
        data = whole(station)
    assert sorted(_missing(data)) == sorted(
        [gone, short, bad]
    )  # the backup is made all the same, and says so

    there = other(tmp_path)
    incoming = fullbackup.Incoming(there)
    incoming.feed(data)
    summary = incoming.finish()
    assert summary["missing"] == 3 and summary["recordings"] == len(rest) and summary["linked"] == 0
    assert fullbackup.shortfall(summary)[0] == (
        "3 recordings are missing from this backup. Their detections are in it."
    )
    # From the command line it is said before anything is replaced, and there is a way out.
    file = tmp_path / "full.tar"
    file.write_bytes(data)
    heard = count(there)
    monkeypatch.setattr("builtins.input", lambda _q: "n")
    assert cli._restore_everything(there, file, False) == 1 and count(there) == heard
    assert "3 recordings are missing from this backup." in capsys.readouterr().out
    # Restored all the same, when that is wanted: every other recording, every detection, and no file
    # of zeros in place of a recording that couldn't be read.
    fullbackup.read_all(there, io.BytesIO(data))
    fullbackup.apply(there)
    assert count(there) == count(station) and count(there, "clips") == count(station, "clips")
    assert all((there.root / n).read_bytes() == held[n] for n in rest)
    assert not any((there.root / n).exists() for n in (gone, short, bad))


def test_a_backup_that_says_nothing_of_missing_recordings_is_found_out(station, tmp_path):
    """One made before backups listed them: its own database says what should be there. And recordings
    only linked from a BirdNET-Pi are missing where that BirdNET-Pi isn't."""
    birds = sorted(n for n in everything(station) if n.startswith("clips/") and "sounds" not in n)
    here = tmp_path / "BirdSongs" / "kept.wav"
    here.parent.mkdir()
    here.write_bytes(b"a recording BirdNET-Pi keeps")
    con = connect(station.db_path)
    con.execute("UPDATE clips SET external = 1, path = ? WHERE path = ?", (str(here), birds[0][6:]))
    con.execute("UPDATE clips SET external = 1, path = '/home/pi/x.wav' WHERE path = ?", (birds[1][6:],))
    con.close()
    (station.root / birds[2]).unlink()
    out = io.BytesIO()
    with (
        tarfile.open(fileobj=io.BytesIO(whole(station))) as old,
        tarfile.open(fileobj=out, mode="w", format=tarfile.GNU_FORMAT) as new,
    ):
        for member in old.getmembers():
            body = old.extractfile(member).read()
            if member.name == "recordings.json":
                told = json.loads(body)
                del told["missing"]
                body = json.dumps(told).encode()
                member.size = len(body)
            new.addfile(member, io.BytesIO(body))
    incoming = fullbackup.Incoming(other(tmp_path))
    incoming.feed(out.getvalue())
    summary = incoming.finish()
    assert (summary["missing"], summary["linked"]) == (1, 1)
    assert fullbackup.shortfall(summary) == [
        "1 recording is missing from this backup. Its detection is in it.",
        "1 recording was kept in BirdNET-Pi's own folder, which isn't on this station.",
        "It has no passwords in it. The station keeps its own for cameras and alerts that are the same "
        "in the backup. Any others have to be typed in again.",
    ]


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
    refused(good[: len(good) // 2], "upload stopped before the whole backup arrived", "c")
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
    assert (
        refused.status_code == 422
        and "upload stopped before the whole backup arrived" in refused.json()["detail"]
    )
    assert admin2.get("/api/v2/backups").json()["restore_pending"] is None
    assert admin2.post("/api/v2/backups/restore/accept").status_code == 422  # (there is nothing to accept)

    def restart() -> bool:
        """Whether it is the backed-up station after a restart."""
        con, _ = open_store(there, starting=True)
        con.close()
        return count(there) == heard

    # What it holds is said first. However often Wrennie restarts, nothing is restored until it is asked for.
    taken = admin2.post("/api/v2/backups/upload", content=sent.content).json()
    assert taken["staged"]["kind"] == "full" and "Nothing changes until you choose" in taken["message"]
    assert not restart() and not restart()
    listing = admin2.get("/api/v2/backups").json()
    assert listing["restore_pending"] is None and listing["restore_full"] is None
    assert listing["restore_offered"] == taken["staged"]
    assert taken["staged"]["station"] == "Maple Lane" and taken["staged"]["damaged"] == 0
    assert taken["staged"]["recordings"] == sum(n.startswith("clips/") for n in held)
    actions = [e["action"] for e in admin2.get("/api/v2/audit").json()["items"]]
    assert "backup_uploaded" in actions and "restore_staged" not in actions
    assert member2.post("/api/v2/backups/restore/accept").status_code == 403
    seen = {"offer_id": taken["staged"]["offer_id"]}
    assert admin2.post("/api/v2/backups/restore/accept", json=seen).json() == {"staged": "full"}
    listing = admin2.get("/api/v2/backups").json()
    assert listing["restore_pending"] == "full" and listing["restore_offered"] is None
    assert listing["restore_full"]["station"] == "Maple Lane"
    assert "restore_staged" in [e["action"] for e in admin2.get("/api/v2/audit").json()["items"]]

    # A file that isn't a backup, or doesn't all arrive, leaves the choice that was made as it is.
    for wrong in (b"not a backup" * 100, sent.content[:5000], b"\x1f\x8b not really gzip"):
        assert admin2.post("/api/v2/backups/upload", content=wrong).status_code == 422
    assert backup.pending(there) == "full" and fullbackup.staged(there) and not backup.offered(there)
    assert not (there.root / fullbackup.ARRIVING).exists()

    # Thought better of: nothing is restored, and the staged files are gone.
    assert admin2.delete("/api/v2/backups/restore").json() == {"staged": None}
    assert not (there.root / fullbackup.STAGING).exists() and not restart()

    # One of the station's ordinary backups can be sent the same way.
    ordinary = backup.make(station, "manual", now_ms=NOW)
    taken = admin2.post("/api/v2/backups/upload", content=ordinary.read_bytes()).json()
    assert taken["staged"]["kind"] == "backup" and backup.NAME.match(taken["staged"]["name"])
    name = taken["staged"]["name"]
    assert "wrennie-upload-" in name and taken["staged"]["station"] == "Maple Lane"
    listing = admin2.get("/api/v2/backups").json()
    assert listing["restore_pending"] is None and listing["restore_offered"] == taken["staged"]
    assert not restart()
    seen = {"offer_id": taken["staged"]["offer_id"]}
    assert admin2.post("/api/v2/backups/restore/accept", json=seen).json() == {"staged": name}
    assert admin2.post("/api/v2/backups/upload", content=b"\x1f\x8b not really gzip").status_code == 422
    assert not list(there.backups.glob(".upload*"))
    assert (
        admin2.get("/api/v2/backups").json()["restore_pending"] == name
    )  # (the refused one changed nothing)
    # Another good one takes its place, and waits to be asked for in its turn.
    assert admin2.post("/api/v2/backups/upload", content=sent.content).status_code == 200
    assert backup.pending(there) is None and backup.offered(there)["kind"] == "full"
    # And so does one picked from the station's own list, which is a choice already: the large one goes.
    assert admin2.post(f"/api/v2/backups/{name}/restore").status_code == 200
    assert backup.pending(there) == name and backup.offered(there) is None
    assert not (there.root / fullbackup.STAGING).exists()


@pytest.mark.parametrize("first", ("full", "ordinary"))
@pytest.mark.parametrize("second", ("full", "ordinary"))
def test_a_choice_is_about_the_backup_that_was_seen(station, tmp_path, first, second):
    """Two people, or two tabs: one looks at what a backup holds while another sends a different one. The
    first one's "Restore this backup" restored the other's."""
    oak = other(tmp_path, "oak")
    settings = oak.load()
    oak.save(settings.model_copy(update={"station_name": "Oak Hollow"}))
    files = {
        kind: {
            name: whole(data) if kind == "full" else backup.make(data, "manual", now_ms=NOW).read_bytes()
            for name, data in (("Maple Lane", station), ("Oak Hollow", oak))
        }
        for kind in ("full", "ordinary")
    }
    here = other(tmp_path, "here")
    app = create_app(here, clock=lambda: NOW, run_jobs=False)
    one, two = signed_in(app, here), signed_in(app, here)
    accept, cancel = "/api/v2/backups/restore/accept", "/api/v2/backups/restore"

    def send(tab, kind, name) -> dict:
        assert tab.post("/api/v2/backups/upload", content=files[kind][name]).status_code == 200
        held = tab.get("/api/v2/backups").json()["restore_offered"]
        assert held["station"] == name
        return held

    seen = send(one, first, "Maple Lane")
    newer = send(two, second, "Oak Hollow")
    assert seen["offer_id"] != newer["offer_id"]
    # What the first one chose is about a backup that is gone: neither is restored, neither is removed.
    for said in ({"offer_id": seen["offer_id"]}, {}, None):
        refused = one.post(accept, json=said)
        assert (
            refused.status_code == 409 and "A different backup has been uploaded" in refused.json()["detail"]
        )
    assert one.delete(cancel, params={"offer_id": seen["offer_id"]}).status_code == 409
    assert backup.pending(here) is None and backup.offered(here) == newer
    # Having looked again, they can: and then the other tab's page is the one that is out of date.
    assert one.post(accept, json={"offer_id": newer["offer_id"]}).status_code == 200
    late = two.delete(cancel, params={"offer_id": newer["offer_id"]})
    assert late.status_code == 409 and "It hasn’t been canceled" in late.json()["detail"]
    again = two.post(accept, json={"offer_id": newer["offer_id"]})
    assert again.status_code == 409 and "Another restore has been chosen" in again.json()["detail"]
    assert backup.pending(here) in ("full", newer["name"])
    assert two.delete(cancel).status_code == 200 and backup.pending(here) is None
    # The same file sent twice is two offers.
    twice = [send(one, first, "Maple Lane") for _ in range(2)]
    assert twice[0]["offer_id"] != twice[1]["offer_id"]
    assert one.delete(cancel, params={"offer_id": twice[1]["offer_id"]}).status_code == 200
    assert backup.offered(here) is None


def test_a_download_that_never_began_is_over(station, monkeypatch):
    """It is written down who downloads a backup. When that couldn't be done nothing was sent, but every
    later download, and starting over, was refused until Wrennie restarted."""
    from wrennie.auth import AuthStore

    admin = signed_in(create_app(station, clock=lambda: NOW, run_jobs=False), station)
    audit = AuthStore.audit

    def busy(self, action, **how):
        if action == "full_backup_downloaded":
            raise sqlite3.OperationalError("database is locked")
        return audit(self, action, **how)

    with monkeypatch.context() as patch:
        patch.setattr(AuthStore, "audit", busy)
        with pytest.raises(sqlite3.OperationalError):
            admin.get("/api/v2/backups/full.tar")
    assert not list(station.backups.glob(".full-*"))
    assert admin.get("/api/v2/backups").json()["full"]["downloading"] is False
    assert admin.get("/api/v2/backups/full.tar").status_code == 200


def test_a_download_and_starting_over_wait_for_each_other(station, monkeypatch):
    """The recordings of a full backup are read until the last moment of its download. The screen that
    starts over offers that download, and it could be gone through with before it had finished: then
    the recordings were neither on the station nor in the backup."""
    app = create_app(station, clock=lambda: NOW, run_jobs=False)
    admin, other_tab = signed_in(app, station), signed_in(app, station)
    held, words, during = everything(station), {"confirm": startover.CONFIRM}, []
    pieces, start_over = fullbackup.Outgoing.pieces, startover.start_over

    def slowly(self):
        for n, piece in enumerate(pieces(self)):
            if n == 1:
                during.append(other_tab.get("/api/v2/backups").json()["full"]["downloading"])
                during.append(other_tab.post("/api/v2/start-over", json=words))
            yield piece

    monkeypatch.setattr(fullbackup.Outgoing, "pieces", slowly)
    sent = admin.get("/api/v2/backups/full.tar")
    downloading, refused = during
    assert downloading is True and refused.status_code == 409
    assert "still downloading" in refused.json()["detail"]
    with tarfile.open(fileobj=io.BytesIO(sent.content)) as tar:
        assert {n for n in held if n.startswith("clips/")} <= set(tar.getnames())
    assert everything(station) == held

    # Nor does a backup begin, of either kind, while the recordings are being removed.
    task, begun = app.state.wrennie, []

    def and_a_backup(data):
        begun.append(other_tab.get("/api/v2/backups/full.tar").status_code)
        begun.append(task.backup_task._lock.acquire(blocking=False))
        return start_over(data)

    monkeypatch.setattr(startover, "start_over", and_a_backup)
    assert admin.get("/api/v2/backups").json()["full"]["downloading"] is False
    assert admin.post("/api/v2/start-over", json=words).status_code == 200
    assert begun == [409, False]
    assert admin.get("/api/v2/backups/full.tar").status_code == 200  # (and both are free again)


@pytest.mark.parametrize("gone_after", (0, 1, 3))
def test_a_download_someone_gave_up_on_is_over(station, gone_after):
    """At whatever moment they went, the next one can begin, and nothing of it is left on the disk."""
    from wrennie.api.routes.backups import Download

    out, over, sent = fullbackup.Outgoing(station, now_ms=NOW), [], []

    def finished():
        over.append(True)
        out.discard()

    async def send(message):
        if len(sent) == gone_after:
            raise OSError("they went away")
        sent.append(message)

    async def receive():
        await asyncio.sleep(3600)

    answer = Download(out.pieces(), finished, media_type="application/x-tar")
    with pytest.raises(BaseException):  # noqa: B017 (however the framework says that they went)
        asyncio.run(answer({"type": "http", "asgi": {"spec_version": "2.4"}}, receive, send))
    assert over == [True] and not list(station.backups.glob(".full-*"))


def test_recordings_that_were_damaged_on_the_station_are_said(station, tmp_path):
    """An empty file, or one cut short by a power cut, goes into a backup as it is and comes out of it
    the same: only the size noted when it was saved tells."""
    birds = [n for n in everything(station) if n.startswith("clips/") and "sounds" not in n]
    sound = next(n for n in everything(station) if n.startswith("clips/sounds/"))
    (station.root / birds[0]).write_bytes(b"")
    (station.root / sound).write_bytes((station.root / sound).read_bytes()[:10])
    con = connect(station.db_path)  # (one whose size was never noted, and one that has grown: both fine)
    con.execute("UPDATE clips SET bytes = 0 WHERE path = ?", (birds[1][6:],))
    con.execute("UPDATE clips SET bytes = bytes - 1 WHERE path = ?", (birds[2][6:],))
    con.close()
    held = everything(station)
    there = other(tmp_path)
    summary = fullbackup.read_all(there, io.BytesIO(whole(station)))
    assert (summary["damaged"], summary["missing"]) == (2, 0)
    assert summary["recordings"] == sum(n.startswith("clips/") for n in held) - 2
    said = "2 recordings in this backup are damaged. They are empty or cut short."
    assert fullbackup.shortfall(summary)[0] == said
    assert fullbackup.shortfall({"damaged": 1, "secrets": True}) == [
        "1 recording in this backup is damaged. It is empty or cut short."
    ]
    fullbackup.apply(there)
    assert everything(there) == held  # restored all the same, with what there is of those two


def test_a_list_of_recordings_that_cant_be_read_is_no_empty_one(station, monkeypatch):
    app = create_app(station, clock=lambda: NOW, run_jobs=False)
    admin = signed_in(app, station)
    real = sqlite3.connect

    class Failing:
        def execute(self, *_):
            raise sqlite3.OperationalError("disk I/O error")

        def close(self):
            pass

    def connecting(name, *args, **kwargs):
        failing = "mode=ro" in str(name) and ".full-" in str(name)
        return Failing() if failing else real(name, *args, **kwargs)

    monkeypatch.setattr(fullbackup.sqlite3, "connect", connecting)
    refused = admin.get("/api/v2/backups/full.tar")
    assert refused.status_code == 507 and "list of recordings couldn't be read" in refused.json()["detail"]
    monkeypatch.undo()
    assert not list(station.backups.glob(".full-*"))
    assert admin.get("/api/v2/backups/full.tar").status_code == 200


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


@pytest.mark.parametrize("links", [True, False])
def test_a_sound_that_gives_way_while_a_backup_downloads_is_in_it_still(
    station, tmp_path, monkeypatch, links
):
    """Only the clearest few recordings of an hour's other sounds are kept: one can be replaced in
    the hours a large backup takes. Its list was made before that, and has it."""
    if not links:

        def refuse(*_):
            raise OSError(1, "Operation not permitted")

        monkeypatch.setattr(os, "link", refuse)
    held = {n: body for n, body in everything(station).items() if n.startswith("clips/sounds/")}
    pieces = fullbackup.Outgoing(station, now_ms=NOW).pieces()
    data = [next(pieces)]
    for name in held:
        (station.root / name).unlink()
    data += list(pieces)
    with tarfile.open(fileobj=io.BytesIO(b"".join(data))) as tar:
        listed = json.loads(tar.extractfile("recordings.json").read())
    if links:
        assert held and listed["missing"] == [] and held.keys() <= listed["files"].keys()
        with tarfile.open(fileobj=io.BytesIO(b"".join(data))) as tar:
            assert all(tar.extractfile(name).read() == body for name, body in held.items())
    else:  # (a disk that can't hold them: what is missing is said, as ever)
        assert set(listed["missing"]) == set(held)
    assert not list(station.backups.glob(".full-*"))
