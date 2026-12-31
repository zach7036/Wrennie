"""Recordings and the detections they belong to: the library, a detection's own page, pinning,
"it's a different bird", deleting with thirty days to change your mind, and other forms of a
recording (WAV, MP3, lowered in pitch, several in a ZIP)."""

from __future__ import annotations

import contextlib
import io
import os
import zipfile
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from tests.conftest import signed_in
from tests.test_notify import NOW, TODAY, TZ, Station, at, day
from wrennie import backup, recordings, retention, startover
from wrennie.api import create_app
from wrennie.audio.pitch import lower_pitch
from wrennie.clips import ClipStore
from wrennie.insights import snapshots
from wrennie.insights.station import reviews as review_stats
from wrennie.models.base import ModelInfo
from wrennie.settings import DataDir, Detection
from wrennie.store import Repository, connect, library
from wrennie.store.queries import species_standing
from wrennie.store.repo import INSIGHTS_BASIS
from wrennie.timeutil import local_stamp

RATE = 48000
CLIP = "SELECT path FROM clips WHERE event_id = ?"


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


def test_birds_can_be_deleted_one_after_another(yard):
    """The newest recording's number, and the newest answer's, went to the next one when it was deleted.
    Deleting that one failed for as long as the first was in Recently deleted, and so did deleting
    any others with it."""
    y = yard
    client = signed_in(create_app(y.data, clock=lambda: NOW, run_jobs=False), y.data)
    heard = []
    for n in range(4):
        event = y.recorded("Cyanocitta cristata", "Blue Jay", at(TODAY, f"08:{30 + n}"), hz=2000 + 500 * n)
        y.repo.record_review(event, "no")
        gone = client.post("/api/v2/detections/delete", json={"ids": [event]})
        assert gone.status_code == 200 and gone.json()["deleted"] == 1
        heard.append(event)
    # An older bird whose answer is the newest, and one more, together.
    y.repo.record_review(y.cardinals[0], "no")
    assert client.post("/api/v2/detections/delete", json={"ids": [y.cardinals[0]]}).json()["deleted"] == 1
    for event in y.cardinals[1:]:
        y.repo.record_review(event, "no")
    gone = client.post("/api/v2/detections/delete", json={"ids": y.cardinals[1:]})
    assert gone.json()["deleted"] == len(y.cardinals) - 1
    # Each comes back as itself, in whatever order.
    for event in (heard[2], heard[0], heard[3], heard[1]):
        assert client.post("/api/v2/deleted/restore", json={"ids": [event]}).json()["restored"] == 1
    assert client.post("/api/v2/deleted/restore", json={"ids": y.cardinals}).json()["restored"] == len(
        y.cardinals
    )
    for n, event in enumerate(heard):
        samples, rate = sf.read(y.data.clips / y.con.execute(CLIP, (event,)).fetchone()[0], dtype="float32")
        assert peak_hz(samples, rate) == pytest.approx(2000 + 500 * n, rel=0.01)
        answers = y.con.execute("SELECT verdict FROM reviews WHERE event_id = ?", (event,)).fetchall()
        assert [a[0] for a in answers] == ["no"]


