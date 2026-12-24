"""Which birds count, and what the station means by a visit, a return and a rarity: rules and a
bird's own threshold, the three counting settings applied wherever they show, sounds that aren't
birds, and a bird's data (recordings deleted on their own, or everything heard of it)."""

from __future__ import annotations

import datetime as dt
import json

import pytest

from tests.test_notify import NOW, TODAY, TZ, Station, at, day
from tests.test_recordings import Yard, client_for
from wrennie import recordings
from wrennie.insights import snapshots
from wrennie.insights.explore import _visits
from wrennie.notify.news import classify, is_rare
from wrennie.runtime import detector_config
from wrennie.settings import Counting
from wrennie.store import library
from wrennie.store import queries as q
from wrennie.store.repo import RULES_VERSION
from wrennie.timeutil import local_stamp

CARDINAL = ("Cardinalis cardinalis", "Northern Cardinal")
WREN = ("Thryothorus ludovicianus", "Carolina Wren")
OWL = ("Strix varia", "Barred Owl")
JAY = ("Cyanocitta cristata", "Blue Jay")
DAY_MS = 86_400_000


@pytest.fixture
def yard(tmp_path) -> Yard:
    y = Yard(tmp_path)
    y.cardinals = [
        y.recorded(*CARDINAL, at(day(-2), "06:10"), conf=0.81),
        y.recorded(*CARDINAL, at(day(-1), "06:12"), conf=0.97),
        y.recorded(*CARDINAL, at(TODAY, "06:14"), conf=0.88),
        y.recorded(*CARDINAL, at(TODAY, "06:16"), conf=0.72),
    ]
    y.wren = y.recorded(*WREN, at(TODAY, "07:00"), conf=0.91)
    y.faint = y.recorded(*OWL, at(day(-1), "22:30"), conf=0.41, status="unconfirmed")
    y.unrecorded = y.heard(*JAY, at(TODAY, "08:00"))
    return y


def species_of(y: Station, event_id: int) -> int:
    return y.con.execute("SELECT species_id FROM events WHERE id = ?", (event_id,)).fetchone()[0]


def save_settings(client, change) -> dict:
    current = client.get("/api/v2/settings").json()
    body = {k: v for k, v in current.items() if k not in ("revision", "applied_revision")}
    change(body)
    out = client.put("/api/v2/settings", json={"revision": current["revision"], "settings": body})
    assert out.status_code == 200, out.text
    return out.json()


# -- rules, and a bird's own threshold ---------------------------------------------------------------


def test_rules_for_birds_in_the_app(yard):
    y = yard
    admin, member = client_for(y), client_for(y, "member")
    cardinal = species_of(y, y.cardinals[0])
    assert member.get("/api/v2/rules").status_code == 403
    empty = admin.get("/api/v2/rules").json()
    assert empty["never"] == empty["always"] == empty["only"] == empty["thresholds"] == []
    assert empty["min_conf"] == 0.7
    before = y.repo.get_meta(RULES_VERSION)
    # A member may favourite a bird, but which birds count is the station's business.
    assert member.post(f"/api/v2/species/{cardinal}/prefs", json={"favorite": True}).status_code == 200
    assert member.post(f"/api/v2/species/{cardinal}/prefs", json={"rule": "never"}).status_code == 403
    assert member.post(f"/api/v2/species/{cardinal}/prefs", json={"min_conf": 0.5}).status_code == 403
    assert member.post(f"/api/v2/species/{cardinal}/prefs", json={"min_conf": None}).status_code == 403
    assert y.repo.get_meta(RULES_VERSION) == before
    prefs = admin.post(f"/api/v2/species/{cardinal}/prefs", json={"rule": "always", "min_conf": 0.55}).json()
    assert (prefs["rule"], prefs["min_conf"], prefs["favorite"]) == ("always", 0.55, 1)
    assert y.repo.get_meta(RULES_VERSION) != before  # the listening engine reads them again
    # A bird that hasn't been heard here yet can be given a rule, by name.
    nuthatch = admin.post("/api/v2/rules", json={"sci_name": "Sitta canadensis", "rule": "only"}).json()
    assert nuthatch["rule"] == "only"
    for unknown in ("Dog", "Nonsense nonsense"):
        assert admin.post("/api/v2/rules", json={"sci_name": unknown, "rule": "never"}).status_code == 422
    listed = admin.get("/api/v2/rules").json()
    assert [b["common_name"] for b in listed["only"]] == ["Red-breasted Nuthatch"]
    assert [b["common_name"] for b in listed["always"]] == ["Northern Cardinal"]
    assert [(b["common_name"], b["min_conf"]) for b in listed["thresholds"]] == [("Northern Cardinal", 0.55)]
    detail = admin.get(f"/api/v2/species/{cardinal}").json()
    assert detail["prefs"]["min_conf"] == 0.55 and detail["prefs"]["rule"] == "always"
    assert detail["station"] == {"min_conf": 0.7, "listening_only": 1, "never_expected": False}
    # Taking them back: "auto", and null for the station's own score.
    cleared = admin.post(f"/api/v2/species/{cardinal}/prefs", json={"rule": "auto", "min_conf": None}).json()
    assert (cleared["rule"], cleared["min_conf"]) == ("auto", None)
    again = admin.post("/api/v2/rules", json={"sci_name": "Sitta canadensis", "rule": "auto"}).json()
    assert again["rule"] == "auto" and admin.get("/api/v2/rules").json()["only"] == []
    assert admin.post(f"/api/v2/species/{cardinal}/prefs", json={"min_conf": 2}).status_code == 422
    assert admin.post(f"/api/v2/species/{cardinal}/prefs", json={"rule": "sometimes"}).status_code == 422
    noted = [
        json.loads(r[0])
        for r in y.con.execute("SELECT detail FROM audit_log WHERE action = 'bird_rule_changed' ORDER BY id")
    ]
    assert noted[0] == {"species": "Cardinalis cardinalis", "rule": "always", "min_conf": 0.55}
    assert len(noted) == 4


