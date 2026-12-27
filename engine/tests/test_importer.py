import datetime as dt
import sqlite3

import pytest

from tests.conftest import likely_here
from wrennie.importers.birdnetpi import import_birdnetpi, on_wrennie_scale
from wrennie.insights import Ctx
from wrennie.insights.migration import migration
from wrennie.store import reviewing
from wrennie.store.queries import Evidence, species_detail, species_list
from wrennie.timeutil import local_to_utc_ms, zone

NOW_MS = local_to_utc_ms("2026-09-28", "12:00:00", zone("America/Chicago"))

DETECTIONS = [
    # Date, Time, Sci, Com, Confidence, File_Name
    (
        "2026-09-27",
        "06:30:00",
        "Cardinalis cardinalis",
        "Northern Cardinal",
        0.81,
        "Northern_Cardinal-81-2026-09-27-birdnet-06-30-00.mp3",
    ),
    (
        "2026-09-27",
        "06:30:03",
        "Cardinalis cardinalis",
        "Northern Cardinal",
        0.93,
        "Northern_Cardinal-93-2026-09-27-birdnet-06-30-03.mp3",
    ),
    (
        "2026-09-27",
        "06:30:06",
        "Cardinalis cardinalis",
        "Northern Cardinal",
        0.77,
        "Northern_Cardinal-77-2026-09-27-birdnet-06-30-06.mp3",
    ),
    (
        "2026-09-27",
        "07:00:00",
        "Cardinalis cardinalis",
        "Northern Cardinal",
        0.88,
        "Northern_Cardinal-88-2026-09-27-birdnet-07-00-00.mp3",
    ),
    (
        "2026-09-27",
        "06:30:01",
        "Cyanocitta cristata",
        "Blue Jay",
        0.74,
        "Blue_Jay-74-2026-09-27-birdnet-06-30-01.mp3",
    ),
    (
        "2026-11-01",
        "01:30:00",
        "Strix varia",
        "Barred Owl",
        0.9,
        "Barred_Owl-90-2026-11-01-birdnet-01-30-00.mp3",
    ),
    ("not-a-date", "xx", "Strix varia", "Barred Owl", 0.9, "broken.mp3"),
]