def test_a_station_whose_numbers_were_given_twice_can_delete_and_restore(yard):
    """One that an earlier version had already given the same numbers out twice."""
    y = yard
    jay = y.recorded("Cyanocitta cristata", "Blue Jay", at(TODAY, "08:30"), hz=2000)
    y.repo.record_review(jay, "yes")
    recordings.delete(y.data, y.con, [jay], user_id=None, now_ms=NOW)
    twice = [
        y.recorded("Cyanocitta cristata", "Blue Jay", at(TODAY, f"08:{40 + n}"), hz=3000 + 500 * n)
        for n in range(2)
    ]
    for event in twice:
        y.repo.record_review(event, "yes")
    for table in ("clips", "reviews"):  # as they were numbered then
        number = y.con.execute(f"SELECT id FROM deleted_{table} WHERE event_id = ?", (jay,)).fetchone()[0]
        y.con.execute(f"UPDATE {table} SET id = ? WHERE event_id = ?", (number, twice[0]))
    clip = y.con.execute("SELECT id FROM clips WHERE event_id = ?", (twice[0],)).fetchone()[0]
    y.con.executemany(
        "INSERT INTO legacy_detections (file_name, event_id, at_utc_ms, conf, clip_id) VALUES (?, ?, 1, 0.9, ?)",
        [("jay.mp3", twice[0], clip), ("other.mp3", twice[1], None)],
    )
    path = {e: y.con.execute(CLIP, (e,)).fetchone()[0] for e in twice}
    assert recordings.delete(y.data, y.con, twice, user_id=None, now_ms=NOW + 1)["deleted"] == 2
    assert y.con.execute("SELECT count(DISTINCT id), count(*) FROM deleted_clips").fetchone()[:] == (3, 3)
    assert recordings.restore(y.data, y.con, [*twice, jay])["restored"] == 3
    for event in twice:
        assert (
            y.con.execute(CLIP, (event,)).fetchone()[0] == path[event]
            and (y.data.clips / path[event]).is_file()
        )
    # What came from a BirdNET-Pi still knows its own recording.
    linked = y.con.execute(
        "SELECT c.event_id FROM legacy_detections l JOIN clips c ON c.id = l.clip_id WHERE l.file_name = 'jay.mp3'"
    ).fetchall()
    assert [r[0] for r in linked] == [twice[0]]
    assert y.con.execute("SELECT count(*) FROM reviews WHERE verdict = 'yes'").fetchone()[0] == 3


def test_a_browser_asks_whether_a_recording_is_still_the_same(yard):
    """A browser could keep a recording for a year without asking. After a full backup of another station
    was restored, it played the old one for the bird that has that number now."""
    y = yard
    client = signed_in(create_app(y.data, clock=lambda: NOW, run_jobs=False), y.data)
    event = y.cardinals[0]
    for params in ({}, {"pitch": -5}, {"format": "wav"}):
        first = client.get(f"/api/v2/clips/{event}", params=params)
        assert first.headers["cache-control"] == "private, no-cache"
        known = {"If-None-Match": first.headers["etag"]}
        same = client.get(f"/api/v2/clips/{event}", params=params, headers=known)
        assert same.status_code == 304 and same.content == b""
        some = client.get(f"/api/v2/clips/{event}", params=params, headers={"Range": "bytes=0-99"})
        assert some.status_code == 206 and some.content == first.content[:100]
        # Another recording at the same address, whatever its date says: never the copy of the one before.
        path = y.data.clips / y.con.execute(CLIP, (event,)).fetchone()[0]
        kept, when = path.read_bytes(), path.stat().st_mtime
        sf.write(path, tone(1500, 3.0), RATE, format="FLAC")
        os.utime(path, (when - 5000, when - 5000))
        other = client.get(f"/api/v2/clips/{event}", params=params, headers=known)
        assert other.status_code == 200 and other.content != first.content
        path.write_bytes(kept)


def _hear(data, sci: str, common: str, clock: str, hz: float) -> tuple[int, int]:
    """A bird and a dog heard at a station that is closed again after: their numbers."""
    con = connect(data.db_path)
    try:
        repo, clips = Repository(con), ClipStore(data.clips, "flac")
        start = at(TODAY, clock)
        stamp = local_stamp(start, TZ)
        mic = repo.ensure_source("Garden mic", "alsa")
        event = repo.insert_event(
            species_id=repo.ensure_species(sci, common), source_id=mic, model_id=repo.ensure_model(ModelInfo("test", "1", RATE, 3.0)),
            start_ms=start, end_ms=start + 3000, stamp=stamp, max_conf=0.9, mean_conf=0.9, hits=2,
        )  # fmt: skip
        rel, codec, size, ms = clips.save(event, TODAY, tone(hz), RATE)
        repo.add_clip(event, rel, codec=codec, sample_rate=RATE, duration_ms=ms, size_bytes=size)
        dog = repo.add_other_sound(
            "Dog", source_id=mic, start_ms=start, end_ms=start + 3000, stamp=stamp, max_conf=0.9, hits=2
        )
        rel, codec, size, ms = clips.save_sound(dog, TODAY, tone(hz / 2), RATE)
        repo.set_sound_recording(dog, rel, codec=codec, duration_ms=ms, size_bytes=size)
        return event, dog
    finally:
        con.close()


