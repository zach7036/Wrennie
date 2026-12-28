"""How likely a bird is here, and what that does to what is heard: the two lines, the marks they put
on detections, history gone through again when the numbers or the lines change, and the birds that
were one to the older BirdNET and are several now."""

from __future__ import annotations

import datetime as dt
import math
import random

import pytest

from tests.conftest import likely_here, signed_in
from tests.test_notify import NOW, TODAY, TZ, Station, at, day
from wrennie import likely
from wrennie.api import create_app
from wrennie.detect.events import settle
from wrennie.settings import Detection
from wrennie.store import queries as q
from wrennie.store import reviewing
from wrennie.timeutil import birdnet_week

CARDINAL = ("Cardinalis cardinalis", "Northern Cardinal")
WREN = ("Thryothorus ludovicianus", "Carolina Wren")
OWL = ("Strix varia", "Barred Owl")
JAY = ("Cyanocitta cristata", "Blue Jay")
JUNCO = ("Junco hyemalis", "Dark-eyed Junco")
LINES = (0.5, 0.1)
EVIDENCE = {"min_hits": 2, "single_hit_conf": 0.85}


class Yard(Station):
    def clear(self, bird, date: str, hhmm: str = "07:00", **how) -> int:
        """A detection clear enough to count (heard twice)."""
        return self.heard(*bird, at(date, hhmm), **how)

    def of(self, event_id: int) -> tuple[str, str]:
        row = self.con.execute("SELECT status, flags FROM events WHERE id = ?", (event_id,)).fetchone()
        return row["status"], row["flags"]

    def look(self, lines=LINES, judge="all") -> int:
        return likely.look_again(self.repo, lines, EVIDENCE, judge=judge)

    def id_of(self, bird) -> int:
        return self.repo.ensure_species(*bird)

    def days(self, bird) -> int:
        return self.con.execute(
            "SELECT count(*) FROM daily_species WHERE species_id = ?", (self.id_of(bird),)
        ).fetchone()[0]


@pytest.fixture
def yard(tmp_path) -> Yard:
    return Yard(tmp_path)


def test_the_two_lines():
    assert [likely.mark(c, LINES) for c in (0.0, 0.0999, 0.1, 0.4999, 0.5, 1.0)] == [
        likely.UNLIKELY,
        likely.UNLIKELY,
        likely.POSSIBLE,
        likely.POSSIBLE,
        "",
        "",
    ]
    assert likely.mark(1.0, (1.0, 0.1)) == likely.POSSIBLE  # "Never: always ask me"
    assert likely.mark(0.0, (0.5, 0.0)) == likely.POSSIBLE  # "Never set any aside"
    assert likely.marked("pinned,less_likely", likely.UNLIKELY) == "out_of_range,pinned"
    assert likely.marked("out_of_range,established", "") == "established"
    assert Detection().lines == LINES


def test_a_day_is_in_the_same_week_in_sql_as_in_python(yard):
    day1 = dt.date(2026, 1, 1)
    days = [(day1 + dt.timedelta(days=k)).isoformat() for k in range(365)]
    got = [
        yard.con.execute(f"SELECT {likely.week_sql('?')}".replace("?", f"'{d}'")).fetchone()[0] for d in days
    ]
    assert got == [birdnet_week(dt.date.fromisoformat(d)) for d in days]


def test_a_detection_is_settled_by_its_mark():
    """(established, doubted, allowed, listed) is what the station knows of its birds."""
    nobody = (set(), set(), set(), set())

    def now(mark: str, standing=nobody, status="confirmed", strong=True):
        return settle(status, (mark,) if mark else (), 1, standing, strong=strong)[0]

    assert now("") == "confirmed"  # likely here: it counts at once, new or not
    assert now("less_likely", status="unconfirmed") == "unconfirmed"  # possible, and new: it waits
    assert now("less_likely", (set(), set(), set(), {1}), "unconfirmed") == "confirmed"  # on the list
    assert now("out_of_range", (set(), set(), set(), {1}), "unconfirmed") == "unconfirmed"  # set aside
    assert now("out_of_range", ({1}, set(), {1}, {1}), "unconfirmed") == "confirmed"  # "It was here"
    assert now("", (set(), {1}, set(), {1})) == "unconfirmed"  # never here: nothing counts


