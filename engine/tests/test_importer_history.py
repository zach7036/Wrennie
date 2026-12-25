"""Bringing a BirdNET-Pi's history in, as it really is: answers about single recordings, birds a
person named, a history brought in more than once, clocks and zones, old bird names, sounds that
aren't birds, every recording of a visit, and a database still being written to. Every BirdNET-Pi
here is one this test lays out."""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import sqlite3
import unicodedata
from pathlib import Path

import pytest

from wrennie import recordings, startover
from wrennie.importers import birdnetpi
from wrennie.importers.birdnetpi import (
    NOTIFY_TO_ALERTS,
    CopyFailed,
    copy_live,
    held,
    import_birdnetpi,
    on_wrennie_scale,
)
from wrennie.importers.job import check_upload
from wrennie.store import queries as q
from wrennie.sun import sun_times
from wrennie.timeutil import computer_zone, local_stamp, local_to_utc_ms, zone

TZ = "America/Chicago"
HERE = (38.63, -90.2)  # (the demo station's made-up place)

SCHEMA = """
CREATE TABLE detections (Date DATE, Time TIME, Sci_Name VARCHAR(100) NOT NULL, Com_Name VARCHAR(100) NOT NULL,
  Confidence FLOAT, Lat FLOAT, Lon FLOAT, Cutoff FLOAT, Week INT, Sens FLOAT, Overlap FLOAT,
  File_Name VARCHAR(100) NOT NULL);
CREATE TABLE detection_reviews (id INTEGER PRIMARY KEY, file_name VARCHAR(100) NOT NULL UNIQUE,
  sci_name VARCHAR(100) NOT NULL, com_name VARCHAR(100) NOT NULL, date DATE NOT NULL, time TIME NOT NULL,
  status TEXT NOT NULL, reviewed_via TEXT, note TEXT, created_at TEXT);
CREATE TABLE review_rename_archive (id INTEGER PRIMARY KEY, old_file TEXT NOT NULL, new_file TEXT NOT NULL,
  snapshot_json TEXT NOT NULL, created_at INTEGER NOT NULL);
CREATE TABLE species_prefs (sci_name VARCHAR(100) PRIMARY KEY, com_name VARCHAR(100),
  favorite INTEGER NOT NULL DEFAULT 0, muted INTEGER NOT NULL DEFAULT 0,
  notify_mode TEXT NOT NULL DEFAULT 'default', custom_threshold FLOAT, crowned_clip VARCHAR(100), updated_at TEXT);
CREATE TABLE notes (id INTEGER PRIMARY KEY, date DATE, sci_name VARCHAR(100), file_name VARCHAR(100),
  body TEXT NOT NULL, created_at TEXT);
CREATE TABLE weather (Date DATE, Hour INT, Temp FLOAT, ConditionCode INT, IsDay INT, WindSpeed FLOAT,
  WindDirection INT, PRIMARY KEY(Date, Hour));
CREATE TABLE weather_local_observations (Id INTEGER PRIMARY KEY, RunId INTEGER NOT NULL, Date TEXT NOT NULL,
  Hour INTEGER NOT NULL, Field TEXT NOT NULL, Value REAL NOT NULL, Entity TEXT NOT NULL, ReportedAt REAL NOT NULL,
  UNIQUE(RunId, Field));
"""


def name_of(com: str, conf: float, date: str, clock: str, stream: str = "", suffix: str = ".mp3") -> str:
    """The name BirdNET-Pi gives a detection's recording."""
    return f"{com.replace(chr(39), '').replace(' ', '_')}-{round(conf * 100)}-{date}-birdnet-{stream}{clock}{suffix}"


def row(date, clock, sci, com, conf, *, file=None, sens=1.0, at=HERE, overlap=1.5):
    return (date, clock, sci, com, conf, *at, 0.4, 39, sens, overlap, file or name_of(com, conf, date, clock))


def old_station(path, rows, *, reviews=(), archive=(), prefs=(), notes=(), weather=(), own=()):
    """A BirdNET-Pi database: its detections, and as much of the rest as is given."""
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    con.executemany("INSERT INTO detections VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    con.executemany(
        "INSERT INTO detection_reviews (file_name, sci_name, com_name, date, time, status, reviewed_via, note, "
        "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [(*r, *(None,) * (9 - len(r))) for r in reviews],
    )
    con.executemany(
        "INSERT INTO review_rename_archive (old_file, new_file, snapshot_json, created_at) VALUES (?, ?, ?, ?)",
        archive,
    )
    con.executemany(
        "INSERT INTO species_prefs (sci_name, com_name, favorite, muted, notify_mode, custom_threshold, crowned_clip) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        prefs,
    )
    con.executemany(
        "INSERT INTO notes (date, sci_name, file_name, body, created_at) VALUES (?, ?, ?, ?, ?)", notes
    )
    con.executemany("INSERT INTO weather VALUES (?, ?, ?, ?, ?, ?, ?)", weather)
    con.executemany(
        "INSERT INTO weather_local_observations (RunId, Date, Hour, Field, Value, Entity, ReportedAt) "
        "VALUES (?, ?, ?, ?, ?, 'sensor.garden', 0)",
        own,
    )
    con.commit()
    con.close()
    return path


def events(repo) -> list[dict]:
    return [
        dict(r)
        for r in repo.con.execute(
            "SELECT e.*, s.sci_name, o.sci_name AS model_named FROM events e JOIN species s ON s.id = e.species_id "
            "LEFT JOIN species o ON o.id = e.original_species_id ORDER BY e.start_utc_ms, e.id"
        )
    ]


def reviews(repo) -> list[tuple]:
    return [
        tuple(r)
        for r in repo.con.execute(
            "SELECT e.start_utc_ms, r.verdict, r.source, r.reason FROM reviews r JOIN events e ON e.id = r.event_id "
            "ORDER BY e.start_utc_ms"
        )
    ]


def ms(date: str, clock: str) -> int:
    return local_to_utc_ms(date, clock, zone(TZ))


CARDINAL = ("Cardinalis cardinalis", "Northern Cardinal")
JAY = ("Cyanocitta cristata", "Blue Jay")
SPARROW = ("Passer domesticus", "House Sparrow")
FINCH = ("Haemorhous mexicanus", "House Finch")
OWL = ("Strix varia", "Barred Owl")
DAY = "2026-09-27"


def test_one_damaged_letter_doesnt_stop_the_import(repo, tmp_path):
    """A card that is wearing out leaves a letter that isn't one in a bird's name, now and then. That
    line comes over with the letter replaced, and so does everything after it."""
    db = old_station(
        tmp_path / "birds.db",
        [
            row(DAY, "06:10:00", *CARDINAL, 0.91),
            row(DAY, "06:20:00", *JAY, 0.88),
            row(DAY, "06:30:00", *OWL, 0.9),
        ],
    )
    con = sqlite3.connect(db)
    con.execute(
        "UPDATE detections SET Com_Name = CAST(x'426C7565204AFF79' AS TEXT) WHERE Sci_Name = ?", (JAY[0],)
    )
    con.commit()
    con.close()
    report = import_birdnetpi(db, repo, TZ)
    assert report.events == 3
    assert [e["sci_name"] for e in events(repo)] == [CARDINAL[0], JAY[0], OWL[0]]


# -- answers about single recordings, and birds a person named ----------------------------------------


