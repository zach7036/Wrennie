"""Bringing a long history in on a memory card: what the first install on a real Raspberry Pi asked
for. Where the station's database is the import's alone the history is written in one go, all of
it or none; BirdNET-Pi's recordings are listed as they are come upon and put in order once; how
far along the reading is, is said as it goes; and what came is said in words."""

from __future__ import annotations

import sqlite3

import pytest

from tests.test_importer_history import CARDINAL, DAY, JAY, TZ, events, name_of, old_station, recorded, row
from wrennie.importers import birdnetpi
from wrennie.importers.birdnetpi import ImportReport, import_birdnetpi, in_words
from wrennie.store import Repository, connect, migrate


def mode(con: sqlite3.Connection) -> str:
    return con.execute("PRAGMA journal_mode").fetchone()[0]


def mornings(days: int = 3, visits: int = 2) -> list[tuple]:
    """A cardinal and a jay on each of some mornings, a visit every ten minutes each. (The reading
    goes bird by bird and day by day, and what was read is written between days.)"""
    return [
        row(f"2026-09-{day + 1:02d}", f"07:{10 * i:02d}:00", *bird, 0.9)
        for bird in (CARDINAL, JAY)
        for day in range(days)
        for i in range(visits)
    ]


def test_alone_the_history_is_written_in_one_go(repo, data, tmp_path, monkeypatch):
    """Nobody else has the station's database open (installing, the station isn't running yet): the
    detections are written as one change, however many lots they are read in, and the database is
    as it was kept before, for the station to open."""
    monkeypatch.setattr(birdnetpi, "BATCH_EVENTS", 2)
    began = []
    whole = birdnetpi._Run._write

    def watched(self, batch):
        began.append((self.con.in_transaction, mode(self.con)))
        whole(self, batch)

    monkeypatch.setattr(birdnetpi._Run, "_write", watched)
    report = import_birdnetpi(old_station(tmp_path / "birds.db", mornings()), repo, TZ)
    assert report.events == 12 and len(events(repo)) == 12
    # Every lot was written inside the one change, kept in a plain journal meanwhile.
    assert len(began) > 2 and set(began) == {(True, "truncate")}
    assert mode(repo.con) == "wal" and not repo.con.in_transaction
    assert repo.con.execute("PRAGMA cache_size").fetchone()[0] == -16000  # (as the station keeps it)
    other = connect(data.db_path)  # the station, opening it afterwards
    assert other.execute("SELECT count(*) FROM events").fetchone()[0] == 12
    other.close()


def test_with_the_station_running_it_is_written_a_lot_at_a_time(repo, data, tmp_path, monkeypatch):
    """The app has the database open too, and writes to it as it listens: the import leaves the
    database as it is kept and writes a lot at a time, as it always did, so neither waits long on
    the other. What comes in is the same."""
    monkeypatch.setattr(birdnetpi, "BATCH_EVENTS", 2)
    station = connect(data.db_path)
    seen = []
    whole = birdnetpi._Run._write

    def watched(self, batch):
        seen.append(mode(self.con))
        whole(self, batch)
        # (Between lots the station can write: nothing of the import is holding the database.)
        assert not self.con.in_transaction
        Repository(station).set_meta("lots", str(len(seen)))

    monkeypatch.setattr(birdnetpi._Run, "_write", watched)
    report = import_birdnetpi(old_station(tmp_path / "birds.db", mornings()), repo, TZ)
    assert Repository(station).get_meta("lots") == str(len(seen))
    station.close()
    assert report.events == 12 and len(events(repo)) == 12
    assert len(seen) > 2 and set(seen) == {"wal"} and mode(repo.con) == "wal"