def test_a_birds_own_threshold_decides_what_is_clear_enough_for_it(yard):
    y = yard
    owl = species_of(y, y.faint)

    def status() -> str:
        return y.con.execute("SELECT status FROM events WHERE id = ?", (y.faint,)).fetchone()[0]

    # Its owner says the owl is here; a detection this faint still isn't clear enough to count...
    y.repo.set_verdict(owl, "here", user_id=None, now_ms=NOW)
    assert status() == "unconfirmed"
    # ...until the owl is counted from a lower score of its own.
    y.repo.set_pref(owl, min_conf=0.4)
    y.repo.resettle(owl, 0.7)
    assert status() == "confirmed"


# -- a visit, a return, a rarity ---------------------------------------------------------------------


def test_a_visit_is_what_the_station_says_it_is(tmp_path):
    y = Yard(tmp_path)
    jays = [y.heard(*JAY, at(TODAY, hhmm)) for hhmm in ("06:00", "06:04", "06:12")]
    jay = species_of(y, jays[0])
    admin = client_for(y)

    def visits() -> list[int]:
        now = admin.get("/api/v2/now").json()
        return [
            now["species"][0]["visits"],
            now["today"]["visits"],
            now["hero"]["visits_today"],
            len(admin.get(f"/api/v2/days/{TODAY}").json()["lanes"][0]["visits"]),
            admin.get(f"/api/v2/species/{jay}").json()["stats"]["visits_today"],
            len(admin.get(f"/api/v2/species/{jay}/visits").json()["items"]),
            sum(_visits(snapshots.context(y.con, y.data.load(), NOW), None, TODAY, TODAY).values()),
        ]

    def around_the_first() -> int:
        return len(admin.get(f"/api/v2/detections/{jays[0]}").json()["visit"]["detections"])

    # Four minutes apart is one visit, eight is two: five minutes unless the station says otherwise.
    assert visits() == [2] * 7 and around_the_first() == 2
    saved = save_settings(admin, lambda s: s["counting"].update(visit_gap_minutes=10))
    assert [e["key"] for e in saved["effects"]] == ["counting"]
    assert visits() == [1] * 7 and around_the_first() == 3
    save_settings(admin, lambda s: s["counting"].update(visit_gap_minutes=2))
    assert visits() == [3] * 7 and around_the_first() == 1