def test_an_answer_about_one_recording_decides_that_recording_alone(repo, tmp_path):
    """BirdNET-Pi's answers were about one recording ("Other recordings are unchanged"): each makes an
    event of its own, and the visit around it is counted as the rest of it would be."""
    visit = [row(DAY, f"07:00:{s:02d}", *CARDINAL, 0.8) for s in (0, 3, 6, 9, 12)]
    flicker = [row(DAY, f"08:00:{s:02d}", *JAY, 0.9) for s in (0, 3, 6)]
    answers = [
        (visit[2][-1], *CARDINAL, DAY, "07:00:06", "false_positive", "guided_clip"),  # the middle one: a wren
        (flicker[0][-1], *JAY, DAY, "08:00:00", "hidden", "guided_clip"),  # the jay on the radio
        (flicker[2][-1], *JAY, DAY, "08:00:06", "confirmed", "guided_clip"),
    ]
    report = import_birdnetpi(old_station(tmp_path / "birds.db", visit + flicker, reviews=answers), repo, TZ)
    got = [(e["sci_name"], e["hits"], e["status"], e["flags"]) for e in events(repo)]
    assert got == [
        ("Cardinalis cardinalis", 4, "confirmed", ""),  # the other four, still one visit
        ("Cardinalis cardinalis", 1, "rejected", "birdnetpi_word"),  # (once: marked, were the no undone)
        ("Cyanocitta cristata", 1, "rejected", "not_wild"),
        ("Cyanocitta cristata", 1, "confirmed", ""),  # nobody answered for this one
        ("Cyanocitta cristata", 1, "verified", ""),
    ]
    assert report.reviews == 3 and (report.confirmed, report.verified, report.rejected) == (2, 1, 2)
    rejected = repo.con.execute(
        "SELECT count(*) FROM legacy_detections l JOIN events e ON e.id = l.event_id WHERE e.status = 'rejected'"
    ).fetchone()[0]
    assert rejected == 2  # one recording each, as on BirdNET-Pi
    assert any("hidden from the statistics" in r for r in report.remarks)


def test_a_bird_a_person_named_on_birdnet_pi_is_their_answer_not_a_guess(repo, tmp_path):
    """BirdNET-Pi puts the score at 0 when a person gives a recording another bird (its name keeps
    the model's score). That is a person's word: an event of its own, confirmed, and never rescaled
    into a guess. Where BirdNET-Pi Enhanced kept what the bird was before, it is "a different bird"
    as it is here: the model's bird is remembered."""
    named = row(DAY, "07:00:03", *SPARROW, 0.0, file=name_of(SPARROW[1], 0.8, DAY, "07:00:03"), sens=1.25)
    moved = row(DAY, "09:00:00", *SPARROW, 0.0, file=name_of(SPARROW[1], 0.7, DAY, "09:00:00"), sens=1.25)
    rows = [
        row(DAY, "07:00:00", *SPARROW, 0.45, sens=1.25),  # the model's own, around it
        named,
        row(DAY, "07:00:06", *SPARROW, 0.45, sens=1.25),
        moved,
    ]
    snapshot = {"metadata": {"review": None}, "evidence": None}
    archive = [
        (name_of(FINCH[1], 0.7, DAY, "09:00:00"), moved[-1], json.dumps(snapshot), 1790000000),
    ]
    old = old_station(tmp_path / "birds.db", [*rows, row(DAY, "06:00:00", *FINCH, 0.9)], archive=archive)
    report = import_birdnetpi(old, repo, TZ)
    sparrows = [e for e in events(repo) if e["sci_name"] == SPARROW[0]]
    faint = round(on_wrennie_scale(0.45, 1.25), 4)
    assert [(e["hits"], e["max_conf"], e["status"], e["model_named"]) for e in sparrows] == [
        (2, faint, "confirmed", None),  # the model's two faint ones, apart from the person's
        (1, 0.0, "verified", None),  # named by a person: what the model had said is lost
        (1, round(on_wrennie_scale(0.7, 1.25), 4), "verified", FINCH[0]),  # the model said finch
    ]
    assert reviews(repo) == [
        (ms(DAY, "07:00:03"), "yes", "import_named", None),  # no check of the model
        (ms(DAY, "09:00:00"), "no", "import", None),  # a check: the model was wrong about the finch
    ]
    assert report.named == 2 and report.species == 2  # the sparrow and the finch
    when = repo.con.execute("SELECT created_utc_ms FROM reviews WHERE verdict = 'no'").fetchone()[0]
    assert when == 1790000000 * 1000  # when the person named it


def test_answers_keep_their_notes_and_their_day_and_are_about_the_bird_they_named(repo, tmp_path):
    """An answer's note becomes a note on its detection, and the answer keeps the day it was given
    (BirdNET-Pi wrote it by its own clock). An answer kept from before a recording was given another
    bird is about that other bird: it isn't taken as said of this one."""
    rows = [row(DAY, "07:00:00", *CARDINAL, 0.6), row(DAY, "07:30:00", *JAY, 0.6)]
    answers = [
        (
            rows[0][-1],
            *CARDINAL,
            DAY,
            "07:00:00",
            "confirmed",
            "guided_clip",
            "Singing from the lilac",
            "2026-09-28 18:05:00",
        ),
        (rows[1][-1], *FINCH, DAY, "07:30:00", "false_positive", "guided_clip", None, "2026-09-28 18:06:00"),
        ("Gone-90-2026-09-01-birdnet-07:00:00.mp3", *JAY, "2026-09-01", "07:00:00", "confirmed", "visit"),
    ]
    report = import_birdnetpi(old_station(tmp_path / "birds.db", rows, reviews=answers), repo, TZ)
    cardinal, jay = events(repo)
    # (The jay has no answer of its own: it counts as BirdNET-Pi counted it, on its word.)
    assert (cardinal["status"], jay["status"], jay["flags"]) == ("verified", "confirmed", "birdnetpi_word")
    when = repo.con.execute("SELECT created_utc_ms FROM reviews").fetchone()[0]
    assert when == ms("2026-09-28", "18:05:00")
    note = repo.con.execute("SELECT * FROM notes").fetchone()
    assert (note["body"], note["event_id"], note["created_utc_ms"]) == (
        "Singing from the lilac",
        cardinal["id"],
        ms("2026-09-28", "18:05:00"),
    )
    assert report.reviews == 1 and report.notes == 1
    assert report.orphans == 2  # the one about the finch, and the one about a recording deleted there


def test_what_is_about_birds_never_heard_here_makes_no_bird(repo, tmp_path):
    """A favourite or a note about a bird with nothing heard of it (its detections were deleted on
    BirdNET-Pi) doesn't make it one of the station's birds. A note keeps its words and its day."""
    rows = [row(DAY, "07:00:00", *CARDINAL, 0.9)]
    prefs = [("Lophodytes cucullatus", "Hooded Merganser", 1, 0, "every_visit", None, None)]
    notes = [("2026-09-20", "Lophodytes cucullatus", None, "A pair on the pond", "2026-09-20 09:00:00")]
    report = import_birdnetpi(old_station(tmp_path / "birds.db", rows, prefs=prefs, notes=notes), repo, TZ)
    assert [r[0] for r in repo.con.execute("SELECT sci_name FROM species")] == [CARDINAL[0]]
    assert report.species == 1 and report.favorites == 0 and report.orphans == 2
    note = repo.con.execute("SELECT body, species_id, local_date FROM notes").fetchone()
    assert tuple(note) == ("A pair on the pond", None, "2026-09-20")


def test_the_rare_only_choice_is_alerts_only_when_its_news(repo, tmp_path):
    assert NOTIFY_TO_ALERTS["rare_only"] == "news"
    rows = [row(DAY, "07:00:00", *CARDINAL, 0.9)]
    prefs = [(*CARDINAL, 0, 0, "rare_only", None, None)]
    import_birdnetpi(old_station(tmp_path / "birds.db", rows, prefs=prefs), repo, TZ)
    assert repo.con.execute("SELECT alerts FROM species_prefs").fetchone()[0] == "news"


def test_a_birds_own_score_is_put_on_this_stations_scale(repo, tmp_path):
    rows = [row(DAY, "07:00:00", *CARDINAL, 0.9, sens=1.25)]
    prefs = [(*CARDINAL, 0, 0, "default", 0.8, None)]
    report = import_birdnetpi(old_station(tmp_path / "birds.db", rows, prefs=prefs), repo, TZ)
    assert report.own_scores[0]["here"] == round(on_wrennie_scale(0.8, 1.25), 2) == 0.86
    assert repo.con.execute("SELECT min_conf FROM species_prefs").fetchone() is None  # not set for them


# -- bringing it in again ----------------------------------------------------------------------------------