def _plays(data, address: str) -> float | int:
    """How high the recording at this address sounds, or why it can't be played."""
    app = create_app(data, clock=lambda: NOW, run_jobs=False)
    answer = signed_in(app, data).get(address)
    app.state.wrennie.pool.close()
    if answer.status_code != 200:
        return answer.status_code
    samples, rate = sf.read(io.BytesIO(answer.content), dtype="float32")
    return peak_hz(samples, rate)


def _bare(folder) -> DataDir:
    """A station with nothing heard yet."""
    station = Station(folder)
    station.con.close()
    return station.data


def test_what_is_heard_after_a_restore_takes_no_recordings_place(tmp_path):
    """A backup holds the detections, not the recordings. After an older one was restored, birds were
    given the same numbers again, and their recordings took the place of the ones that had them."""
    data = _bare(tmp_path / "one")
    older = backup.make(data, "manual", now_ms=NOW)
    jay, dog = _hear(data, "Cyanocitta cristata", "Blue Jay", "05:10", 3000)
    before = backup.restore(data, older, now_ms=NOW + 10_000)
    wren, dog2 = _hear(data, "Troglodytes aedon", "House Wren", "05:40", 5000)
    assert (wren, dog2) == (jay, dog)  # the same numbers, on the same day
    low = "?pitch=-12"
    assert _plays(data, f"/api/v2/clips/{wren}") == pytest.approx(5000, rel=0.01)
    assert _plays(data, f"/api/v2/clips/{wren}{low}") == pytest.approx(2500, rel=0.01)
    # Thought better of: the restore is undone, and every recording is the one it was.
    backup.restore(data, before, now_ms=NOW + 20_000)
    assert _plays(data, f"/api/v2/clips/{jay}") == pytest.approx(3000, rel=0.01)
    assert _plays(data, f"/api/v2/clips/{jay}{low}") == pytest.approx(1500, rel=0.01)
    assert _plays(data, f"/api/v2/sounds/{dog}/clip") == pytest.approx(1500, rel=0.01)


def test_another_stations_backup_never_plays_this_ones_recordings(tmp_path):
    """Moved to a new card that has listened a while: the backup's birds have numbers that this card's
    recordings have too."""
    old, new = _bare(tmp_path / "old"), _bare(tmp_path / "new")
    jay, dog = _hear(old, "Cyanocitta cristata", "Blue Jay", "05:10", 3000)
    assert _hear(new, "Troglodytes aedon", "House Wren", "05:40", 5000) == (jay, dog)
    backup.restore(new, backup.make(old, "manual", now_ms=NOW), now_ms=NOW + 10_000)
    assert _plays(new, f"/api/v2/clips/{jay}") == 410  # (its recording is on the old card)
    assert _plays(new, f"/api/v2/sounds/{dog}/clip") == 410


def _delete(data, event: int, *, whole: bool, when: int = NOW + 20_000) -> None:
    con = connect(data.db_path)
    try:
        gone = (recordings.delete if whole else recordings.delete_recordings)(
            data, con, [event], user_id=None, now_ms=when
        )
        assert gone["deleted"] == 1
    finally:
        con.close()


def _kept(data) -> list[str]:
    """What there is of birds' recordings in the station's folders."""
    return sorted(
        f"{top.name}:{p.name.partition('-')[0]}"
        for top in (data.clips, data.trash)
        for p in top.rglob("*.flac")
        if "sounds" not in p.parts
    )