def test_history_is_gone_through_by_how_likely_each_bird_was(yard):
    y = yard
    week = birdnet_week(dt.date.fromisoformat(TODAY))
    wren = [y.clear(WREN, day(d)) for d in (-5, -1)]
    owl = y.clear(OWL, day(-2))
    jay = y.clear(JAY, day(-3))
    old_jay = y.clear(JAY, day(-60))
    cardinal = y.clear(CARDINAL, day(-1))
    crow = y.clear(("Corvus ossifragus", "Fish Crow"), day(-1))
    assert y.look() == 0 and likely.chance_on(y.con, WREN[0], dt.date.fromisoformat(TODAY)) is None
    likely_here(
        y.repo,
        {
            CARDINAL: 0.9,
            WREN: 0.3,  # possible, all year
            OWL: 0.04,  # unlikely, all year
            JAY: {w: 0.8 if w < week - 4 else 0.2 for w in range(1, 49)},  # likely in summer only
        },
    )
    assert y.look() == 3
    assert [y.of(e) for e in wren] == [("unconfirmed", "less_likely")] * 2
    assert y.of(owl) == ("unconfirmed", "out_of_range")
    # It was likely when it first came, so it is on the list, and counts when it is only possible too.
    assert y.of(old_jay) == ("confirmed", "") and y.of(jay) == ("confirmed", "less_likely")
    # A bird the location model doesn't know has nothing held against it.
    assert y.of(cardinal) == y.of(crow) == ("confirmed", "")
    assert (y.days(WREN), y.days(OWL), y.days(JAY)) == (0, 0, 2)
    assert y.look() == 0  # once is enough

    # Gone past the first line, what waited counts by itself, the earlier days too.
    likely_here(y.repo, {CARDINAL: 0.9, WREN: 0.55, OWL: 0.2, JAY: 0.8})
    assert y.look() == 3
    assert y.days(WREN) == 2 and [y.of(e) for e in wren] == [("confirmed", "")] * 2
    assert y.of(owl) == ("unconfirmed", "less_likely")


def test_raising_the_line_asks_about_new_birds_and_leaves_the_list_alone(yard):
    y = yard
    wren, owl = y.clear(WREN, day(-5)), y.clear(OWL, day(-2))
    likely_here(y.repo, {WREN: 0.6, OWL: 0.35})
    y.look()
    assert y.of(wren) == ("confirmed", "") and y.of(owl) == ("unconfirmed", "less_likely")
    assert y.look((0.7, 0.1), judge="waiting") == 0 and y.of(wren) == ("confirmed", "")
    # Lowered, what waited between the two lines counts.
    assert y.look((0.3, 0.1), judge="waiting") == 1 and y.of(owl) == ("confirmed", "")
    # The second line moves what is set aside.
    assert y.look((0.5, 0.0), judge="waiting") == 0
    jay = y.clear(JAY, day(-1))
    likely_here(y.repo, {WREN: 0.6, OWL: 0.35, JAY: 0.06})
    y.look()
    assert y.of(jay) == ("unconfirmed", "out_of_range")
    assert y.look((0.5, 0.05), judge="waiting") == 1 and y.of(jay) == ("unconfirmed", "less_likely")


def test_a_bird_told_to_count_always_counts_whatever_the_numbers(yard):
    y = yard
    owl = y.clear(OWL, day(-2))
    likely_here(y.repo, {OWL: 0.02})
    y.look()
    assert y.of(owl) == ("unconfirmed", "out_of_range")
    y.repo.set_pref(y.id_of(OWL), rule="always")
    assert y.look(judge="waiting") == 1 and y.of(owl) == ("confirmed", "")