def test_bringing_it_in_again_finds_each_visit_by_any_of_its_recordings(repo, tmp_path):
    """A visit brought in before is known by any of its recordings: one the old station has deleted
    since doesn't make it new, what arrived since joins it, and nothing is counted twice."""
    first = [row(DAY, f"07:00:{s:02d}", *CARDINAL, 0.8) for s in (0, 3, 6)]
    old = old_station(tmp_path / "birds.db", first)
    import_birdnetpi(old, repo, TZ)
    (visit,) = events(repo)
    # Since then, on BirdNET-Pi: the visit's first recording deleted, and two more seconds of it heard.
    con = sqlite3.connect(old)
    con.execute("DELETE FROM detections WHERE File_Name = ?", (first[0][-1],))
    con.executemany(
        "INSERT INTO detections VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [row(DAY, "07:00:09", *CARDINAL, 0.95), row(DAY, "07:00:12", *CARDINAL, 0.7)],
    )
    con.commit()
    con.close()
    again = import_birdnetpi(old, repo, TZ)
    (now,) = events(repo)
    assert again.events == 0 and again.already_imported == 1 and now["id"] == visit["id"]
    assert (now["hits"], now["max_conf"], now["end_utc_ms"] - now["start_utc_ms"]) == (5, 0.95, 15_000)
    assert repo.con.execute("SELECT count(*) FROM legacy_detections").fetchone()[0] == 5
    counted = repo.con.execute("SELECT events FROM daily_species").fetchone()[0]
    assert counted == 1


def test_a_visit_said_no_to_stays_so_and_a_new_answer_is_about_its_own_recording(repo, tmp_path):
    first = [row(DAY, f"07:00:{s:02d}", *CARDINAL, 0.8) for s in (0, 3, 6)]
    jays = [row(DAY, f"08:00:{s:02d}", *JAY, 0.8) for s in (0, 3, 6)]
    old = old_station(tmp_path / "birds.db", first + jays)
    import_birdnetpi(old, repo, TZ)
    cardinal, jay = events(repo)
    repo.record_review(cardinal["id"], "no")  # said here: not a cardinal
    con = sqlite3.connect(old)
    con.execute(
        "INSERT INTO detections VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        row(DAY, "07:00:09", *CARDINAL, 0.9),
    )
    con.execute(  # and on BirdNET-Pi, the jay's last recording is found to be a mimic
        "INSERT INTO detection_reviews (file_name, sci_name, com_name, date, time, status, reviewed_via) "
        "VALUES (?, ?, ?, ?, ?, 'false_positive', 'guided_clip')",
        (jays[2][-1], *JAY, DAY, "08:00:06"),
    )
    con.commit()
    con.close()
    again = import_birdnetpi(old, repo, TZ)
    got = [(e["sci_name"], e["hits"], e["status"]) for e in events(repo)]
    assert got == [
        ("Cardinalis cardinalis", 4, "rejected"),  # it came, and the no stands
        ("Cyanocitta cristata", 2, "confirmed"),
        ("Cyanocitta cristata", 1, "rejected"),  # taken out of its visit, with its own answer
    ]
    assert again.events == 1 and again.reviews == 1
    moved = repo.con.execute(
        "SELECT event_id FROM legacy_detections WHERE file_name = ?", (jays[2][-1],)
    ).fetchone()[0]
    assert moved == events(repo)[2]["id"] and events(repo)[1]["id"] == jay["id"]


def test_a_recording_renamed_on_birdnet_pi_since_is_the_same_recording(repo, tmp_path):
    """Given another bird on BirdNET-Pi after its history came over, a recording is known by its new
    name: its detection becomes the person's bird here, the model's remembered, and nothing doubles."""
    finch = [row(DAY, f"07:00:{s:02d}", *FINCH, 0.8, sens=1.0) for s in (0, 3)]
    old = old_station(tmp_path / "birds.db", finch)
    import_birdnetpi(old, repo, TZ)
    renamed = name_of(SPARROW[1], 0.8, DAY, "07:00:03")
    con = sqlite3.connect(old)
    con.execute(
        "UPDATE detections SET Sci_Name = ?, Com_Name = ?, Confidence = 0, File_Name = ? WHERE File_Name = ?",
        (*SPARROW, renamed, finch[1][-1]),
    )
    con.execute(
        "INSERT INTO review_rename_archive (old_file, new_file, snapshot_json, created_at) VALUES (?, ?, '{}', ?)",
        (finch[1][-1], renamed, 1790000000),
    )
    con.commit()
    con.close()
    again = import_birdnetpi(old, repo, TZ)
    got = [(e["sci_name"], e["hits"], e["status"], e["flags"], e["model_named"]) for e in events(repo)]
    assert got == [  # (one chunk left of the finch's visit: it counts on BirdNET-Pi's word now)
        ("Haemorhous mexicanus", 1, "confirmed", "birdnetpi_word", None),
        ("Passer domesticus", 1, "verified", "birdnetpi_word", "Haemorhous mexicanus"),
    ]
    assert again.events == 1 and repo.con.execute("SELECT count(*) FROM legacy_detections").fetchone()[0] == 2


def test_notes_are_known_by_their_number_there(repo, tmp_path):
    """A note brought once isn't brought again, even when it was deleted here since; one an earlier
    version brought (known then by its words) isn't brought twice either."""
    rows = [row(DAY, "07:00:00", *CARDINAL, 0.9)]
    notes = [(DAY, CARDINAL[0], None, "First of the year", None), (DAY, CARDINAL[0], None, "Pair", None)]
    old = old_station(tmp_path / "birds.db", rows, notes=notes)
    cardinal = repo.ensure_species(*CARDINAL)
    repo.add_note("Pair", species_id=cardinal, local_date=DAY)  # brought by an earlier version
    first = import_birdnetpi(old, repo, TZ)
    assert first.notes == 1 and repo.con.execute("SELECT count(*) FROM notes").fetchone()[0] == 2
    repo.con.execute("DELETE FROM notes WHERE body = 'First of the year'")  # deleted here
    again = import_birdnetpi(old, repo, TZ)
    assert again.notes == 0 and [r[0] for r in repo.con.execute("SELECT body FROM notes")] == ["Pair"]


# -- clocks, zones and places ------------------------------------------------------------------------------


def test_the_autumn_hour_that_comes_twice_is_read_in_the_order_it_was_heard(repo, tmp_path):
    night = "2026-11-01"
    rows = [
        row(night, "01:30:00", *OWL, 0.9),
        row(night, "01:30:03", *OWL, 0.9),
        row(night, "01:55:00", *OWL, 0.9),
        row(night, "01:10:00", *OWL, 0.9),  # the clock has gone back: an hour later than 01:55
        row(night, "01:30:01", *OWL, 0.9),
        row(night, "02:20:00", *OWL, 0.9),
    ]
    import_birdnetpi(old_station(tmp_path / "birds.db", rows), repo, TZ)
    got = [(e["tz_offset_min"], e["hits"], e["local_hour"]) for e in events(repo)]
    assert got == [(-300, 2, 1), (-300, 1, 1), (-360, 1, 1), (-360, 1, 1), (-360, 1, 2)]
    starts = [e["start_utc_ms"] for e in events(repo)]
    assert starts[3] - starts[0] == 3_601_000  # the second 01:30, an hour and a second after the first


def test_computer_zone_is_the_one_the_clock_follows(tmp_path):
    etc = tmp_path / "etc"
    etc.mkdir()
    assert computer_zone(etc) is None
    (etc / "timezone").write_text("Europe/London\n", encoding="utf-8")
    assert computer_zone(etc) == "Europe/London"
    zones = tmp_path / "usr" / "share" / "zoneinfo" / "America"
    zones.mkdir(parents=True)
    (zones / "Chicago").write_bytes(b"TZif")
    try:
        os.symlink(zones / "Chicago", etc / "localtime")
    except OSError:
        pytest.skip("this computer doesn't let the test make links")
    assert computer_zone(etc) == "America/Chicago"  # what the clock follows wins
    (etc / "timezone").write_text("Not/AZone\n", encoding="utf-8")
    assert computer_zone(etc) == "America/Chicago"