@pytest.mark.parametrize("whole", [True, False])
def test_a_recording_deleted_since_the_backup_plays_again_after_restoring_it(tmp_path, whole):
    """The backup has its detection and that it has a recording; the file waited in the trash, where
    nothing looked for it any more."""
    data = _bare(tmp_path)
    jay, _ = _hear(data, "Cyanocitta cristata", "Blue Jay", "05:10", 3000)
    earlier = backup.make(data, "manual", now_ms=NOW)
    _delete(data, jay, whole=whole)
    assert _kept(data) == [f"trash:{jay}"]
    before = backup.restore(data, earlier, now_ms=NOW + 30_000)
    assert _kept(data) == [f"clips:{jay}"]
    assert _plays(data, f"/api/v2/clips/{jay}") == pytest.approx(3000, rel=0.01)
    # Undone, it is in Recently deleted again, and can still be put back from there.
    backup.restore(data, before, now_ms=NOW + 40_000)
    assert _kept(data) == [f"trash:{jay}"]
    con = connect(data.db_path)
    try:
        if whole:
            assert recordings.restore(data, con, [jay])["restored"] == 1
        else:
            assert recordings.restore_recordings(data, con, deleted_utc_ms=NOW + 20_000)["restored"] == 1
    finally:
        con.close()
    assert _plays(data, f"/api/v2/clips/{jay}") == pytest.approx(3000, rel=0.01)


@pytest.mark.parametrize("whole", [True, False])
def test_a_recording_that_is_deleted_again_after_a_restore_waits_with_the_deleted_ones(tmp_path, whole):
    data = _bare(tmp_path)
    jay, _ = _hear(data, "Cyanocitta cristata", "Blue Jay", "05:10", 3000)
    _delete(data, jay, whole=whole)
    earlier = backup.make(data, "manual", now_ms=NOW)
    con = connect(data.db_path)
    if whole:
        recordings.restore(data, con, [jay])
    else:
        recordings.restore_recordings(data, con, deleted_utc_ms=NOW + 20_000)
    con.close()
    assert _kept(data) == [f"clips:{jay}"]
    backup.restore(data, earlier, now_ms=NOW + 30_000)
    assert _kept(data) == [f"trash:{jay}"]
    # So it goes for good with the rest of them.
    recordings.empty_trash(data, now_ms=NOW + 31 * 86_400_000)
    assert _kept(data) == []


@pytest.mark.parametrize("whole", [True, False])
def test_a_deleted_recording_that_a_restore_forgets_is_in_no_backup_and_still_goes(tmp_path, whole):
    """Heard and deleted after the backup: no list has it once that is restored. It stayed on the station
    for good, and every full backup carried it, though Recently deleted was empty."""
    import tarfile

    from wrennie import fullbackup

    def carried(station) -> list[str]:
        file = io.BytesIO(b"".join(fullbackup.Outgoing(station, now_ms=NOW).pieces()))
        with tarfile.open(fileobj=file) as tar:
            return [n for n in tar.getnames() if n.endswith(".flac") and "sounds" not in n]

    data = _bare(tmp_path)
    wren, _ = _hear(data, "Troglodytes aedon", "House Wren", "05:00", 5000)
    older = backup.make(data, "manual", now_ms=NOW)
    jay, _ = _hear(data, "Cyanocitta cristata", "Blue Jay", "05:10", 3000)
    old = next(p for p in data.clips.rglob(f"{jay}-*.flac") if "sounds" not in p.parts)
    os.utime(old, (NOW / 1000 - 90 * 86_400,) * 2)  # (made long ago: it is when it was deleted that counts)
    _delete(data, jay, whole=whole)
    assert sorted(n.split("/")[0] for n in carried(data)) == ["clips", "trash"]  # (as it can be put back)
    before = backup.restore(data, older, now_ms=NOW + 30_000)
    assert _kept(data) == [f"clips:{wren}", f"trash:{jay}"]
    assert [n.split("/")[0] for n in carried(data)] == ["clips"]

    # It stays thirty days, so undoing the restore still finds it...
    import time

    now = round(time.time() * 1000)
    assert "leftover" not in recordings.empty_trash(data, now_ms=now + 29 * 86_400_000)
    backup.restore(data, before, now_ms=NOW + 40_000)
    assert sorted(n.split("/")[0] for n in carried(data)) == ["clips", "trash"]
    backup.restore(data, older, now_ms=NOW + 50_000)
    # ...and then goes, or at once when Recently deleted is emptied by hand.
    if whole:
        said = recordings.empty_trash(data, now_ms=now + 31 * 86_400_000)
        assert "1 leftover deleted recordings removed for good" in said
    else:
        app = create_app(data, clock=lambda: NOW, run_jobs=False)
        emptied = signed_in(app, data).post("/api/v2/deleted/purge", json={"everything": True}).json()
        app.state.wrennie.pool.close()
        assert emptied["removed"] == 0 and emptied["freed_bytes"] > 1000
    assert _kept(data) == [f"clips:{wren}"]