def test_alone_an_import_that_stops_halfway_leaves_nothing_behind(repo, tmp_path, monkeypatch):
    """All of it, or none: a station isn't left with half a history that looks like a whole one.
    Run again, it starts from the beginning."""
    monkeypatch.setattr(birdnetpi, "BATCH_EVENTS", 2)
    old = old_station(tmp_path / "birds.db", mornings())
    whole = birdnetpi._Run._write
    lots = []

    def stops(self, batch):
        lots.append(len(batch))
        if len(lots) == 3:
            raise OSError("the card was pulled out")
        whole(self, batch)

    monkeypatch.setattr(birdnetpi._Run, "_write", stops)
    with pytest.raises(OSError, match="pulled out"):
        import_birdnetpi(old, repo, TZ)
    assert repo.con.execute("SELECT count(*) FROM events").fetchone()[0] == 0
    assert repo.con.execute("SELECT count(*) FROM legacy_detections").fetchone()[0] == 0
    assert mode(repo.con) == "wal" and not repo.con.in_transaction
    monkeypatch.setattr(birdnetpi._Run, "_write", whole)
    again = import_birdnetpi(old, repo, TZ)
    assert again.events == 12 and again.already_imported == 0


def test_a_database_kept_in_memory_is_left_as_it_is(tmp_path):
    """(As the tests of other parts keep theirs.) Nothing about how it is kept is changed."""
    con = sqlite3.connect(":memory:", isolation_level=None)
    con.row_factory = sqlite3.Row
    migrate(con)
    with birdnetpi._to_itself(Repository(con)) as alone:
        assert alone is False and not con.in_transaction
    con.close()


def test_two_recordings_with_one_name_and_the_ones_that_stay_behind(tmp_path):
    """BirdNET-Pi's recordings are listed as they are come upon, day by day, and put in order
    once. Of two with one name (one copied to another folder, say) the first come upon is the one
    found; each name counts once among those that stay behind; and a list that was never used
    leaves them all behind."""
    theirs = tmp_path / "Extracted"
    first = name_of(CARDINAL[1], 0.9, DAY, "07:00:00")
    recorded(theirs, DAY, "Northern_Cardinal", first, b"the first come upon")
    recorded(theirs, "2026-09-28", "Northern_Cardinal", first, b"a copy of it, longer")
    recorded(theirs, DAY, "Blue_Jay", name_of(JAY[1], 0.8, DAY, "08:00:00"))
    recorded(theirs, DAY, "Blue_Jay", name_of(JAY[1], 0.8, DAY, "08:00:00") + ".png", b"a picture")
    index = birdnetpi._Recordings(theirs / "By_Date", tmp_path / "work")
    try:
        key = birdnetpi._key(first)
        found = index.find([key, "nothing-by-this-name.mp3"])
        assert list(found) == [key]
        path, size = found[key]
        assert DAY in path and size == len(b"the first come upon")
        assert index.left() == 2  # (the cardinal's once, and the jay's; never the picture)
        index.used({key: (path, size, True)})
        index.used({birdnetpi._key("unused.mp3"): ("somewhere", 1)})  # (found, and not gone with a detection)
        assert index.left() == 1
        kept = index.path
    finally:
        index.close()
    assert not kept.exists()


def test_a_recordings_name_is_its_key_whatever_became_of_its_colons():
    """Letters, digits, dots and dashes, in small letters: the same for a name in plain letters
    (the quick way) and one with others in it."""
    plain = "Ring-necked_Pheasant-44-2026-09-28-birdnet-RTSP_1-19:30:15.mp3"
    assert birdnetpi._key(plain) == "ring-neckedpheasant-44-2026-09-28-birdnet-rtsp1-193015.mp3"
    assert birdnetpi._key(plain.replace(":", "_")) == birdnetpi._key(plain)
    other = "Gråsparv's_Ñandú №5-91-2026-03-05-birdnet-09:15:32.MP3"
    slowly = "".join(ch for ch in other if ch.isalnum() or ch in ".-").casefold()
    assert birdnetpi._key(other) == slowly == "gråsparvsñandú5-91-2026-03-05-birdnet-091532.mp3"


def test_how_far_along_the_reading_is_is_said_as_it_goes(repo, tmp_path, monkeypatch):
    """A tenth of the way at a time, with about how long is left, and never the last tenth (it is
    over by then). On a quick computer it isn't said every few seconds: not at all, for a short
    history."""
    old = old_station(tmp_path / "birds.db", mornings(30, 1))
    quick = []
    import_birdnetpi(old, repo, TZ, progress=quick.append)
    assert not [m for m in quick if "read," in m]

    monkeypatch.setattr(birdnetpi, "BATCH_EVENTS", 1)
    monkeypatch.setattr(birdnetpi, "SAID_EVERY_S", 0.0)
    said = []
    import_birdnetpi(old, repo, TZ, progress=said.append)
    along = [m for m in said if "% read, " in m]
    assert [m.split("%")[0] for m in along] == [str(n) for n in range(10, 100, 10)]
    assert all(m.endswith(" left") for m in along) and said.index(along[0]) > said.index(
        "Reading 60 detections"
    )