def make_birdnetpi(path, clips_root=None):
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE detections (Date DATE, Time TIME, Sci_Name VARCHAR(100) NOT NULL, Com_Name VARCHAR(100) NOT NULL,
          Confidence FLOAT, Lat FLOAT, Lon FLOAT, Cutoff FLOAT, Week INT, Sens FLOAT, Overlap FLOAT,
          File_Name VARCHAR(100) NOT NULL);
        CREATE TABLE detection_reviews (id INTEGER PRIMARY KEY, file_name VARCHAR(100) NOT NULL UNIQUE,
          sci_name VARCHAR(100) NOT NULL, com_name VARCHAR(100) NOT NULL, date DATE NOT NULL, time TIME NOT NULL,
          status TEXT NOT NULL, reviewed_via TEXT, note TEXT, created_at TEXT);
        CREATE TABLE species_prefs (sci_name VARCHAR(100) PRIMARY KEY, com_name VARCHAR(100),
          favorite INTEGER NOT NULL DEFAULT 0, muted INTEGER NOT NULL DEFAULT 0,
          notify_mode TEXT NOT NULL DEFAULT 'default', custom_threshold FLOAT, crowned_clip VARCHAR(100),
          updated_at TEXT);
        CREATE TABLE notes (id INTEGER PRIMARY KEY, date DATE, sci_name VARCHAR(100), file_name VARCHAR(100),
          body TEXT NOT NULL, created_at TEXT);
        CREATE TABLE weather (Date DATE, Hour INT, Temp FLOAT, ConditionCode INT, IsDay INT, WindSpeed FLOAT,
          WindDirection INT, PRIMARY KEY(Date, Hour));
    """)
    con.executemany(
        "INSERT INTO detections (Date, Time, Sci_Name, Com_Name, Confidence, File_Name) VALUES (?, ?, ?, ?, ?, ?)",
        DETECTIONS,
    )
    con.executemany(
        "INSERT INTO detection_reviews (file_name, sci_name, com_name, date, time, status) VALUES (?, ?, ?, ?, ?, ?)",
        [
            (
                DETECTIONS[2][5],
                "Cardinalis cardinalis",
                "Northern Cardinal",
                "2026-09-27",
                "06:30:06",
                "confirmed",
            ),
            (DETECTIONS[4][5], "Cyanocitta cristata", "Blue Jay", "2026-09-27", "06:30:01", "false_positive"),
        ],
    )
    con.executemany(
        "INSERT INTO species_prefs (sci_name, com_name, favorite, muted, notify_mode, crowned_clip) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [
            ("Cardinalis cardinalis", "Northern Cardinal", 1, 0, "every_visit", DETECTIONS[1][5]),
            ("Cyanocitta cristata", "Blue Jay", 0, 1, "default", None),
        ],
    )
    con.execute(
        "INSERT INTO notes (date, sci_name, file_name, body, created_at) VALUES (?, ?, ?, ?, ?)",
        ("2026-09-27", "Cardinalis cardinalis", DETECTIONS[0][5], "Pair in the lilac", "2026-09-27 08:00:00"),
    )
    con.execute("INSERT INTO weather VALUES ('2026-09-27', 6, 50.0, 0, 0, 10.0, 180)")
    con.commit()
    con.close()
    if clips_root is not None:
        folder = clips_root / "By_Date" / "2026-09-27" / "Northern_Cardinal"
        folder.mkdir(parents=True)
        (folder / DETECTIONS[1][5]).write_bytes(b"ID3fake-mp3")


@pytest.fixture
def legacy(tmp_path):
    db = tmp_path / "birds.db"
    clips = tmp_path / "Extracted"
    make_birdnetpi(db, clips)
    return db, clips


def test_import_merges_chunks_and_keeps_every_link(repo, legacy):
    db, clips = legacy
    report = import_birdnetpi(db, repo, "America/Chicago", clips_root=clips)
    assert report.detections == 7 and report.unreadable == 1
    # Cardinal 06:30 (two chunks, and the third, which its owner confirmed, apart), cardinal 07:00,
    # blue jay, owl.
    assert report.events == 5
    rows = {  # by bird, and the minute and second of the hour it began
        (r["sci_name"], r["start_utc_ms"] // 1000 % 3600): r
        for r in repo.con.execute(
            "SELECT e.*, s.sci_name FROM events e JOIN species s ON s.id = e.species_id"
        )
    }
    merged, confirmed = rows[("Cardinalis cardinalis", 1800)], rows[("Cardinalis cardinalis", 1806)]
    assert (merged["hits"], merged["max_conf"], merged["status"]) == (2, 0.93, "confirmed")
    assert merged["end_utc_ms"] - merged["start_utc_ms"] == 6000
    assert (confirmed["hits"], confirmed["max_conf"], confirmed["status"]) == (1, 0.77, "verified")
    assert rows[("Cyanocitta cristata", 1801)]["status"] == "rejected"
    assert repo.con.execute("SELECT count(*) FROM legacy_detections").fetchone()[0] == 6
    assert report.reviews == 2 and report.favorites == 1 and report.muted == 1 and report.notes == 1
    assert report.clips_linked == 1 and report.pinned == 1 and report.weather_hours == 1
    assert report.kinds == 3 and report.species == 3  # cardinal, blue jay, owl: all new to this station
    assert (report.confirmed, report.verified, report.rejected, report.unconfirmed) == (3, 1, 1, 0)


def test_imported_preferences_notes_and_weather(repo, legacy):
    db, clips = legacy
    import_birdnetpi(db, repo, "America/Chicago", clips_root=clips)
    prefs = {
        r["sci_name"]: r
        for r in repo.con.execute(
            "SELECT s.sci_name, p.* FROM species_prefs p JOIN species s ON s.id = p.species_id"
        )
    }
    assert (
        prefs["Cardinalis cardinalis"]["favorite"] == 1
        and prefs["Cardinalis cardinalis"]["alerts"] == "every"
    )
    assert prefs["Cyanocitta cristata"]["alerts"] == "never"
    note = repo.con.execute("SELECT * FROM notes").fetchone()
    assert note["body"] == "Pair in the lilac" and note["event_id"] is not None
    weather = repo.con.execute("SELECT temp_c, wind_ms FROM weather_hourly").fetchone()
    assert weather["temp_c"] == 10.0 and abs(weather["wind_ms"] - 4.47) < 0.01


def test_rollups_reflect_reviews_after_import(repo, legacy):
    db, clips = legacy
    import_birdnetpi(db, repo, "America/Chicago", clips_root=clips)
    counts = {
        r["sci_name"]: r["events"]
        for r in repo.con.execute(
            "SELECT s.sci_name, d.events FROM daily_species d JOIN species s ON s.id = d.species_id "
            "WHERE d.local_date = '2026-09-27'"
        )
    }
    assert counts == {"Cardinalis cardinalis": 3}  # the rejected blue jay no longer counts


def test_daylight_saving_times_import_unambiguously(repo, legacy):
    db, _ = legacy
    import_birdnetpi(db, repo, "America/Chicago")
    owl = repo.con.execute(
        "SELECT e.* FROM events e JOIN species s ON s.id = e.species_id WHERE s.sci_name = 'Strix varia'"
    ).fetchone()
    assert owl["local_date"] == "2026-11-01" and owl["local_hour"] == 1 and owl["tz_offset_min"] == -300


def test_running_the_import_twice_adds_nothing(repo, legacy):
    db, clips = legacy
    import_birdnetpi(db, repo, "America/Chicago", clips_root=clips)
    second = import_birdnetpi(db, repo, "America/Chicago", clips_root=clips)
    assert second.events == 0 and second.already_imported == 5 and second.reviews == 0
    assert second.kinds == 0 and second.species == 0 and second.clips_linked == 0
    assert repo.con.execute("SELECT count(*) FROM events").fetchone()[0] == 5


def test_what_was_deleted_here_stays_deleted_when_history_comes_in_again(repo, legacy, data):
    from wrennie import recordings

    db, clips = legacy
    import_birdnetpi(db, repo, "America/Chicago", clips_root=clips)
    cardinal = repo.con.execute(
        "SELECT e.id FROM events e JOIN species s ON s.id = e.species_id "
        "WHERE s.sci_name = 'Cardinalis cardinalis' ORDER BY e.start_utc_ms LIMIT 1"
    ).fetchone()[0]
    recordings.delete(data, repo.con, [cardinal], user_id=None, now_ms=NOW_MS)
    again = import_birdnetpi(db, repo, "America/Chicago", clips_root=clips)
    assert again.events == 0 and again.already_imported == 5
    # ...and after its thirty days are up, too.
    recordings.purge(data, repo.con, event_ids=[cardinal])
    later = import_birdnetpi(db, repo, "America/Chicago", clips_root=clips)
    assert later.events == 0 and repo.con.execute("SELECT count(*) FROM events").fetchone()[0] == 4
    assert (
        clips / "By_Date" / "2026-09-27" / "Northern_Cardinal" / DETECTIONS[1][5]
    ).is_file()  # theirs, untouched


def test_the_source_database_is_never_modified(repo, legacy):
    db, _ = legacy
    before = db.read_bytes()
    import_birdnetpi(db, repo, "America/Chicago")
    assert db.read_bytes() == before


def test_a_database_without_detections_is_refused(tmp_path, repo):
    other = tmp_path / "other.db"
    sqlite3.connect(other).execute("CREATE TABLE x (y)").connection.commit()
    with pytest.raises(ValueError, match="no detections table"):
        import_birdnetpi(other, repo, "UTC")


def make_simple(path, rows, reviews=()):
    """A minimal BirdNET-Pi database: detections with their sensitivity, and optional reviews."""
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE detections (Date DATE, Time TIME, Sci_Name VARCHAR(100) NOT NULL, Com_Name VARCHAR(100) NOT NULL,
          Confidence FLOAT, Sens FLOAT, File_Name VARCHAR(100) NOT NULL);
        CREATE TABLE detection_reviews (id INTEGER PRIMARY KEY, file_name VARCHAR(100) NOT NULL UNIQUE,
          sci_name VARCHAR(100) NOT NULL, com_name VARCHAR(100) NOT NULL, date DATE NOT NULL, time TIME NOT NULL,
          status TEXT NOT NULL, reviewed_via TEXT, note TEXT, created_at TEXT);
    """)
    con.executemany("INSERT INTO detections VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    con.executemany(
        "INSERT INTO detection_reviews (file_name, sci_name, com_name, date, time, status, reviewed_via) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(*r, None)[:7] for r in reviews],  # a seventh value says how it was answered (reviewed_via)
    )
    con.commit()
    con.close()


