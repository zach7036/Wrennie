"""Pages that grew to cover what BirdNET-Pi's did: the Birds page over a stretch of time, a visit's
detections in the Journal, the eBird checklist's details, and the field guides a bird's page links to."""

from __future__ import annotations

import csv
import io

from tests.conftest import signed_in
from tests.test_notify import NOW, TODAY, TZ, Station, at, day
from wrennie import guides
from wrennie.api import create_app
from wrennie.export import COMMENT, EBIRD_COLUMNS
from wrennie.settings import Appearance
from wrennie.store import queries as q

CARDINAL = ("Cardinalis cardinalis", "Northern Cardinal")
JAY = ("Cyanocitta cristata", "Blue Jay")
OWL = ("Strix varia", "Barred Owl")
HAWK = ("Accipiter cooperii", "Cooper’s Hawk")


# -- the Birds page, over a stretch of time -----------------------------------------------------------


def test_birds_over_a_stretch_of_time(tmp_path):
    s = Station(tmp_path)  # it is 08:41
    s.heard(*CARDINAL, at(TODAY, "07:00"), conf=0.81)
    s.heard(*CARDINAL, at(TODAY, "07:01"), conf=0.97)
    s.heard(*CARDINAL, at(day(-1), "09:30"), conf=0.66)  # yesterday, and within 24 hours
    s.heard(*CARDINAL, at(day(-1), "08:00"), conf=0.99)  # yesterday, but more than 24 hours ago
    s.heard(*JAY, at(day(-6), "12:00"), conf=0.9)  # the first of the last seven days
    s.heard(*JAY, at(day(-7), "12:00"), conf=0.95)  # the day before them
    s.heard(*OWL, at(day(-200), "02:00"), conf=0.7)
    s.heard(*OWL, at(day(-400), "02:00"), conf=0.75)  # more than a year ago
    s.heard(*JAY, at(TODAY, "08:00"), status="unconfirmed", conf=0.2)  # faint: never counted
    cardinal, jay, owl = (s.repo.ensure_species(*b) for b in (CARDINAL, JAY, OWL))

    def heard(period: str) -> dict[int, dict]:
        got = q.birds_heard(s.con, TZ, NOW, period)
        assert got["period"] == period and got["last_date"] == TODAY
        return {b["species_id"]: b for b in got["birds"]} | {"first_date": got["first_date"]}

    last_day = heard("24h")
    assert set(last_day) == {cardinal, "first_date"} and last_day["first_date"] == day(-1)
    assert last_day[cardinal] == {
        "species_id": cardinal,
        "events": 3,
        "days": 2,
        "best_conf": 0.97,
        "first_utc_ms": at(day(-1), "09:30"),
        "last_utc_ms": at(TODAY, "07:01"),
    }

    week = heard("7d")
    assert week["first_date"] == day(-6) and set(week) == {cardinal, jay, "first_date"}
    assert (week[cardinal]["events"], week[cardinal]["days"], week[cardinal]["best_conf"]) == (4, 2, 0.99)
    assert (week[jay]["events"], week[jay]["days"], week[jay]["best_conf"]) == (1, 1, 0.9)
    assert week[jay]["first_utc_ms"] == week[jay]["last_utc_ms"] == at(day(-6), "12:00")

    month = heard("30d")
    assert (month[jay]["events"], month[jay]["days"], month[jay]["best_conf"]) == (2, 2, 0.95)
    assert owl not in month and owl not in heard("90d")
    year = heard("1y")
    assert year["first_date"] == day(-364) and (year[owl]["events"], year[owl]["best_conf"]) == (1, 0.7)

    # The whole list says each bird's clearest score ever, for the "clearest" sort.
    everything = {b["species_id"]: b for b in q.species_list(s.con, TZ, NOW)["items"]}
    assert [everything[b]["best_conf"] for b in (cardinal, jay, owl)] == [0.99, 0.95, 0.75]

    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    viewer = signed_in(app, s.data, "viewer")
    got = viewer.get("/api/v2/birds/heard?period=30d").json()
    assert got["first_date"] == day(-29) and {b["species_id"] for b in got["birds"]} == {cardinal, jay}
    assert viewer.get("/api/v2/birds/heard").json()["period"] == "7d"
    assert viewer.get("/api/v2/birds/heard?period=fortnight").status_code == 422