def dawn_chorus(days: int = 8) -> list[tuple]:
    """A cardinal singing from half an hour before sunrise, through the morning, at HERE."""
    out = []
    for d in range(days):
        day = dt.date(2026, 6, 10) + dt.timedelta(days=d)
        rise = sun_times(day, *HERE, zone(TZ)).sunrise
        for minutes in range(-30, 300, 2):
            when = rise + dt.timedelta(minutes=minutes)
            out.append(row(when.date().isoformat(), when.strftime("%H:%M:%S"), *CARDINAL, 0.8))
    return out


def test_times_read_in_the_wrong_zone_are_found_out_by_the_dawn_chorus(repo, tmp_path):
    from wrennie.store import Repository, connect, migrate

    old = old_station(tmp_path / "birds.db", dawn_chorus())
    report = import_birdnetpi(old, repo, "UTC")
    assert report.dawn_shift_hours == pytest.approx(-5, abs=0.5)
    assert any("about 5 hours before sunrise" in w and "look 5 hours early" in w for w in report.warnings)
    con = connect(tmp_path / "another.db")
    migrate(con)
    right = import_birdnetpi(old, Repository(con), TZ)
    con.close()
    assert abs(right.dawn_shift_hours) < 1 and not any("sunrise" in w for w in right.warnings)


def test_a_station_that_moved_is_said(repo, tmp_path):
    rows = [row(DAY, "07:00:00", *CARDINAL, 0.9), row(DAY, "08:00:00", *CARDINAL, 0.9, at=(39.085, -90.2))]
    report = import_birdnetpi(old_station(tmp_path / "birds.db", rows), repo, TZ)
    assert any(
        "1 of BirdNET-Pi’s detections were made somewhere else, up to 51 km" in w for w in report.warnings
    )


def test_the_station_in_cli_reads_its_times_in_this_computers_zone(data, tmp_path, monkeypatch, capsys):
    from wrennie import cli, timeutil
    from wrennie.settings import Location, Settings

    data.save(Settings(location=Location(timezone=TZ)))
    old = old_station(tmp_path / "birds.db", [row(DAY, "07:00:00", *CARDINAL, 0.9)])
    monkeypatch.setattr(timeutil, "computer_zone", lambda: "Europe/London")
    assert (
        cli.main(
            ["import-birdnetpi", "--db", str(old), "--data", str(data.root), "--computer-zone", "--json"]
        )
        == 0
    )
    report = json.loads(capsys.readouterr().out.strip().splitlines()[-1])["report"]
    assert report["timezone"] == "Europe/London"
    assert "this computer’s own time zone" in report["remarks"][0]
    assert not list((data.root / "imports").glob("*"))  # the copy it read, and its list, are gone


# -- what the old station ran, and what it called its birds -------------------------------------------


def test_each_chunk_is_kept_so_the_history_can_be_judged_again(repo, tmp_path):
    """BirdNET-Pi counted every detection; Wrennie's rule asks for two clear chunks or one very clear
    one. What BirdNET-Pi counted counts, and every chunk's time and score stay, so the history can be
    judged by Wrennie's rule instead (``rejudge``), and back again."""
    rows = [
        row(DAY, "07:00:00", *CARDINAL, 0.75, sens=1.25),
        row(DAY, "07:00:03", *CARDINAL, 0.72, sens=1.25),
        row(DAY, "08:00:00", *JAY, 0.5, sens=1.25),
        row(DAY, "09:00:00", *FINCH, 0.45, sens=1.25),
    ]
    old = old_station(tmp_path / "birds.db", rows)
    report = import_birdnetpi(old, repo, TZ)
    assert report.birdnet_pi_counted == report.wrennie_counts == {"events": 3, "birds": 3}
    assert report.on_birdnet_pi_word == {"events": 2, "birds": 2}
    judged = import_birdnetpi(old, repo, TZ, rejudge=True)
    assert judged.birdnet_pi_counted == {"events": 3, "birds": 3}
    assert judged.wrennie_counts == {"events": 1, "birds": 1} and judged.on_birdnet_pi_word["events"] == 0
    assert any("BirdNET-Pi counted 3 visits of 3 kinds of birds" in r for r in judged.remarks)
    assert [(e["status"], e["flags"]) for e in events(repo)] == [
        ("confirmed", ""),
        ("unconfirmed", ""),
        ("unconfirmed", ""),
    ]
    back = import_birdnetpi(old, repo, TZ)
    assert back.wrennie_counts == {"events": 3, "birds": 3} and back.events == 0
    assert [(e["status"], e["flags"]) for e in events(repo)] == [
        ("confirmed", ""),
        ("confirmed", "birdnetpi_word"),
        ("confirmed", "birdnetpi_word"),
    ]
    kept = repo.con.execute(
        "SELECT file_name, at_utc_ms, conf FROM legacy_detections ORDER BY at_utc_ms"
    ).fetchall()
    assert [(r[1], r[2]) for r in kept] == [
        (ms(DAY, "07:00:00"), round(on_wrennie_scale(0.75, 1.25), 4)),
        (ms(DAY, "07:00:03"), round(on_wrennie_scale(0.72, 1.25), 4)),
        (ms(DAY, "08:00:00"), 0.5),
        (ms(DAY, "09:00:00"), round(on_wrennie_scale(0.45, 1.25), 4)),
    ]


def test_perch_scores_are_kept_as_they_were(repo, tmp_path):
    rows = [
        row(DAY, "07:00:00", *CARDINAL, 0.75, sens=1.25),
        row(DAY, "07:00:05", *CARDINAL, 0.75, sens=1.25),
    ]
    report = import_birdnetpi(old_station(tmp_path / "birds.db", rows), repo, TZ, conf={"MODEL": "Perch_v2"})
    (event,) = events(repo)
    assert (event["max_conf"], event["hits"], event["end_utc_ms"] - event["start_utc_ms"]) == (
        0.75,
        2,
        10_000,
    )
    assert report.rescaled == 0 and any("Perch_v2" in r for r in report.remarks)


def test_a_sensitivity_that_isnt_a_number_bends_nothing(repo, tmp_path):
    rows = [row(DAY, "07:00:00", *CARDINAL, 0.8, sens="1,25"), row(DAY, "08:00:00", *JAY, 0.8, sens=None)]
    report = import_birdnetpi(old_station(tmp_path / "birds.db", rows), repo, TZ)
    assert report.unreadable == 0 and [e["max_conf"] for e in events(repo)] == [0.8, 0.8]


def test_birds_named_by_the_first_birdnet_come_under_their_names_now(repo, tmp_path):
    kinglet = ("Regulus calendula", "Ruby-crowned Kinglet")
    rows = [
        row("2023-04-01", "07:00:00", *kinglet, 0.9),  # BirdNET V1
        row(DAY, "07:00:00", "Corthylio calendula", "Ruby-crowned Kinglet", 0.9),  # 2.4
        row(DAY, "08:00:00", "Amazilia brevirostris", "White-chested Emerald", 0.9),  # gone from 2.4
    ]
    prefs = [(*kinglet, 1, 0, "default", None, None)]
    report = import_birdnetpi(old_station(tmp_path / "birds.db", rows, prefs=prefs), repo, TZ)
    birds = sorted(r[0] for r in repo.con.execute("SELECT sci_name FROM species"))
    assert birds == ["Amazilia brevirostris", "Corthylio calendula"]  # one kinglet, under its name now
    assert report.renamed == 1 and report.favorites == 1
    assert report.unknown_names == ["Amazilia brevirostris"]
    assert any("Amazilia brevirostris" in w for w in report.warnings)