WEAK = [
    # A lone 0.45 guess, two middling chunks, and a strong pair (sensitivity 1.0 leaves scores as they are).
    ("2026-09-27", "05:10:00", "Passerella iliaca", "Fox Sparrow", 0.45, 1.0, "a.mp3"),
    ("2026-09-27", "06:00:00", "Setophaga palmarum", "Palm Warbler", 0.62, 1.0, "b1.mp3"),
    ("2026-09-27", "06:00:03", "Setophaga palmarum", "Palm Warbler", 0.66, 1.0, "b2.mp3"),
    ("2026-09-27", "07:00:00", "Cardinalis cardinalis", "Northern Cardinal", 0.72, 1.0, "c1.mp3"),
    ("2026-09-27", "07:00:03", "Cardinalis cardinalis", "Northern Cardinal", 0.75, 1.0, "c2.mp3"),
]


def test_what_birdnet_pi_counted_counts_and_the_weak_ones_are_marked(repo, tmp_path):
    """Everything BirdNET-Pi counted counts here. What Wrennie's own rule wouldn't have counted is
    marked as counting on BirdNET-Pi's word, and what its owner confirmed is a person's yes."""
    db = tmp_path / "weak.db"
    make_simple(
        db, WEAK, [("b1.mp3", "Setophaga palmarum", "Palm Warbler", "2026-09-27", "06:00:00", "confirmed")]
    )
    report = import_birdnetpi(db, repo, "America/Chicago")
    assert (report.confirmed, report.verified, report.unconfirmed) == (3, 1, 0)
    status = sorted(
        (r["sci_name"], r["max_conf"], r["status"], r["flags"])
        for r in repo.con.execute(
            "SELECT s.sci_name, e.max_conf, e.status, e.flags FROM events e JOIN species s ON s.id = e.species_id"
        )
    )
    assert status == [
        ("Cardinalis cardinalis", 0.75, "confirmed", ""),  # clear by itself: twice at 0.7 or better
        ("Passerella iliaca", 0.45, "confirmed", "birdnetpi_word"),
        ("Setophaga palmarum", 0.62, "verified", "birdnetpi_word"),  # the recording its owner confirmed
        ("Setophaga palmarum", 0.66, "confirmed", "birdnetpi_word"),  # and the one beside it
    ]
    counted = {
        r[0]: r[1]
        for r in repo.con.execute(
            "SELECT s.sci_name, sum(d.events) FROM daily_species d JOIN species s ON s.id = d.species_id GROUP BY 1"
        )
    }
    assert counted == {"Setophaga palmarum": 2, "Cardinalis cardinalis": 1, "Passerella iliaca": 1}
    # (The one bird is the sparrow: the warbler has a person's yes.)
    assert report.on_birdnet_pi_word == {"events": 2, "birds": 1}
    assert report.remarks[1:] == [  # (after the one about the zone its times were read in)
        "Birds that BirdNET-Pi counted also count here: 4 visits of 3 kinds of birds. From now on, Wrennie "
        "counts a bird when it’s heard clearly twice, or once very clearly.",
        "1 bird was only ever heard faintly or once. It counts here because BirdNET-Pi counted it. If you know "
        "it isn’t around, you can leave it out on its page.",
    ]