def test_removing_leftovers_never_takes_what_a_list_has(yard):
    y = yard
    recordings.delete(y.data, y.con, [y.cardinals[0]], user_id=None, now_ms=NOW)
    recordings.delete_recordings(y.data, y.con, [y.cardinals[1]], user_id=None, now_ms=NOW)
    there = sorted(p for p in y.data.trash.rglob("*") if p.is_file())
    assert len(there) == 2
    stray = y.data.trash / "2026/01/01/77-abc.flac"
    stray.parent.mkdir(parents=True)
    stray.write_bytes(b"x" * 10)
    assert recordings.purge_leftovers(y.data, y.con) == {"removed": 1, "freed_bytes": 10, "stuck": 0}
    assert sorted(p for p in y.data.trash.rglob("*") if p.is_file()) == there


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


def test_another_sound_as_wav_too(yard):
    """What is kept of a dog or an engine plays where a bird's does: a browser that can't play what
    the station saves asks for WAV."""
    y = yard
    path = y.con.execute(CLIP, (y.cardinals[1],)).fetchone()[0]
    kept = "sounds/dog.flac"
    (y.data.clips / "sounds").mkdir()
    (y.data.clips / kept).write_bytes((y.data.clips / path).read_bytes())
    sound = y.con.execute(
        "INSERT INTO other_sounds (label, source_id, start_utc_ms, end_utc_ms, local_date, local_hour, max_conf,"
        " hits, clip_path, clip_codec) SELECT 'Dog', source_id, start_utc_ms, end_utc_ms, local_date, local_hour,"
        " 0.8, 1, ?, 'flac' FROM events WHERE id = ?",
        (kept, y.cardinals[1]),
    ).lastrowid
    y.con.commit()
    client = client_for(y, "viewer")
    saved = client.get(f"/api/v2/sounds/{sound}/clip")
    assert saved.status_code == 200 and saved.headers["content-type"] == "audio/flac"
    assert saved.content == (y.data.clips / kept).read_bytes()
    wav = client.get(f"/api/v2/sounds/{sound}/clip", params={"format": "wav"})
    assert wav.headers["content-type"].startswith("audio/wav")
    assert peak_hz(sf.read(io.BytesIO(wav.content), dtype="float32")[0]) == pytest.approx(4000, rel=0.01)
    assert wav.headers["etag"] != saved.headers["etag"]
    assert client.get(f"/api/v2/sounds/{sound}/clip", params={"format": "ogg"}).status_code == 422