def test_birds_come_under_the_names_of_the_model_the_station_listens_with(repo, tmp_path):
    """BirdNET+ V3.0 follows a newer checklist than BirdNET-Pi's models did. A bird it names otherwise
    is the same bird here, under V3.0's name (the Cooper's Hawk is Astur cooperii now), and one it
    counts with another is counted with it (the Hoary Redpoll is a Redpoll), so that a station's
    history and what it hears from now on are one."""
    hawk = ("Accipiter cooperii", "Cooper's Hawk")
    rows = [
        row(DAY, "07:00:00", *hawk, 0.9),
        row(DAY, "08:00:00", "Acanthis hornemanni", "Hoary Redpoll", 0.9),
        row(DAY, "08:00:03", "Acanthis flammea", "Common Redpoll", 0.9),
    ]
    old = old_station(tmp_path / "birds.db", rows, prefs=[(*hawk, 1, 0, "default", None, None)])
    report = import_birdnetpi(old, repo, TZ)
    assert [(e["sci_name"], e["hits"]) for e in events(repo)] == [
        ("Astur cooperii", 1),
        ("Acanthis flammea", 2),
    ]
    assert (report.renamed, report.favorites, report.unknown_names) == (2, 1, [])
    assert any("names otherwise now" in r for r in report.remarks)
    favorite = repo.con.execute(
        "SELECT s.sci_name FROM species_prefs p JOIN species s ON s.id = p.species_id WHERE p.favorite"
    ).fetchall()
    assert [r[0] for r in favorite] == ["Astur cooperii"]


def test_names_come_in_the_stations_own_language(data, tmp_path, capsys):
    from wrennie import cli
    from wrennie.settings import Detection, Location, Settings
    from wrennie.store import connect

    data.save(Settings(location=Location(timezone=TZ), detection=Detection(language="de")))
    names = tmp_path / "model" / "l18n"
    names.mkdir(parents=True)
    (names / "labels_de.json").write_text(json.dumps({CARDINAL[0]: "Rotkardinal"}), encoding="utf-8")
    (names / "labels_en.json").write_text(json.dumps({CARDINAL[0]: "Northern Cardinal"}), encoding="utf-8")
    old = old_station(tmp_path / "birds.db", [row(DAY, "07:00:00", *CARDINAL, 0.9)])
    assert (
        cli.main(
            ["import-birdnetpi", "--db", str(old), "--data", str(data.root), "--names", str(names.parent)]
        )
        == 0
    )
    capsys.readouterr()
    con = connect(data.db_path)
    assert con.execute("SELECT common_name FROM species").fetchone()[0] == "Rotkardinal"
    con.close()


# -- sounds that aren't birds, and rows written twice ---------------------------------------------------


def test_sounds_that_arent_birds_are_never_birds(repo, tmp_path):
    dog = ("Dog", "Dog")
    rows = [
        row(DAY, "07:00:00", *dog, 0.9),
        row(DAY, "07:00:03", *dog, 0.9),
        row(DAY, "09:00:00", *dog, 0.5),  # faint: not noted, as the station wouldn't
        row(DAY, "07:30:00", "Human vocal", "Human vocal", 0.9),
        row(DAY, "08:00:00", *CARDINAL, 0.9),
    ]
    old = old_station(tmp_path / "birds.db", rows)
    report = import_birdnetpi(old, repo, TZ, other_sounds=True)
    assert [e["sci_name"] for e in events(repo)] == [CARDINAL[0]]
    # (Under the name the station's model has for one, as it would note one it heard itself.)
    assert [tuple(r) for r in repo.con.execute("SELECT label, hits FROM other_sounds")] == [
        ("Canis familiaris", 2)
    ]
    assert [s["name"] for s in q.other_sounds(repo.con, DAY)] == ["Dog"]
    assert (report.other_sounds, report.sounds_left_out) == (1, 2)
    assert import_birdnetpi(old, repo, TZ, other_sounds=True).other_sounds == 0  # (not twice)
    quiet = import_birdnetpi(old_station(tmp_path / "quiet.db", rows[:2]), repo, TZ)  # not noting them
    assert (quiet.other_sounds, quiet.sounds_left_out, quiet.events) == (0, 2, 0)


def test_rows_written_twice_count_once_and_each_stream_is_its_own(repo, tmp_path):
    twice = row(DAY, "07:00:00", *CARDINAL, 0.75)
    rows = [
        twice,
        twice,  # the same recording written twice
        row(DAY, "07:00:00", *CARDINAL, 0.74),  # the same moment from a second analysis of it
        row(DAY, "08:00:00", *JAY, 0.75, file=name_of(JAY[1], 0.75, DAY, "08:00:00", "RTSP_1-")),
        row(DAY, "08:00:00", *JAY, 0.75, file=name_of(JAY[1], 0.75, DAY, "08:00:00", "RTSP_2-")),
    ]
    report = import_birdnetpi(old_station(tmp_path / "birds.db", rows), repo, TZ)
    assert report.duplicates == 1
    got = [
        (e["sci_name"], e["hits"], e["flags"], name)
        for e in events(repo)
        for name in repo.con.execute("SELECT name FROM sources WHERE id = ?", (e["source_id"],)).fetchone()
    ]
    assert got == [  # one moment each: not sure enough by itself, on either stream
        ("Cardinalis cardinalis", 1, "birdnetpi_word", "BirdNET-Pi import"),
        ("Cyanocitta cristata", 1, "birdnetpi_word", "BirdNET-Pi import, stream 1"),
        ("Cyanocitta cristata", 1, "birdnetpi_word", "BirdNET-Pi import, stream 2"),
    ]
    assert repo.con.execute("SELECT count(*) FROM legacy_detections").fetchone()[0] == 4


# -- weather ---------------------------------------------------------------------------------------------


def test_weather_that_cant_be_read_is_passed_over_and_the_rest_comes(repo, tmp_path):
    rows = [row(DAY, "07:00:00", *CARDINAL, 0.9)]
    weather = [
        (DAY, None, 50.0, 0, 1, 5.0, 180),  # no hour
        (DAY, 1, "n/a", 0, 1, 5.0, 180),
        (DAY, 2, 41.0, 0, 1, None, None),  # night, though it says day (an early BirdNET-Pi)
        (DAY, 12, 68.0, 3, 1, 10.0, 200),
        (DAY, 13, 68.0, 3, 1, 10.0, 200),
    ]
    own = [
        (1, DAY, 12, "Temp", 59.0),
        (2, DAY, 12, "Temp", 60.8),  # the later reading stands
        (2, DAY, 12, "WindSpeed", 0.0),
        (2, DAY, 14, "ConditionCode", 61),  # an hour only the station's own sensors had
        (3, DAY, 14, "Humidity", 50.0),
    ]
    report = import_birdnetpi(old_station(tmp_path / "birds.db", rows, weather=weather, own=own), repo, TZ)
    assert (report.weather_hours, report.weather_skipped, report.weather_own_hours) == (3, 2, 2)
    assert report.events == 1 and report.kinds == 1  # the rest came after it
    hours = {
        r["local_hour"]: tuple(r)[2:]
        for r in repo.con.execute(
            "SELECT local_date, local_hour, temp_c, condition_code, is_day, wind_ms, source, own FROM weather_hourly"
        )
    }
    assert hours[2] == (5.0, 0, 0, None, "birdnet-pi", "")
    assert hours[12] == (16.0, 3, 1, 0.0, "home-assistant", "temp=1,wind=1")  # its own sensors' readings
    assert hours[13] == (20.0, 3, 1, 4.47, "birdnet-pi", "")
    assert hours[14] == (None, 61, 1, None, "home-assistant", "sky=1")
    assert any("2 hours of BirdNET-Pi’s weather" in w for w in report.warnings)


def test_a_part_that_fails_leaves_the_rest_to_come(repo, tmp_path):
    old = old_station(
        tmp_path / "birds.db", [row(DAY, "07:00:00", *CARDINAL, 0.9)], notes=[(DAY, None, None, "Hi", None)]
    )
    con = sqlite3.connect(old)
    con.executescript("DROP TABLE species_prefs; CREATE TABLE species_prefs (sci_name TEXT, oddly TEXT);")
    con.execute("INSERT INTO species_prefs VALUES (?, 'x')", (CARDINAL[0],))
    con.commit()
    con.close()
    report = import_birdnetpi(old, repo, TZ)
    assert any("preferences couldn’t be brought in" in w for w in report.warnings)
    assert report.notes == 1 and report.events == 1 and report.kinds == 1