def test_judged_by_wrennie_rule_weak_detections_wait_as_unconfirmed(repo, tmp_path):
    """Judged again by Wrennie's own rule (``rejudge``), an old station that saved everything above
    0.4 doesn't fill the yard list with guesses, and what its owner confirmed still counts."""
    db = tmp_path / "weak.db"
    make_simple(
        db, WEAK, [("b1.mp3", "Setophaga palmarum", "Palm Warbler", "2026-09-27", "06:00:00", "confirmed")]
    )
    report = import_birdnetpi(db, repo, "America/Chicago", rejudge=True)
    # (Counted once the answers are in: the confirmed palm warbler is a person's yes, not the rule's.)
    assert (report.confirmed, report.verified, report.unconfirmed) == (1, 1, 2)
    status = sorted(
        (r["sci_name"], r["max_conf"], r["status"])
        for r in repo.con.execute(
            "SELECT s.sci_name, e.max_conf, e.status FROM events e JOIN species s ON s.id = e.species_id"
        )
    )
    assert status == [
        ("Cardinalis cardinalis", 0.75, "confirmed"),
        ("Passerella iliaca", 0.45, "unconfirmed"),
        ("Setophaga palmarum", 0.62, "verified"),  # the recording its owner confirmed
        ("Setophaga palmarum", 0.66, "unconfirmed"),  # and the one beside it, which nobody answered for
    ]
    counted = {
        r[0]
        for r in repo.con.execute(
            "SELECT s.sci_name FROM daily_species d JOIN species s ON s.id = d.species_id"
        )
    }
    assert counted == {"Setophaga palmarum", "Cardinalis cardinalis"}


def test_scores_move_to_wrennie_scale(repo, tmp_path):
    # BirdNET-Pi's sensitivity 1.25 is a flatter curve: 0.70 there is 0.76 on Wrennie's scale.
    assert on_wrennie_scale(0.7, 1.25) == pytest.approx(0.756, abs=0.002)
    assert on_wrennie_scale(0.4, 1.25) == pytest.approx(0.368, abs=0.002)
    assert on_wrennie_scale(0.8, 1.0) == 0.8 and on_wrennie_scale(0.8, None) == 0.8
    assert on_wrennie_scale(0.0, 1.25) == pytest.approx(0.0, abs=1e-6)
    db = tmp_path / "sens.db"
    make_simple(
        db, [("2026-09-27", "07:00:00", "Cardinalis cardinalis", "Northern Cardinal", 0.8, 1.25, "c.mp3")]
    )
    report = import_birdnetpi(db, repo, "America/Chicago")
    event = repo.con.execute("SELECT max_conf, status FROM events").fetchone()
    assert event["max_conf"] == pytest.approx(0.864, abs=0.002) and event["status"] == "confirmed"
    assert report.rescaled == 1


def asked(repo) -> list[tuple[str, str]]:
    """The birds Review asks about, and why."""
    found = reviewing.questions(repo.con, dt.date(2026, 9, 28), NOW_MS, Evidence())
    names = dict(repo.con.execute("SELECT id, common_name FROM species").fetchall())
    return [(names[f["species_id"]], f["kind"]) for f in found]


