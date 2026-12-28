"""What BirdNET-Pi heard while the installer moved the station (``importers.birdnetpi.catch_up``): its
history is read while it goes on listening, and the rest once Wrennie has taken over, beside a
station that runs. Read in two parts, a history is what it is read in one; and what both heard in
those minutes counts once."""

from __future__ import annotations

import datetime as dt
import random
import sqlite3

import pytest

from tests.conftest import likely_here
from tests.test_importer import make_simple
from wrennie import cli
from wrennie.importers.birdnetpi import catch_up, caught_up_in_words, import_birdnetpi, in_words
from wrennie.jobs.runner import POKE_PREFIX
from wrennie.models.base import ModelInfo
from wrennie.settings import DataDir
from wrennie.store import Repository, connect, migrate
from wrennie.timeutil import local_stamp, local_to_utc_ms, zone

TZ = "America/Chicago"
OWL, JAY, WREN, CROW, BUNTING = BIRDS = (
    ("Strix varia", "Barred Owl"),
    ("Cyanocitta cristata", "Blue Jay"),
    ("Thryothorus ludovicianus", "Carolina Wren"),
    ("Corvus brachyrhynchos", "American Crow"),
    ("Passerina ciris", "Painted Bunting"),
)


def add(path, rows) -> None:
    con = sqlite3.connect(path)
    con.executemany("INSERT INTO detections VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    con.commit()
    con.close()


def holds(repo) -> dict:
    """What the station holds of a history: every visit as it stands, its detections and recordings,
    and the day counts."""
    q = repo.con.execute
    return {
        "events": sorted(
            (r[0], r[1], r[2], r[3], r[4], r[5], r[6], ",".join(sorted(filter(None, r[7].split(",")))))
            for r in q(
                "SELECT s.sci_name, e.start_utc_ms, e.end_utc_ms, e.hits, e.max_conf, e.status, e.auto_status, "
                "e.flags FROM events e JOIN species s ON s.id = e.species_id"
            )
        ),
        "detections": sorted(
            tuple(r)
            for r in q(
                "SELECT l.file_name, l.at_utc_ms, l.conf, e.start_utc_ms, l.clip_id IS NOT NULL "
                "FROM legacy_detections l JOIN events e ON e.id = l.event_id"
            )
        ),
        "clips": sorted(tuple(r) for r in q("SELECT path, start_offset_ms, external FROM clips")),
        "days": sorted(
            tuple(r)
            for r in q(
                "SELECT d.local_date, s.sci_name, d.events, d.first_utc_ms, d.last_utc_ms, d.max_conf "
                "FROM daily_species d JOIN species s ON s.id = d.species_id"
            )
        ),
        "hours": sorted(
            tuple(r)
            for r in q(
                "SELECT h.local_date, h.local_hour, s.sci_name, h.events "
                "FROM hourly_species h JOIN species s ON s.id = h.species_id"
            )
        ),
    }


def station(tmp_path, name: str) -> Repository:
    con = connect(DataDir(tmp_path / name).db_path)
    migrate(con)
    return Repository(con)


@pytest.mark.parametrize("seed", range(10))
def test_read_in_two_parts_it_is_what_it_is_read_in_one(tmp_path, seed):
    rng = random.Random(seed)
    at = dt.datetime(2026, 9, 20, 4, 0)
    rows = []
    clips = tmp_path / "Extracted"
    for n in range(260):
        at += dt.timedelta(seconds=rng.choice((3, 3, 3, 6, 15, 900, 5400)))
        sci, com = rng.choice(BIRDS) if n % 4 == 0 or not rows else rows[-1][2:4]
        name = f"{com.replace(' ', '_')}-{n}.mp3"
        rows.append(
            (f"{at:%Y-%m-%d}", f"{at:%H:%M:%S}", sci, com, round(rng.uniform(0.4, 0.99), 2), 1.0, name)
        )
        if rng.random() < 0.6:
            folder = clips / "By_Date" / f"{at:%Y-%m-%d}" / com.replace(" ", "_")
            folder.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(b"sound")
    chances = {OWL: 0.3, JAY: 0.9, WREN: 0.9, BUNTING: 0.02}
    # (The last minutes, a day's end between them or not; or nothing at all since.)
    cut = len(rows) - rng.choice((0, 1, 2, 7, 25, 60))
    whole, parts = station(tmp_path, "whole"), station(tmp_path, "parts")
    try:
        for repo in (whole, parts):
            if seed % 3:
                likely_here(repo, chances)
        make_simple(tmp_path / "all.db", rows)
        import_birdnetpi(tmp_path / "all.db", whole, TZ, clips_root=clips)
        make_simple(tmp_path / "birds.db", rows[:cut])
        import_birdnetpi(tmp_path / "birds.db", parts, TZ, clips_root=clips)
        add(tmp_path / "birds.db", rows[cut:])
        report = catch_up(tmp_path / "birds.db", parts, TZ, clips_root=clips)
        assert report.came_since == len(rows) - cut
        assert holds(parts) == holds(whole)
        # Asked for again, nothing more comes; nor when the whole history is brought in once more.
        assert catch_up(tmp_path / "birds.db", parts, TZ, clips_root=clips).came_since == 0
        import_birdnetpi(tmp_path / "birds.db", parts, TZ, clips_root=clips)
        assert holds(parts) == holds(whole)
    finally:
        whole.con.close()
        parts.con.close()


def heard_here(repo, bird, clock: str, *, status: str = "confirmed") -> None:
    """Wrennie itself hears a bird, beside BirdNET-Pi."""
    start = local_to_utc_ms("2026-09-27", clock, zone(TZ))
    repo.insert_event(
        species_id=repo.ensure_species(*bird),
        source_id=repo.ensure_source("BirdNET-Pi", "stream"),
        model_id=repo.ensure_model(ModelInfo("birdnet", "3.0", 32000, 3.0)),
        start_ms=start,
        end_ms=start + 4500,
        stamp=local_stamp(start, zone(TZ)),
        max_conf=0.9,
        mean_conf=0.8,
        hits=3,
        status=status,
    )


def test_what_both_heard_in_those_minutes_counts_once(repo, tmp_path):
    path = tmp_path / "birds.db"
    make_simple(path, [("2026-09-27", "06:00:00", *JAY, 0.9, 1.0, "before.mp3")])
    import_birdnetpi(path, repo, TZ)
    heard_here(repo, JAY, "06:10:08")  # (the stream comes some seconds late)
    heard_here(repo, OWL, "06:11:00", status="unconfirmed")  # heard faintly: Wrennie doesn't count it
    add(
        path,
        [
            ("2026-09-27", "06:10:00", *JAY, 0.9, 1.0, "both.mp3"),  # Wrennie counted this one
            ("2026-09-27", "06:10:03", *JAY, 0.9, 1.0, "both2.mp3"),
            ("2026-09-27", "06:05:00", *JAY, 0.9, 1.0, "alone.mp3"),  # before Wrennie listened
            ("2026-09-27", "06:11:00", *OWL, 0.9, 1.0, "owl.mp3"),
            ("2026-09-27", "06:12:00", *WREN, 0.9, 1.0, "wren.mp3"),
        ],
    )
    for once_more in (False, True):  # (and bringing the history in again later doesn't undo it)
        if once_more:
            import_birdnetpi(path, repo, TZ)
        else:
            report = catch_up(path, repo, TZ)
            assert (report.came_since, report.both_heard, report.kinds) == (3, 1, 3)
        counted = repo.con.execute(
            "SELECT s.common_name, sum(d.events) FROM daily_species d JOIN species s ON s.id = d.species_id "
            "GROUP BY 1 ORDER BY 1"
        ).fetchall()
        assert [tuple(c) for c in counted] == [("Barred Owl", 1), ("Blue Jay", 3), ("Carolina Wren", 1)]


@pytest.mark.parametrize("before", [True, False])
def test_weeks_of_listening_side_by_side_count_once(repo, tmp_path, before):
    """The whole history is brought in after Wrennie has listened beside BirdNET-Pi: for the first
    time, or once more."""
    path = tmp_path / "birds.db"
    make_simple(path, [("2026-09-20", "06:00:00", *JAY, 0.9, 1.0, "before.mp3")])
    if before:
        import_birdnetpi(path, repo, TZ)
    heard_here(repo, JAY, "06:10:08")
    heard_here(repo, OWL, "06:11:00", status="unconfirmed")
    add(
        path,
        [
            ("2026-09-26", "06:10:00", *JAY, 0.9, 1.0, "day before.mp3"),
            ("2026-09-27", "06:10:00", *JAY, 0.9, 1.0, "both.mp3"),
            ("2026-09-27", "06:11:00", *OWL, 0.9, 1.0, "owl.mp3"),
            ("2026-09-27", "09:00:00", *JAY, 0.9, 1.0, "later.mp3"),
        ],
    )
    report = import_birdnetpi(path, repo, TZ)
    assert report.both_heard == 1
    assert "1 visit that Wrennie had already heard and counted was left out, so nothing counts twice." in (
        in_words(report)
    )
    counted = dict(
        repo.con.execute(
            "SELECT s.common_name, sum(d.events) FROM daily_species d JOIN species s ON s.id = d.species_id "
            "GROUP BY 1"
        ).fetchall()
    )
    assert counted == {"Barred Owl": 1, "Blue Jay": 4}
    again = import_birdnetpi(path, repo, TZ)
    assert (again.events, again.both_heard) == (0, 0)


def test_it_is_done_beside_a_station_that_runs(tmp_path, capsys):
    """The app and the listening engine have the database open, and go on writing to it."""
    data = DataDir(tmp_path / "station")
    data.save(data.load())
    old = tmp_path / "BirdNET-Pi" / "scripts"
    old.mkdir(parents=True)
    make_simple(old / "birds.db", [("2026-09-27", "06:00:00", *JAY, 0.9, 1.0, "before.mp3")])
    command = ["import-birdnetpi", "--db", str(old / "birds.db"), "--tz", TZ, "--data", str(data.root)]
    assert cli.main(command) == 0
    running = connect(data.db_path)
    try:
        add(old / "birds.db", [("2026-09-27", "06:20:00", *WREN, 0.9, 1.0, "wren.mp3")])
        capsys.readouterr()
        assert cli.main([*command, "--since-last"]) == 0
        assert capsys.readouterr().out == (
            "  1 detection of 1 bird from while the station was moving has come over too.\n"
        )
        assert running.execute("SELECT count(*) FROM daily_species").fetchone()[0] == 2
        assert running.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        # Insights are worked out again, with them.
        asked = running.execute("SELECT 1 FROM meta WHERE key = ?", (POKE_PREFIX + "snapshot",)).fetchone()
        assert asked is not None
        assert cli.main([*command, "--since-last"]) == 0
        assert "Nothing was missed while the station moved." in capsys.readouterr().out
        assert not list((data.root / "imports").iterdir())
    finally:
        running.close()


def test_with_nothing_brought_in_before_everything_is(repo, tmp_path):
    """A BirdNET-Pi that had heard nothing yet when its history was read."""
    path = tmp_path / "birds.db"
    make_simple(path, [])
    import_birdnetpi(path, repo, TZ)
    add(path, [("2026-09-27", "06:20:00", *WREN, 0.9, 1.0, "wren.mp3")])
    report = catch_up(path, repo, TZ)
    assert report.came_since == 1 and "1 detection of 1 bird" in caught_up_in_words(report)