# -- recordings ------------------------------------------------------------------------------------------


def recorded(root, day: str, folder: str, name: str, body: bytes = b"ID3 a recording") -> None:
    """A recording where BirdNET-Pi keeps it (named as this computer can hold it)."""
    where = root / "By_Date" / day / folder
    where.mkdir(parents=True, exist_ok=True)
    (where / held(name)).write_bytes(body)


def test_every_recording_of_a_visit_comes_the_clearest_first(repo, tmp_path):
    """Each of a visit's recordings BirdNET-Pi still has is linked, the clearest first so it is the one
    that plays (or, when it is gone, the clearest left), each beginning where BirdNET-Pi cut it: a
    second and a half before its chunk (or as its EXTRACTION_LENGTH said). The one crowned there is
    the one pinned here, and the report says what stays behind."""
    visit = [
        row(DAY, "07:00:00", *CARDINAL, 0.8),
        row(DAY, "07:00:03", *CARDINAL, 0.95),
        row(DAY, "07:00:06", *CARDINAL, 0.9),
    ]
    gone_best = [
        row(DAY, "08:00:00", *JAY, 0.8),
        row(DAY, "08:00:03", *JAY, 0.95),
        row(DAY, "08:00:06", *JAY, 0.9),
    ]
    theirs = tmp_path / "Extracted"
    for r in visit + [gone_best[0], gone_best[2]]:  # (the jay's clearest was tidied away there)
        recorded(theirs, DAY, r[3].replace(" ", "_"), r[-1])
    recorded(theirs, DAY, "Blue_Jay", name_of(JAY[1], 0.7, DAY, "09:09:09"))  # no detection of it
    recorded(theirs, DAY, "Blue_Jay", name_of(JAY[1], 0.8, DAY, "08:00:00") + ".png", b"a picture")
    prefs = [(*CARDINAL, 0, 0, "default", None, visit[0][-1])]  # crowned: the faintest of them
    old = old_station(tmp_path / "birds.db", visit + gone_best, prefs=prefs)
    report = import_birdnetpi(old, repo, TZ, clips_root=theirs, conf={"EXTRACTION_LENGTH": "10"})
    assert (report.clips_linked, report.clips_missing, report.recordings_left, report.pinned) == (5, 1, 1, 1)
    clips = repo.con.execute(
        "SELECT c.*, l.file_name FROM clips c JOIN legacy_detections l ON l.clip_id = c.id ORDER BY c.id"
    ).fetchall()
    assert [c["file_name"] for c in clips] == [
        visit[1][-1],
        visit[2][-1],
        visit[0][-1],
        gone_best[2][-1],
        gone_best[0][-1],
    ]
    cardinal = events(repo)[0]["start_utc_ms"]
    assert [c["start_offset_ms"] for c in clips[:3]] == [3000 - 3500, 6000 - 3500, -3500]
    assert [c["pinned"] for c in clips] == [0, 0, 1, 0, 0]
    assert all(
        c["external"] == 1 and c["species_id"] is not None and c["start_utc_ms"] == cardinal
        for c in clips[:3]
    )
    jay = events(repo)[1]["id"]
    played = repo.con.execute(
        "SELECT l.file_name FROM clips c JOIN legacy_detections l ON l.clip_id = c.id WHERE c.event_id = ? "
        "ORDER BY c.pinned DESC, c.id LIMIT 1",
        (jay,),
    ).fetchone()[0]
    assert played == gone_best[2][-1]  # the clearest it still has
    again = import_birdnetpi(old, repo, TZ, clips_root=theirs)
    assert (again.clips_linked, again.recordings_left) == (0, 1)


def test_a_recording_is_found_wherever_birdnet_pi_put_it(repo, tmp_path):
    """Under a folder a "/" in its bird's name nested and a name cut short (as an older BirdNET-Pi
    left them), under another folder, with its colons changed on the way, in any form that plays;
    and one in a form the app can't play stays behind, counted."""
    theirs = tmp_path / "Extracted"
    reed = ("Acrocephalus scirpaceus", "Kärrsångare/Rörsångare")
    cut = "Rörsångare-85-2026-09-27-birdnet-07:00:00.mp3"
    recorded(theirs, DAY, "Kärrsångare/Rörsångare/Kärrsångare", cut)
    wav = name_of(CARDINAL[1], 0.9, DAY, "07:10:00", suffix=".wavpcm")
    recorded(theirs, DAY, "Cardinal_Renamed", wav)
    colons = name_of(JAY[1], 0.9, DAY, "07:20:00", suffix=".ogg")
    recorded(theirs, DAY, "Blue_Jay", colons.replace(":", "_"))
    aiff = name_of(FINCH[1], 0.9, DAY, "07:30:00", suffix=".aiff")
    recorded(theirs, DAY, "House_Finch", aiff)
    rows = [
        row(DAY, "07:00:00", *reed, 0.85, file=cut),
        row(DAY, "07:10:00", *CARDINAL, 0.9, file=wav),
        row(DAY, "07:20:00", *JAY, 0.9, file=colons),
        row(DAY, "07:30:00", *FINCH, 0.9, file=aiff),
    ]
    report = import_birdnetpi(old_station(tmp_path / "birds.db", rows), repo, TZ, clips_root=theirs)
    assert (report.clips_linked, report.clips_missing, report.recordings_left) == (3, 0, 1)
    codecs = [r[0] for r in repo.con.execute("SELECT codec FROM clips ORDER BY id")]
    assert codecs == ["mp3", "wav", "vorbis"]
    assert (
        repo.con.execute("SELECT count(*) FROM clips c WHERE c.path LIKE '%Kärrsångare%'").fetchone()[0] == 1
    )


def test_recordings_a_backup_brings_go_where_its_tool_put_them(tmp_path):
    """BirdNET-Pi's backup keeps a recording under nested folders when its bird's name had a "/" in
    it: it comes; one in a form the app can't play doesn't, and is counted."""
    import io
    import tarfile

    from wrennie.importers import oldbackup
    from wrennie.settings import DataDir

    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name, body in (
            (
                "By_Date/2026-09-27/Kärrsångare/Rörsångare/Kärrsångare/Rörsångare-85-2026-09-27-birdnet-07:00:00.mp3",
                b"a",
            ),
            ("By_Date/2026-09-27/House_Finch/House_Finch-90-2026-09-27-birdnet-07:30:00.aiff", b"b"),
            ("By_Date/2026-09-27/House_Finch/House_Finch-90-2026-09-27-birdnet-07:30:00.aiff.png", b"c"),
        ):
            info = tarfile.TarInfo(name)
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
    incoming = oldbackup.Incoming(DataDir(tmp_path / "station"), recordings=True, now_ms=1)
    incoming.feed(out.getvalue())
    brought = incoming.finish()
    assert (brought.recordings, brought.left_out) == (1, 1)
    kept = [p.relative_to(brought.folder).parts for p in brought.folder.rglob("*") if p.is_file()]
    assert len(kept) == 1 and kept[0][:5] == (
        "By_Date",
        "2026-09-27",
        "Kärrsångare",
        "Rörsångare",
        "Kärrsångare",
    )