def test_changing_what_counts_works_insights_out_again(yard):
    y = yard
    admin = client_for(y)
    version = snapshots.data_version(y.con)
    assert y.repo.get_meta("jobs.poke.snapshot") is None
    save_settings(admin, lambda s: s["counting"].update(rare_days=5))
    assert snapshots.data_version(y.con) != version
    assert y.repo.get_meta("jobs.poke.snapshot") == str(NOW + 5_000)
    bad = admin.get("/api/v2/settings").json()
    body = {k: v for k, v in bad.items() if k not in ("revision", "applied_revision")}
    body["counting"]["visit_gap_minutes"] = 0
    refused = admin.put("/api/v2/settings", json={"revision": bad["revision"], "settings": body})
    assert refused.status_code == 422 and refused.json()["errors"][0]["field"] == "counting.visit_gap_minutes"


@pytest.fixture
def seasoned(tmp_path) -> Yard:
    """Two months of listening, with a wren back after ten days away and an owl on its fifth day."""
    y = Yard(tmp_path)
    for d in range(-60, 0):
        y.heard(*CARDINAL, at(day(d), "07:00"), origin="import")
    for d in (-30, -29, -28, -27, -10):
        y.heard(*WREN, at(day(d), "07:30"), origin="import")
    for d in (-40, -20, -8, -5):
        y.heard(*OWL, at(day(d), "02:00"), origin="import")
    y.wren = y.heard(*WREN, at(TODAY, "06:30"))
    y.owl = y.recorded(*OWL, at(TODAY, "05:00"))
    return y


def test_back_and_rare_mean_what_the_station_says(seasoned):
    y = seasoned
    # Ten days away isn't "back" until the station says a week is enough.
    assert classify(y.con, y.wren).kind == "first_of_day"
    back = classify(y.con, y.wren, Counting(back_after_days=7))
    assert (back.kind, back.days_away) == ("back", 10)
    stories = q.now_summary(y.con, TZ, NOW)["stories"]
    assert [s["kind"] for s in stories] == []
    now = q.now_summary(y.con, TZ, NOW, counting=Counting(back_after_days=7))
    assert [(s["kind"], s["common_name"]) for s in now["stories"]] == [("back_after", "Carolina Wren")]
    assert {s["common_name"]: s["badge"] for s in now["species"]} == {
        "Carolina Wren": "back",
        "Barred Owl": None,
    }
    # Five days heard isn't "rare here" until the station counts five as rare.
    assert classify(y.con, y.owl).kind == "first_of_day"
    assert classify(y.con, y.owl, Counting(rare_days=5)).kind == "rare"
    assert classify(y.con, y.owl, Counting(rare_days=4)).kind == "first_of_day"


def test_a_new_station_announces_no_rarities(tmp_path):
    s = Station(tmp_path)
    for d in (-3, -2, -1):
        s.heard(*CARDINAL, at(day(d), "07:00"), origin="import")
    s.heard(*OWL, at(day(-1), "02:00"), origin="import")
    event = s.heard(*OWL, at(TODAY, "05:00"))
    # Only its second day here, but the station itself is four days old: every bird would be rare.
    assert not is_rare(s.con, species_of(s, event), dt.date.fromisoformat(TODAY))
    assert classify(s.con, event).kind == "first_of_day"


# -- sounds that aren't birds ------------------------------------------------------------------------


def test_other_sounds_show_in_the_journal_apart_from_the_birds(yard):
    y = yard
    for hhmm, label in [("06:05", "Dog"), ("06:40", "Dog"), ("09:15", "Dog"), ("07:00", "Siren")]:
        ms = at(TODAY, hhmm)
        y.repo.add_other_sound(
            label,
            source_id=y.source,
            start_ms=ms,
            end_ms=ms + 4000,
            stamp=local_stamp(ms, TZ),
            max_conf=0.9,
            hits=3,
        )
    viewer = client_for(y, "viewer")
    journal = viewer.get(f"/api/v2/days/{TODAY}").json()
    assert [(s["name"], s["times"]) for s in journal["sounds"]] == [("Dog", 3), ("Siren", 1)]
    dog = journal["sounds"][0]
    assert dog["hours"][6] == 2 and dog["hours"][9] == 1
    assert (dog["first_utc_ms"], dog["last_utc_ms"]) == (at(TODAY, "06:05"), at(TODAY, "09:15") + 4000)
    assert journal["summary"]["species"] == 3  # the birds are counted as before
    assert viewer.get(f"/api/v2/days/{day(-1)}").json()["sounds"] == []
    assert viewer.get("/api/v2/species").json()["total"] == 3  # and no "Dog" among them
    # After a year and a bit, the notes are cleared with the trash.
    assert recordings.empty_trash(y.data, now_ms=NOW + 300 * DAY_MS) == "nothing to clear"
    assert "4 old notes of other sounds cleared" in recordings.empty_trash(y.data, now_ms=NOW + 401 * DAY_MS)