def test_what_came_over_is_never_asked_about(repo, tmp_path):
    db = tmp_path / "weak.db"
    make_simple(db, WEAK[:1])
    import_birdnetpi(db, repo, "America/Chicago")
    assert asked(repo) == []  # no recording came along
    event_id = repo.con.execute("SELECT id FROM events").fetchone()[0]
    repo.add_clip(
        event_id,
        str(tmp_path / "a.mp3"),
        codec="mp3",
        sample_rate=48000,
        duration_ms=0,
        size_bytes=1,
        start_offset_ms=0,
        external=True,
    )
    # Its recording came too, and still: a bird a BirdNET-Pi brought over isn't new here.
    assert asked(repo) == [] and repo.con.execute("SELECT origin FROM events").fetchone()[0] == "import"


def test_established_birds_count_on_one_clear_detection(repo, tmp_path):
    """Judged by Wrennie's own rule (``rejudge``), a bird the history shows is here (two strong
    days) counts on a single clear detection; one heard only once, faintly, still waits."""
    db = tmp_path / "standing.db"
    rows = [
        ("2026-09-20", "07:00:00", "Cardinalis cardinalis", "Northern Cardinal", 0.9, 1.0, "c1.mp3"),
        ("2026-09-21", "07:00:00", "Cardinalis cardinalis", "Northern Cardinal", 0.9, 1.0, "c2.mp3"),
        ("2026-09-22", "07:00:00", "Cardinalis cardinalis", "Northern Cardinal", 0.74, 1.0, "c3.mp3"),
        ("2026-09-22", "08:00:00", "Cardinalis cardinalis", "Northern Cardinal", 0.55, 1.0, "c4.mp3"),
        ("2026-09-22", "07:30:00", "Setophaga palmarum", "Palm Warbler", 0.74, 1.0, "p1.mp3"),
    ]
    make_simple(db, rows)
    report = import_birdnetpi(db, repo, "America/Chicago", rejudge=True)
    got = {
        r["name"]: r["status"]
        for r in repo.con.execute(
            "SELECT s.common_name || ' ' || e.local_date || ' ' || e.max_conf AS name, e.status "
            "FROM events e JOIN species s ON s.id = e.species_id"
        )
    }
    assert got["Northern Cardinal 2026-09-22 0.74"] == "confirmed"  # established: one clear detection counts
    assert got["Northern Cardinal 2026-09-22 0.55"] == "unconfirmed"  # below the clear line, never
    assert got["Palm Warbler 2026-09-22 0.74"] == "unconfirmed"  # not established here
    assert report.established == 1 and report.confirmed == 3 and report.unconfirmed == 2


def test_a_recording_marked_wrong_there_is_one_recording_here(repo, tmp_path):
    """BirdNET-Pi's "false positive" was about one recording, and comes over as that: the bird's
    other detections count. Whether the bird is never here is its owner's to say."""
    db = tmp_path / "doubt.db"
    pheasant = ("Phasianus colchicus", "Ring-necked Pheasant")
    rows = [
        (f"2026-09-{d}", "07:00:00", *pheasant, 0.95, 1.0, f"f{n}.mp3") for n, d in enumerate((20, 21, 22), 1)
    ]
    make_simple(db, rows, [("f1.mp3", *pheasant, "2026-09-20", "07:00:00", "false_positive")])
    report = import_birdnetpi(db, repo, "America/Chicago", now_ms=NOW_MS)

    def statuses():
        return sorted(r[0] for r in repo.con.execute("SELECT status FROM events"))

    assert statuses() == ["confirmed", "confirmed", "rejected"] and report.doubted == 0
    assert repo.con.execute("SELECT count(*) FROM daily_species").fetchone()[0] == 2 and asked(repo) == []
    bird = repo.ensure_species(*pheasant)
    assert repo.set_verdict(bird, "not_here", user_id=None, now_ms=NOW_MS)["doubted"] == 2
    assert statuses() == ["rejected", "unconfirmed", "unconfirmed"]
    assert repo.set_verdict(bird, None, user_id=None, now_ms=NOW_MS)["restored"] == 2
    assert statuses() == ["confirmed", "confirmed", "rejected"]


