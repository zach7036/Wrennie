"""Any bird the BirdNET model knows can be found by name and opened, heard here or not; and the birds
"Listen for next" names have a page and a photo before the station has heard them. A bird never
heard is on no list and in no count."""

from __future__ import annotations

import datetime as dt

import pytest

from tests.conftest import signed_in
from wrennie import photos
from wrennie.api import create_app
from wrennie.auth.policy import required
from wrennie.demo import seed_demo
from wrennie.insights import snapshots
from wrennie.settings import DataDir
from wrennie.store import connect
from wrennie.timeutil import to_utc_ms, zone

NOW = to_utc_ms(dt.datetime(2026, 9, 28, 8, 41, tzinfo=zone("America/Chicago")))


@pytest.fixture
def station(tmp_path) -> DataDir:
    data = DataDir(tmp_path / "any-bird")
    seed_demo(data, days=5, now_ms=NOW, with_clips=False)
    settings = data.load()
    settings.photos = True
    data.save(settings)
    return data


def never_heard(con) -> tuple[str, str]:
    """A bird the location model names for this place that the station has no row for."""
    return con.execute(
        "SELECT sci_name, common_name FROM expected_species "
        "WHERE sci_name NOT IN (SELECT sci_name FROM species) ORDER BY sci_name LIMIT 1"
    ).fetchone()


def poked(con) -> bool:
    return con.execute("SELECT 1 FROM meta WHERE key = 'jobs.poke.photos'").fetchone() is not None


def test_a_bird_never_heard_is_found_by_name_and_opened(station):
    app = create_app(station, clock=lambda: NOW)
    viewer = signed_in(app, station, "viewer")
    con = connect(station.db_path)
    sci, common = never_heard(con)
    listed = len(viewer.get("/api/v2/species").json()["items"])
    con.execute("DELETE FROM meta WHERE key = 'jobs.poke.photos'")

    # Found by part of its name, and said to be neither on the list nor heard at all.
    found = {
        b["sci_name"]: b for b in viewer.get("/api/v2/birds/search", params={"q": common[:6]}).json()["items"]
    }
    assert found[sci] == {
        "species_id": None,
        "sci_name": sci,
        "common_name": common,
        "heard_here": False,
        "detected": False,
    }
    mine = viewer.get("/api/v2/birds/search", params={"q": "cardinal"}).json()["items"][0]
    assert mine["heard_here"] and mine["detected"] and mine["species_id"]

    # Opening it gives it a row of its own, once, and asks for its photo.
    opened = viewer.post("/api/v2/birds/lookup", json={"sci_name": sci})
    assert opened.status_code == 200 and opened.json()["new"] is True
    species_id = opened.json()["species_id"]
    assert viewer.post("/api/v2/birds/lookup", json={"sci_name": sci}).json() == {
        "species_id": species_id,
        "new": False,
    }
    assert poked(con)
    assert species_id in photos.due(con, NOW, 1000) and sci in photos.waiting(con)

    # Its page says it hasn't been heard; it is on no list and in no count.
    page = viewer.get(f"/api/v2/species/{species_id}").json()
    assert page["species"]["common_name"] == common
    assert page["stats"]["detections"] == 0 and page["stats"]["days_heard"] == 0
    assert page["likely"] is not None  # how often it is around here comes from the location model
    assert len(viewer.get("/api/v2/species").json()["items"]) == listed
    again = {
        b["sci_name"]: b for b in viewer.get("/api/v2/birds/search", params={"q": common[:6]}).json()["items"]
    }
    assert (
        again[sci]["species_id"] == species_id and not again[sci]["heard_here"] and not again[sci]["detected"]
    )
    assert con.execute("SELECT count(*) FROM events WHERE species_id = ?", (species_id,)).fetchone()[0] == 0
    con.close()


def test_only_a_bird_the_model_knows_and_only_someone_who_may_look(station):
    app = create_app(station, clock=lambda: NOW)
    viewer = signed_in(app, station, "viewer")
    assert viewer.post("/api/v2/birds/lookup", json={"sci_name": "Draco volans"}).status_code == 422
    assert viewer.post("/api/v2/birds/lookup", json={"sci_name": "Engine"}).status_code == 422
    # A share link's visitor looks at the station's own birds; finding and opening others is for people
    # with an account.
    assert required("GET", "/api/v2/birds/search") == "viewer"
    assert required("POST", "/api/v2/birds/lookup") == "viewer"


def test_listen_for_next_gives_its_birds_a_page_before_they_are_heard(station):
    con = connect(station.db_path)
    assert never_heard(con)  # (the demo's place has birds the station has never heard)
    top = con.execute("SELECT max(id) FROM species").fetchone()[0]
    con.execute("DELETE FROM meta WHERE key = 'jobs.poke.photos'")
    snapshots.run(station, NOW)
    items = snapshots.read(con, "topic:migration").body["next"]["items"]
    assert items and all(item["species_id"] is not None for item in items)
    made = {r[0] for r in con.execute("SELECT id FROM species WHERE id > ? AND kind = 'bird'", (top,))}
    # Only the birds it names are given a row, and their photos are asked for.
    assert made and made <= {item["species_id"] for item in items}
    assert all(item["last_heard"] is None for item in items if item["species_id"] in made)
    assert poked(con)
    assert made <= set(photos.due(con, NOW, 1000))
    # Worked out again, nothing more is made.
    snapshots.run(station, NOW + 60_000)
    assert con.execute("SELECT max(id) FROM species").fetchone()[0] == max(made)
    # None of them is on the station's list for it, and none has a detection.
    app = create_app(station, clock=lambda: NOW)
    listed = {
        b["species_id"] for b in signed_in(app, station, "viewer").get("/api/v2/species").json()["items"]
    }
    assert not listed & made
    marks = ",".join("?" * len(made))
    assert (
        con.execute(f"SELECT count(*) FROM events WHERE species_id IN ({marks})", tuple(made)).fetchone()[0]
        == 0
    )
    con.close()


def test_the_page_gives_them_a_page_too_when_it_is_the_first_to_work_the_list_out(station):
    # On the first look of a new day the page works "Listen for next" out itself, before the job has.
    con = connect(station.db_path)
    top = con.execute("SELECT max(id) FROM species").fetchone()[0]
    app = create_app(station, clock=lambda: NOW)
    viewer = signed_in(app, station, "viewer")
    items = viewer.get("/api/v2/insights/migration").json()["next"]["items"]
    assert items and all(item["species_id"] is not None for item in items)
    made = {r[0] for r in con.execute("SELECT id FROM species WHERE id > ? AND kind = 'bird'", (top,))}
    assert made and made <= {item["species_id"] for item in items}
    for species_id in made:  # each opens, as a bird not heard here yet
        bird = viewer.get(f"/api/v2/species/{species_id}")
        assert bird.status_code == 200 and bird.json()["stats"]["detections"] == 0
    # Asked again, the same birds and no more rows.
    again = viewer.get("/api/v2/insights/migration").json()["next"]["items"]
    assert [item["species_id"] for item in again] == [item["species_id"] for item in items]
    assert con.execute("SELECT max(id) FROM species").fetchone()[0] == max(made)
    con.close()
