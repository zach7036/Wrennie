"""The statements behind the busiest pages keep to their indexes whatever SQLite's statistics say.

A real station's statistics once made SQLite start the detections feed from the birds (a couple of
hundred rows) and sort every detection, instead of walking the newest detections and stopping at
the page's limit: a fifth of a second where a millisecond would do, and far worse on a Raspberry
Pi. These statements now fix the order of their joins; this plans them under those statistics.
"""

from __future__ import annotations

import pytest

from wrennie import checkup
from wrennie.store import library
from wrennie.store import queries as q

# What ``sqlite_stat1`` held at a station with two years of history (a sample of it).
STATS = [
    ("events", "events_date_species", "218952 667 21"),
    ("events", "events_faint", "142448 401 12"),
    ("events", "events_legacy", "218952 1"),
    ("events", "events_reviewed", "122 6 6"),
    ("events", "events_species_conf", "218952 401 3"),
    ("events", "events_species_time", "218952 401 1"),
    ("events", "events_time", "218952 1"),
    ("events", "events_unconfirmed", "142448 1"),
    ("species", "sqlite_autoindex_species_1", "206 1"),
]
FEED = (
    f" WHERE (e.status IN {q.COUNTED} OR (e.status = 'unconfirmed' "
    "AND EXISTS (SELECT 1 FROM clips c2 WHERE c2.event_id = e.id))) "
    "ORDER BY e.start_utc_ms DESC, e.id DESC LIMIT 51"
)


@pytest.fixture
def planner(repo):
    con = repo.con
    con.execute("ANALYZE")
    con.execute("DELETE FROM sqlite_stat1")
    con.executemany("INSERT INTO sqlite_stat1 (tbl, idx, stat) VALUES (?, ?, ?)", STATS)
    con.execute("ANALYZE sqlite_schema")  # read them in

    def steps(sql: str, args: tuple = ()) -> list[str]:
        """The statement's own steps (not its subqueries'), in order."""
        return [r[3] for r in con.execute("EXPLAIN QUERY PLAN " + sql, args) if r[1] == 0]

    return steps


def test_the_feed_and_the_latest_walk_the_newest_detections(planner):
    for sql in (
        q._EVENT_SELECT + FEED,
        q._EVENT_SELECT + " ORDER BY e.start_utc_ms DESC, e.id DESC LIMIT 51",
        q._EVENT_SELECT + f" WHERE e.status IN {q.COUNTED} ORDER BY e.start_utc_ms DESC LIMIT 1",
    ):
        steps = planner(sql)
        assert steps[0] == "SCAN e USING INDEX events_time", steps
        assert not any("TEMP B-TREE" in step for step in steps), steps


def test_the_check_ups_last_bird_is_the_newest_detection_not_a_sort_of_them_all(planner):
    steps = planner(checkup.LAST_BIRD)
    assert steps[0] == "SCAN e USING INDEX events_time", steps
    assert not any("TEMP B-TREE" in step for step in steps), steps


def test_the_library_walks_its_recordings(planner):
    newest = planner(library._RECORDING_SELECT + " ORDER BY c.start_utc_ms DESC, c.id DESC LIMIT 41")
    assert newest[0] == "SCAN c USING INDEX clips_time" and not any("TEMP B-TREE" in s for s in newest), (
        newest
    )
    clearest = planner(
        library._RECORDING_SELECT + " WHERE c.species_id = ? ORDER BY c.max_conf DESC, c.id DESC LIMIT 41",
        (1,),
    )
    assert clearest[0].startswith("SEARCH c USING INDEX clips_species_conf"), clearest
    assert not any("TEMP B-TREE" in s for s in clearest), clearest


def test_the_last_days_birds_start_from_the_day_not_from_every_detection(planner):
    steps = planner(q.HEARD_LAST_DAY, (0,))
    assert steps[0] == "SEARCH e USING INDEX events_time (start_utc_ms>?)", steps


def test_a_days_detections_start_from_the_day(planner):
    day = planner(
        "SELECT e.id, s.common_name FROM events e CROSS JOIN species s ON s.id = e.species_id "
        f"WHERE e.local_date = ? AND e.status IN {q.COUNTED} ORDER BY e.start_utc_ms",
        ("2026-09-28",),
    )
    assert day[0].startswith("SEARCH e USING INDEX events_date_species"), day


def test_linked_recordings_are_counted_from_their_own_small_index(planner):
    """A station with half a million recordings of its own and none of a BirdNET-Pi's shouldn't read
    them all to learn that: the count, and the walk that keeps copies, go through ``clips_linked``."""
    counted = planner(library.LINKED)
    assert counted == ["SCAN clips USING COVERING INDEX clips_linked"], counted
    walked = planner(library.LINKED_ROWS)
    assert walked[0] == "SCAN c USING INDEX clips_linked" and not any("TEMP B-TREE" in s for s in walked), (
        walked
    )