def test_the_background_job_goes_through_it_once(yard):
    y = yard
    wren = y.clear(WREN, day(-1))
    assert "doesn't know yet" in likely.run(y.data)
    likely_here(y.repo, {WREN: 0.3})
    assert "1 birds changed" in likely.run(y.data) and y.of(wren)[0] == "unconfirmed"
    assert likely.run(y.data) == "nothing has changed"
    settings = y.data.load()
    settings.detection.counts_from = 0.3
    y.data.save(settings)
    assert "1 birds changed" in likely.run(y.data) and y.of(wren) == ("confirmed", "")
    assert likely.run(y.data) == "nothing has changed"


@pytest.mark.parametrize("stopped_in", ["resettle", "_recompute_species"])
def test_a_restart_in_the_middle_of_a_bird_leaves_no_count_wrong(yard, monkeypatch, stopped_in):
    y = yard
    wren = [y.clear(WREN, day(d)) for d in (-5, -1)]
    likely_here(y.repo, {WREN: 0.3})

    def stop(*_args, **_kwargs):
        raise KeyboardInterrupt

    with monkeypatch.context() as m, pytest.raises(KeyboardInterrupt):
        m.setattr(type(y.repo), stopped_in, stop)
        y.look()
    # Its detections have their marks by now, so nothing about them says there is more to do.
    assert [y.of(e)[1] for e in wren] == ["less_likely"] * 2 and y.days(WREN) == 2
    assert "1 birds changed" in likely.run(y.data)
    assert [y.of(e) for e in wren] == [("unconfirmed", "less_likely")] * 2 and y.days(WREN) == 0
    assert y.repo.unsettled() == set() and likely.run(y.data) == "nothing has changed"


def test_a_yes_covers_the_time_of_year_or_the_whole_year(yard):
    """A yes to a bird that was set aside counts it for the weeks around it; of a bird that is never
    likely here, whatever the season, a yes covers the year."""
    y = yard
    summer, winter = y.clear(JUNCO, day(-120)), y.clear(JUNCO, TODAY)
    owls = y.clear(OWL, day(-120)), y.clear(OWL, TODAY)
    week = birdnet_week(dt.date.fromisoformat(TODAY))
    juncos = {w: 0.9 if 8 <= (w - week) % 48 <= 24 else 0.01 for w in range(1, 49)}
    likely_here(y.repo, {JUNCO: juncos, OWL: 0.03})
    y.look()
    assert y.of(winter)[1] == y.of(owls[0])[1] == "out_of_range"
    y.repo.record_review(winter, "yes")
    y.repo.resettle(y.id_of(JUNCO))
    assert y.of(winter)[0] == "verified" and y.of(summer)[0] == "unconfirmed"
    y.repo.record_review(owls[1], "yes")
    y.repo.resettle(y.id_of(OWL))
    assert y.of(owls[0])[0] == "confirmed"


def test_birds_that_were_one_and_are_several_now(yard):
    """BirdNET 2.4's Yellow Warbler is the Mangrove Yellow Warbler's name in V3.0: the history is
    the bird's that lives here, and what is heard from now on joins it."""
    y = yard
    old = ("Setophaga petechia", "Mangrove Yellow Warbler")
    new = ("Setophaga aestiva", "Northern Yellow Warbler")
    before = [y.clear(old, day(d), origin="import") for d in (-90, -80)]
    likely_here(y.repo, {new: 0.8, CARDINAL: 0.9}, known=[old[0]])
    assert likely.lives_here(y.con)[old[0]] == new[0]
    y.look()
    names = [tuple(r) for r in y.con.execute("SELECT sci_name, common_name FROM species")]
    assert new in names and old not in names and y.days(new) == 2
    assert [y.of(e) for e in before] == [("confirmed", "")] * 2
    # Heard here under the old name as well, only the history moves.
    here = y.clear(old, TODAY)
    again = y.clear(old, day(-70), origin="import")
    y.look()
    of = dict(y.con.execute("SELECT e.id, s.sci_name FROM events e JOIN species s ON s.id = e.species_id"))
    assert of[again] == new[0] and of[here] == old[0]