@pytest.mark.parametrize(
    "common, plain, whole",
    [
        ("Northern Cardinal", "Northern-Cardinal", None),
        ("Mésange charbonnière", "Mesange-charbonniere", "M%C3%A9sange-charbonni%C3%A8re"),
        ("Зяблик", "bird", "%D0%97%D1%8F%D0%B1%D0%BB%D0%B8%D0%BA"),
        ("白头鹎", "bird", "%E7%99%BD%E5%A4%B4%E9%B9%8E"),
        ("Dzięcioł duży", "Dziecio-duzy", "Dzi%C4%99cio%C5%82-du%C5%BCy"),
    ],
)
def test_a_download_named_in_any_language(yard, common, plain, whole):
    """The station's bird names can be in any of BirdNET's languages. A header can't, and the
    download of a bird with other letters in its name used to fail."""
    y = yard
    event = y.cardinals[1]
    y.con.execute(
        "UPDATE species SET common_name = ? WHERE id = (SELECT species_id FROM events WHERE id = ?)",
        (common, event),
    )
    y.con.commit()
    got = client_for(y, "viewer").get(f"/api/v2/clips/{event}", params={"format": "wav", "download": True})
    assert got.status_code == 200
    header = f'attachment; filename="{day(-1)}_061200_{plain}_97.wav"'
    if whole:
        header += f"; filename*=UTF-8''{day(-1)}_061200_{whole}_97.wav"
    assert got.headers["content-disposition"] == header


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
    kept = {p.name for p in (y.data.cache / "clips").iterdir()}
    which = recordings.identity(y.data.clips / y.con.execute(CLIP, (event,)).fetchone()[0])
    assert {f"{event}-{which}-12st.flac", f"{event}-{which}.wav"} <= kept
    client.get(f"/api/v2/clips/{event}", params={"pitch": -12})
    assert {p.name for p in (y.data.cache / "clips").iterdir()} == kept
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


def _copies(y: Yard) -> set[int]:
    """Whose converted copies there are."""
    return {int(p.name.partition("-")[0]) for p in (y.data.cache / "clips").iterdir()}


@pytest.mark.parametrize("what", ["recordings", "detections"])
def test_removed_for_good_is_gone_in_every_form(yard, what):
    """A recording that was played as WAV or lower, or downloaded as MP3, left that copy on the
    station for two weeks after it was removed for good."""
    y = yard
    client = client_for(y)
    gone, stays = y.cardinals[1], y.wren
    forms = [{"format": "wav"}, {"pitch": -12}, {"format": "wav", "pitch": -3}]
    if recordings.mp3_supported():
        forms.append({"format": "mp3"})
    for event in (gone, stays):
        for form in forms:
            assert client.get(f"/api/v2/clips/{event}", params=form).status_code == 200
    kept = len(list((y.data.cache / "clips").iterdir()))
    assert kept == 2 * len(forms) and _copies(y) == {gone, stays}
    assert client.post(f"/api/v2/{what}/delete", json={"ids": [gone]}).json()["deleted"] == 1
    assert client.post("/api/v2/deleted/purge", json={"everything": True}).status_code == 200
    assert _copies(y) == {stays} and len(list((y.data.cache / "clips").iterdir())) == len(forms)
    assert client.get(f"/api/v2/clips/{stays}", params={"format": "wav"}).status_code == 200