# -- the Journal: a visit's detections ---------------------------------------------------------------


def test_a_visit_opens_to_its_detections(tmp_path):
    s = Station(tmp_path)
    first = s.heard(*CARDINAL, at(TODAY, "07:00"), conf=0.8)
    s.heard(*CARDINAL, at(TODAY, "07:02"), status="unconfirmed", conf=0.3)  # too faint to count
    third = s.heard(*CARDINAL, at(TODAY, "07:03"), conf=0.9)
    s.heard(*CARDINAL, at(TODAY, "08:00"))  # a later visit
    s.heard(*JAY, at(TODAY, "07:01"))  # another bird, in the same minutes
    cardinal = s.repo.ensure_species(*CARDINAL)
    visit = {"species_id": cardinal, "from_ms": at(TODAY, "07:00"), "to_ms": at(TODAY, "07:03")}

    got = q.list_events(s.con, counted=True, **visit)
    assert [e["id"] for e in got["items"]] == [third, first] and got["next_before_id"] is None
    assert len(q.list_events(s.con, **visit)["items"]) == 3  # the faint one too, when asked for all

    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    viewer = signed_in(app, s.data, "viewer")
    listed = viewer.get("/api/v2/events", params={**visit, "counted": True}).json()["items"]
    assert [e["id"] for e in listed] == [third, first]


# -- the eBird checklist's details ---------------------------------------------------------------------


def test_an_ebird_checklist_says_what_its_maker_chose(tmp_path):
    s = Station(tmp_path)
    s.heard(*JAY, at(day(-1), "16:05"), status="verified")
    s.heard(*CARDINAL, at(TODAY, "07:10"), status="verified")
    s.heard(*JAY, at(TODAY, "07:20"), status="verified")
    s.heard(*JAY, at(TODAY, "07:40"), status="verified")  # the same bird in the same hour: one line
    s.heard(*OWL, at(TODAY, "02:00"))  # nobody confirmed it: never on a checklist
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    member, viewer = signed_in(app, s.data, "member"), signed_in(app, s.data, "viewer")

    plain = member.get("/api/v2/export/ebird").json()
    assert plain["columns"] == list(EBIRD_COLUMNS) and len(EBIRD_COLUMNS) == 19
    assert (plain["lines"], plain["checklists"], plain["birds"]) == (3, 2, 2)
    assert (plain["first_date"], plain["last_date"]) == (day(-1), TODAY)
    row = dict(zip(plain["columns"], plain["rows"][0], strict=True))
    assert (row["Common name"], row["Start time"], row["Location name"]) == ("Blue Jay", "16:00", "Oak Hill")
    assert (row["Protocol"], row["Observers"], row["Minutes"]) == ("Stationary", "1", "60")
    assert (row["State or province"], row["Country"], row["Checklist comments"]) == ("", "", COMMENT)

    chosen = {
        "location": "  Oak   Hill, the yard ",
        "state": "mo",
        "country": "us",
        "protocol": "incidental",
        "observers": 2,
        "comments": "Feeder\n microphone.",
        "from": TODAY,
        "to": TODAY,
    }
    detailed = member.get("/api/v2/export/ebird", params=chosen).json()
    assert (detailed["lines"], detailed["checklists"], detailed["first_date"]) == (2, 1, TODAY)
    row = dict(zip(detailed["columns"], detailed["rows"][0], strict=True))
    assert (row["Location name"], row["State or province"], row["Country"]) == (
        "Oak Hill, the yard",
        "MO",
        "US",
    )
    # No claim about how long, for a checklist that isn't a count; and a station doesn't travel.
    assert (row["Protocol"], row["Observers"], row["Minutes"], row["Miles"]) == ("Incidental", "2", "", "")
    assert row["Checklist comments"] == f"Feeder microphone. {COMMENT}"

    # The file holds the same lines, and a name with a comma in it stays one field.
    got = member.get("/api/v2/export/ebird.csv", params=chosen)
    assert got.headers["content-type"].startswith("text/csv")
    assert list(csv.reader(io.StringIO(got.text))) == detailed["rows"]

    for wrong in ({"country": "USA"}, {"state": "Missouri"}, {"observers": 0}, {"protocol": "traveling"}):
        assert member.get("/api/v2/export/ebird", params=wrong).status_code == 422, wrong
        assert member.get("/api/v2/export/ebird.csv", params=wrong).status_code == 422, wrong
    assert viewer.get("/api/v2/export/ebird").status_code == 403