def test_a_birds_page_says_how_likely_it_is(yard):
    y = yard
    week = birdnet_week(dt.date.fromisoformat(TODAY))
    y.clear(WREN, TODAY)
    viewer = signed_in(create_app(y.data, clock=lambda: NOW, run_jobs=False), y.data, "viewer")
    wren = y.id_of(WREN)
    assert viewer.get(f"/api/v2/species/{wren}").json()["likely"] is None
    assert viewer.get("/api/v2/rules").status_code == 403
    y.repo.replace_expected([(week, *WREN, 0.624), (week % 48 + 1, *WREN, 0.08)])
    here = viewer.get(f"/api/v2/species/{wren}").json()["likely"]
    assert (here["now"], here["week"], here["counts_from"], here["aside_under"]) == (62, week, 50, 10)
    assert len(here["year"]) == 48 and here["year"][week % 48] == 8 and sum(here["year"]) == 70
    out = viewer.get("/api/v2/expected").json()
    assert out["available"] and (out["counts_from"], out["aside_under"]) == (0.5, 0.1)
    assert [(i["common_name"], i["heard_here"]) for i in out["items"]] == [("Carolina Wren", True)]
    assert (out["known"], out["never_expected"]) == (1, 0)  # (too few birds expected to leave any out)


def test_a_birds_page_says_when_the_station_doesnt_listen_for_it(yard):
    y = yard
    likely_here(y.repo, {**LOCALS, WREN: 0.6}, known=[OWL[0], LYREBIRD])
    y.clear(WREN, TODAY)
    owl = y.repo.ensure_species(*OWL)
    app = create_app(y.data, clock=lambda: NOW, run_jobs=False)
    member = signed_in(app, y.data, "member")

    def unheard(species_id: int) -> bool:
        return member.get(f"/api/v2/species/{species_id}").json()["station"]["never_expected"]

    out = member.get("/api/v2/expected").json()
    assert (out["known"], out["never_expected"]) == (len(LOCALS) + 3, 2)
    assert unheard(owl) and not unheard(y.id_of(WREN))
    assert likely.is_absent(y.con, OWL[0]) and not likely.is_absent(y.con, JAY[0])  # (the jay: unknown to it)
    # Its owner's yes, or a place on Always allow, and the station listens for it: the page says so.
    assert member.post(f"/api/v2/species/{owl}/verdict", json={"verdict": "here"}).status_code == 200
    assert not unheard(owl)
    assert member.delete(f"/api/v2/species/{owl}/verdict").status_code == 200
    assert unheard(owl)
    y.repo.set_pref(owl, rule="always")
    assert not unheard(owl)
    y.repo.set_pref(owl, rule="auto")
    # A station told to leave no bird out says it of none.
    y.data.save(y.data.load().model_copy(update={"detection": Detection(leave_out_absent=False)}))
    again = signed_in(create_app(y.data, clock=lambda: NOW, run_jobs=False), y.data, "member")
    assert not again.get(f"/api/v2/species/{owl}").json()["station"]["never_expected"]