def test_the_nightly_job_leaves_no_copy_of_what_is_gone(yard):
    """Recordings also go by themselves: to make room, or for a clearer one of the same sound."""
    y = yard
    client = client_for(y)
    rel, codec, size, ms = y.clips.save_sound(y.wren, TODAY, tone(300), RATE)
    dog = y.con.execute(
        "INSERT INTO other_sounds (label, source_id, start_utc_ms, end_utc_ms, local_date, local_hour, max_conf,"
        " hits, clip_path, clip_codec, clip_ms, clip_bytes) SELECT 'Dog', source_id, start_utc_ms, end_utc_ms,"
        " local_date, local_hour, 0.9, 2, ?, ?, ?, ? FROM events WHERE id = ?",
        (rel, codec, ms, size, y.wren),
    ).lastrowid
    y.con.commit()
    for address in (f"clips/{y.wren}", f"clips/{y.cardinals[0]}", f"sounds/{dog}/clip"):
        assert client.get(f"/api/v2/{address}", params={"format": "wav"}).status_code == 200
    folder = y.data.cache / "clips"
    (folder / f"{y.cardinals[0]}-{'0' * 16}.wav").write_bytes(b"of a recording that was here before")
    recordings.empty_trash(y.data, now_ms=NOW)
    assert sorted(p.name.partition("-")[0] for p in folder.iterdir()) == sorted(
        str(n) for n in (y.wren, y.cardinals[0], dog)
    )
    (y.data.clips / y.con.execute(CLIP, (y.cardinals[0],)).fetchone()[0]).unlink()
    y.con.execute("DELETE FROM clips WHERE event_id = ?", (y.cardinals[0],))
    for number, path in y.repo.sound_recordings():
        y.clips.remove(path)
        y.repo.forget_sound_recordings([number])
    y.con.commit()
    recordings.empty_trash(y.data, now_ms=NOW)
    assert [p.name.partition("-")[0] for p in folder.iterdir()] == [str(y.wren)]


@pytest.mark.parametrize("for_good", [False, True])
def test_a_copy_being_made_when_its_recording_goes_doesnt_stay(yard, for_good, monkeypatch):
    y = yard
    event = y.cardinals[1]
    client = client_for(y)
    write = recordings.sf.write

    def slow(*args, **more):  # (read already; deleted before the copy is written)
        with contextlib.closing(connect(y.data.db_path)) as con:
            recordings.delete_recordings(y.data, con, [event], user_id=None, now_ms=NOW)
            if for_good:
                recordings.purge_recordings(y.data, con, before_ms=NOW + 1)
        return write(*args, **more)

    monkeypatch.setattr(recordings.sf, "write", slow)
    answer = client.get(f"/api/v2/clips/{event}", params={"format": "wav"})
    assert answer.status_code == 415 and "no longer on the station" in answer.text
    assert list((y.data.cache / "clips").iterdir()) == []


@pytest.mark.parametrize("what", ["recording", "detection"])
def test_nor_does_one_of_a_birdnet_pi_recording_whose_file_stays_where_it_is(
    yard, tmp_path, what, monkeypatch
):
    y = yard
    event = y.cardinals[1]
    theirs = tmp_path / "BirdSongs" / "By_Date" / "2026-09-20" / "cardinal.wav"
    theirs.parent.mkdir(parents=True)
    recordings.sf.write(str(theirs), tone(300), RATE)
    held = theirs.read_bytes()
    y.con.execute("DELETE FROM clips WHERE event_id = ?", (event,))
    y.repo.add_clip(
        event,
        str(theirs.resolve()),
        codec="wav",
        sample_rate=RATE,
        duration_ms=1,
        size_bytes=1,
        external=True,
    )
    y.con.commit()
    client = client_for(y)
    copy = {"format": "wav"}
    assert client.get(f"/api/v2/clips/{event}", params=copy).status_code == 200  # (left alone, it plays)
    (kept,) = (y.data.cache / "clips").iterdir()
    kept.unlink()
    write = recordings.sf.write

    def slow(*args, **more):
        with contextlib.closing(connect(y.data.db_path)) as con:
            if what == "recording":
                recordings.delete_recordings(y.data, con, [event], user_id=None, now_ms=NOW)
                recordings.purge_recordings(y.data, con, before_ms=NOW + 1)
            else:
                evidence = y.data.load().detection.evidence
                recordings.delete(y.data, con, [event], user_id=None, now_ms=NOW, **evidence)
                recordings.purge(y.data, con, event_ids=[event])
        return write(*args, **more)

    monkeypatch.setattr(recordings.sf, "write", slow)
    answer = client.get(f"/api/v2/clips/{event}", params=copy)
    assert answer.status_code == 415 and "no longer on the station" in answer.text
    assert list((y.data.cache / "clips").iterdir()) == [] and theirs.read_bytes() == held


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


# -- a file the disk won't let go of -----------------------------------------------------------------