def test_history_is_judged_by_how_likely_each_bird_was_there(repo, tmp_path):
    """Where the station knows which birds are likely at its place, what comes over of one that was
    unlikely that week is set aside; of one only possible, never counted when it was likely, it waits
    for a yes; and one only possible now, likely earlier in the year, counts all through."""
    jay, owl, bunting = (
        ("Cyanocitta cristata", "Blue Jay"),
        ("Strix varia", "Barred Owl"),
        ("Passerina ciris", "Painted Bunting"),
    )
    week = 36  # September 22 to 30
    likely_here(repo, {jay: {w: 0.9 if w < week else 0.3 for w in range(1, 49)}, owl: 0.3, bunting: 0.02})
    rows = [
        ("2026-06-10", "07:00:00", *jay, 0.9, 1.0, "j1.mp3"),
        ("2026-09-25", "07:00:00", *jay, 0.75, 1.0, "j2.mp3"),
        ("2026-09-25", "02:00:00", *owl, 0.9, 1.0, "o1.mp3"),
        ("2026-09-26", "02:00:00", *owl, 0.9, 1.0, "o2.mp3"),
        ("2026-09-26", "09:00:00", *bunting, 0.97, 1.0, "b1.mp3"),
    ]
    make_simple(tmp_path / "birds.db", rows)
    report = import_birdnetpi(tmp_path / "birds.db", repo, "America/Chicago", now_ms=NOW_MS)
    got = {
        (r[0], r[1]): (r[2], r[3].replace("birdnetpi_word", "").strip(","))
        for r in repo.con.execute(
            "SELECT s.common_name, e.local_date, e.status, e.flags FROM events e JOIN species s ON s.id = e.species_id"
        )
    }
    assert got == {
        ("Blue Jay", "2026-06-10"): ("confirmed", ""),
        ("Blue Jay", "2026-09-25"): ("confirmed", "less_likely"),
        ("Barred Owl", "2026-09-25"): ("unconfirmed", "less_likely"),
        ("Barred Owl", "2026-09-26"): ("unconfirmed", "less_likely"),
        ("Painted Bunting", "2026-09-26"): ("unconfirmed", "out_of_range"),
    }
    assert report.wrennie_counts == {"events": 2, "birds": 1}
    assert (
        "1 bird that is less usual near you waits in Review for your approval. Set aside: 1 visit of birds that "
        "were unlikely near you when they were heard." in report.remarks[1]
    )
    others = reviewing.without_recording(repo.con, Evidence(), set())
    assert [(o["common_name"], o["days"]) for o in others] == [("Barred Owl", 2)]
    # Brought in again, nothing changes; and said to be there, the owl counts with both its days.
    assert import_birdnetpi(tmp_path / "birds.db", repo, "America/Chicago", now_ms=NOW_MS).events == 0
    repo.set_verdict(repo.ensure_species(*owl), "here", user_id=None, now_ms=NOW_MS)
    again = import_birdnetpi(tmp_path / "birds.db", repo, "America/Chicago", now_ms=NOW_MS)
    assert again.wrennie_counts == {"events": 4, "birds": 2}


def test_a_bird_heard_faintly_first_is_first_confirmed(repo, tmp_path):
    """(Judged by Wrennie's own rule, ``rejudge``: counted as BirdNET-Pi counted it, nothing of it waits.)"""
    db = tmp_path / "faint.db"
    # A month of a resident cardinal first, so the station has listened long enough to call arrivals.
    rows = [
        (
            f"2026-08-{d:02d}",
            f"08:00:0{k}",
            "Cardinalis cardinalis",
            "Northern Cardinal",
            0.9,
            1.0,
            f"c{d}{k}.mp3",
        )
        for d in range(20, 32)
        for k in (0, 3)
    ] + [
        (
            f"2026-09-{d:02d}",
            f"08:00:0{k}",
            "Cardinalis cardinalis",
            "Northern Cardinal",
            0.9,
            1.0,
            f"s{d}{k}.mp3",
        )
        for d in range(1, 28)
        for k in (0, 3)
    ]
    rows += [
        ("2026-09-20", "06:00:00", "Passerella iliaca", "Fox Sparrow", 0.5, 1.0, "f1.mp3"),
        ("2026-09-27", "07:00:00", "Passerella iliaca", "Fox Sparrow", 0.9, 1.0, "f2.mp3"),
        ("2026-09-27", "07:00:03", "Passerella iliaca", "Fox Sparrow", 0.9, 1.0, "f3.mp3"),
    ]
    make_simple(db, rows)
    import_birdnetpi(db, repo, "America/Chicago", rejudge=True)
    items = {i["sci_name"]: i for i in species_list(repo.con, zone("America/Chicago"), NOW_MS)["items"]}
    assert items["Passerella iliaca"]["first_date"] == "2026-09-27"
    arrivals = migration(Ctx(repo.con, zone("America/Chicago"), NOW_MS))["arrivals"]
    fox = next(a for a in arrivals if a["sci_name"] == "Passerella iliaca")
    detail = species_detail(
        repo.con, items["Passerella iliaca"]["species_id"], zone("America/Chicago"), NOW_MS
    )
    assert detail["calendar"]["faint"] == ["2026-09-20"] and detail["stats"]["faint_days"] == 1
    assert fox["first_ever"] and fox["faint_before"]  # "First confirmed", not "New here"