def test_birds_set_aside_are_listed_and_can_be_said_to_have_been_here(yard):
    y = yard
    for d in range(-40, 0):
        y.heard(*CARDINAL, at(day(d), "07:00"))
    likely_here(y.repo, {CARDINAL: 0.9, OWL: dict.fromkeys(range(1, 49), 0.0) | {1: 0.3}, JAY: 0.3})
    owls = [
        y.clear(OWL, day(d), status="unconfirmed", flags="out_of_range", conf=conf)
        for d, conf in ((-4, 0.95), (-1, 0.9))
    ]
    y.repo.add_clip(owls[0], "a.opus", codec="opus", sample_rate=48000, duration_ms=3000, size_bytes=9)
    y.heard(*JAY, at(TODAY, "08:00"), status="unconfirmed", conf=0.6, hits=1, flags="out_of_range")
    member = signed_in(create_app(y.data, clock=lambda: NOW, run_jobs=False), y.data, "member")
    aside = member.get("/api/v2/review/aside").json()
    [bird] = aside["items"]  # (the faint jay is left out: it wouldn't have counted anyway)
    assert (bird["common_name"], bird["detections"], bird["play"], bird["event_id"]) == (
        "Barred Owl",
        2,
        owls[0],
        owls[1],
    )
    assert (bird["first_date"], bird["last_date"], bird["likely_then"]) == (day(-4), day(-1), 0)
    assert aside["dropped"] == [] and aside["days"] == 30
    # It is nowhere else: not a question, not counted, and a quiet line in that day's Journal.
    assert member.get("/api/v2/review/queue").json()["total"] == 0
    assert [a["common_name"] for a in member.get(f"/api/v2/days/{day(-1)}").json()["aside"]] == ["Barred Owl"]
    assert member.get(f"/api/v2/days/{day(-2)}").json()["aside"] == []
    owl = y.id_of(OWL)
    assert member.get(f"/api/v2/species/{owl}").json()["stats"]["standing"] == "aside"
    done = member.post(f"/api/v2/review/aside/{owl}").json()
    assert done["days"] == 2 and [y.of(e)[0] for e in owls] == ["confirmed", "verified"]
    assert member.get("/api/v2/review/aside").json()["items"] == []
    assert member.post(f"/api/v2/review/aside/{owl}").status_code == 404
    assert member.post(f"/api/v2/reviews/{done['review_id']}/undo").status_code == 200
    assert [y.of(e)[0] for e in owls] == ["unconfirmed"] * 2
    assert len(member.get("/api/v2/review/aside").json()["items"]) == 1
    # "It was here" isn't a check of how often the station is right: nobody listened.
    evidence = q.Evidence.of(y.data.load())
    assert reviewing.count(y.con, dt.date.fromisoformat(TODAY), NOW, evidence) == 0


def test_the_lists_head_and_the_standing_of_each_bird(yard):
    y = yard
    for d in range(-40, 0):
        y.heard(*CARDINAL, at(day(d), "07:00"))
    likely_here(y.repo, {CARDINAL: 0.9, OWL: 0.3})
    y.clear(OWL, day(-1), status="unconfirmed", flags="less_likely")
    y.heard(*JAY, at(TODAY, "08:00"), status="unconfirmed", conf=0.6, hits=1)
    listing = q.species_list(y.con, TZ, NOW)
    assert [(i["common_name"], i["confirmed"]) for i in listing["items"]] == [("Northern Cardinal", False)]
    evidence = q.Evidence.of(y.data.load())

    def stands(bird) -> str:
        return q.species_detail(y.con, y.id_of(bird), TZ, NOW, evidence=evidence)["stats"]["standing"]

    assert [stands(b) for b in (CARDINAL, OWL, JAY)] == ["counts", "waits", "faint"]
    y.repo.set_verdict(y.id_of(CARDINAL), "here", user_id=None, now_ms=NOW)
    assert q.species_list(y.con, TZ, NOW)["items"][0]["confirmed"] is True
    y.repo.set_verdict(y.id_of(CARDINAL), "not_here", user_id=None, now_ms=NOW)
    assert stands(CARDINAL) == "never" and q.species_list(y.con, TZ, NOW)["items"] == []