def test_time_left_and_time_taken_are_said_roundly():
    assert birdnetpi._left(60, 100, 1000) == "about 9 minutes left"
    assert birdnetpi._left(60, 500, 1000) == "about a minute left"
    assert birdnetpi._left(60, 900, 1000) == "under a minute left"
    assert birdnetpi._left(0, 0, 1000) == "under a minute left"
    assert [birdnetpi._took(s) for s in (0.2, 46.4, 60, 830.29)] == [
        "1 second",
        "46 seconds",
        "1 minute",
        "13 minutes 50 seconds",
    ]


def test_what_came_is_said_in_words(data, tmp_path, capsys):
    """The command a person runs (the installer does, and shows what it prints) says what came in
    sentences: no table of numbers, and the old app by the name its owner knows."""
    from wrennie import cli
    from wrennie.settings import Location, Settings

    data.save(Settings(location=Location(timezone=TZ)))
    theirs = tmp_path / "BirdNET-Pi" / "scripts"
    theirs.mkdir(parents=True)
    (theirs / "release_updates.php").write_text("<?php", encoding="utf-8")  # (it is Enhanced)
    rows = mornings(1, 2)
    recordings = tmp_path / "Extracted"
    recorded(recordings, "2026-09-01", "Northern_Cardinal", rows[0][-1])
    recorded(recordings, DAY, "Blue_Jay", name_of(JAY[1], 0.7, DAY, "09:09:09"))  # no detection of it
    answer = (rows[2][-1], *JAY, "2026-09-01", "07:00:00", "confirmed")
    old = old_station(theirs / "birds.db", rows, reviews=[answer])
    done = cli.main(
        ["import-birdnetpi", "--db", str(old), "--data", str(data.root), "--clips", str(recordings)]
    )
    out = capsys.readouterr().out
    assert done == 0 and "{" not in out and '"detections"' not in out
    lines = [line.strip() for line in out.splitlines()]
    assert lines[0] == "Copying BirdNET-Pi Enhanced's database"
    said = " ".join(lines)
    assert "4 detections of 2 birds came over, in " in said and ", with 1 answer you gave." in said
    assert (
        "1 of its recordings plays in Wrennie, from where it is. BirdNET-Pi Enhanced no longer has the "
        "recordings of the other 3 detections: they are here without their sound." in said
    )
    assert (
        "1 recording stays behind in BirdNET-Pi Enhanced’s folder: it has no detection to go with, or is "
        "in a form the app can’t play." in said
    )
    assert "What BirdNET-Pi Enhanced counted counts here: 4 visits of 2 kinds of birds." in said
    # Folded as the installer folds its own lines: none wider than a terminal, the rest set in.
    assert all(len(line) <= 100 for line in out.splitlines())


def test_in_words_says_only_what_there_is():
    """A history with no recordings, answers or weather says none of them; one brought in again
    says what was here already; what may need putting right comes last."""
    bare = ImportReport(detections=1, kinds=1, seconds=61)
    assert in_words(bare) == ["1 detection of 1 bird came over, in 1 minute 1 second."]
    full = ImportReport(
        detections=1200,
        kinds=12,
        seconds=75.2,
        reviews=2,
        favorites=1,
        notes=3,
        pinned=1,
        weather_hours=24,
        already_imported=7,
        clips_missing=1,
        remarks=["Worth knowing."],
        warnings=["Worth putting right."],
    )
    assert in_words(full) == [
        "1,200 detections of 12 birds came over, in 1 minute 15 seconds, with 2 answers you gave, "
        "1 favorite, 3 notes, 1 recording you protected and the weather of 24 hours.",
        "7 visits were here already, from the time before: nothing is there twice.",
        "BirdNET-Pi no longer has the recording of 1 detection: it is here without its sound.",
        "Worth knowing.",
        "Worth putting right.",
    ]
