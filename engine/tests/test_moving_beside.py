"""A BirdNET-Pi on the same computer: Wrennie reads its settings, its history and its recordings where
they are and changes nothing of them, and can keep copies of the recordings for when it is gone.
The BirdNET-Pi here is a folder this test lays out, with contents of its own."""

from __future__ import annotations

import json
import os
import re
import shutil
from collections import namedtuple
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

import pytest

from tests.conftest import signed_in, with_labels
from tests.test_moving_backup import CONF, HEARD, SUFFIX, clips_of, left_in, name_of, old_database, sound
from tests.test_notify import NOW, Station
from tests.test_recordings import _link_folder
from wrennie import power, units
from wrennie.api import create_app
from wrennie.importers.beside import SETTINGS, Beside
from wrennie.importers.birdnetpi import held, import_birdnetpi, keep_linked
from wrennie.importers.settings import MAX_FILE, MAX_LOCKS
from wrennie.jobs import tasks
from wrennie.settings import DataDir


def their_station(tmp_path) -> Beside:
    """A BirdNET-Pi as it lies on a Pi: its own folder, and its recordings in another."""
    home = tmp_path / "home" / "birds" / "BirdNET-Pi"
    (home / "scripts").mkdir(parents=True)
    (home / "birdnet.conf").write_text(CONF, encoding="utf-8")
    (home / "apprise.txt").write_text("ntfy://oakhill-birds\n", encoding="utf-8")
    # Its protection file: its own part (each bird's best, the jay's here), and one someone locked.
    jay, warbler = (f"{row[0]}/{row[3].replace(' ', '_')}/{name_of(row)}" for row in (HEARD[2], HEARD[3]))
    (home / "scripts" / "disk_check_exclude.txt").write_text(
        f"##start\n{jay}\n{jay}.png\n##end\n{warbler}\n{warbler}.png\n", encoding="utf-8"
    )
    (home / "scripts" / "birdnet_analysis.py").write_text("# its own program\n", encoding="utf-8")
    old_database(home / "scripts" / "birds.db")
    recordings = tmp_path / "home" / "birds" / "BirdSongs" / "Extracted"
    for n, row in enumerate(HEARD):
        folder = recordings / "By_Date" / row[0] / row[3].replace(" ", "_")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / held(name_of(row))).write_bytes(sound(1.5, n))
    return Beside(home, recordings)


def everything_in(folder) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()
    }