def test_a_station_from_before_upgrades_and_its_held_birds_count_again(tmp_path, monkeypatch):
    """An earlier version held a new bird back until its owner said yes, and kept "ask me tomorrow"
    and Your list. Upgraded, those are gone: the held bird counts (a likely new bird counts at once
    now), and what was held for its place is judged afresh once the station has its new numbers."""
    from wrennie.store import Repository, connect
    from wrennie.store import db as dbmod

    real = dbmod.available_migrations()
    con = connect(tmp_path / "wrennie.db")
    monkeypatch.setattr(dbmod, "available_migrations", lambda: real[:19])
    dbmod.migrate(con)
    con.executescript("""
        INSERT INTO species (id, sci_name, common_name) VALUES (1, 'Strix varia', 'Barred Owl'),
          (2, 'Cyanocitta cristata', 'Blue Jay');
        INSERT INTO sources (id, name, kind, created_utc_ms) VALUES (1, 'mic', 'alsa', 0);
        INSERT INTO models (id, name, version) VALUES (1, 'fake', '1');
        INSERT INTO events (id, species_id, source_id, model_id, start_utc_ms, end_utc_ms, tz_offset_min,
                            local_date, local_hour, max_conf, mean_conf, hits, auto_status, status, flags)
        VALUES (7, 1, 1, 1, 1790594200000, 1790594206000, -300, '2026-09-28', 6, 0.9, 0.9, 3,
                'unconfirmed', 'unconfirmed', 'doubted'),
               (8, 2, 1, 1, 1790594300000, 1790594306000, -300, '2026-09-28', 6, 0.9, 0.9, 3,
                'unconfirmed', 'unconfirmed', 'out_of_range');
        INSERT INTO held_birds (species_id, since_utc_ms) VALUES (1, 5);
        INSERT INTO review_snoozes (event_id, species_id, until_utc_ms, created_utc_ms) VALUES (7, 1, 9, 5);
        INSERT INTO list_kept (species_id, kept_utc_ms) VALUES (2, 5);
        INSERT INTO expected_species (week, sci_name, common_name, probability)
        VALUES (36, 'Strix varia', 'Barred Owl', 0.2);
        INSERT INTO meta (key, value) VALUES ('expected.key', 'old'), ('standing.rules', '3');
    """)
    monkeypatch.setattr(dbmod, "available_migrations", lambda: real)
    assert dbmod.migrate(con, backup_dir=tmp_path / "backups") == (19, len(real))
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert not {"held_birds", "review_snoozes", "list_kept"} & tables
    assert {"review_birds", "placed_species"} <= tables
    assert con.execute("SELECT count(*) FROM expected_species").fetchone()[0] == 0  # (the older model's)
    repo = Repository(con)
    assert repo.reapply_standing() == 2

    def stands(event: int) -> tuple[str, str]:
        return tuple(con.execute("SELECT status, flags FROM events WHERE id = ?", (event,)).fetchone())

    assert stands(7) == ("confirmed", "") and stands(8) == ("unconfirmed", "out_of_range")
    # With the new numbers, the jay turns out to be likely here: it counts by itself.
    likely_here(repo, {JAY: 0.8, OWL: 0.7})
    assert likely.look_again(repo, LINES, EVIDENCE) == 1 and stands(8) == ("confirmed", "")
    con.close()


# ---- birds the location model never expects here are not listened for -------------------------

LOCALS = {(f"Avis localis {k}", f"Local bird {k}"): 0.4 for k in range(likely.LEAST_GUIDE)}
THRUSH = ("Hylocichla mustelina", "Wood Thrush")
LYREBIRD, KIWI = "Menura novaehollandiae", "Apteryx australis"
PHOEBE = "Sayornis saya"  # a bird of a few states away: never expected here, but within reach