def test_judged_by_wrennies_rule_a_faint_bird_counts_nowhere(repo, tmp_path):
    """Counted as BirdNET-Pi counted it, a bird only ever heard faintly is one of the station's birds;
    judged by Wrennie's own rule (``rejudge``), it isn't on the list, and its page says why."""
    db = tmp_path / "possible.db"
    rows = [
        ("2026-09-26", "06:00:00", "Passerella iliaca", "Fox Sparrow", 0.5, 1.0, "f1.mp3"),
        ("2026-09-27", "06:00:00", "Passerella iliaca", "Fox Sparrow", 0.55, 1.0, "f2.mp3"),
        ("2026-09-27", "08:00:00", "Cardinalis cardinalis", "Northern Cardinal", 0.9, 1.0, "c1.mp3"),
        ("2026-09-27", "08:00:03", "Cardinalis cardinalis", "Northern Cardinal", 0.9, 1.0, "c2.mp3"),
    ]
    make_simple(db, rows)

    def listed() -> list[str]:
        listing = species_list(repo.con, zone("America/Chicago"), NOW_MS)
        return sorted(i["common_name"] for i in listing["items"])

    import_birdnetpi(db, repo, "America/Chicago")
    assert listed() == ["Fox Sparrow", "Northern Cardinal"]
    import_birdnetpi(db, repo, "America/Chicago", rejudge=True)
    assert listed() == ["Northern Cardinal"]
    fox = repo.ensure_species("Passerella iliaca", "Fox Sparrow")
    stats = species_detail(repo.con, fox, zone("America/Chicago"), NOW_MS)["stats"]
    assert (stats["standing"], stats["days_heard"], stats["faint_days"]) == ("faint", 0, 2)


def test_hidden_recordings_and_whole_visit_answers_come_over_as_what_they_were(repo, tmp_path):
    """BirdNET-Pi's "Hide from statistics" made no claim about the bird, and an answer given to a
    whole visit was one listen: neither becomes a mark against the bird or a check of the model."""
    from wrennie.insights import Ctx
    from wrennie.insights import station as accuracy
    from wrennie.store.queries import species_standing

    owl, wren = ("Strix varia", "Barred Owl"), ("Thryothorus ludovicianus", "Carolina Wren")
    rows = [
        ("2026-09-25", "02:00:00", *owl, 0.9, 1.0, "o1.mp3"),
        ("2026-09-25", "02:00:03", *owl, 0.9, 1.0, "o2.mp3"),
        ("2026-09-26", "02:00:00", *owl, 0.9, 1.0, "o3.mp3"),
        ("2026-09-26", "02:00:03", *owl, 0.9, 1.0, "o4.mp3"),
        ("2026-09-27", "20:15:00", *owl, 0.9, 1.0, "tv1.mp3"),  # an owl on the television
        ("2026-09-27", "20:15:03", *owl, 0.9, 1.0, "tv2.mp3"),
        ("2026-09-27", "07:00:00", *wren, 0.9, 1.0, "w1.mp3"),
        ("2026-09-27", "07:00:03", *wren, 0.9, 1.0, "w2.mp3"),
        ("2026-09-27", "07:02:00", *wren, 0.9, 1.0, "w3.mp3"),
        ("2026-09-27", "07:02:03", *wren, 0.9, 1.0, "w4.mp3"),
    ]
    reviews = [
        ("tv1.mp3", *owl, "2026-09-27", "20:15:00", "hidden", "guided_clip"),
        ("tv2.mp3", *owl, "2026-09-27", "20:15:03", "hidden", "visit"),
        ("w1.mp3", *wren, "2026-09-27", "07:00:00", "confirmed", "visit"),
        ("w2.mp3", *wren, "2026-09-27", "07:00:03", "confirmed", "visit"),
        ("w3.mp3", *wren, "2026-09-27", "07:02:00", "confirmed", "guided_clip"),  # this one was listened to
        ("w4.mp3", *wren, "2026-09-27", "07:02:03", "confirmed", "visit"),
    ]
    db = tmp_path / "answers.db"
    make_simple(db, rows, reviews)
    report = import_birdnetpi(db, repo, "America/Chicago")
    assert report.reviews == 3
    said = {
        (r["sci_name"], r["local_hour"], r["start_utc_ms"] % 600_000): (
            r["verdict"],
            r["reason"],
            r["source"],
        )
        for r in repo.con.execute(
            "SELECT s.sci_name, e.local_hour, e.start_utc_ms, r.verdict, r.reason, r.source FROM reviews r "
            "JOIN events e ON e.id = r.event_id JOIN species s ON s.id = coalesce(e.original_species_id, e.species_id)"
        )
    }
    assert sorted(said.values()) == [
        ("no", "not_wild", "import"),
        ("yes", None, "import"),  # a whole-visit answer and a listen on one event: it was listened to
        ("yes", None, "import_visit"),
    ]
    owl_id = repo.ensure_species(*owl)
    tv = repo.con.execute(
        "SELECT status, flags FROM events WHERE species_id = ? AND local_date = '2026-09-27'", (owl_id,)
    ).fetchone()
    assert tv["status"] == "rejected" and "not_wild" in tv["flags"].split(",")
    # still a bird of this station (heard clearly on two days), with nothing said against it
    assert species_standing(repo.con, owl_id) == ({owl_id}, set(), set(), {owl_id})
    checks = accuracy.reviews(Ctx(repo.con, zone("America/Chicago"), NOW_MS))
    assert (checks["checked"], checks["confirmed"]) == (
        1,
        1,
    )  # one listen, not three; the television says nothing