def test_the_library_plays_each_of_a_detections_recordings(tmp_path):
    from tests.conftest import signed_in
    from tests.test_notify import NOW, Station
    from wrennie.api import create_app

    s = Station(tmp_path)
    theirs = tmp_path / "Extracted"
    visit = [row(DAY, "07:00:00", *CARDINAL, 0.8), row(DAY, "07:00:03", *CARDINAL, 0.95)]
    for n, r in enumerate(visit):
        recorded(theirs, DAY, "Northern_Cardinal", r[-1], f"recording {n}".encode())
    import_birdnetpi(old_station(tmp_path / "birds.db", visit), s.repo, TZ, clips_root=theirs)
    s.con.close()
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    admin = signed_in(app, s.data)
    items = admin.get("/api/v2/recordings").json()["items"]
    assert len(items) == 2 and items[0]["id"] == items[1]["id"]  # one detection, two recordings
    heard = sorted(admin.get(i["clip"]["url"]).content for i in items)
    assert heard == [b"recording 0", b"recording 1"]
    event = items[0]["id"]
    assert admin.get(f"/api/v2/clips/{event}").content == b"recording 1"  # the clearest plays first
    assert admin.get(f"/api/v2/clips/{event}?clip=999999").status_code == 404
    assert admin.post("/api/v2/import/birdnetpi?timezone=Not/AZone", content=b"x").status_code == 422


def test_a_detection_with_several_recordings_comes_back_whole(repo, data, tmp_path):
    """Deleted and put back after its number was taken, a detection's recordings keep names of
    their own, and stay known as the recordings of its chunks."""

    theirs = tmp_path / "Extracted"
    visit = [row(DAY, "07:00:00", *CARDINAL, 0.8), row(DAY, "07:00:03", *CARDINAL, 0.95)]
    for r in visit:
        recorded(theirs, DAY, "Northern_Cardinal", r[-1])
    import_birdnetpi(old_station(tmp_path / "birds.db", visit), repo, TZ, clips_root=theirs, adopt=data.clips)
    (event,) = events(repo)
    before = [r[0].rsplit("/", 1)[1] for r in repo.con.execute("SELECT path FROM clips ORDER BY id")]
    assert before[0] == f"{event['id']}.mp3" and before[1].startswith(f"{event['id']}-")
    recordings.delete(data, repo.con, [event["id"]], user_id=None, now_ms=1)
    taken = repo.insert_event(  # its number is someone else's now
        species_id=event["species_id"],
        source_id=event["source_id"],
        model_id=event["model_id"],
        start_ms=1,
        end_ms=2,
        stamp=local_stamp(1, zone(TZ)),
        max_conf=0.9,
        mean_conf=0.9,
        hits=1,
    )
    repo.con.execute("UPDATE events SET id = ? WHERE id = ?", (event["id"], taken))
    back = recordings.restore(data, repo.con, [event["id"]])["ids"][event["id"]]
    after = [r[0] for r in repo.con.execute("SELECT path FROM clips WHERE event_id = ? ORDER BY id", (back,))]
    assert back != event["id"] and [p.rsplit("/", 1)[1] for p in after] == [
        f"{back}.mp3",
        f"{back}{before[1][len(str(event['id'])) :]}",
    ]
    assert all((data.clips / p).is_file() for p in after)
    linked = repo.con.execute(
        "SELECT count(*) FROM legacy_detections l JOIN clips c ON c.id = l.clip_id WHERE l.event_id = ?",
        (back,),
    ).fetchone()[0]
    assert linked == 2


# -- a database still being written to ----------------------------------------------------------------


def detections_in(path) -> int:
    con = sqlite3.connect(path)
    try:
        return con.execute("SELECT count(*) FROM detections").fetchone()[0]
    finally:
        con.close()


def test_a_live_database_is_copied_without_holding_it_up(tmp_path, monkeypatch):
    old = old_station(tmp_path / "birds.db", [row(DAY, "07:00:00", *CARDINAL, 0.9)])
    copy = tmp_path / "copy.db"
    copy_live(old, copy)
    assert detections_in(copy) == 1

    # Written to while it was being copied: copied again, straight after.
    real, calls = shutil.copyfile, []

    def copying(src, dst):
        calls.append(src)
        if len(calls) == 1:
            writer = sqlite3.connect(old)
            writer.execute(
                "INSERT INTO detections VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                row(DAY, "08:00:00", *JAY, 0.9),
            )
            writer.commit()
            writer.close()
        return real(src, dst)

    monkeypatch.setattr(birdnetpi.shutil, "copyfile", copying)
    copy_live(old, copy)
    assert len(calls) == 2 and detections_in(copy) == 2
    monkeypatch.setattr(birdnetpi.shutil, "copyfile", real)

    # A write under way (its journal live) is waited out; one that never ends is said so.
    journal = tmp_path / "birds.db-journal"
    journal.write_bytes(birdnetpi.JOURNAL_HEADER + b"\0" * 504)
    with pytest.raises(CopyFailed, match="kept writing"):
        copy_live(old, copy, tries=2, pause=0)
    journal.write_bytes(b"\0" * 512)  # (a journal left empty is no write)
    copy_live(old, copy, tries=2, pause=0)

    # A database that is damaged is said to be, and what isn't one at all, too.
    broken = tmp_path / "broken.db"
    broken.write_bytes(old.read_bytes()[:100] + b"\xff" * (len(old.read_bytes()) - 100))
    with pytest.raises(CopyFailed, match="damaged"):
        copy_live(broken, copy)
    (tmp_path / "words.db").write_text("not a database", encoding="utf-8")
    with pytest.raises(CopyFailed, match="isn’t a database"):
        copy_live(tmp_path / "words.db", copy)
    assert not (tmp_path / "copy.db.part").exists()

    # One in WAL mode, whose readers never hold up its writer, is copied by SQLite.
    wal = old_station(tmp_path / "wal.db", [row(DAY, "07:00:00", *CARDINAL, 0.9)])
    con = sqlite3.connect(wal)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute(
        "INSERT INTO detections VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", row(DAY, "09:00:00", *JAY, 0.9)
    )
    con.commit()
    copy_live(wal, copy)
    con.close()
    assert detections_in(copy) == 2


def test_the_birdnet_pi_beside_is_read_in_this_computers_zone_from_a_copy(tmp_path):
    """The app asks for the BirdNET-Pi on the same computer to be read from a copy, in this
    computer's own zone (unless a zone is given), with its birdnet.conf; an uploaded copy is read
    where it is."""
    from tests.conftest import signed_in
    from tests.test_moving_beside import their_station
    from tests.test_notify import NOW, Station
    from wrennie.api import create_app

    s = Station(tmp_path)
    s.con.close()
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    admin = signed_in(app, s.data)
    app.state.wrennie.beside = their_station(tmp_path)
    asked = []
    app.state.wrennie.importer._begin = lambda what, command, total, remove: (
        asked.append((command, remove)) or True
    )
    app.state.wrennie.importer.state = lambda: {"what": "history"}

    assert admin.post("/api/v2/import/birdnetpi/beside").status_code == 202
    command, remove = asked[-1]
    assert "--computer-zone" in command and "--no-snapshot" not in command
    conf = command[command.index("--conf") + 1]
    assert Path(conf).read_text(encoding="utf-8").startswith('SITE_NAME="Oak Hill"') and remove == (
        Path(conf),
    )
    assert admin.post("/api/v2/import/birdnetpi/beside?timezone=Europe/London").status_code == 202
    command, _ = asked[-1]
    assert "--computer-zone" not in command and command[command.index("--tz") + 1] == "Europe/London"
    assert admin.post("/api/v2/import/birdnetpi/beside?timezone=Mars/Olympus").status_code == 422

    upload = old_station(tmp_path / "upload.db", [row(DAY, "07:00:00", *CARDINAL, 0.9)]).read_bytes()
    assert admin.post("/api/v2/import/birdnetpi", content=upload).status_code == 202
    command, _ = asked[-1]
    assert "--no-snapshot" in command and "--computer-zone" not in command


def test_a_live_database_is_counted_at_once(tmp_path):
    old = old_station(
        tmp_path / "birds.db", [row(DAY, "07:00:00", *CARDINAL, 0.9), row(DAY, "07:10:00", *CARDINAL, 0.9)]
    )
    con = sqlite3.connect(old)
    con.execute("DELETE FROM detections WHERE Time = '07:00:00'")
    con.commit()
    con.close()
    assert (check_upload(old), check_upload(old, live=True)) == (
        1,
        2,
    )  # about how many: its last row's number


# -- odd rows, and what must not go astray ------------------------------------------------------------------