def test_an_hour_of_a_sound_can_be_listened_to(yard):
    import numpy as np

    from wrennie.clips import ClipStore

    y = yard
    store = ClipStore(y.data.clips)
    ids = {}
    for hhmm, conf, recorded in [
        ("06:05", 0.74, False),
        ("06:40", 0.93, True),
        ("06:55", 0.81, True),
        ("09:15", 0.9, True),
    ]:
        ms = at(TODAY, hhmm)
        ids[hhmm] = y.repo.add_other_sound(
            "Dog",
            source_id=y.source,
            start_ms=ms,
            end_ms=ms + 4000,
            stamp=local_stamp(ms, TZ),
            max_conf=conf,
            hits=3,
        )
        if recorded:
            rel, codec, size, duration = store.save_sound(
                ids[hhmm], TODAY, np.zeros(48000 * 3, dtype=np.float32), 48000
            )
            y.repo.set_sound_recording(ids[hhmm], rel, codec=codec, duration_ms=duration, size_bytes=size)
    guest = client_for(y, "viewer")
    dog = guest.get(f"/api/v2/days/{TODAY}").json()["sounds"][0]
    assert (dog["hours"][6], dog["recorded"][6], dog["recorded"][9], sum(dog["recorded"])) == (3, 2, 1, 3)

    hour = guest.get(f"/api/v2/days/{TODAY}/sounds", params={"label": "Dog", "hour": 6}).json()
    assert (hour["name"], hour["times"], hour["hour"]) == ("Dog", 3, 6)
    # The clearest first; the one with no recording is still listed, as noted.
    assert [(i["id"], i["max_conf"], i["clip"] is not None) for i in hour["items"]] == [
        (ids["06:40"], 0.93, True),
        (ids["06:55"], 0.81, True),
        (ids["06:05"], 0.74, False),
    ]
    clip = hour["items"][0]["clip"]
    assert clip == {"url": f"/api/v2/sounds/{ids['06:40']}/clip", "duration_ms": 3000}
    played = guest.get(clip["url"])
    assert (
        played.status_code == 200 and played.headers["content-type"].startswith("audio/") and played.content
    )
    assert guest.get(f"/api/v2/sounds/{ids['06:05']}/clip").status_code == 404  # none was kept
    assert guest.get("/api/v2/sounds/999999/clip").status_code == 404
    assert (
        guest.get(f"/api/v2/days/{TODAY}/sounds", params={"label": "Siren", "hour": 6}).json()["items"] == []
    )
    assert guest.get(f"/api/v2/days/{TODAY}/sounds", params={"label": "Dog", "hour": 24}).status_code == 422
    # Nobody who isn't let in hears them.
    from fastapi.testclient import TestClient

    from wrennie.api import create_app

    stranger = TestClient(create_app(y.data, clock=lambda: NOW, run_jobs=False))
    assert stranger.get(clip["url"]).status_code in (401, 403)

    # After a month the recordings go; the notes of the sounds stay for their year.
    files = [p for p in (y.data.clips / "sounds").rglob("*") if p.is_file()]
    assert len(files) == 3
    assert recordings.empty_trash(y.data, now_ms=NOW + 29 * DAY_MS) == "nothing to clear"
    said = recordings.empty_trash(y.data, now_ms=NOW + 32 * DAY_MS)
    assert "3 recordings of other sounds from more than 30 days ago cleared" in said
    assert not any(p.is_file() for p in (y.data.clips / "sounds").rglob("*"))
    assert y.repo.con.execute("SELECT count(*), count(clip_path) FROM other_sounds").fetchone()[:] == (4, 0)
    assert guest.get(clip["url"]).status_code == 404
    again = guest.get(f"/api/v2/days/{TODAY}/sounds", params={"label": "Dog", "hour": 6}).json()
    assert again["times"] == 3 and all(i["clip"] is None for i in again["items"])


# -- a bird's data -----------------------------------------------------------------------------------


def _path(y: Yard, event_id: int) -> str:
    return y.con.execute("SELECT path FROM clips WHERE event_id = ?", (event_id,)).fetchone()[0]