def test_the_birds_left_out_are_the_ones_expected_nowhere_near_in_any_week(yard):
    y = yard
    assert likely.absent(y.con) == set()  # a station without its numbers leaves no bird out
    # The thrush is expected for one week of the year; the owl, the lyrebird and the kiwi the model
    # knows and expects nowhere within reach, ever. The phoebe it gives nothing here either, but
    # expects a few states away: it could wander in, so it is still listened for.
    likely_here(y.repo, {**LOCALS, THRUSH: {20: 0.3}}, known=[OWL[0], LYREBIRD, KIWI, PHOEBE], near=[PHOEBE])
    assert likely.absent(y.con) == {OWL[0], LYREBIRD, KIWI}
    assert not likely.is_absent(y.con, PHOEBE) and likely.is_absent(y.con, KIWI)
    # A bird the model doesn't know at all (the jay, here) isn't judged by it.
    assert JAY[0] not in likely.absent(y.con)
    # Being heard, however often, keeps no bird...
    y.heard(*OWL, at(TODAY, "02:00"), status="unconfirmed", flags=likely.UNLIKELY)
    assert OWL[0] in likely.absent(y.con)
    # ...its owner's yes does: of the bird itself,
    y.repo.set_verdict(y.id_of(OWL), "here", user_id=None, now_ms=NOW)
    assert likely.absent(y.con) == {LYREBIRD, KIWI}
    y.repo.set_verdict(y.id_of(OWL), None, user_id=None, now_ms=NOW)
    assert OWL[0] in likely.absent(y.con)
    # or to one detection of it.
    y.heard(LYREBIRD, "Superb Lyrebird", at(day(-3), "06:00"), status="verified")
    assert likely.absent(y.con) == {OWL[0], KIWI}
    # A no to one keeps nothing.
    no = y.heard(KIWI, "Southern Brown Kiwi", at(day(-3), "03:00"), status="unconfirmed")
    y.con.execute("UPDATE events SET status = 'rejected' WHERE id = ?", (no,))
    assert KIWI in likely.absent(y.con)


def test_no_bird_is_left_out_where_the_location_model_is_no_guide(yard):
    # A place it expects next to nothing at (open sea, or far from anyone who reports birds).
    few = dict(list(LOCALS.items())[: likely.LEAST_GUIDE - 1])
    likely_here(yard.repo, few, known=[OWL[0], LYREBIRD])
    assert likely.absent(yard.con) == set()


def test_the_places_asked_about_ring_the_station_out_to_the_distance():
    def km(a: tuple[float, float], b: tuple[float, float]) -> float:
        la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
        h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
        return 2 * 6371 * math.asin(math.sqrt(h))

    # A station inland, one near a pole, and two by the date line: every place is a real one, none
    # farther than the distance, and the outermost ring is at it.
    for home in ((38.0, -90.0), (89.0, 10.0), (-45.0, 179.5), (0.0, -179.9)):
        places = likely.places_around(*home)
        assert all(-90 <= lat <= 90 and -180 <= lon <= 180 for lat, lon in places)
        far = [km(home, p) for p in places]
        assert max(far) <= likely.NEAR_KM + 1 and min(far) >= likely.NEAR_KM / likely.NEAR_RINGS - 1
        assert sum(f > likely.NEAR_KM - 1 for f in far) >= 20  # the outer ring, closely enough set
        assert 850 <= len(places) <= 1050 and len(set(places)) == len(places)
        # Wherever a bird lives within the distance, a place that is asked about is near it: under a
        # hundred kilometres (sixty miles), so one with a small range isn't missed between them.
        rng = random.Random(1)
        for _ in range(60):
            distance, bearing = likely.NEAR_KM * math.sqrt(rng.random()), 2 * math.pi * rng.random()
            lat, lon, f = math.radians(home[0]), math.radians(home[1]), distance / 6371
            lat2 = math.asin(math.sin(lat) * math.cos(f) + math.cos(lat) * math.sin(f) * math.cos(bearing))
            lon2 = lon + math.atan2(
                math.sin(bearing) * math.sin(f) * math.cos(lat), math.cos(f) - math.sin(lat) * math.sin(lat2)
            )
            spot = (math.degrees(lat2), math.degrees(lon2))
            assert min(km(spot, p) for p in (home, *places)) < 97
    # A bird that passes through in a few weeks passes a place that is asked about in one of them.
    assert len(likely.NEAR_WEEKS) == 16 and all(1 <= w <= 48 for w in likely.NEAR_WEEKS)


def test_leaving_birds_out_goes_with_setting_birds_aside():
    assert Detection().leaves_out  # as a station comes
    assert not Detection(leave_out_absent=False).leaves_out
    # "Never set any aside": any bird BirdNET knows can be counted, so none is left out either.
    assert not Detection(aside_under=0.0).leaves_out