def prefs_of(repo) -> dict:
    return {
        r["sci_name"]: r
        for r in repo.con.execute(
            "SELECT s.sci_name, p.* FROM species_prefs p JOIN species s ON s.id = p.species_id"
        )
    }


def test_a_birds_own_score_is_listed_and_first_ever_alerts_come_over(repo, tmp_path):
    db = tmp_path / "birds.db"
    make_birdnetpi(db)
    old = sqlite3.connect(db)
    old.execute(
        "UPDATE species_prefs SET custom_threshold = 0.82, notify_mode = 'first_lifetime' "
        "WHERE sci_name = 'Cardinalis cardinalis'"
    )
    old.execute(  # (a score that isn't one is left where it was)
        "INSERT INTO species_prefs (sci_name, com_name, custom_threshold) VALUES ('Strix varia', 'Barred Owl', 7)"
    )
    old.commit()
    old.close()
    report = import_birdnetpi(db, repo, "America/Chicago")
    prefs = prefs_of(repo)
    # BirdNET-Pi kept a score for each bird given one and never used it: it isn't set here, it is
    # listed for its owner to set by hand, on this station's scale.
    assert prefs["Cardinalis cardinalis"]["min_conf"] is None and report.thresholds == 1
    assert report.own_scores == [
        {
            "sci_name": "Cardinalis cardinalis",
            "common_name": "Northern Cardinal",
            "birdnet_pi": 0.82,
            "here": 0.82,
        }
    ]
    assert any("Northern Cardinal 0.82" in w for w in report.warnings)
    assert (
        prefs["Cardinalis cardinalis"]["alerts"] == "first_ever"
    )  # "first ever only" is its own choice here
    assert "Strix varia" not in prefs or prefs["Strix varia"]["min_conf"] is None


def test_what_the_station_chose_for_itself_is_not_written_over(repo, legacy):
    db, _ = legacy
    cardinal = repo.ensure_species("Cardinalis cardinalis", "Northern Cardinal")
    repo.set_pref(cardinal, alerts="never", min_conf=0.9)  # chosen here, before anything came over
    report = import_birdnetpi(db, repo, "America/Chicago")
    mine = prefs_of(repo)["Cardinalis cardinalis"]
    assert (mine["alerts"], mine["min_conf"]) == ("never", 0.9)
    assert mine["favorite"] == 1 and report.favorites == 1  # what it hadn't chosen still comes


def test_done_again_it_neither_doubles_notes_nor_undoes_what_was_changed_here(repo, legacy):
    db, clips = legacy
    first = import_birdnetpi(db, repo, "America/Chicago", clips_root=clips)
    assert (first.notes, first.pinned, first.favorites, first.muted) == (1, 1, 1, 1)
    ids = {r["sci_name"]: r["species_id"] for r in prefs_of(repo).values()}
    # Since then, here: the cardinal is no favourite and has the usual alerts, the jay is told
    # about again, and the cardinal's best recording is no longer pinned.
    repo.set_pref(ids["Cardinalis cardinalis"], favorite=0, alerts="unusual")
    repo.set_pref(ids["Cyanocitta cristata"], alerts="unusual")
    repo.con.execute("UPDATE clips SET pinned = 0")
    # And on BirdNET-Pi: a bird it hadn't heard before, which it made a favourite.
    old = sqlite3.connect(db)
    old.execute(
        "INSERT INTO detections (Date, Time, Sci_Name, Com_Name, Confidence, File_Name) VALUES "
        "('2026-09-28', '07:00:00', 'Turdus migratorius', 'American Robin', 0.95, "
        "'American_Robin-95-2026-09-28-birdnet-07-00-00.mp3')"
    )
    old.execute(
        "INSERT INTO species_prefs (sci_name, com_name, favorite) VALUES ('Turdus migratorius', 'American Robin', 1)"
    )
    old.commit()
    old.close()

    again = import_birdnetpi(db, repo, "America/Chicago", clips_root=clips)
    assert again.events == 1 and again.already_imported == 5
    assert (again.notes, again.pinned, again.favorites, again.muted) == (0, 0, 1, 0)
    assert repo.con.execute("SELECT count(*) FROM notes").fetchone()[0] == 1
    assert repo.con.execute("SELECT count(*) FROM clips WHERE pinned = 1").fetchone()[0] == 0
    prefs = prefs_of(repo)
    assert (prefs["Cardinalis cardinalis"]["favorite"], prefs["Cardinalis cardinalis"]["alerts"]) == (
        0,
        "unusual",
    )
    assert prefs["Cyanocitta cristata"]["alerts"] == "unusual"
    assert prefs["Turdus migratorius"]["favorite"] == 1  # the new bird's own choice came with it