@pytest.fixture
def stubborn(monkeypatch):
    """Files whose names are in the set can't be removed (a card that has gone read-only, say)."""
    names: set[str] = set()
    real = Path.unlink

    def unlink(self, missing_ok=False):
        if self.name in names and self.exists():
            raise PermissionError(13, "Permission denied")
        return real(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)
    return names


def _path(y: Yard, event: int) -> Path:
    return Path(y.con.execute("SELECT path FROM clips WHERE event_id = ?", (event,)).fetchone()[0])


def test_a_recording_that_couldnt_be_removed_isnt_said_to_be(yard, stubborn):
    y = yard
    going = y.cardinals[:2]
    stuck, freed = (_path(y, e) for e in going)
    size = (y.data.clips / freed).stat().st_size
    recordings.delete(y.data, y.con, going, user_id=None, now_ms=NOW)
    stubborn.add(stuck.name)
    client = client_for(y)
    out = client.post("/api/v2/deleted/purge", json={"ids": going}).json()
    assert out == {"removed": 2, "freed_bytes": size, "stuck": 1}
    assert (y.data.trash / stuck).is_file() and not (y.data.trash / freed).exists()
    # "Remove all" finds it again; so does the nightly job, which says so.
    everything = client.post("/api/v2/deleted/purge", json={"everything": True}).json()
    assert (everything["freed_bytes"], everything["stuck"]) == (0, 1)
    os.utime(y.data.trash / stuck, (0, 0))
    assert recordings.empty_trash(y.data, now_ms=NOW) == "1 recordings couldn't be removed from the disk"
    stubborn.clear()
    assert "1 leftover deleted recordings removed for good" in recordings.empty_trash(y.data, now_ms=NOW)
    assert not (y.data.trash / stuck).exists()


def test_a_sounds_recording_that_couldnt_be_removed_is_tried_again(yard, stubborn):
    y = yard
    numbers = [
        y.repo.add_other_sound("Dog", source_id=y.source, start_ms=NOW + i, end_ms=NOW + i + 3000, stamp=local_stamp(NOW, TZ), max_conf=0.9, hits=2)
        for i in range(2)
    ]  # fmt: skip
    paths = []
    for number in numbers:
        rel, codec, size, duration = y.clips.save_sound(number, TODAY, tone(400.0), RATE)
        y.repo.set_sound_recording(number, rel, codec=codec, duration_ms=duration, size_bytes=size)
        paths.append(y.data.clips / rel)
    stubborn.add(paths[0].name)
    out = recordings.forget_sound_recordings(y.data, y.con)
    assert (out["removed"], out["stuck"], out["freed_bytes"]) == (1, 1, size)
    assert [i for i, _ in y.repo.sound_recordings()] == [numbers[0]]
    stubborn.clear()
    assert recordings.forget_sound_recordings(y.data, y.con)["removed"] == 1
    assert y.repo.sound_recordings() == [] and not any(p.exists() for p in paths)


def test_tidying_goes_on_past_one_that_cant_be_removed(yard, stubborn):
    y = yard
    rows = {r[0]: r[1] for r in y.con.execute("SELECT id, event_id FROM clips")}
    first = y.data.clips / y.con.execute("SELECT path FROM clips ORDER BY id LIMIT 1").fetchone()[0]
    stubborn.add(first.name)
    gone = retention._remove(y.con, y.data, rows)
    assert gone == set(sorted(rows)[1:]) and first.is_file()
    assert [r[0] for r in y.con.execute("SELECT id FROM clips")] == [min(rows)]


def test_starting_over_says_only_the_room_it_freed(yard, monkeypatch):
    y = yard
    whole = startover.what_goes(y.con, y.data)["bytes"]
    monkeypatch.setattr(startover.shutil, "rmtree", lambda *_a, **_k: None)
    removed = startover.start_over(y.data)
    assert whole > 0 and removed["stuck_bytes"] == whole and removed["detections"] == 7
