"""Recordings and the detections they belong to: the library, a detection's own page, pinning,
"it's a different bird", deleting with thirty days to change your mind, and other forms of a
recording (WAV, MP3, lowered in pitch, several in a ZIP)."""

from __future__ import annotations

import io
import os
import threading
import time
import zipfile
from pathlib import Path
from urllib.parse import unquote

import numpy as np
import pytest
import soundfile as sf

from tests.conftest import signed_in
from tests.test_notify import NOW, TODAY, TZ, Station, at, day
from wrennie import recordings
from wrennie.api import create_app
from wrennie.audio.pitch import lower_pitch
from wrennie.clips import ClipStore
from wrennie.insights import snapshots
from wrennie.insights.station import reviews as review_stats
from wrennie.settings import Detection
from wrennie.store import library
from wrennie.store.queries import species_standing
from wrennie.store.repo import INSIGHTS_BASIS

RATE = 48000


def tone(hz: float, seconds: float = 4.0, amplitude: float = 0.4) -> np.ndarray:
    t = np.arange(round(RATE * seconds)) / RATE
    return (amplitude * np.sin(2 * np.pi * hz * t)).astype(np.float32)


def peak_hz(samples: np.ndarray, rate: int = RATE) -> float:
    middle = samples[len(samples) // 4 : -len(samples) // 4]
    spectrum = np.abs(np.fft.rfft(middle * np.hanning(len(middle))))
    return float(np.argmax(spectrum) * rate / len(middle))


class Yard(Station):
    """A station with real (if short) recordings on disk."""

    def __init__(self, tmp_path) -> None:
        super().__init__(tmp_path)
        # The stand-in model, so the list of birds it knows needs no BirdNET files.
        settings = self.data.load()
        self.data.save(settings.model_copy(update={"detection": Detection(model="fake")}))
        self.clips = ClipStore(self.data.clips, "flac")

    def recorded(self, sci, common, when, *, conf=0.93, status="confirmed", hz=4000.0, pinned=False) -> int:
        event = self.heard(sci, common, when, status=status, conf=conf)
        local_date = self.con.execute("SELECT local_date FROM events WHERE id = ?", (event,)).fetchone()[0]
        rel, codec, size, duration = self.clips.save(event, local_date, tone(hz), RATE)
        self.repo.add_clip(
            event, rel, codec=codec, sample_rate=RATE, duration_ms=duration, size_bytes=size, pinned=pinned
        )
        return event

    def daily(self, species: str, date: str) -> int:
        row = self.con.execute(
            "SELECT d.events FROM daily_species d JOIN species s ON s.id = d.species_id "
            "WHERE s.sci_name = ? AND d.local_date = ?",
            (species, date),
        ).fetchone()
        return row[0] if row else 0


@pytest.fixture
def yard(tmp_path) -> Yard:
    y = Yard(tmp_path)
    y.cardinals = [
        y.recorded("Cardinalis cardinalis", "Northern Cardinal", at(day(-2), "06:10"), conf=0.81),
        y.recorded("Cardinalis cardinalis", "Northern Cardinal", at(day(-1), "06:12"), conf=0.97),
        y.recorded("Cardinalis cardinalis", "Northern Cardinal", at(TODAY, "06:14"), conf=0.88),
        y.recorded("Cardinalis cardinalis", "Northern Cardinal", at(TODAY, "06:16"), conf=0.72),
    ]
    y.wren = y.recorded("Thryothorus ludovicianus", "Carolina Wren", at(TODAY, "07:00"), conf=0.91)
    y.faint = y.recorded("Strix varia", "Barred Owl", at(day(-1), "22:30"), conf=0.41, status="unconfirmed")
    y.unrecorded = y.heard("Cyanocitta cristata", "Blue Jay", at(TODAY, "08:00"))
    return y


def client_for(y: Yard, role: str = "admin"):
    return signed_in(create_app(y.data, clock=lambda: NOW, run_jobs=False), y.data, role)


# -- the library ---------------------------------------------------------------------------------


def test_each_recording_carries_what_it_is_sorted_by(yard):
    rows = yard.con.execute("SELECT c.species_id, c.start_utc_ms, c.local_date, c.max_conf, e.species_id, "
                            "e.start_utc_ms, e.local_date, e.max_conf FROM clips c JOIN events e ON e.id = c.event_id").fetchall()  # fmt: skip
    assert len(rows) == 6 and all(tuple(r)[:4] == tuple(r)[4:] for r in rows)


def test_the_library_pages_through_recordings(yard):
    first = library.list_recordings(yard.con, TZ, limit=4)
    assert first["total"]["recordings"] == 6 and first["total"]["bytes"] > 0
    times = [i["start_utc_ms"] for i in first["items"]]
    assert times == sorted(times, reverse=True) and first["next"]
    rest = library.list_recordings(yard.con, TZ, limit=4, cursor=first["next"])
    assert len(rest["items"]) == 2 and rest["next"] is None and "total" not in rest
    assert not {i["id"] for i in first["items"]} & {i["id"] for i in rest["items"]}
    assert yard.unrecorded not in {i["id"] for i in first["items"] + rest["items"]}  # nothing to play
    item = first["items"][0]
    assert (
        item["clip"]["bytes"] > 0
        and item["clip"]["sample_rate"] == RATE
        and not item["clip"]["from_birdnet_pi"]
    )

    oldest = library.list_recordings(yard.con, TZ, sort="oldest")["items"]
    assert [i["id"] for i in oldest] == [i["id"] for i in reversed(first["items"] + rest["items"])]

    clearest = library.list_recordings(yard.con, TZ, sort="clearest", limit=2)
    assert [i["max_conf"] for i in clearest["items"]] == [0.97, 0.91]
    more = library.list_recordings(yard.con, TZ, sort="clearest", limit=2, cursor=clearest["next"])
    assert [i["max_conf"] for i in more["items"]] == [0.88, 0.81]


def test_the_library_filters(yard):
    cardinal = yard.con.execute("SELECT id FROM species WHERE sci_name = 'Cardinalis cardinalis'").fetchone()[
        0
    ]

    def ids(**kw):
        return {i["id"] for i in library.list_recordings(yard.con, TZ, **kw)["items"]}

    assert ids(species_id=cardinal) == set(yard.cardinals)
    assert ids(first=TODAY, last=TODAY) == {yard.cardinals[2], yard.cardinals[3], yard.wren}
    assert ids(last=day(-2)) == {yard.cardinals[0]}
    assert ids(min_conf=0.9) == {yard.cardinals[1], yard.wren}
    assert ids(answer="waiting") == {yard.faint} and yard.faint not in ids(answer="counted")
    assert ids(pinned=True) == set()
    yard.repo.pin_clips([yard.wren, yard.cardinals[0]], True)
    assert ids(pinned=True) == {yard.wren, yard.cardinals[0]}
    yard.repo.record_review(yard.wren, "yes")
    assert ids(answer="yes") == {yard.wren} and ids(answer="no") == set()
    filtered = library.list_recordings(yard.con, TZ, species_id=cardinal, min_conf=0.85)
    assert filtered["total"]["recordings"] == 2


def test_recordings_by_bird_and_by_day(yard):
    birds = {b["common_name"]: b for b in library.recordings_by_bird(yard.con)}
    assert list(birds) == ["Barred Owl", "Carolina Wren", "Northern Cardinal"]  # by name
    assert birds["Northern Cardinal"]["recordings"] == 4 and birds["Northern Cardinal"]["best_conf"] == 0.97
    assert birds["Northern Cardinal"]["bytes"] > birds["Carolina Wren"]["bytes"] > 0
    days = library.recordings_by_day(yard.con)["items"]
    assert [(d["local_date"], d["recordings"], d["species"]) for d in days] == [
        (TODAY, 3, 2),
        (day(-1), 2, 2),
        (day(-2), 1, 1),
    ]
    assert library.totals(yard.con)["recordings"] == 6


def test_a_detection_knows_its_visit_and_its_recording(yard):
    found = library.detection(yard.con, yard.cardinals[2], TZ)
    assert found["event"]["common_name"] == "Northern Cardinal" and found["event"]["clip"]["bytes"] > 0
    assert found["heard"]["source"] == "Yard" and found["heard"]["seconds"] == 3.0
    assert found["original"] is None and found["reviews"] == []
    # 06:14 and 06:16 are one visit; the day before is the previous detection of the bird.
    assert [d["id"] for d in found["visit"]["detections"]] == [yard.cardinals[2], yard.cardinals[3]]
    assert found["previous_id"] == yard.cardinals[1] and found["next_id"] == yard.cardinals[3]
    assert library.detection(yard.con, 999_999, TZ) is None
    alone = library.detection(yard.con, yard.unrecorded, TZ)
    assert alone["event"]["clip"] is None and alone["previous_id"] is None and alone["next_id"] is None


def test_recent_visits_of_a_bird(yard):
    cardinal = yard.con.execute("SELECT id FROM species WHERE sci_name = 'Cardinalis cardinalis'").fetchone()[
        0
    ]
    visits = library.recent_visits(yard.con, cardinal, TZ, NOW)
    assert [v["events"] for v in visits] == [2, 1, 1]  # newest first; the two this morning are one visit
    assert visits[0]["clip_url"] == f"/api/v2/clips/{yards_best(yard, yard.cardinals[2:])}"


def yards_best(y: Yard, events: list[int]) -> int:
    return max(
        events, key=lambda e: y.con.execute("SELECT max_conf FROM events WHERE id = ?", (e,)).fetchone()[0]
    )


# -- it's a different bird -----------------------------------------------------------------------


def test_a_different_bird_moves_the_detection_and_remembers_the_model(yard):
    y = yard
    event = y.cardinals[2]
    wren = y.con.execute("SELECT id FROM species WHERE sci_name = 'Thryothorus ludovicianus'").fetchone()[0]
    cardinal = y.con.execute("SELECT id FROM species WHERE sci_name = 'Cardinalis cardinalis'").fetchone()[0]
    assert (y.daily("Cardinalis cardinalis", TODAY), y.daily("Thryothorus ludovicianus", TODAY)) == (2, 1)

    result = y.repo.record_review(event, "no", species_id=wren)
    row = y.con.execute(
        "SELECT species_id, original_species_id, status FROM events WHERE id = ?", (event,)
    ).fetchone()
    assert tuple(row) == (wren, cardinal, "verified") and result.status == "verified"
    assert (y.daily("Cardinalis cardinalis", TODAY), y.daily("Thryothorus ludovicianus", TODAY)) == (1, 2)
    assert y.con.execute("SELECT species_id FROM clips WHERE event_id = ?", (event,)).fetchone()[0] == wren
    assert library.detection(y.con, event, TZ)["original"]["common_name"] == "Northern Cardinal"

    # The model was wrong about a cardinal: a no for the cardinal, nothing claimed about the wren.
    ctx = snapshots.context(y.con, y.data.load(), NOW)
    by_bird = {r["common_name"]: r for r in review_stats(ctx)["by_species"]}
    assert (by_bird["Northern Cardinal"]["yes"], by_bird["Northern Cardinal"]["no"]) == (0, 1)
    assert "Carolina Wren" not in by_bird
    bands = review_stats(ctx)["by_confidence"]
    assert (
        sum(b["no"] for b in bands) == 1 and sum(b["yes"] for b in bands) == 0
    )  # a disagreement at that confidence
    standing = species_standing(y.con)
    # A person heard the wren. The cardinal was named wrongly once, which says nothing of the bird.
    assert wren in standing.established and cardinal not in standing.doubted

    # Taking the answer back puts it where the model had it.
    y.repo.undo_review(result.review_id)
    row = y.con.execute(
        "SELECT species_id, original_species_id, status FROM events WHERE id = ?", (event,)
    ).fetchone()
    assert tuple(row) == (cardinal, None, "confirmed")
    assert (y.daily("Cardinalis cardinalis", TODAY), y.daily("Thryothorus ludovicianus", TODAY)) == (2, 1)
    assert (
        y.con.execute("SELECT species_id FROM clips WHERE event_id = ?", (event,)).fetchone()[0] == cardinal
    )


def test_only_its_owner_says_a_bird_is_never_here(yard):
    y = yard
    wren = y.con.execute("SELECT id FROM species WHERE sci_name = 'Thryothorus ludovicianus'").fetchone()[0]
    owl = y.con.execute("SELECT id FROM species WHERE sci_name = 'Strix varia'").fetchone()[0]
    y.repo.record_review(y.faint, "no", species_id=wren)  # the owl's only detection was a wren
    assert y.con.execute("SELECT count(*) FROM events WHERE species_id = ?", (owl,)).fetchone()[0] == 0
    assert owl not in species_standing(y.con).doubted  # heard wrongly once: that says nothing of the owl
    # Its owner's word does, with nothing of the bird left to go by.
    y.repo.set_verdict(owl, "not_here", user_id=None, now_ms=NOW)
    assert owl in species_standing(y.con).doubted and owl in species_standing(y.con, owl).doubted


def test_changing_the_bird_in_the_app(yard):
    y = yard
    client = client_for(y, "member")
    event = y.cardinals[0]
    found = client.get("/api/v2/birds/search", params={"q": "wren"}).json()["items"]
    assert [b["common_name"] for b in found] == ["Carolina Wren"] and found[0]["heard_here"]
    # Nothing typed: the station's own birds. A bird never heard here comes from BirdNET's list.
    assert {b["common_name"] for b in client.get("/api/v2/birds/search").json()["items"]} >= {
        "Northern Cardinal"
    }
    jay = client.get("/api/v2/birds/search", params={"q": "nuthatch"}).json()["items"]
    assert (
        jay
        and jay[0]["sci_name"] == "Sitta canadensis"
        and not jay[0]["heard_here"]
        and jay[0]["species_id"] is None
    )

    changed = client.post(
        f"/api/v2/events/{event}/species", json={"sci_name": "Sitta canadensis", "request_id": "c-1"}
    )
    assert changed.status_code == 200 and changed.json()["status"] == "verified"
    again = client.post(
        f"/api/v2/events/{event}/species", json={"sci_name": "Sitta canadensis", "request_id": "c-1"}
    )
    assert again.json()["replayed"]
    page = client.get(f"/api/v2/detections/{event}").json()
    assert (
        page["event"]["common_name"] == "Red-breasted Nuthatch"
        and page["original"]["common_name"] == "Northern Cardinal"
    )
    assert (
        page["reviews"][0]["verdict"] == "no" and page["reviews"][0]["common_name"] == "Red-breasted Nuthatch"
    )
    # Back to what the model said is a plain yes.
    back = client.post(f"/api/v2/events/{event}/species", json={"sci_name": "Cardinalis cardinalis"}).json()
    assert back["status"] == "verified"
    page = client.get(f"/api/v2/detections/{event}").json()
    assert page["event"]["common_name"] == "Northern Cardinal" and page["original"] is None
    assert (
        client.post(f"/api/v2/events/{event}/species", json={"sci_name": "Nonsense birdus"}).status_code
        == 422
    )
    assert (
        client.post("/api/v2/events/999999/species", json={"sci_name": "Sitta canadensis"}).status_code == 404
    )
    viewer = client_for(y, "viewer")
    assert (
        viewer.post(f"/api/v2/events/{event}/species", json={"sci_name": "Sitta canadensis"}).status_code
        == 403
    )


# -- pinning -------------------------------------------------------------------------------------


def test_pinning_in_the_app(yard):
    client = client_for(yard, "member")
    done = client.post("/api/v2/recordings/pin", json={"ids": [yard.wren, yard.unrecorded]}).json()
    assert done == {"changed": 1, "pinned": True}  # the jay has no recording to pin
    assert client.get(f"/api/v2/detections/{yard.wren}").json()["event"]["clip"]["pinned"]
    assert (
        client.post("/api/v2/recordings/pin", json={"ids": [yard.wren], "pinned": False}).json()["changed"]
        == 1
    )
    assert (
        client_for(yard, "viewer").post("/api/v2/recordings/pin", json={"ids": [yard.wren]}).status_code
        == 403
    )


# -- deleting, and putting back ------------------------------------------------------------------


def test_deleting_keeps_everything_for_thirty_days_and_puts_it_back(yard):
    y = yard
    event = y.cardinals[2]
    review = y.repo.record_review(event, "yes")
    y.con.execute(
        "INSERT INTO notes (species_id, event_id, body, local_date, created_utc_ms) "
        "VALUES ((SELECT species_id FROM events WHERE id = ?), ?, 'first of the day', ?, 0)",
        (event, event, TODAY),
    )
    path = y.con.execute("SELECT path FROM clips WHERE event_id = ?", (event,)).fetchone()[0]
    assert (y.data.clips / path).is_file() and y.daily("Cardinalis cardinalis", TODAY) == 2
    version = snapshots.data_version(y.con)

    out = recordings.delete(y.data, y.con, [event, 999_999], user_id=None, now_ms=NOW)
    assert out == {"deleted": 1, "deleted_utc_ms": NOW}
    assert y.con.execute("SELECT count(*) FROM events WHERE id = ?", (event,)).fetchone()[0] == 0
    assert y.con.execute("SELECT count(*) FROM clips WHERE event_id = ?", (event,)).fetchone()[0] == 0
    assert y.con.execute("SELECT count(*) FROM reviews WHERE event_id = ?", (event,)).fetchone()[0] == 0
    assert y.daily("Cardinalis cardinalis", TODAY) == 1  # counts follow
    assert not (y.data.clips / path).exists() and (y.data.trash / path).is_file()
    assert y.con.execute("SELECT event_id FROM notes WHERE body = 'first of the day'").fetchone()[0] is None
    assert snapshots.data_version(y.con) != version and y.repo.get_meta(INSIGHTS_BASIS)
    listed = library.deleted(y.con, NOW + 86_400_000 * 3)
    assert listed["total"]["detections"] == 1 and listed["items"][0]["common_name"] == "Northern Cardinal"
    assert listed["items"][0]["days_left"] == 27 and listed["items"][0]["clips"] == 1

    back = recordings.restore(y.data, y.con, [event])
    assert back["restored"] == 1 and back["ids"] == {event: event}
    assert (y.data.clips / path).is_file() and not (y.data.trash / path).exists()
    assert y.daily("Cardinalis cardinalis", TODAY) == 2
    row = y.con.execute("SELECT status FROM events WHERE id = ?", (event,)).fetchone()
    assert row[0] == "verified"  # its answer came back with it
    assert y.con.execute("SELECT verdict FROM reviews WHERE event_id = ?", (event,)).fetchone()[0] == "yes"
    assert y.con.execute("SELECT event_id FROM notes WHERE body = 'first of the day'").fetchone()[0] == event
    assert library.deleted(y.con, NOW)["total"]["detections"] == 0
    assert review.review_id  # (the answer itself has a new number; nothing refers to the old one)


def test_a_new_detection_never_takes_a_deleted_ones_number(yard):
    y = yard
    newest = y.con.execute("SELECT max(id) FROM events").fetchone()[0]
    recordings.delete(y.data, y.con, [newest], user_id=None, now_ms=NOW)
    fresh = y.heard("Cyanocitta cristata", "Blue Jay", at(TODAY, "08:30"))
    assert fresh == newest + 1
    assert recordings.restore(y.data, y.con, [newest])["ids"] == {newest: newest}
    assert y.con.execute("SELECT count(*) FROM events WHERE id IN (?, ?)", (newest, fresh)).fetchone()[0] == 2


def test_the_newest_recording_can_be_deleted_again_and_again(yard):
    y = yard
    # Each is the newest when it goes, so the next recording and answer get the numbers it had.
    gone = []
    for minute in ("10", "20", "30"):
        event = y.recorded("Cyanocitta cristata", "Blue Jay", at(TODAY, f"08:{minute}"), conf=0.9)
        y.repo.record_review(event, "no")
        y.repo.record_review(event, "yes")
        path = y.con.execute("SELECT path FROM clips WHERE event_id = ?", (event,)).fetchone()[0]
        assert recordings.delete(y.data, y.con, [event], user_id=None, now_ms=NOW)["deleted"] == 1
        gone.append((event, path))
    # Each comes back with its own recording, and with the answer that stood.
    assert recordings.restore(y.data, y.con, [event for event, _ in gone])["restored"] == 3
    for event, path in gone:
        assert y.con.execute("SELECT path FROM clips WHERE event_id = ?", (event,)).fetchone()[0] == path
        assert (y.data.clips / path).is_file()
        said = y.con.execute(
            "SELECT verdict FROM reviews WHERE event_id = ? ORDER BY id", (event,)
        ).fetchall()
        assert [r[0] for r in said] == ["no", "yes"]


def test_after_thirty_days_deleted_things_go_for_good(yard):
    y = yard
    event = y.cardinals[0]
    path = y.con.execute("SELECT path FROM clips WHERE event_id = ?", (event,)).fetchone()[0]
    recordings.delete(y.data, y.con, [event], user_id=None, now_ms=NOW)
    assert recordings.empty_trash(y.data, now_ms=NOW + 29 * 86_400_000) == "nothing to clear"
    assert (y.data.trash / path).is_file()
    said = recordings.empty_trash(y.data, now_ms=NOW + 31 * 86_400_000)
    assert said.startswith("1 deleted detections removed for good")
    assert not (y.data.trash / path).exists()
    assert y.con.execute("SELECT count(*) FROM deleted_events").fetchone()[0] == 0
    assert recordings.restore(y.data, y.con, [event])["restored"] == 0


def test_a_birdnet_pi_recording_is_unlinked_never_moved_and_stays_deleted_on_reimport(yard, tmp_path):
    y = yard
    theirs = tmp_path / "BirdSongs" / "Extracted" / "By_Date" / "robin.mp3"
    theirs.parent.mkdir(parents=True)
    theirs.write_bytes(b"x" * 5000)
    event = y.heard("Turdus migratorius", "American Robin", at(day(-3), "07:00"), origin="import")
    y.con.execute("UPDATE events SET legacy_ref = 'robin-0700.mp3' WHERE id = ?", (event,))
    y.con.execute(
        "INSERT INTO legacy_detections (file_name, event_id) VALUES ('robin-0700.mp3', ?)", (event,)
    )
    y.con.execute(
        "INSERT INTO legacy_detections (file_name, event_id) VALUES ('robin-0703.mp3', ?)", (event,)
    )
    y.repo.add_clip(
        event, str(theirs), codec="mp3", sample_rate=48000, duration_ms=6000, size_bytes=5000, external=True
    )

    recordings.delete(y.data, y.con, [event], user_id=None, now_ms=NOW)
    assert theirs.is_file() and not y.data.trash.exists()  # their file is left exactly where it is
    recordings.purge(y.data, y.con, event_ids=[event])
    assert theirs.is_file()
    # The importer skips what was deleted here, even after it's gone for good.
    assert {r[0] for r in y.con.execute("SELECT file_name FROM deleted_legacy")} == {
        "robin-0700.mp3",
        "robin-0703.mp3",
    }


def test_deleting_in_the_app(yard):
    y = yard
    admin, member = client_for(y), client_for(y, "member")
    assert member.post("/api/v2/detections/delete", json={"ids": [y.wren]}).status_code == 403
    assert member.get("/api/v2/deleted").status_code == 403
    done = admin.post("/api/v2/detections/delete", json={"ids": [y.wren, y.cardinals[0]]}).json()
    assert done["deleted"] == 2 and done["days"] == 30
    assert admin.get(f"/api/v2/detections/{y.wren}").status_code == 404
    assert admin.get(f"/api/v2/clips/{y.wren}").status_code == 404
    listed = admin.get("/api/v2/deleted").json()
    assert {i["id"] for i in listed["items"]} == {y.wren, y.cardinals[0]} and listed["items"][0][
        "deleted_by"
    ] == "Test admin"
    # Everything deleted in one go comes back in one go.
    assert admin.post("/api/v2/deleted/restore", json={"deleted_utc_ms": done["deleted_utc_ms"]}).json() == {
        "restored": 2
    }
    assert admin.get(f"/api/v2/clips/{y.wren}").status_code == 200
    assert admin.post("/api/v2/deleted/restore", json={}).status_code == 422
    admin.post("/api/v2/detections/delete", json={"ids": [y.faint]})
    assert admin.post("/api/v2/deleted/purge", json={"everything": True}).json()["removed"] == 1
    assert admin.get("/api/v2/deleted").json()["items"] == []
    actions = [r[0] for r in y.con.execute("SELECT action FROM audit_log ORDER BY id")]
    assert actions[-4:] == [
        "detections_deleted",
        "detections_restored",
        "detections_deleted",
        "detections_purged",
    ]


def test_alerts_about_a_deleted_detection_stop_and_dont_block_a_later_one(yard):
    y = yard
    target = y.targets().add("webhook", "Phone", now_ms=NOW, secret={"url": "https://hooks.example/a"})
    from wrennie.notify import delivery

    delivery.enqueue(y.con, target, "news", f"news:{target}:{y.wren}", {"utc_ms": NOW}, NOW, event_id=y.wren)
    recordings.delete(y.data, y.con, [y.wren], user_id=None, now_ms=NOW)
    row = y.con.execute("SELECT status, event_id, dedupe_key FROM outbox").fetchone()
    assert (
        row["status"] == "skipped"
        and row["event_id"] is None
        and row["dedupe_key"] != f"news:{target}:{y.wren}"
    )


# -- other forms of a recording ------------------------------------------------------------------


def test_lowering_the_pitch_keeps_the_speed():
    high = tone(6000, 3.0)
    for semitones, expected in ((-12, 3000.0), (-6, 6000 * 2**-0.5), (-24, 1500.0)):
        low = lower_pitch(high, RATE, semitones)
        assert len(low) == len(high)
        assert peak_hz(low) == pytest.approx(expected, rel=0.01)
        loud = float(np.sqrt(np.mean(low[RATE // 2 : -RATE // 2] ** 2)))
        assert loud == pytest.approx(0.4 / np.sqrt(2), rel=0.2)  # about as loud as it was
    assert np.array_equal(lower_pitch(high, RATE, 0), high)
    assert len(lower_pitch(high[:100], RATE, -12)) == 100  # too short to work on: left as it is


@pytest.mark.parametrize("name", ["スズメ", "Большая синица", "Sýkora modřinka"])
def test_a_recording_is_downloaded_whatever_language_its_bird_is_named_in(yard, name):
    """The file is named after the bird, and a header can't hold most of the world's letters as they are."""
    y = yard
    event = y.cardinals[1]
    y.con.execute(
        "UPDATE species SET common_name = ? WHERE id = (SELECT species_id FROM events WHERE id = ?)",
        (name, event),
    )
    got = client_for(y, "viewer").get(f"/api/v2/clips/{event}", params={"download": True})
    assert got.status_code == 200
    form, _, said = got.headers["content-disposition"].partition("''")
    assert form.lower() == "attachment; filename*=utf-8"
    assert unquote(said) == f"{day(-1)}_061200_{name.replace(' ', '-')}_97.flac"


def test_a_recording_in_other_forms(yard):
    y = yard
    client = client_for(y, "viewer")
    event = y.cardinals[1]
    original = client.get(f"/api/v2/clips/{event}")
    assert original.status_code == 200 and original.headers["content-type"] == "audio/flac"
    assert "content-disposition" not in original.headers

    wav = client.get(f"/api/v2/clips/{event}", params={"format": "wav", "download": True})
    assert wav.headers["content-type"].startswith("audio/wav")
    assert (
        wav.headers["content-disposition"]
        == f'attachment; filename="{day(-1)}_061200_Northern-Cardinal_97.wav"'
    )
    samples, rate = sf.read(io.BytesIO(wav.content), dtype="float32")
    assert rate == RATE and peak_hz(samples) == pytest.approx(4000, rel=0.01)

    if recordings.mp3_supported():
        mp3 = client.get(f"/api/v2/clips/{event}", params={"format": "mp3"})
        assert mp3.status_code == 200 and mp3.headers["content-type"] == "audio/mpeg"
        samples, rate = sf.read(io.BytesIO(mp3.content), dtype="float32")
        assert peak_hz(samples, rate) == pytest.approx(4000, rel=0.01)

    lowered = client.get(f"/api/v2/clips/{event}", params={"pitch": -12, "download": True})
    assert (
        lowered.headers["content-type"] == "audio/flac"
        and "_lowered.flac" in lowered.headers["content-disposition"]
    )
    samples, rate = sf.read(io.BytesIO(lowered.content), dtype="float32")
    assert peak_hz(samples, rate) == pytest.approx(2000, rel=0.01)
    # Made once, then kept.
    kept = sorted(p.name for p in (y.data.cache / "clips").iterdir())
    assert f"{event}-12st.flac" in kept and f"{event}.wav" in kept
    stamp = (y.data.cache / "clips" / f"{event}-12st.flac").stat().st_mtime_ns
    client.get(f"/api/v2/clips/{event}", params={"pitch": -12})
    assert (y.data.cache / "clips" / f"{event}-12st.flac").stat().st_size > 0 and stamp > 0
    assert client.get(f"/api/v2/clips/{event}", params={"pitch": -30}).status_code == 422
    assert client.get(f"/api/v2/clips/{y.unrecorded}", params={"format": "wav"}).status_code == 404
    assert set(client.get("/api/v2/recordings").json()["formats"]) >= {"original", "wav"}


def _link_folder(link, target) -> None:
    """A folder that leads to another: a link (on Windows, which keeps those for administrators, a
    junction)."""
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            raise
        import _winapi

        _winapi.CreateJunction(str(target), str(link))


def test_a_recording_asked_for_twice_at_once_comes_whole_both_times(yard, monkeypatch):
    y = yard
    event = y.cardinals[1]
    path, codec = y.con.execute("SELECT path, codec FROM clips WHERE event_id = ?", (event,)).fetchone()
    source = y.data.clips / path
    length = sf.info(str(source)).frames
    first_half = threading.Event()

    def slowly(file, samples, rate, **kw):  # the second comes while the first is half written
        half = len(samples) // 2
        with sf.SoundFile(file, "w", rate, 1, **kw) as out:
            out.write(samples[:half])
            if not first_half.is_set():
                first_half.set()
                time.sleep(0.3)
            out.write(samples[half:])

    monkeypatch.setattr(recordings.sf, "write", slowly)
    got = []

    def ask():
        try:
            file, _ = recordings.rendered(y.data, source, event, codec, fmt="wav")
            got.append(sf.info(str(file)).frames)
        except Exception as exc:
            got.append(exc)

    one, two = threading.Thread(target=ask), threading.Thread(target=ask)
    one.start()
    assert first_half.wait(5)
    two.start()
    one.join(10)
    two.join(10)
    assert got == [length, length]
    assert [p.name for p in (y.data.cache / "clips").iterdir()] == [f"{event}.wav"]


def test_a_birdnet_pi_recording_plays_however_it_was_kept(yard, tmp_path):
    """Recordings linked from a BirdNET-Pi play where they lie: whatever kind of sound file it saved
    them as, and through a day's folder that is a link, while that stays among its recordings."""
    y = yard
    client = client_for(y, "viewer")
    extracted = tmp_path / "BirdSongs" / "Extracted"

    def linked(day_folder: str, name: str, codec: str, when: str) -> tuple[int, Path]:
        event = y.heard("Turdus migratorius", "American Robin", at(day(-3), when), origin="import")
        path = extracted / "By_Date" / day_folder / "American_Robin" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        y.repo.add_clip(
            event, str(path), codec=codec, sample_rate=RATE, duration_ms=0, size_bytes=1, external=True
        )
        return event, path

    # Ogg Vorbis, brought in labelled as Opus: an Ogg file is said to be one, whatever its label.
    ogg, path = linked("2026-09-20", "American_Robin-91-2026-09-20-birdnet-070000.ogg", "opus", "07:00")
    sf.write(str(path), tone(3000), RATE, format="OGG", subtype="VORBIS")
    played = client.get(f"/api/v2/clips/{ogg}")
    assert played.status_code == 200 and played.headers["content-type"] == "audio/ogg"
    assert played.content == path.read_bytes()
    # AIFF, which browsers don't play: played as WAV, downloaded as it was saved.
    aiff, path = linked("2026-09-20", "American_Robin-88-2026-09-20-birdnet-070500.aiff", "aiff", "07:05")
    sf.write(str(path), tone(3000), RATE, format="AIFF", subtype="PCM_16")
    played = client.get(f"/api/v2/clips/{aiff}")
    assert played.status_code == 200 and played.headers["content-type"].startswith("audio/wav")
    samples, rate = sf.read(io.BytesIO(played.content), dtype="float32")
    assert rate == RATE and peak_hz(samples) == pytest.approx(3000, rel=0.01)
    kept = client.get(f"/api/v2/clips/{aiff}", params={"download": True})
    assert kept.content == path.read_bytes() and kept.headers["content-disposition"].endswith('.aiff"')
    # A kind Wrennie can't read at all (WavPack): said plainly, and still there to download.
    wavpack, path = linked("2026-09-20", "American_Robin-85-2026-09-20-birdnet-071000.wv", "wv", "07:10")
    path.write_bytes(b"wvpk" + bytes(300))
    refused = client.get(f"/api/v2/clips/{wavpack}")
    assert refused.status_code == 415 and "saved as WV" in refused.json()["detail"]
    assert client.get(f"/api/v2/clips/{wavpack}", params={"download": True}).content == path.read_bytes()

    # A day's folder that is a link to another of BirdNET-Pi's recordings folders: played.
    archived = extracted / "Archive" / "2026-09-18" / "American_Robin"
    archived.mkdir(parents=True)
    _link_folder(extracted / "By_Date" / "2026-09-18", extracted / "Archive" / "2026-09-18")
    moved, path = linked("2026-09-18", "American_Robin-90-2026-09-18-birdnet-071500.mp3", "mp3", "07:15")
    (archived / path.name).write_bytes(b"ID3 an mp3 kept in the archive")
    played = client.get(f"/api/v2/clips/{moved}")
    assert played.status_code == 200 and played.content == b"ID3 an mp3 kept in the archive"
    assert played.headers["content-type"] == "audio/mpeg"
    # A bird's folder that leads out of its recordings (to Wrennie's own secrets, say): never followed.
    (y.data.root / "secrets.json").write_text('{"sources": {"Roof": {"password": "hunter2"}}}')
    (extracted / "By_Date" / "2026-09-19").mkdir()
    _link_folder(extracted / "By_Date" / "2026-09-19" / "American_Robin", y.data.root)
    stolen, path = linked("2026-09-19", "secrets.json", "mp3", "07:20")
    assert "hunter2" in path.read_text()  # (there through the link, for anyone who follows it)
    answer = client.get(f"/api/v2/clips/{stolen}")
    assert answer.status_code == 410 and "hunter2" not in answer.text


def test_old_converted_copies_are_cleared(yard):
    y = yard
    folder = y.data.cache / "clips"
    folder.mkdir(parents=True)
    import os
    import time

    (folder / "1.wav").write_bytes(b"x" * 100)
    (folder / "2.wav").write_bytes(b"x" * 100)
    old = time.time() - 15 * 86400
    os.utime(folder / "1.wav", (old, old))
    assert recordings.prune_cache(y.data) == 1 and [p.name for p in folder.iterdir()] == ["2.wav"]


def test_several_recordings_in_one_download(yard):
    y = yard
    client = client_for(y, "viewer")
    ids = ",".join(str(i) for i in [y.wren, y.cardinals[1], y.unrecorded, 999_999])
    answer = client.get("/api/v2/recordings.zip", params={"ids": ids})
    assert answer.status_code == 200 and answer.headers["content-type"] == "application/zip"
    archive = zipfile.ZipFile(io.BytesIO(answer.content))
    names = archive.namelist()
    assert names == [
        f"{day(-1)}_061200_Northern-Cardinal_97.flac",
        f"{TODAY}_070000_Carolina-Wren_91.flac",
        "recordings.csv",
    ]
    assert archive.testzip() is None
    sheet = archive.read("recordings.csv").decode().splitlines()
    assert sheet[0] == "file,date,time,common_name,scientific_name,confidence,status" and len(sheet) == 3
    samples, _ = sf.read(io.BytesIO(archive.read(names[1])), dtype="float32")
    assert peak_hz(samples) == pytest.approx(4000, rel=0.01)
    assert client.get("/api/v2/recordings.zip", params={"ids": str(y.unrecorded)}).status_code == 404
    guest_level = client_for(y, "member")
    assert guest_level.get("/api/v2/recordings.zip", params={"ids": str(y.wren)}).status_code == 200


def test_the_library_in_the_app(yard):
    y = yard
    client = client_for(y, "viewer")
    page = client.get("/api/v2/recordings", params={"limit": 2}).json()
    assert len(page["items"]) == 2 and page["total"]["recordings"] == 6 and page["all"]["recordings"] == 6
    following = client.get("/api/v2/recordings", params={"limit": 2, "cursor": page["next"]}).json()
    assert "total" not in following and not {i["id"] for i in page["items"]} & {
        i["id"] for i in following["items"]
    }
    assert (
        client.get("/api/v2/recordings", params={"from": TODAY, "to": TODAY}).json()["total"]["recordings"]
        == 3
    )
    assert client.get("/api/v2/recordings", params={"from": "today"}).status_code == 422
    birds = client.get("/api/v2/recordings/birds").json()
    assert [b["common_name"] for b in birds["items"]] == ["Barred Owl", "Carolina Wren", "Northern Cardinal"]
    assert client.get("/api/v2/recordings/days").json()["items"][0]["local_date"] == TODAY
    cardinal = birds["items"][2]["species_id"]
    visits = client.get(f"/api/v2/species/{cardinal}/visits").json()
    assert visits["days"] == 7 and len(visits["items"]) == 3


def test_moved_to_a_bird_heard_at_that_moment_it_says_which_one_counts(tmp_path):
    yard = Yard(tmp_path)
    own = yard.recorded("Cyanocitta cristata", "Blue Jay", at(TODAY, "08:10"))
    event = yard.recorded("Cardinalis cardinalis", "Northern Cardinal", at(TODAY, "08:10"))
    later = yard.recorded("Cardinalis cardinalis", "Northern Cardinal", at(TODAY, "07:30"))
    client = signed_in(create_app(yard.data, clock=lambda: NOW), yard.data)
    jay = {"sci_name": "Cyanocitta cristata"}
    done = client.post(f"/api/v2/events/{event}/species", json=jay).json()
    assert (done["status"], done["counted_already"]) == ("verified", True)
    page = client.get(f"/api/v2/detections/{event}").json()
    assert page["event"]["common_name"] == "Blue Jay" and page["event"]["flags"] == ["counted_already"]
    assert page["counted_in"]["id"] == own
    assert client.get(f"/api/v2/detections/{own}").json()["counted_in"] is None
    # It is among what was said yes to, not among the noes; and a file of detections says why not.
    listed = {
        answer: [r["id"] for r in client.get(f"/api/v2/recordings?answer={answer}").json()["items"]]
        for answer in ("yes", "no", "counted")
    }
    assert listed["yes"] == [event] and listed["no"] == [] and set(listed["counted"]) == {own, later}
    assert (
        "counted already: the bird has its own detection then"
        in client.get("/api/v2/export/detections.csv").text
    )
    # One the bird wasn't heard at counts.
    done = client.post(f"/api/v2/events/{later}/species", json=jay).json()
    assert (done["status"], done["counted_already"]) == ("verified", False)
    assert client.get(f"/api/v2/detections/{later}").json()["counted_in"] is None