def test_two_birds_with_one_name_heard_at_one_moment_both_come(repo, tmp_path):
    """Two birds can have one name in the old station's language: heard as surely at one moment,
    BirdNET-Pi gave both the same recording. The history comes all the same, and only once."""
    same = name_of("Weißbauchamazilie", 0.8, DAY, "07:00:00")
    rows = [
        row(DAY, "07:00:00", "Avis prima", "Weißbauchamazilie", 0.8, file=same),
        row(DAY, "07:00:00", "Avis secunda", "Weißbauchamazilie", 0.8, file=same),
        row(DAY, "07:00:03", "Avis secunda", "Weißbauchamazilie", 0.9),
        row(DAY, "08:00:00", *JAY, 0.9),
    ]
    old = old_station(tmp_path / "birds.db", rows)
    assert import_birdnetpi(old, repo, TZ).events == 3
    held = [(e["sci_name"], e["start_utc_ms"], e["hits"]) for e in events(repo)]
    assert held == [
        ("Avis prima", ms(DAY, "07:00:00"), 1),
        ("Avis secunda", ms(DAY, "07:00:00"), 2),
        ("Cyanocitta cristata", ms(DAY, "08:00:00"), 1),
    ]
    assert import_birdnetpi(old, repo, TZ).events == 0 and len(events(repo)) == 3


def test_a_recordings_number_given_to_another_takes_nothing_from_it(repo, data, tmp_path):
    """The number of a recording that was deleted goes to the next one the station makes. What is
    then said on BirdNET-Pi of the first one's detection leaves the new recording where it is."""
    rows = [row(DAY, f"07:00:{s:02d}", *CARDINAL, 0.8 + s / 100) for s in (0, 3, 6)]
    old = old_station(tmp_path / "birds.db", rows)
    folder = tmp_path / "Extracted" / "By_Date" / DAY / "Northern_Cardinal"
    folder.mkdir(parents=True)
    (folder / rows[0][-1]).write_bytes(b"sound")
    import_birdnetpi(old, repo, TZ, clips_root=tmp_path / "Extracted")
    [cardinal] = events(repo)
    recordings.delete_recordings(data, repo.con, [cardinal["id"]], user_id=None, now_ms=ms(DAY, "09:00:00"))
    jay = repo.insert_event(
        species_id=repo.ensure_species(*JAY),
        source_id=repo.ensure_source("Yard", "alsa"),
        model_id=cardinal["model_id"],
        start_ms=ms(DAY, "10:00:00"),
        end_ms=ms(DAY, "10:00:03"),
        stamp=local_stamp(ms(DAY, "10:00:00"), zone(TZ)),
        max_conf=0.9,
        mean_conf=0.9,
        hits=2,
    )
    repo.add_clip(
        jay, "jay.opus", codec="opus", sample_rate=48000, duration_ms=6000, size_bytes=4, start_offset_ms=-900
    )
    con = sqlite3.connect(old)
    con.execute(
        "INSERT INTO detection_reviews (file_name, sci_name, com_name, date, time, status, reviewed_via) "
        "VALUES (?, ?, ?, ?, '07:00:00', 'false_positive', 'guided_clip')",
        (rows[0][-1], *CARDINAL, DAY),
    )
    con.commit()
    con.close()
    import_birdnetpi(old, repo, TZ, clips_root=tmp_path / "Extracted")
    assert [e["hits"] for e in events(repo)] == [1, 2, 2]  # (the answer is about its own recording)
    assert [tuple(c) for c in repo.con.execute("SELECT event_id, path, start_offset_ms FROM clips")] == [
        (jay, "jay.opus", -900)
    ]


def test_detections_that_cant_be_read_are_said(repo, tmp_path):
    rows = [
        row(DAY, "07:00:00", *CARDINAL, 0.9),
        row(DAY, "7 o'clock", *CARDINAL, 0.9),
        (*row(DAY, "07:10:00", *CARDINAL, 0.9)[:-1], ""),  # no recording's name
    ]
    report = import_birdnetpi(old_station(tmp_path / "birds.db", rows), repo, TZ)
    assert report.unreadable == 2 and len(events(repo)) == 1
    said = birdnetpi.in_words(report)
    assert said[0].startswith("1 detection of 1 bird came over")
    assert (
        "2 of BirdNET-Pi’s detections couldn’t be read, and were left out: a date, time, score, bird or "
        "recording’s name is missing or damaged." in said
    )


def test_a_name_with_accents_is_found_however_they_are_written(repo, tmp_path):
    """A recording that has been on a Mac can come back with each accent as a letter of its own."""
    heard = row(DAY, "07:00:00", "Cyanistes caeruleus", "Mésange bleue", 0.9)
    folder = tmp_path / "Extracted" / "By_Date" / DAY / "Mesange_bleue"
    folder.mkdir(parents=True)
    apart = unicodedata.normalize("NFD", heard[-1])
    assert apart != heard[-1]
    (folder / apart).write_bytes(b"sound")
    old = old_station(tmp_path / "birds.db", [heard])
    report = import_birdnetpi(old, repo, TZ, clips_root=tmp_path / "Extracted")
    assert (report.clips_linked, report.recordings_left) == (1, 0)


def test_brought_in_again_after_starting_over_it_is_as_the_first_time(repo, data, tmp_path):
    """As its report advises when the times were read in the wrong zone: a note is on its
    detection again, and what came is told once."""
    rows = [row(DAY, "07:00:00", *CARDINAL, 0.9), row(DAY, "08:00:00", *JAY, 0.9)]
    old = old_station(
        tmp_path / "birds.db",
        rows,
        reviews=[(rows[1][-1], *JAY, DAY, "08:00:00", "confirmed", None, "By the gate", None)],
        notes=[(DAY, CARDINAL[0], rows[0][-1], "Pair", None), (DAY, None, None, "Rain", None)],
    )

    def notes() -> list[tuple]:
        return [
            tuple(r)
            for r in repo.con.execute(
                "SELECT n.body, s.sci_name FROM notes n LEFT JOIN events e ON e.id = n.event_id "
                "LEFT JOIN species s ON s.id = e.species_id ORDER BY n.body"
            )
        ]

    import_birdnetpi(old, repo, "America/New_York")
    first, had = birdnetpi.came(repo.con), notes()
    assert had == [("By the gate", JAY[0]), ("Pair", CARDINAL[0]), ("Rain", None)]
    startover.start_over(data)
    import_birdnetpi(old, repo, TZ)
    assert notes() == had
    assert birdnetpi.came(repo.con) == first and first["reviews"] == 1


def test_a_damaged_index_doesnt_keep_the_history_from_coming(repo, tmp_path):
    """Of a card that is wearing out, too: what BirdNET-Pi finds its rows by is damaged, and every row
    is there. The copy is mended, and BirdNET-Pi's own file is left as it is."""
    rows = [row(DAY, f"{h:02d}:{m:02d}:00", *JAY, 0.9) for h in range(5, 20) for m in range(60)]
    old = old_station(tmp_path / "birds.db", rows)
    con = sqlite3.connect(old)
    con.execute("CREATE INDEX detections_File_Name ON detections (File_Name)")
    con.commit()
    tables = dict(con.execute("SELECT name, rootpage FROM sqlite_master").fetchall())
    size = con.execute("PRAGMA page_size").fetchone()[0]
    con.close()

    def damage(what: str) -> bytes:
        raw = bytearray(old.read_bytes())
        at = (tables[what] - 1) * size
        raw[at : at + 64] = bytes(64)
        old.write_bytes(raw)
        return bytes(raw)

    damaged, copy = damage("detections_File_Name"), tmp_path / "copy.db"
    copy_live(old, copy, pause=0)
    assert import_birdnetpi(copy, repo, TZ).events == len(rows)
    assert old.read_bytes() == damaged
    damage("detections")  # and where the rows themselves are damaged, that is said
    with pytest.raises(CopyFailed, match="damaged"):
        copy_live(old, tmp_path / "again.db", pause=0)
    assert not list(tmp_path.glob("again.db*"))