def test_what_is_beside_is_only_what_can_be_read(tmp_path):
    nothing = Beside.here({})
    assert not nothing.found and nothing.database is None and nothing.clips is None and nothing.files() == {}
    assert Beside.here({"WRENNIE_BIRDNET_PI": "BirdNET-Pi"}).home is None  # not a whole path: not believed
    gone = Beside.here({"WRENNIE_BIRDNET_PI": str(tmp_path / "removed"), "WRENNIE_BIRDNET_PI_RECORDINGS": ""})
    assert not gone.found and gone.database is None and gone.files() == {}  # BirdNET-Pi was taken away

    their = their_station(tmp_path)
    there = Beside.here(
        {"WRENNIE_BIRDNET_PI": str(their.home), "WRENNIE_BIRDNET_PI_RECORDINGS": str(their.recordings)}
    )
    assert (there.home, there.recordings, there.settings) == (their.home, their.recordings, SETTINGS)
    assert there.found and there.clips == their.recordings
    assert there.database == their.home / "scripts" / "birds.db"
    files = their.files()
    assert sorted(files) == ["apprise.txt", "birdnet.conf", "disk_check_exclude.txt"]
    assert files["birdnet.conf"] == CONF and "##start" in files["disk_check_exclude.txt"]
    # A file far larger than any settings file, and one that leads out of BirdNET-Pi's folder, are
    # passed over; its protection file may be larger (its own part grows with every bird it hears).
    (their.home / "body.txt").write_bytes(b"x" * (MAX_FILE + 1))
    (tmp_path / "elsewhere.txt").write_text("not BirdNET-Pi's", encoding="utf-8")
    try:
        os.symlink(tmp_path / "elsewhere.txt", their.home / "custom_info.html")
    except OSError:  # (this computer doesn't let the test make links)
        pass
    locks = their.home / "scripts" / "disk_check_exclude.txt"
    locks.write_text(
        "##start\n" + "2026-01-01/Blue_Jay/x.mp3\n" * (MAX_FILE // 20) + "##end\n", encoding="utf-8"
    )
    assert MAX_FILE < locks.stat().st_size < MAX_LOCKS
    assert sorted(their.files()) == ["apprise.txt", "birdnet.conf", "disk_check_exclude.txt"]


def test_its_settings_are_read_where_birdnet_pi_reads_them(tmp_path):
    """BirdNET-Pi reads its settings at /etc/birdnet/birdnet.conf, normally a link to the copy in its
    own folder; an update could leave a copy there instead, the one in its folder going stale. Its
    whitelist and confirmed birds are in scripts/ on an older station."""
    their = their_station(tmp_path)
    etc = tmp_path / "etc" / "birdnet" / "birdnet.conf"
    etc.parent.mkdir(parents=True)
    it = Beside(their.home, their.recordings, etc)
    assert it.files()["birdnet.conf"] == CONF  # (nothing there: the one in its folder)
    etc.write_text(
        '\ufeffSITE_NAME="Elm Row"\n', encoding="utf-8"
    )  # (with a byte-order mark, read without it)
    assert it.files()["birdnet.conf"] == 'SITE_NAME="Elm Row"\n'
    etc.unlink()
    try:
        os.symlink(their.home / "birdnet.conf", etc)
        assert it.files()["birdnet.conf"] == CONF
        etc.unlink()
        (tmp_path / "elsewhere.conf").write_text('SITE_NAME="Not Theirs"\n', encoding="utf-8")
        os.symlink(tmp_path / "elsewhere.conf", etc)
        assert it.files()["birdnet.conf"] == CONF  # (a link out of both: passed over)
    except OSError:  # (this computer doesn't let the test make links)
        pass

    # An older station's whitelist was where its pages wrote it, and its listening never looked.
    scripts = their.home / "scripts"
    (scripts / "whitelist_species_list.txt").write_text("Cyanocitta cristata_Blue Jay\n", encoding="utf-8")
    (scripts / "confirmed_species_list.txt").write_text("Cardinalis cardinalis\n", encoding="utf-8")
    files = their.files()
    assert (
        files["whitelist_species_list.txt"].startswith("Cyanocitta") and "confirmed_species_list.txt" in files
    )
    assert their.unread() == {"whitelist_species_list.txt"}
    (their.home / "whitelist_species_list.txt").write_text("Strix varia\n", encoding="utf-8")
    assert their.files()["whitelist_species_list.txt"] == "Strix varia\n" and their.unread() == set()

    # Its own bird names, in any language it has them in.
    l18n = their.home / "model" / "l18n"
    l18n.mkdir(parents=True)
    (l18n / "labels_de.json").write_text(json.dumps({"Turdus merula": "Amsel"}), encoding="utf-8")
    assert their.bird_names("de") == {"Turdus merula": "Amsel"}
    assert their.bird_names("fr") == {} and their.bird_names("../de") == {}
    assert Beside().bird_names("de") == {} and Beside().unread() == set()


def test_a_birdnet_pi_on_the_same_computer(tmp_path, monkeypatch):
    their = their_station(tmp_path)
    before = everything_in(tmp_path / "home")
    s = Station(tmp_path)
    s.con.close()
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    admin, member = signed_in(app, s.data), signed_in(app, s.data, "member")

    # A station on its own has nothing beside it.
    alone = admin.get("/api/v2/import/birdnetpi/beside").json()
    assert alone["found"] is False and alone["settings"] == [] and alone["linked"] == {"count": 0, "bytes": 0}
    assert admin.post("/api/v2/import/birdnetpi/beside").status_code == 404
    assert admin.post("/api/v2/import/birdnetpi/keep").status_code == 409
    assert admin.get("/api/v2/health").json()["pause"] is None  # (its default microphone, on its own)

    app.state.wrennie.beside = their
    # Beside it, with no microphone or stream set up, nothing is listened to: its microphone isn't taken.
    assert admin.get("/api/v2/health").json()["pause"] == {"by": "none", "until_utc_ms": None}
    assert member.get("/api/v2/import/birdnetpi/beside").status_code == 403
    assert member.post("/api/v2/import/birdnetpi/beside").status_code == 403
    found = admin.get("/api/v2/import/birdnetpi/beside").json()
    assert found["found"] and found["history"] and found["recordings"] and found["free_bytes"] > 0
    assert found["settings"] == ["apprise.txt", "birdnet.conf", "disk_check_exclude.txt"]

    # Its settings are looked through where they are (a file chosen by hand is used in place of its own).
    review = admin.post("/api/v2/import/birdnetpi/settings", json={"beside": True}).json()
    assert review["read"] == found["settings"] and "body.txt" in review["missing"]
    assert {p["key"]: p["kind"] for p in review["proposals"]}["station_name"] == "same"  # both are Oak Hill
    other = admin.post(
        "/api/v2/import/birdnetpi/settings",
        json={"beside": True, "files": {"birdnet.conf": 'SITE_NAME="Elm Row"\n'}},
    ).json()
    named = {p["key"]: p for p in other["proposals"]}["station_name"]
    assert named["kind"] == "change" and named["old"] == "Elm Row" and "apprise.txt" in other["read"]
    # Beside a BirdNET-Pi that still runs, what both would send starts unticked.
    assert {p["key"]: p["ticked"] for p in review["proposals"]}["alerts"] is False
    # A whitelist an older station kept in scripts/ comes too, saying it wasn't in force there (one
    # chosen by hand says nothing of where it was).
    with_labels(s.data.models, {"Cyanocitta cristata": "Blue Jay"})
    whitelist = their.home / "scripts" / "whitelist_species_list.txt"
    whitelist.write_text("Cyanocitta cristata_Blue Jay\n", encoding="utf-8")
    for given, said in (({}, True), ({"whitelist_species_list.txt": "Cyanocitta cristata\n"}, False)):
        looked = admin.post("/api/v2/import/birdnetpi/settings", json={"beside": True, "files": given}).json()
        always = {p["key"]: p for p in looked["proposals"]}["rules.always"]
        assert ("never had any effect there" in always["note"]) is said
    whitelist.unlink()

    # Its history comes from a copy made while it carries on, and its recordings play where they lie.
    started = admin.post("/api/v2/import/birdnetpi/beside")
    assert started.status_code == 202 and started.json()["what"] == "history", started.text
    app.state.wrennie.importer.wait(120)
    state = admin.get("/api/v2/import/birdnetpi").json()
    assert state["phase"] == "done" and state["error"] is None, state
    # (Every recording of each event: the cardinal's two as well.)
    assert state["report"]["events"] == 3 and state["report"]["clips_linked"] == 4
    clips = clips_of(s.data)
    assert all(c["external"] == 1 and c["path"].startswith(str(their.recordings)) for c in clips)
    played = admin.get(f"/api/v2/clips/{clips[0]['event_id']}")
    assert played.status_code == 200 and played.content == sound(1.5, 1)
    assert left_in(s.data.root / "imports") == []  # the copy it read from is gone
    linked = admin.get("/api/v2/import/birdnetpi/beside").json()["linked"]
    assert linked == {"count": 4, "bytes": sum(c["bytes"] for c in clips)}
    # What was locked on BirdNET-Pi is pinned here.
    taken = admin.post("/api/v2/import/birdnetpi/settings/apply", json={"beside": True, "accept": ["pins"]})
    assert taken.json()["applied"] == ["pins"] and [c["pinned"] for c in clips_of(s.data)] == [0, 0, 0, 1]

    # Copies are kept only when there is room for them all...
    usage = namedtuple("usage", "total used free")
    with monkeypatch.context() as tight:
        tight.setattr(shutil, "disk_usage", lambda _path: usage(10**12, 0, 1000))
        refused = admin.post("/api/v2/import/birdnetpi/keep")
        assert refused.status_code == 507 and "free space" in refused.json()["detail"]
    # ...and then each recording is the station's own: under its event's number, with its real length.
    keeping = admin.post("/api/v2/import/birdnetpi/keep")
    assert (
        keeping.status_code == 202 and keeping.json()["what"] == "recordings" and keeping.json()["total"] == 4
    )
    app.state.wrennie.importer.wait(120)
    state = admin.get("/api/v2/import/birdnetpi").json()
    assert state["phase"] == "done" and state["error"] is None, state
    assert state["report"] == {"kept": 4, "bytes": linked["bytes"], "missing": 0, "no_room": 0}
    kept = clips_of(s.data)
    for clip in kept:
        day = clip["local_date"]
        name = rf"{day.replace('-', '/')}/{clip['event_id']}-[0-9a-f]{{8}}{SUFFIX}"
        assert clip["external"] == 0 and re.fullmatch(name, clip["path"])
        assert (s.data.clips / clip["path"]).stat().st_size == clip["bytes"]
        assert 1400 <= clip["duration_ms"] <= 1800
    assert [c["pinned"] for c in clips_of(s.data)] == [0, 0, 0, 1]
    assert admin.get(f"/api/v2/clips/{clips[0]['event_id']}").content == sound(1.5, 1)
    assert admin.get("/api/v2/import/birdnetpi/beside").json()["linked"] == {"count": 0, "bytes": 0}
    assert admin.post("/api/v2/import/birdnetpi/keep").status_code == 409  # nothing left to copy
    actions = [e["action"] for e in admin.get("/api/v2/audit").json()["items"]]
    assert "recordings_kept" in actions and "history_import" in actions

    # Through all of it, nothing of BirdNET-Pi's was changed, moved or added to.
    assert everything_in(tmp_path / "home") == before


def test_keeping_copies_carries_on_where_it_stopped(repo, data, tmp_path):
    their = their_station(tmp_path)
    import_birdnetpi(their.database, repo, "America/Chicago", clips_root=their.clips)
    rows = repo.con.execute("SELECT id, path, external, duration_ms FROM clips ORDER BY id").fetchall()
    assert len(rows) == 4 and all(r["external"] == 1 and r["duration_ms"] == 0 for r in rows)

    # No room at all: nothing is copied, and everything still plays from where it was.
    assert keep_linked(repo.con, data.clips, spare=10**18) == {
        "kept": 0,
        "bytes": 0,
        "missing": 0,
        "no_room": 4,
    }
    assert repo.con.execute("SELECT count(*) FROM clips WHERE external = 1").fetchone()[0] == 4
    # One recording has gone from BirdNET-Pi's folder meanwhile: the others are kept, it is counted.
    lost = tmp_path / "set-aside"
    os.replace(rows[0]["path"], lost)
    ticks = []
    first = keep_linked(
        repo.con, data.clips, tick=lambda phase, done, total: ticks.append((phase, done, total))
    )
    assert (first["kept"], first["missing"], first["no_room"]) == (3, 1, 0)
    assert ticks[0] == ("keeping", 0, 4) and ticks[-1] == ("keeping", 4, 4)
    assert repo.con.execute("SELECT count(*) FROM clips WHERE external = 1").fetchone()[0] == 1
    # It is back: doing it again copies just that one.
    os.replace(lost, rows[0]["path"])
    again = keep_linked(repo.con, data.clips)
    assert (again["kept"], again["missing"]) == (1, 0)
    kept = repo.con.execute("SELECT path, external, duration_ms, bytes FROM clips").fetchall()
    assert all(c["external"] == 0 and c["duration_ms"] > 1000 for c in kept)
    assert sorted(p.name for p in data.clips.rglob("*") if p.is_file()) == sorted(
        c["path"].split("/")[-1] for c in kept
    )
    assert keep_linked(repo.con, data.clips) == {"kept": 0, "bytes": 0, "missing": 0, "no_room": 0}


def test_a_day_kept_elsewhere_among_its_recordings_is_found_and_nothing_outside_them(repo, data, tmp_path):
    """A day's folder that is a link to another of BirdNET-Pi's recordings folders is looked through
    (its recordings link and play as any other); a bird's folder that leads out of them, to the
    station's own files say, is never followed: not when its history is read, and not when copies
    are kept."""
    their = their_station(tmp_path)
    by_date = their.clips / "By_Date"
    days = sorted(p.name for p in by_date.iterdir())
    # The first day moved to an archive folder beside By_Date, and linked back where it was.
    archive = their.clips / "Archive"
    archive.mkdir()
    shutil.move(str(by_date / days[0]), str(archive / days[0]))
    _link_folder(by_date / days[0], archive / days[0])
    # The last day's first bird: a link to a folder of the station's own, holding a "recording" by
    # that name with a secret in it.
    bird = sorted(p for p in (by_date / days[-1]).iterdir())[0]
    secret = tmp_path / "wrennie-own"
    secret.mkdir()
    for recording in bird.iterdir():
        (secret / recording.name).write_text('{"password": "hunter2"}')
    shutil.rmtree(bird)
    _link_folder(bird, secret)

    report = import_birdnetpi(their.database, repo, "America/Chicago", clips_root=their.clips)
    linked = [r["path"] for r in repo.con.execute("SELECT path FROM clips WHERE external = 1")]
    assert any(f"{days[0]}" in path for path in linked)  # the archived day: found through its link
    assert not any(bird.name in path and days[-1] in path for path in linked)  # never the way out
    assert report.clips_missing >= 1

    # Keeping copies goes by the same rule, even for a link put in place after the history came.
    first = Path(linked[0])
    stolen = tmp_path / "wrennie-own-2"
    stolen.mkdir()
    (stolen / first.name).write_text('{"password": "hunter2"}')
    shutil.rmtree(first.parent)
    _link_folder(first.parent, stolen)
    kept = keep_linked(repo.con, data.clips)
    assert kept["missing"] >= 1 and kept["kept"] >= 1
    assert all(b"hunter2" not in f.read_bytes() for f in data.clips.rglob("*") if f.is_file())


def test_what_someone_pinned_or_noted_is_copied_in_while_birdnet_pi_runs(repo, data, tmp_path):
    """BirdNET-Pi tidies its own folder by its own rules, which know nothing of Wrennie's pins: a
    recording someone pinned, or wrote a note on, is copied in to be the station's own, a few each
    minute; the rest go on playing from BirdNET-Pi's folder."""
    their = their_station(tmp_path)
    import_birdnetpi(their.database, repo, "America/Chicago", clips_root=their.clips)
    clips = repo.con.execute("SELECT id, event_id FROM clips ORDER BY id").fetchall()
    assert len(clips) == 4 and tasks.keep_cherished(data) == ""  # nothing pinned or noted yet
    repo.pin_recordings([clips[0]["id"]], True)
    repo.con.execute(
        "INSERT INTO notes (event_id, body, created_utc_ms) VALUES (?, 'Sang from the oak', 1)",
        (clips[2]["event_id"],),
    )
    before = everything_in(tmp_path / "home")
    assert tasks.keep_cherished(data) == "kept copies of 2 recordings pinned or noted"
    external = dict(repo.con.execute("SELECT id, external FROM clips"))
    assert [external[c["id"]] for c in clips] == [0, 1, 0, 1]
    assert everything_in(tmp_path / "home") == before  # BirdNET-Pi's files only read
    assert tasks.keep_cherished(data) == ""  # once is enough


def test_the_service_beside_a_birdnet_pi_sees_two_folders_and_may_only_read_them(tmp_path, capsys):
    values = {"root": "/opt/wrennie", "data": "/var/lib/wrennie", "port": 8390, "user": "wrennie"}
    alone = units.render("wrennie.service", **values)
    assert (
        "ProtectHome=yes" in alone and "BindReadOnlyPaths" not in alone and "WRENNIE_BIRDNET_PI" not in alone
    )

    theirs = {"birdnet_pi": "/home/birds/BirdNET-Pi", "recordings": "/home/birds/BirdSongs/Extracted/"}
    beside = units.render("wrennie.service", **values, **theirs)
    assert "ProtectHome=yes" not in beside and "ProtectHome=tmpfs\n" in beside
    # Its recordings folder whole (a day kept in another of its folders through a link plays too), and
    # By_Date on its own as well, for when that is a link itself.
    assert (
        "BindReadOnlyPaths=-/home/birds/BirdNET-Pi -/home/birds/BirdSongs/Extracted "
        "-/home/birds/BirdSongs/Extracted/By_Date\n" in beside
    )
    assert "Environment=WRENNIE_BIRDNET_PI=/home/birds/BirdNET-Pi\n" in beside
    assert "Environment=WRENNIE_BIRDNET_PI_RECORDINGS=/home/birds/BirdSongs/Extracted\n" in beside
    assert "ReadWritePaths=/var/lib/wrennie\n" in beside  # what it may write is as it was
    service = beside.split("[Service]")[1].split("[Install]")[0]
    assert "BindReadOnlyPaths" in service and "WRENNIE_BIRDNET_PI_RECORDINGS" in service
    only_its_folder = units.render("wrennie.service", **values, birdnet_pi="/home/birds/BirdNET-Pi")
    assert "BindReadOnlyPaths=-/home/birds/BirdNET-Pi\n" in only_its_folder
    assert "WRENNIE_BIRDNET_PI_RECORDINGS" not in only_its_folder
    for name in units.NAMES:  # the helpers that run as root are shown nothing more
        if name != "wrennie.service":
            assert units.render(name, **values, **theirs) == units.render(name, **values)
    # Installed with --no-import: BirdNET-Pi is only named, so that its microphone is never taken,
    # and none of its folders is shown.
    named = units.render("wrennie.service", **values, **theirs, unread=True)
    assert "ProtectHome=yes\n" in named and "BindReadOnlyPaths" not in named
    assert "Environment=WRENNIE_BIRDNET_PI=/home/birds/BirdNET-Pi\n" in named
    assert "WRENNIE_BIRDNET_PI_RECORDINGS" not in named

    # The installer says so on the command line, the first time the units are written...
    fresh = tmp_path / "first"
    fresh.mkdir()
    told = [
        "--birdnet-pi",
        theirs["birdnet_pi"],
        "--birdnet-pi-recordings",
        "/home/birds/BirdSongs/Extracted",
    ]
    assert units.main(["install", "--folder", str(fresh), "--files-only", "--user", "wrennie", *told]) == 0
    assert (fresh / "wrennie.service").read_text(encoding="utf-8") == beside
    assert units.installed(fresh)["recordings"] == "/home/birds/BirdSongs/Extracted"
    capsys.readouterr()
    # ...and a station on its own is shown nothing.
    assert (
        units.main(
            [
                "install",
                "--folder",
                str(fresh),
                "--files-only",
                "--birdnet-pi",
                "",
                "--birdnet-pi-recordings",
                "",
            ]
        )
        == 0
    )
    assert (fresh / "wrennie.service").read_text(encoding="utf-8") == alone
    capsys.readouterr()
    # Beside a BirdNET-Pi with --no-import, as the installer says it, kept by an update, and undone
    # when the installer is run again without it.
    written = ["install", "--folder", str(fresh), "--files-only"]
    only_named = ["--birdnet-pi", theirs["birdnet_pi"], "--birdnet-pi-recordings", "", "--birdnet-pi-unread"]
    assert units.main([*written, *only_named]) == 0
    unit = (fresh / "wrennie.service").read_text(encoding="utf-8")
    assert units.installed(fresh)["unread"] is True and "BindReadOnlyPaths" not in unit
    assert units.main(written) == 0 and units.installed(fresh)["unread"] is True
    assert units.main([*written, *told, "--no-birdnet-pi-unread"]) == 0
    assert (fresh / "wrennie.service").read_text(encoding="utf-8") == beside
    assert "unread" not in units.installed(fresh)
    capsys.readouterr()

    # An update writes the units again, keeping what the installed service was shown.
    units.install(tmp_path, run=None, **values, **theirs)
    assert units.installed(tmp_path) == {**values, **theirs, "recordings": "/home/birds/BirdSongs/Extracted"}
    assert units.main(["install", "--folder", str(tmp_path), "--files-only"]) == 0
    assert "all as they were" in capsys.readouterr().out
    assert units.installed(tmp_path)["birdnet_pi"] == "/home/birds/BirdNET-Pi"

    # Only a plain, whole path goes into a unit.
    for odd in (
        "/home/my birds/BirdNET-Pi",
        "/home/birds/../../etc",
        "BirdNET-Pi",
        "/home/birds/a\nUser=root",
    ):
        with pytest.raises(ValueError, match="plain absolute path"):
            units.render("wrennie.service", **values, birdnet_pi=odd)
    assert (
        units.main(["install", "--folder", str(tmp_path), "--files-only", "--birdnet-pi", "/home/a b"]) == 1
    )
    assert "couldn't be written" in capsys.readouterr().err


def test_a_folder_birdnet_pi_replaces_while_wrennie_runs(tmp_path, monkeypatch):
    """BirdNET-Pi restoring a backup puts a new By_Date where the old one was. The service goes on
    seeing the old one, deleted, until it starts again: so it is started again, once."""
    shown = units.shown("/home/birds/BirdNET-Pi", "/home/birds/BirdSongs/Extracted/")
    assert shown == [
        "/home/birds/BirdNET-Pi",
        "/home/birds/BirdSongs/Extracted",
        "/home/birds/BirdSongs/Extracted/By_Date",
    ]
    # The folders as the service sees them, by how many names each still has (a deleted one, none).
    names = dict.fromkeys(shown, 2)

    def stat(path: str):
        if path not in names:
            raise FileNotFoundError(path)
        return SimpleNamespace(st_nlink=names[path])

    assert units.replaced([*shown, "/home/birds/elsewhere"], stat) == dict.fromkeys(shown, False)
    their = Beside(PurePosixPath("/home/birds/BirdNET-Pi"), PurePosixPath("/home/birds/BirdSongs/Extracted"))
    monkeypatch.setattr(Beside, "here", classmethod(lambda cls, env=None: their))
    monkeypatch.setattr(power, "available", lambda: True)
    data = DataDir(tmp_path / "station")
    data.root.mkdir()
    asked = data.root / power.REQUEST
    look = tasks.birdnet_pi(data, stat=stat)
    assert look() == "BirdNET-Pi's folders are seen as they are" and not asked.exists()

    names["/home/birds/BirdSongs/Extracted/By_Date"] = 0  # replaced: the old one deleted
    assert look().endswith("By_Date was replaced: Wrennie is restarting to see the new one")
    assert json.loads(asked.read_text(encoding="utf-8"))["action"] == "restart"
    asked.unlink()
    look()
    assert not asked.exists()  # asked once, not again while it restarts

    # One already replaced when this Wrennie first looked was never seen whole: it is said, but no
    # restart is asked for (so one restart can never lead to another). Nor without root's helper.
    started_late = tasks.birdnet_pi(data, stat=stat)
    assert started_late().endswith("was replaced: restart Wrennie to see the new one") and not asked.exists()
    names["/home/birds/BirdSongs/Extracted/By_Date"] = 2
    monkeypatch.setattr(power, "available", lambda: False)
    alone = tasks.birdnet_pi(data, stat=stat)
    alone()
    names["/home/birds/BirdNET-Pi"] = 0
    assert alone() == "/home/birds/BirdNET-Pi was replaced: restart Wrennie to see the new one"
    assert not asked.exists()
    # Nothing shown at all (a station on its own, or one told not to read BirdNET-Pi's folders).
    monkeypatch.setattr(Beside, "here", classmethod(lambda cls, env=None: Beside()))
    assert tasks.birdnet_pi(data, stat=stat)() == "none of BirdNET-Pi's folders is shown"


def test_taking_birdnet_pis_place_is_asked_of_the_helper(tmp_path, monkeypatch):
    """The app only asks (a small request in the station's folder), and shows what the helper
    left word of. Admins only; never without a BirdNET-Pi beside it, or twice at once."""
    from wrennie import switch
    from wrennie.settings import Source

    their = their_station(tmp_path)
    s = Station(tmp_path)
    s.con.close()
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    admin, member = signed_in(app, s.data), signed_in(app, s.data, "member")
    mic = {"device": "plughw:CARD=Device,DEV=0", "name": "USB PnP Sound Device"}
    monkeypatch.setattr(switch, "microphones", lambda: [mic])
    request = s.data.root / switch.REQUEST

    def left_to_do() -> dict:  # Today's list of what is left, by what each is about
        return {i["key"]: i for i in admin.get("/api/v2/setup/checklist").json()["items"]}

    alone = admin.get("/api/v2/switch").json()
    assert alone["beside"] is False and alone["microphones"] == [] and alone["switched"] is False
    assert "switch" not in left_to_do()  # (nothing to switch over from)
    assert (
        admin.post("/api/v2/switch", json={"action": "over", "microphone": mic["device"]}).status_code == 409
    )

    # Whether the other app is what runs the station: a disk it keeps nearly full is no worry then.
    disk = type("Usage", (), {"total": 64 * 1024**3, "free": round(1.5 * 1024**3)})()
    monkeypatch.setattr("wrennie.api.routes.station.shutil.disk_usage", lambda _path: disk)

    def short_of_room() -> tuple[bool, bool]:
        told = admin.get("/api/v2/health").json()["disk"]
        return told["low"], told["theirs"]

    assert short_of_room() == (True, False)
    app.state.wrennie.beside = their
    assert short_of_room() == (True, True)
    assert member.get("/api/v2/switch").status_code == 403
    assert member.post("/api/v2/switch", json={"action": "over"}).status_code == 403
    # A station that wasn't set up by the installer has no helper to ask.
    there = admin.get("/api/v2/switch").json()
    assert there["beside"] and not there["available"] and there["microphones"] == [mic]
    # Today says so too: BirdNET-Pi still has the microphone, and switching over is left to do
    # (never something the station needs: it can stay beside BirdNET-Pi as long as its owner likes).
    todo = left_to_do()
    assert list(todo).index("switch") == list(todo).index("first") + 1
    assert todo["switch"]["done"] is False and todo["switch"]["needed"] is False
    assert "BirdNET-Pi is still in charge of the microphone" in todo["switch"]["text"]
    assert todo["switch"]["href"] == "/station/settings/advanced#taking-over"
    refused = admin.post("/api/v2/switch", json={"action": "over", "microphone": mic["device"]})
    assert refused.status_code == 409 and "installer" in refused.json()["detail"]
    monkeypatch.setattr(switch, "available", lambda: True)

    # With no microphone named, it must have something of its own to listen to.
    nothing = admin.post("/api/v2/switch", json={"action": "over"})
    assert nothing.status_code == 422 and "choose a microphone" in nothing.json()["detail"]
    odd = admin.post("/api/v2/switch", json={"action": "over", "microphone": "hw:0; rm -rf /"})
    assert odd.status_code == 422 and not request.exists()
    assert admin.post("/api/v2/switch", json={"action": "back"}).status_code == 409  # nothing to go back from
    assert admin.post("/api/v2/switch", json={"action": "sideways"}).status_code == 422

    asked = admin.post("/api/v2/switch", json={"action": "over", "microphone": mic["device"]})
    assert asked.status_code == 202 and asked.json() == {"asked": "over"}
    assert json.loads(request.read_text(encoding="utf-8"))["microphone"] == mic["device"]
    state = admin.get("/api/v2/switch").json()
    assert state["under_way"] and state["microphones"] == []  # (nothing is listed while it is done)
    assert (
        admin.post("/api/v2/switch", json={"action": "over", "microphone": mic["device"]}).status_code == 409
    )

    # The helper takes the request, leaves word that it is under way, then of how it went.
    request.unlink()
    word = s.data.root / switch.STATUS
    word.write_text(json.dumps({"at_utc_ms": NOW, "action": "over", "ok": False, "working": True}))
    state = admin.get("/api/v2/switch").json()
    assert state["under_way"] and state["last"] is None
    done = {
        "at_utc_ms": NOW,
        "action": "over",
        "ok": True,
        "switched": True,
        "message": "Done.",
        "steps": ["a"],
    }
    word.write_text(json.dumps(done))
    state = admin.get("/api/v2/switch").json()
    assert state["switched"] and not state["under_way"] and state["last"]["steps"] == ["a"]
    assert short_of_room() == (True, False)  # (Wrennie runs it now, and has its own room to see to)
    assert left_to_do()["switch"]["done"] is True
    assert state["port"] is None and state["port_80"] is False  # (not started by ``wrennie serve``)
    # The computer's name at home, however long a name it gives itself: where both apps are opened from
    # by someone whose own address for Wrennie leads to Wrennie only.
    monkeypatch.setattr("wrennie.api.routes.moving.socket.gethostname", lambda: "birdnetpi.lan")
    assert admin.get("/api/v2/switch").json()["home"] == "birdnetpi.local"
    # The model that names the birds, so the card can say it is BirdNET still.
    assert state["model"] == app.state.wrennie.settings.detection.model
    monkeypatch.setenv("WRENNIE_PORTS", "8390,80")
    state = admin.get("/api/v2/switch").json()
    assert state["port"] == 8390 and state["port_80"] is True  # where BirdNET-Pi's pages were, too
    assert (
        admin.post("/api/v2/switch", json={"action": "over", "microphone": mic["device"]}).status_code == 409
    )
    assert admin.post("/api/v2/switch", json={"action": "back"}).status_code == 202
    assert json.loads(request.read_text(encoding="utf-8"))["action"] == "back"
    request.unlink()

    # A helper that never finished stops being "under way" after a while.
    word.write_text(
        json.dumps({"at_utc_ms": NOW - 21 * 60_000, "action": "over", "ok": False, "working": True})
    )
    assert admin.get("/api/v2/switch").json()["under_way"] is False

    # Something of its own to listen to (a camera) is enough without a microphone.
    word.unlink()
    store = app.state.wrennie.settings_store
    camera = Source(name="Camera", kind="stream", url="rtsp://camera.local/audio")
    store.set(
        sources=[
            *(x.model_dump(mode="json") for x in store.current().sources),
            camera.model_dump(mode="json"),
        ]
    )
    assert admin.get("/api/v2/switch").json()["own"] == ["Camera"]
    assert admin.post("/api/v2/switch", json={"action": "over"}).status_code == 202
    assert "microphone" not in json.loads(request.read_text(encoding="utf-8"))
    # Each asking is on the station's audit log.
    audited = json.dumps(admin.get("/api/v2/audit").json())
    assert "switch_over" in audited and "switch_back" in audited


def test_a_station_that_has_moved_says_what_came_over(tmp_path, monkeypatch):
    """Installed on a computer with BirdNET-Pi, Wrennie takes over from it. As its owner first opens
    it, BirdNET-Pi's settings come over by themselves (what looking through them would offer
    ticked), once, and what became of each is kept to be shown, with what came of its history."""
    from wrennie import switch

    their = their_station(tmp_path)
    (their.home / "birdnet.conf").write_text(
        CONF + "FULL_DISK=purge\nPURGE_THRESHOLD=95\nCADDY_PWD=hunter2\nBIRDWEATHER_ID=abcdefgh12345678\n",
        encoding="utf-8",
    )
    before = everything_in(tmp_path / "home")
    s = Station(tmp_path)
    s.con.close()
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    admin, member = signed_in(app, s.data), signed_in(app, s.data, "member")

    alone = admin.get("/api/v2/import/birdnetpi/moved").json()
    assert alone["beside"] is False and alone["moved"] is False
    assert alone["history"] is None and alone["settled"] is None
    assert alone["recordings"] == {"count": 0, "bytes": 0}
    assert admin.post("/api/v2/import/birdnetpi/moved").status_code == 409  # nothing to bring them from

    app.state.wrennie.beside = their
    assert member.get("/api/v2/import/birdnetpi/moved").status_code == 403
    assert member.post("/api/v2/import/birdnetpi/moved").status_code == 403
    # Its history, as the installer brings it in (twice, as a station installed again would).
    for _ in range(2):
        assert admin.post("/api/v2/import/birdnetpi/beside").status_code == 202
        app.state.wrennie.importer.wait(120)
    beside = admin.get("/api/v2/import/birdnetpi/moved").json()
    assert beside["beside"] is True and beside["moved"] is False and beside["settled"] is None
    assert beside["history"] == {
        "detections": 4,
        "visits": 3,
        "birds": 3,
        "first": "2026-09-27",
        "last": "2026-09-28",
        "reviews": 0,
        "named": 0,
        "favorites": 0,
        "notes": 0,
        "pinned": 0,
        "weather_hours": 0,
        "weather_own_hours": 0,
    }
    assert beside["recordings"]["count"] == 4 and beside["listening"] == []

    # Where the old app's pages are (the installer notes it) is told to everyone while it runs
    # beside Wrennie.
    settings = admin.get("/api/v2/settings").json()
    saved = admin.put(
        "/api/v2/settings",
        json={
            "revision": settings["revision"],
            "settings": {**settings, "classic_url": "http://birdnetpi.local/"},
        },
    )
    assert saved.status_code == 200, saved.text
    assert member.get("/api/v2/settings").json()["classic_url"] == "http://birdnetpi.local/"

    # Wrennie takes over (the helper's word of it), and listens to the microphone.
    (s.data.root / switch.STATUS).write_text(
        json.dumps({"at_utc_ms": NOW, "action": "over", "ok": True, "switched": True, "steps": []})
    )
    mic = {"name": "Microphone", "kind": "alsa", "device": "plughw:CARD=Device,DEV=0"}
    settings = admin.get("/api/v2/settings").json()
    saved = admin.put(
        "/api/v2/settings",
        json={"revision": settings["revision"], "settings": {**settings, "sources": [mic]}},
    )
    assert saved.status_code == 200, saved.text
    # The old app is stopped now, and its address is Wrennie's own: no one is sent there. (It is
    # kept all the same, for a station that goes back.)
    assert member.get("/api/v2/settings").json()["classic_url"] is None
    assert admin.get("/api/v2/settings").json()["classic_url"] == "http://birdnetpi.local/"
    # Looked through now, what both would have sent is ticked: BirdNET-Pi sends nothing any more.
    review = admin.post("/api/v2/import/birdnetpi/settings", json={"beside": True}).json()
    by_key = {p["key"]: p for p in review["proposals"]}
    assert by_key["alerts"]["ticked"] is True and "comes twice" not in by_key["alerts"]["note"]
    assert by_key["microphone"]["kind"] == "same"
    # What happens when the disk fills is as it was (BirdNET-Pi's own tidying carries on): nothing
    # to do, and said with what it means, that only the sound of a recording ever goes.
    assert by_key["when_full"]["kind"] == "same" and by_key["when_full"]["new"].startswith(
        "The same as before"
    )
    assert "still manages the disk" in by_key["when_full"]["note"]
    assert "Only the sound is removed. Every detection stays" in by_key["when_full"]["note"]

    moved = admin.post("/api/v2/import/birdnetpi/moved")
    assert moved.status_code == 200, moved.text
    moved = moved.json()
    assert moved["moved"] is True and moved["listening"] == ["Microphone"]
    settled = moved["settled"]
    assert settled["at_utc_ms"] == NOW and settled["failed"] == []
    brought = {p["key"]: p for p in settled["brought"]}
    # What it had: taken now (where alerts go, BirdWeather, its locked recording), or so already.
    assert {"station_name", "location", "alerts", "birdweather", "pins", "microphone"} <= set(brought)
    assert brought["alerts"]["old"] == "1 Apprise address (ntfy)"
    assert set(brought["location"]) == {"key", "group", "title", "old", "new", "note", "href", "here"}
    targets = {t["name"]: t["kind"] for t in admin.get("/api/v2/notify/targets").json()["items"]}
    assert targets == {"From BirdNET-Pi": "apprise", "BirdWeather": "birdweather"}
    assert [c["pinned"] for c in clips_of(s.data)] == [0, 0, 0, 1]
    # And what can't come over says why, and where it is set here. The score a bird counted from is
    # one of those: a number of the model BirdNET-Pi ran, which the newer model here scores above,
    # so the station keeps its own.
    left = {p["key"]: p for p in settled["left"]}
    assert "min_conf" not in {p["key"] for p in (*settled["yours"], *settled["brought"])}
    assert left["min_conf"]["new"].startswith("Not brought over.") and left["min_conf"]["href"].endswith(
        "#sure-title"
    )
    assert admin.get("/api/v2/settings").json()["detection"]["min_conf"] == settings["detection"]["min_conf"]
    assert "password" in left and left["password"]["href"].endswith("#people-title")
    assert "when_full" in {p["key"] for p in settled["brought"]} and "when_full" not in left
    assert "hunter2" not in json.dumps(moved) and "abcdefgh12345678" not in json.dumps(moved)

    # Asked again, nothing is done twice: the same word of it comes back.
    app.state.wrennie.clock = lambda: NOW + 60_000
    again = admin.post("/api/v2/import/birdnetpi/moved").json()
    assert again["settled"] == settled
    assert admin.get("/api/v2/import/birdnetpi/moved").json()["settled"] == settled
    events = [e for e in admin.get("/api/v2/audit").json()["items"] if e["action"] == "settings_imported"]
    assert len(events) == 1
    assert everything_in(tmp_path / "home") == before


def test_a_station_that_has_moved_is_set_up_as_it_was_once_it_is_claimed(tmp_path):
    """The installer moved the station before anyone had an account. Making the first one is all
    there is to setting it up: BirdNET-Pi's settings have come over by the time its owner looks."""
    from fastapi.testclient import TestClient

    from wrennie import switch

    their = their_station(tmp_path)
    s = Station(tmp_path)
    s.con.close()

    def opened(data, *, moved: bool):
        app = create_app(data, clock=lambda: NOW, run_jobs=False)
        app.state.wrennie.beside = their
        if moved:
            (data.root / switch.STATUS).write_text(
                json.dumps({"at_utc_ms": NOW, "action": "over", "ok": True, "switched": True, "steps": []})
            )
        return app, TestClient(app)

    app, visitor = opened(s.data, moved=True)
    # Before there is an account, the welcome already knows which station this is.
    me = visitor.get("/api/v2/auth/me").json()
    assert me["setup_needed"] is True and me["moved"] is True
    claimed = visitor.post(
        "/api/v2/auth/setup",
        json={"code": app.state.wrennie.setup_code, "name": "ann", "password": "a long password"},
    )
    assert claimed.status_code == 200 and claimed.json()["moved"] is True, claimed.text
    visitor.headers["X-CSRF-Token"] = claimed.json()["csrf"]
    moved = visitor.get("/api/v2/import/birdnetpi/moved").json()
    assert moved["moved"] is True and moved["settled"]["at_utc_ms"] == NOW
    assert "alerts" in {p["key"] for p in moved["settled"]["brought"]}
    assert [t["name"] for t in visitor.get("/api/v2/notify/targets").json()["items"]] == ["From BirdNET-Pi"]
    actions = [e["action"] for e in visitor.get("/api/v2/audit").json()["items"]]
    assert "settings_imported" in actions and "setup" in actions

    # Beside a BirdNET-Pi that still runs, nothing is taken without its owner looking through it.
    other = Station(tmp_path / "beside")
    other.con.close()
    app, visitor = opened(other.data, moved=False)
    assert visitor.get("/api/v2/auth/me").json()["moved"] is False
    claimed = visitor.post(
        "/api/v2/auth/setup",
        json={"code": app.state.wrennie.setup_code, "name": "ann", "password": "a long password"},
    )
    assert claimed.status_code == 200 and claimed.json()["moved"] is False
    visitor.headers["X-CSRF-Token"] = claimed.json()["csrf"]
    assert visitor.get("/api/v2/import/birdnetpi/moved").json()["settled"] is None
    assert visitor.get("/api/v2/notify/targets").json()["items"] == []


@pytest.mark.parametrize(
    "card", ["default", "dsnoop:CARD=Device,DEV=0", "hw:1,0", "plughw:1,0", "sysdefault:CARD=Device"]
)
def test_the_microphone_a_station_moved_with_isnt_added_again(tmp_path, monkeypatch, card):
    """BirdNET-Pi's settings may name a sound card in another way than the one Wrennie took it over by.
    Once the station is claimed it still listens to that one microphone, once."""
    from fastapi.testclient import TestClient

    from wrennie import soundcards, switch

    usb = "plughw:CARD=Device,DEV=0"
    here = {"device": usb, "name": "USB Microphone", "card": "1", "id": "Device", "dev": "0", "usb": True}
    other = {**here, "device": "plughw:CARD=Other,DEV=0", "card": "2", "id": "Other"}
    monkeypatch.setattr(soundcards, "cards", lambda *_: [here, other])
    their = their_station(tmp_path)
    conf = re.sub(r"(?m)^(REC_CARD|RTSP_STREAM)=.*\n", "", CONF)
    (their.home / "birdnet.conf").write_text(f"{conf}REC_CARD={card}\nRTSP_STREAM=\n", encoding="utf-8")
    s = Station(tmp_path)
    s.con.close()
    (s.data.root / switch.STATUS).write_text(
        json.dumps({"at_utc_ms": NOW, "action": "over", "ok": True, "switched": True, "steps": []})
    )
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    ctx = app.state.wrennie
    ctx.beside = their
    now = ctx.settings_store.current()
    body = now.model_dump(mode="json", exclude={"revision"})
    body["sources"] = [{"name": "Microphone", "kind": "alsa", "device": usb}]
    ctx.settings_store.update(body, now.revision)
    ctx.settings = ctx.settings_store.current()
    visitor = TestClient(app)
    claimed = visitor.post(
        "/api/v2/auth/setup", json={"code": ctx.setup_code, "name": "ann", "password": "a long password"}
    )
    assert claimed.status_code == 200, claimed.text
    assert [(src.name, src.device) for src in ctx.settings.sources] == [("Microphone", usb)]
    settled = visitor.get("/api/v2/import/birdnetpi/moved").json()["settled"]
    assert "microphone" in {p["key"] for p in settled["brought"]}


def test_the_app_a_station_moved_from_is_called_by_the_name_its_owner_knows(tmp_path):
    """BirdNET is the model that names the birds; BirdNET-Pi and BirdNET-Pi Enhanced are apps that
    use it. The names are easily taken for each other, so the app is called by its full name:
    someone coming from Enhanced reads "BirdNET-Pi Enhanced", never a bare "BirdNET-Pi"."""
    import re

    from fastapi.testclient import TestClient

    from wrennie import switch
    from wrennie.oldapp import ENHANCED, PLAIN, named

    # Only the name in a sentence is set: not a folder, a longer name, or one already whole.
    assert (
        named("BirdNET-Pi still manages the disk with this setting", ENHANCED)
        == "BirdNET-Pi Enhanced still manages the disk with this setting"
    )
    assert named("A place called “From BirdNET-Pi”", ENHANCED) == "A place called “From BirdNET-Pi Enhanced”"
    for as_it_is in (
        "~/BirdNET-Pi/scripts",
        "BirdNET-Pi-Enhanced-Version",
        "BirdNET-Pi Enhanced is stopped",
        "",
    ):
        assert named(as_it_is, ENHANCED) == as_it_is
    assert named("BirdNET-Pi is stopped", PLAIN) == "BirdNET-Pi is stopped"

    # Enhanced is known by where it was fetched from, or by a page only it has.
    their = their_station(tmp_path)
    assert their.name == PLAIN and Beside(None, None).name == PLAIN
    (their.home / "scripts" / "release_updates.php").write_text("<?php // looks for a release\n")
    assert their.name == ENHANCED
    (their.home / "scripts" / "release_updates.php").unlink()
    (their.home / ".git").mkdir()
    (their.home / ".git" / "config").write_text(
        '[remote "origin"]\n\turl = https://github.com/zach7036/BirdNET-Pi-Enhanced-Version.git\n'
    )
    assert their.name == ENHANCED
    before = everything_in(tmp_path / "home")

    s = Station(tmp_path)
    s.con.close()
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    app.state.wrennie.beside = their
    (s.data.root / switch.STATUS).write_text(
        json.dumps({"at_utc_ms": NOW, "action": "over", "ok": True, "switched": True, "steps": []})
    )
    visitor = TestClient(app)
    # The welcome says where the station came from before there is an account.
    assert visitor.get("/api/v2/auth/me").json()["old_app"] == ENHANCED
    claimed = visitor.post(
        "/api/v2/auth/setup",
        json={"code": app.state.wrennie.setup_code, "name": "ann", "password": "a long password"},
    ).json()
    visitor.headers["X-CSRF-Token"] = claimed["csrf"]
    # What came over hasn't been shown yet: that is where its owner is taken, and what Today lists first.
    assert (claimed["moved"], claimed["moved_welcome"], claimed["old_app"]) == (True, True, ENHANCED)
    first = visitor.get("/api/v2/setup/checklist").json()["items"][0]
    assert (first["key"], first["title"], first["done"], first["href"]) == (
        "moved",
        "See what was brought over from BirdNET-Pi Enhanced",
        False,
        "/setup/moved",
    )

    moved = visitor.get("/api/v2/import/birdnetpi/moved").json()
    assert moved["name"] == ENHANCED
    said = [p for part in ("brought", "yours", "left", "failed") for p in moved["settled"][part]]
    assert len(said) > 5
    bare = re.compile(r"BirdNET-Pi(?! Enhanced)")
    for p in said:
        assert not bare.search(p["title"] + p["new"] + p["note"]), p
    assert any(ENHANCED in p["new"] + p["note"] for p in said)
    # What it had is said as it was written, and what its owner wrote is never reworded.
    name = next(p for p in said if p["key"] == "station_name")
    assert (name["old"], name["new"]) == ("Oak Hill", "Oak Hill")
    # The place its alerts go is named after it.
    assert [t["name"] for t in visitor.get("/api/v2/notify/targets").json()["items"]] == [
        "From BirdNET-Pi Enhanced"
    ]
    looked = {
        p["key"]: p
        for p in visitor.post("/api/v2/import/birdnetpi/settings", json={"beside": True}).json()["proposals"]
    }
    assert looked["alerts"]["kind"] == "same"  # (and it is known for the one already here)

    # Once the welcome has been read, nothing points to it as something left to do.
    assert visitor.post("/api/v2/setup/finish").status_code == 200
    me = visitor.get("/api/v2/auth/me").json()
    assert (me["moved"], me["moved_welcome"]) == (True, False)
    first = visitor.get("/api/v2/setup/checklist").json()["items"][0]
    assert (first["key"], first["done"]) == ("moved", True)

    # Whatever else the station answers says the name in full: the to-do list, how the switch went
    # (in the words root's helper left), why something was refused, and what its old addresses say.
    items = {i["key"]: i for i in visitor.get("/api/v2/setup/checklist").json()["items"]}
    assert items["switch"]["title"] == "Switch over from BirdNET-Pi Enhanced"
    assert items["switch"]["text"].startswith("BirdNET-Pi Enhanced is still in charge of the microphone")
    (s.data.root / switch.STATUS).write_text(
        json.dumps(
            {
                "at_utc_ms": NOW,
                "action": "over",
                "ok": True,
                "switched": True,
                "message": "Wrennie has taken over from BirdNET-Pi.",
                "steps": [
                    "BirdNET-Pi stopped recording.",
                    "BirdNET-Pi's tidying of its recordings carries on.",
                ],
            }
        )
    )
    last = visitor.get("/api/v2/switch").json()["last"]
    assert last["message"] == "Wrennie has taken over from BirdNET-Pi Enhanced."
    assert last["steps"] == [
        "BirdNET-Pi Enhanced stopped recording.",
        "BirdNET-Pi Enhanced's tidying of its recordings carries on.",
    ]
    refused = visitor.post("/api/v2/import/birdnetpi/settings", json={"files": {"odd.txt": "x"}})
    assert refused.status_code == 422
    assert refused.json()["detail"].startswith("odd.txt isn’t one of BirdNET-Pi Enhanced’s settings files.")
    gone = visitor.get("/api/v1/detections")
    assert gone.status_code == 410 and "BirdNET-Pi Enhanced’s /api/v1 isn’t here" in gone.json()["detail"]
    assert everything_in(tmp_path / "home") == before