def test_a_recording_can_be_deleted_and_its_detection_kept(yard):
    y = yard
    event = y.cardinals[1]
    path = _path(y, event)
    out = recordings.delete_recordings(y.data, y.con, [event, y.unrecorded], user_id=None, now_ms=NOW)
    assert out["deleted"] == 1 and out["bytes"] > 0 and out["deleted_utc_ms"] == NOW
    assert y.con.execute("SELECT status FROM events WHERE id = ?", (event,)).fetchone()[0] == "confirmed"
    assert y.con.execute("SELECT count(*) FROM clips WHERE event_id = ?", (event,)).fetchone()[0] == 0
    assert y.daily("Cardinalis cardinalis", day(-1)) == 1  # it still counts
    assert not (y.data.clips / path).exists() and (y.data.trash / path).is_file()
    listed = library.deleted(y.con, NOW + 3 * DAY_MS)
    assert (
        listed["total"] == {"detections": 0, "recordings": 1, "bytes": out["bytes"]} and listed["items"] == []
    )
    (group,) = listed["recordings"]
    assert (group["common_name"], group["recordings"], group["days_left"]) == ("Northern Cardinal", 1, 27)

    assert recordings.restore_recordings(y.data, y.con, deleted_utc_ms=NOW) == {"restored": 1}
    assert (y.data.clips / path).is_file() and not (y.data.trash / path).exists()
    back = y.con.execute(
        "SELECT species_id, local_date, max_conf FROM clips WHERE event_id = ?", (event,)
    ).fetchone()
    assert tuple(back) == (species_of(y, event), day(-1), 0.97)  # the library can sort it again
    assert library.deleted(y.con, NOW)["total"]["recordings"] == 0

    # Left alone, it goes for good after thirty days, like anything else deleted.
    recordings.delete_recordings(y.data, y.con, [event], user_id=None, now_ms=NOW)
    assert recordings.empty_trash(y.data, now_ms=NOW + 29 * DAY_MS) == "nothing to clear"
    said = recordings.empty_trash(y.data, now_ms=NOW + 31 * DAY_MS)
    assert said.startswith("1 deleted recordings removed for good") and not (y.data.trash / path).exists()
    assert recordings.restore_recordings(y.data, y.con, deleted_utc_ms=NOW) == {"restored": 0}
    assert y.con.execute("SELECT count(*) FROM events WHERE id = ?", (event,)).fetchone()[0] == 1


def test_a_deleted_recording_follows_its_detection(yard):
    y = yard
    path = _path(y, y.wren)
    recordings.delete_recordings(y.data, y.con, [y.wren], user_id=None, now_ms=NOW)
    recordings.delete(y.data, y.con, [y.wren], user_id=None, now_ms=NOW + 1000)
    # Its detection has been deleted since: put back, the recording waits with it...
    assert recordings.restore_recordings(y.data, y.con, deleted_utc_ms=NOW) == {"restored": 0}
    assert (y.data.trash / path).is_file()
    assert (
        y.con.execute("SELECT count(*) FROM deleted_clips WHERE event_id = ?", (y.wren,)).fetchone()[0] == 1
    )
    # ...and comes back when the detection does.
    recordings.restore(y.data, y.con, [y.wren])
    assert (y.data.clips / path).is_file() and _path(y, y.wren) == path

    # A recording whose detection has gone for good can't come back: its file goes too.
    gone = y.cardinals[0]
    path = _path(y, gone)
    recordings.delete_recordings(y.data, y.con, [gone], user_id=None, now_ms=NOW)
    recordings.delete(y.data, y.con, [gone], user_id=None, now_ms=NOW + 1000)
    recordings.purge(y.data, y.con, event_ids=[gone])
    assert (y.data.trash / path).is_file()  # still the recording's own thirty days
    assert recordings.restore_recordings(y.data, y.con, deleted_utc_ms=NOW) == {"restored": 0}
    assert not (y.data.trash / path).exists()
    assert y.con.execute("SELECT count(*) FROM deleted_recordings").fetchone()[0] == 0