# -- field guides ------------------------------------------------------------------------------------


def test_field_guides_are_found_by_a_birds_own_names():
    found = guides.links(HAWK[0], HAWK[1], longitude=-90.2)
    assert [(g["label"], g["href"]) for g in found] == [
        ("All About Birds", "https://www.allaboutbirds.org/guide/Coopers_Hawk"),
        ("Wikipedia", "https://en.wikipedia.org/wiki/Accipiter_cooperii"),
        ("xeno-canto", "https://xeno-canto.org/species/Accipiter-cooperii"),
    ]
    # All About Birds covers the Americas, under English names: elsewhere, or without one, no link.
    for english, longitude in (("Eurasian Magpie", 13.4), (None, -90.2), ("Eurasian Magpie", None)):
        assert [g["key"] for g in guides.links("Pica pica", english, longitude=longitude)] == [
            "wikipedia",
            "xenocanto",
        ]
    # Wikipedia in the language the station names its birds in, asked for by scientific name.
    assert guides.links("Pica pica", None, language="de", chosen=["wikipedia"]) == [
        {
            "key": "wikipedia",
            "label": "Wikipedia",
            "href": "https://de.wikipedia.org/wiki/Special:Search?search=Pica%20pica&go=Go",
        }
    ]
    assert guides.links("Pica pica", None, language="zh_TW", chosen=["wikipedia"])[0]["href"].startswith(
        "https://zh.wikipedia.org/"
    )
    # A language that is no Wikipedia's name never becomes part of an address.
    assert guides.links("Pica pica", None, language="evil.example/x", chosen=["wikipedia"])[0]["href"] == (
        "https://en.wikipedia.org/wiki/Pica_pica"
    )
    # Only the guides a station chose, each once, in the usual order.
    assert Appearance(guides=["xenocanto", "wikipedia", "xenocanto"]).guides == ["wikipedia", "xenocanto"]
    assert Appearance().guides == ["allaboutbirds", "wikipedia", "xenocanto"]


def test_a_birds_page_links_to_the_guides_the_station_chose(tmp_path):
    s = Station(tmp_path)
    s.heard(*HAWK, at(TODAY, "07:00"))
    hawk = s.repo.ensure_species(*HAWK)
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    ctx = app.state.wrennie
    viewer = signed_in(app, s.data, "viewer")

    links = viewer.get(f"/api/v2/species/{hawk}").json()["links"]
    assert [g["key"] for g in links] == ["allaboutbirds", "wikipedia", "xenocanto"]
    assert links[0]["href"] == "https://www.allaboutbirds.org/guide/Coopers_Hawk"

    s.data.save(s.data.load().model_copy(update={"appearance": Appearance(guides=["xenocanto"])}))
    ctx.settings = s.data.load()
    assert [g["key"] for g in viewer.get(f"/api/v2/species/{hawk}").json()["links"]] == ["xenocanto"]
    # The settings pages are told which were chosen.
    assert viewer.get("/api/v2/me/prefs").json()["station"]["guides"] == ["xenocanto"]