def test_a_birds_data_in_the_app(yard):
    y = yard
    admin, member = client_for(y), client_for(y, "member")
    cardinal = species_of(y, y.cardinals[0])
    y.repo.pin_clips([y.cardinals[1]], True)

    def stats() -> tuple[int, int, int, int]:
        s = admin.get(f"/api/v2/species/{cardinal}").json()["stats"]
        return s["detections"], s["events"], s["recordings"], s["recordings_pinned"]

    assert stats() == (4, 4, 4, 1)
    assert member.post(f"/api/v2/species/{cardinal}/delete", json={"what": "recordings"}).status_code == 403
    assert member.post("/api/v2/recordings/delete", json={"ids": [y.wren]}).status_code == 403
    assert admin.post(f"/api/v2/species/{cardinal}/delete", json={"what": "the lot"}).status_code == 422
    assert admin.post("/api/v2/species/999999/delete", json={"what": "recordings"}).status_code == 404

    # Its recordings: the pinned one stays, and every detection still counts.
    done = admin.post(f"/api/v2/species/{cardinal}/delete", json={"what": "recordings"}).json()
    assert (done["deleted"], done["what"], done["days"]) == (3, "recordings", 30)
    assert stats() == (4, 4, 1, 1)
    listed = admin.get("/api/v2/deleted").json()
    assert listed["recordings"][0]["recordings"] == 3 and listed["total"]["recordings"] == 3
    assert listed["recordings"][0]["deleted_by"] == "Test admin"
    put_back = {"deleted_utc_ms": done["deleted_utc_ms"], "species_id": cardinal}
    assert admin.post("/api/v2/deleted/recordings/restore", json=put_back).json() == {"restored": 3}
    assert stats() == (4, 4, 4, 1)

    # One recording on its own, then removed for good without waiting.
    one = admin.post("/api/v2/recordings/delete", json={"ids": [y.wren]}).json()
    assert one["deleted"] == 1
    assert admin.get(f"/api/v2/clips/{y.wren}").status_code == 404
    assert admin.get(f"/api/v2/detections/{y.wren}").json()["event"]["clip"] is None
    purged = admin.post("/api/v2/deleted/recordings/purge", json={"deleted_utc_ms": one["deleted_utc_ms"]})
    assert purged.json()["removed"] == 1 and purged.json()["freed_bytes"] > 0

    # Everything heard of the bird: to Recently deleted, and back.
    gone = admin.post(f"/api/v2/species/{cardinal}/delete", json={"what": "everything"}).json()
    assert (gone["deleted"], gone["what"]) == (4, "everything") and stats() == (0, 0, 0, 0)
    assert admin.post("/api/v2/deleted/restore", json={"deleted_utc_ms": gone["deleted_utc_ms"]}).json() == {
        "restored": 4
    }
    assert stats() == (4, 4, 4, 1)
    # "Empty" clears recordings deleted on their own as well.
    admin.post("/api/v2/recordings/delete", json={"ids": [y.cardinals[0]]})
    emptied = admin.post("/api/v2/deleted/purge", json={"everything": True}).json()
    assert emptied["removed"] == 0 and emptied["recordings"] == 1
    actions = {r[0] for r in y.con.execute("SELECT action FROM audit_log")}
    assert {"recordings_deleted", "recordings_restored", "recordings_purged", "detections_deleted"} <= actions


# -- the settings themselves -------------------------------------------------------------------------


def test_the_new_settings_say_what_they_affect(yard):
    y = yard
    admin = client_for(y)

    def effects(change) -> list[str]:
        return [e["key"] for e in save_settings(admin, change)["effects"]]

    assert effects(lambda s: s["storage"].update(clip_seconds=12)) == ["detector"]
    assert detector_config(y.data.load()).clip_seconds == 12
    assert effects(lambda s: s["storage"].update(when_full="thin", max_per_bird=200)) == ["api"]
    # (Other sounds are noted as a station comes: turning that off is what reaches the detector.)
    assert detector_config(y.data.load()).other_sounds is True
    assert effects(lambda s: s["detection"].update(other_sounds=False)) == ["detector"]
    assert detector_config(y.data.load()).other_sounds is False
    current = admin.get("/api/v2/settings").json()
    body = {k: v for k, v in current.items() if k not in ("revision", "applied_revision")}
    for field, value in (("clip_seconds", 20), ("when_full", "panic"), ("max_per_bird", 0)):
        bad = {**body, "storage": {**body["storage"], field: value}}
        refused = admin.put("/api/v2/settings", json={"revision": current["revision"], "settings": bad})
        assert refused.status_code == 422 and refused.json()["errors"][0]["field"] == f"storage.{field}"
