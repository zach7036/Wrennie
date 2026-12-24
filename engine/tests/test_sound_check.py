"""The sound check (wrennie/soundcheck.py): what has to be heard before a
detection "might not be a bird", what it learns from its owner's answers, how a run goes, and the
page's way to it. The model here is a small stand-in that hears by how loud a recording is."""

from __future__ import annotations

import contextlib
import csv
import hashlib
import io
import json
import threading
import time

import numpy as np
import pytest
import soundfile as sf

from tests.conftest import signed_in, with_labels
from tests.test_notify import NOW, Station, at
from wrennie import jobs, soundcheck, startover
from wrennie.api import create_app
from wrennie.api.routes import sound_check as routes
from wrennie.models import install
from wrennie.models.base import ModelInfo
from wrennie.models.sounds import OTHERS, words
from wrennie.soundcheck import BIRD, NOISE, Row
from wrennie.store import connect, db, migrate, schema_version

CARDINAL, OWL, WREN, ROBIN = (
    ("Cardinalis cardinalis", "Northern Cardinal"),
    ("Strix varia", "Barred Owl"),
    ("Thryothorus ludovicianus", "Carolina Wren"),
    ("Turdus migratorius", "American Robin"),
)
RATE = 48000
HOUR = 3_600_000


# -- the rules ----------------------------------------------------------------------------------------


def row(event_id=1, **how) -> Row:
    made = {
        "start_utc_ms": event_id * 5 * HOUR, "bird": 0.9, "other": "Canis familiaris", "other_score": 0.01,
        "print": None, "said": None,
    }  # fmt: skip
    return Row(event_id=event_id, **{**made, **how})


def test_birdnet_has_to_be_surer_of_the_other_sound_than_of_the_bird():
    assert soundcheck.birdnet_says(row(bird=0.62, other_score=0.9)) == {
        "sound": "Canis familiaris",
        "score": 0.9,
    }
    assert soundcheck.birdnet_says(row(bird=0.95, other_score=0.9)) is None
    assert soundcheck.birdnet_says(row(bird=0.2, other_score=0.4)) is None  # sure of neither
    assert soundcheck.birdnet_says(row(bird=None)) is None  # (it wouldn't play)


def sound(kind: int, spread: float, rng) -> bytes:
    """A description of a sound of this kind: the kind's own pattern, and something of its own."""
    own = np.random.default_rng(kind).normal(size=soundcheck_size)
    return soundcheck.pack(own + spread * rng.normal(size=soundcheck_size))


soundcheck_size = 64


def test_it_learns_from_the_answers_and_not_before_there_are_enough():
    rng = np.random.default_rng(1)
    birds = [row(i, said=BIRD, print=sound(i % 3, 0.5, rng)) for i in range(1, 13)]
    gates = [row(100 + i, said=NOISE, print=sound(7, 0.5, rng)) for i in range(6)]
    asked = [row(200, print=sound(7, 0.5, rng)), row(201, print=sound(1, 0.5, rng)), row(202)]
    assert soundcheck.alike([*birds, *gates[:4], *asked]) is None  # four of a kind are too few
    assert soundcheck.alike([*birds[:4], *gates, *asked]) is None
    found = soundcheck.alike([*birds, *gates, *asked])
    assert 200 in found and 201 not in found and 202 not in found
    assert found[200]["to"] in range(100, 106) and found[200]["nearer"] > 0.3
    # Each of the gates is known by the others, and no bird is taken for one.
    assert all(g.event_id in found for g in gates) and not any(b.event_id in found for b in birds)
    # Together with the rest, by what found it.
    why = soundcheck.judge([*birds, *gates, *asked])
    assert set(why[200]) == {"alike"} and why[201] == {}


def test_answers_from_the_same_hour_do_not_vouch_for_each_other():
    """One gate, squeaking six times in ten minutes, says nothing of how the next will be known."""
    rng = np.random.default_rng(2)
    birds = [row(i, said=BIRD, print=sound(i % 3, 0.5, rng)) for i in range(1, 13)]
    minutes = [
        row(100 + i, said=NOISE, start_utc_ms=900 * HOUR + i * 90_000, print=sound(7, 0.5, rng))
        for i in range(6)
    ]
    found = soundcheck.alike([*birds, *minutes, row(200, start_utc_ms=900 * HOUR, print=sound(7, 0.5, rng))])
    assert not any(m.event_id in found for m in minutes)  # as evidence of how well it does, nothing
    assert 200 in found  # but the next squeak, that nobody has answered, is known for what it is


def test_the_line_is_drawn_so_that_birds_are_kept():
    """Some birds here sound like the gate: how much nearer is near enough gives way to them."""
    rng = np.random.default_rng(3)
    squeaky = [row(i, said=BIRD, print=sound(7, 0.6, rng)) for i in range(1, 7)]
    birds = [row(i, said=BIRD, print=sound(i % 3, 0.5, rng)) for i in range(10, 20)]
    gates = [row(100 + i, said=NOISE, print=sound(7, 0.6, rng)) for i in range(6)]
    found = soundcheck.alike([*squeaky, *birds, *gates])
    # Taking no more than one bird in fifty for something else, with sixteen birds, is taking none
    # but by the odd one out, judged by the others.
    assert sum(b.event_id in found for b in [*squeaky, *birds]) <= 1


def test_what_was_found_stands_once_its_description_is_let_go():
    old = row(5, print=None, why={"alike": {"to": 3, "nearer": 0.4}, "birdnet": {"sound": "x", "score": 1}})
    rng = np.random.default_rng(4)
    others = [row(10 + i, said=BIRD, print=sound(i % 3, 0.5, rng)) for i in range(6)]
    others += [row(30 + i, said=NOISE, print=sound(7, 0.5, rng)) for i in range(6)]
    assert soundcheck.judge([old, *others])[5] == {"alike": {"to": 3, "nearer": 0.4}}
    assert soundcheck.judge([old])[5] == {}  # (answers taken back: nothing to have been like any more)


def test_a_sound_in_a_persons_words():
    names = {"Tamias striatus": "Eastern Chipmunk", "Sciurus vulgaris": "Red Squirrel"}
    assert words("Canis familiaris", names) == "a dog" and words("Vehicle horn", names) == "a car horn"
    assert words("Tamias striatus", names) == "an Eastern Chipmunk"
    assert words("Sciurus vulgaris", names) == "a Red Squirrel"
    others = {
        "a": "European Badger",
        "b": "Eurasian Beaver",
        "c": "Utah Prairie Dog",
        "d": "Uinta Ground Squirrel",
    }
    assert [words(k, others) for k in others] == [f"a {name}" for name in others.values()]
    assert words("Alces alces", {}) == "an Alces alces"  # (no names to be had: what the model calls it)
    assert len(OTHERS) == 24 and all(OTHERS.values())  # BirdNET's sixteen sounds, and eight mammals


# -- what an earlier version left behind ---------------------------------------------------------------


def test_files_nothing_uses_any_more_go_by_themselves(tmp_path):
    """Perch 2, 408 MB, was fetched by one trial version: a station that updates gets the room back,
    whether its sound check is on or off, and nothing else in the folder is touched."""
    s = Station(tmp_path)
    s.data.save(s.data.load().model_copy(update={"model_dir": str(tmp_path / "models")}))
    models = tmp_path / "models"
    (models / "perch2").mkdir(parents=True)
    for name in install.RETIRED:
        (models / name).write_bytes(b"large")
    (models / "perch2" / "perch_v2.tflite.partial").write_bytes(b"half")
    (models / "BirdNET.tflite").write_bytes(b"in use")
    record = {name: {"size": 5} for name in (*install.RETIRED, "BirdNET.tflite")}
    (models / install.RECORD).write_text(json.dumps(record), encoding="utf-8")
    assert soundcheck.tick(s.data) == "the sound check is off"
    assert sorted(p.name for p in models.iterdir()) == ["BirdNET.tflite", install.RECORD]
    assert json.loads((models / install.RECORD).read_text(encoding="utf-8")) == {
        "BirdNET.tflite": {"size": 5}
    }
    # With nothing to remove, nothing is written, and a folder that isn't there is no trouble.
    before = (models / install.RECORD).stat().st_mtime_ns
    assert install.clear_retired(models) == 0 and install.clear_retired(tmp_path / "nowhere") == 0
    assert (models / install.RECORD).stat().st_mtime_ns == before
    # Something of someone else's in that folder stays, and so does the folder.
    (models / "perch2").mkdir()
    (models / "perch2" / "labels.csv").write_bytes(b"abc")
    (models / "perch2" / "mine.txt").write_bytes(b"mine")
    assert install.clear_retired(models) == 3
    assert [p.name for p in (models / "perch2").iterdir()] == ["mine.txt"]


def test_what_was_checked_and_answered_outlives_the_second_listener(tmp_path, monkeypatch):
    """A station that ran the trial version with Perch 2 keeps what BirdNET measured, and isn't made
    to listen to anything again."""
    real = db.available_migrations()
    con = connect(tmp_path / "wrennie.db")
    with monkeypatch.context() as m:
        m.setattr(db, "available_migrations", lambda: real[:22])
        migrate(con)
    assert schema_version(con) == 22
    con.execute("PRAGMA foreign_keys = OFF")  # (the detection's bird, microphone and model don't matter)
    con.execute(
        "INSERT INTO events (id, species_id, source_id, model_id, start_utc_ms, end_utc_ms, tz_offset_min, "
        "local_date, local_hour, max_conf, mean_conf, hits, auto_status, status, origin) "
        "VALUES (7, 1, 1, 1, 0, 3000, 0, '2026-12-22', 2, 0.9, 0.9, 1, 'confirmed', 'confirmed', 'live')"
    )
    con.execute(
        "INSERT INTO sound_checks (event_id, checked_utc_ms, at_ms, bird, other, other_score, birds, print, "
        "perch_bird, perch_other, perch_filed, perch_top, perch_utc_ms, label, why) "
        "VALUES (7, 5, 1500, 0.9, 'Engine', 0.1, '[]', x'0102', 0.5, 0.04, 0.3, '[]', 6, 0, '{}')"
    )
    migrate(con)
    kept = dict(con.execute("SELECT * FROM sound_checks").fetchone())
    assert kept == {
        "event_id": 7, "checked_utc_ms": 5, "at_ms": 1500, "bird": 0.9, "other": "Engine", "other_score": 0.1,
        "birds": "[]", "print": b"\x01\x02", "label": 0, "why": "{}",
    }  # fmt: skip
    con.execute("DELETE FROM events WHERE id = 7")  # (its trigger still stands)
    assert con.execute("SELECT count(*) FROM sound_checks").fetchone()[0] == 0


def test_a_download_goes_to_the_card_as_it_comes(tmp_path, monkeypatch):
    """Not all at once at the end: whoever else saves something meanwhile (a detection) would wait
    for the whole of it."""
    whole = b"x" * (install.CHUNK * 9 + 5)
    kept: list[int] = []
    monkeypatch.setattr(install, "SETTLE_EVERY", install.CHUNK * 3)
    monkeypatch.setattr(install.os, "fsync", lambda _fd: kept.append(1))
    file = install.ModelFile(
        "a", len(whole), sha256=hashlib.sha256(whole).hexdigest(), address="https://example.org/a"
    )
    install.install(tmp_path, [file], opener=lambda url, timeout=30: io.BytesIO(whole))
    assert (tmp_path / "a").read_bytes() == whole and len(kept) == 4  # (and the last of it)


# -- a run ------------------------------------------------------------------------------------------------

LABELS = [CARDINAL[0], OWL[0], WREN[0], ROBIN[0], "Canis familiaris", "Engine", "Gryllus campestris"]
GROUPS = ["Aves"] * 4 + ["Mammalia", "Anthropogenic", "Insecta"]
# What the stand-in for BirdNET makes of a window, by its loudest sample (in tenths).
SAYS = {
    1: {CARDINAL[0]: 0.7, ROBIN[0]: 0.4, "Gryllus campestris": 0.99},
    2: {CARDINAL[0]: 0.9, WREN[0]: 0.3, "Canis familiaris": 0.2},
    3: {OWL[0]: 0.6, "Canis familiaris": 0.95},
    4: {OWL[0]: 0.8, "Engine": 0.1},
}


class Bird:
    def __init__(self) -> None:
        self.labels, self.groups = LABELS, GROUPS
        self.info = ModelInfo("stand-in", "1", RATE, 3.0)
        self.windows = 0

    def scores_and_print(self, window):
        assert len(window) == 3 * RATE
        self.windows += 1
        loud = round(float(np.abs(window).max()) * 10)
        out = np.zeros(len(LABELS), dtype=np.float32)
        for name, score in SAYS.get(loud, {}).items():
            out[LABELS.index(name)] = score
        described = np.zeros(8, dtype=np.float32)
        described[loud % 8] = 1.0
        return out, described


class Loader:
    """What a run asks for the model: how often is counted."""

    def __init__(self) -> None:
        self.model, self.loaded = Bird(), 0

    def __call__(self):
        self.loaded += 1
        return soundcheck.Ear(self.model)


def recorded(s: Station, bird, ms: int, louds: list[int], **how) -> int:
    """A detection with a recording a second and a half long for each of ``louds``."""
    event = s.heard(*bird, ms, **how)
    path = s.data.clips / "2026" / f"{event}.flac"
    path.parent.mkdir(parents=True, exist_ok=True)
    tone = np.sin(2 * np.pi * 1000 * np.arange(round(1.5 * RATE)) / RATE)
    samples = np.concatenate([loud / 10 * tone for loud in louds]).astype(np.float32)
    sf.write(str(path), samples, RATE, format="FLAC", subtype="PCM_16")
    s.repo.add_clip(
        event, f"2026/{event}.flac", codec="flac", sample_rate=RATE, duration_ms=1500 * len(louds),
        size_bytes=path.stat().st_size,
    )  # fmt: skip
    return event


def checks(s: Station) -> dict[int, dict]:
    return {r["event_id"]: dict(r) for r in s.con.execute("SELECT * FROM sound_checks")}


def test_a_run_listens_to_wrennies_own_recordings_again(tmp_path):
    s = Station(tmp_path)
    clear = recorded(s, CARDINAL, at("2026-09-01", "07:00"), [1, 1, 2, 2])
    dog = recorded(s, OWL, at("2026-09-02", "02:00"), [3, 3])
    owl = recorded(s, OWL, at("2026-09-03", "02:00"), [4, 4])
    recorded(s, CARDINAL, at("2025-09-01", "07:00"), [2, 2], origin="import")  # the old app's
    s.heard(*WREN, at("2026-09-01", "08:00"))  # nothing was kept of it
    broken = recorded(s, WREN, at("2026-09-01", "09:00"), [1, 1])
    (s.data.clips / "2026" / f"{broken}.flac").write_bytes(b"not a sound at all")
    gone = recorded(s, WREN, at("2026-09-01", "10:00"), [1, 1])
    (s.data.clips / "2026" / f"{gone}.flac").unlink()
    load = Loader()
    assert soundcheck.how_many_wait(s.con) == 5
    report = soundcheck.run(s.data, load=load, clock=lambda: NOW)
    assert (report["checked"], report["unreadable"], report["missing"]) == (3, 1, 1)
    assert not report["stopped"] and report["labelled"] == 1 and load.loaded == 1
    rows = checks(s)
    assert set(rows) == {clear, dog, owl, broken}
    # Where the bird is clearest, what is there beside it, and its best birds over all of it. (A
    # cricket, however loud, is nothing against a bird.)
    one = rows[clear]
    assert (one["at_ms"], round(one["bird"], 2), one["other"]) == (1500, 0.9, "Canis familiaris")
    assert [name for name, _ in json.loads(one["birds"])][:3] == [CARDINAL[0], ROBIN[0], WREN[0]]
    assert len(one["print"]) == 8 and (one["label"], one["why"]) == (0, "{}")
    # The dog.
    assert rows[dog]["label"] == 1
    assert json.loads(rows[dog]["why"]) == {"birdnet": {"sound": "Canis familiaris", "score": 0.95}}
    assert rows[owl]["label"] == 0
    # One that wouldn't play is not tried again, and says nothing.
    assert rows[broken]["bird"] is None and rows[broken]["checked_utc_ms"] == NOW
    # What counts is as it was.
    assert {r[0] for r in s.con.execute("SELECT DISTINCT status FROM events")} == {"confirmed"}
    assert s.con.execute("SELECT count(*) FROM meta WHERE key = ?", (soundcheck.RUN,)).fetchone()[0] == 0

    again = soundcheck.run(s.data, load=load, clock=lambda: NOW)
    assert (again["checked"], again["missing"]) == (0, 1)
    assert load.loaded == 1  # (nothing to listen to, no model to load)


def test_the_labels_come_as_a_long_run_goes(tmp_path, monkeypatch):
    """A first run takes hours: the page has the labels of what is done already."""
    s = Station(tmp_path)
    monkeypatch.setattr(soundcheck, "SAVE_EVERY", 2)
    monkeypatch.setattr(soundcheck, "LABEL_EVERY", 4)
    for d in range(1, 8):
        recorded(s, OWL, at(f"2026-09-0{d}", "02:00"), [3, 3])
    seen: list[int] = []
    worked_out = soundcheck.relabel

    def relabel(con, **how):
        changed = worked_out(con, **how)
        seen.append(con.execute("SELECT count(*) FROM sound_checks WHERE label = 1").fetchone()[0])
        return changed

    monkeypatch.setattr(soundcheck, "relabel", relabel)
    assert soundcheck.run(s.data, load=Loader(), clock=lambda: NOW)["labelled"] == 7
    assert seen == [4, 7]


def test_a_run_that_is_stopped_keeps_what_it_did(tmp_path, monkeypatch):
    s = Station(tmp_path)
    for d in range(1, 8):
        recorded(s, CARDINAL, at(f"2026-09-0{d}", "07:00"), [2, 2])
    load, left = Loader(), [4]

    def stopped() -> bool:
        left[0] -= 1
        return left[0] < 0

    report = soundcheck.run(s.data, load=load, stopped=stopped, clock=lambda: NOW)
    assert report["stopped"] and report["checked"] == 4
    # The latest first: those are the ones being looked at.
    days = [
        r[0]
        for r in s.con.execute(
            "SELECT e.local_date FROM sound_checks k JOIN events e ON e.id = k.event_id ORDER BY 1 DESC"
        )
    ]
    assert days[0] == "2026-09-07" and len(days) == report["checked"]
    report = soundcheck.run(s.data, load=load, clock=lambda: NOW)
    assert len(checks(s)) == 7 and report["checked"] == 3


def test_a_model_that_breaks_marks_nothing_as_unplayable(tmp_path):
    s = Station(tmp_path)
    recorded(s, OWL, at("2026-09-02", "02:00"), [3, 3])
    load = Loader()
    load.model.scores_and_print = lambda window: 1 / 0
    with pytest.raises(ZeroDivisionError):
        soundcheck.run(s.data, load=load, clock=lambda: NOW)
    assert checks(s) == {} and soundcheck.how_many_wait(s.con) == 1


def test_answers_change_the_labels_without_playing_anything(tmp_path):
    s = Station(tmp_path)
    birds = [recorded(s, CARDINAL, at(f"2026-09-{d:02}", "07:00"), [2, 2]) for d in range(1, 8)]
    gates = [recorded(s, CARDINAL, at(f"2026-09-{d:02}", "15:00"), [1, 1]) for d in range(1, 8)]
    soundcheck.run(s.data, load=Loader(), clock=lambda: NOW)
    assert not any(r["label"] for r in checks(s).values())
    for event in birds[:5]:
        s.repo.record_review(event, "yes")
    for event in gates[:4]:
        s.repo.record_review(event, "no", reason="not_bird")
    assert soundcheck.relabel(s.con, now_ms=NOW) == 0
    fifth = s.repo.record_review(gates[4], "no", reason="not_bird")
    assert soundcheck.relabel(s.con, now_ms=NOW) == 7
    rows = checks(s)
    assert {e for e, r in rows.items() if r["label"]} == set(gates)
    assert json.loads(rows[gates[6]]["why"])["alike"]["to"] in gates[:5]
    assert soundcheck.relabel(s.con, now_ms=NOW) == 0  # nothing new to go by
    # An answer taken back is forgotten here too.
    s.repo.undo_review(fifth.review_id)
    assert soundcheck.relabel(s.con, now_ms=NOW) == 7
    assert not any(r["label"] for r in checks(s).values())
    # After a month, only the sounds someone has answered are remembered.
    s.repo.record_review(gates[4], "no", reason="not_bird")
    soundcheck.relabel(s.con, now_ms=NOW + 40 * 24 * HOUR)
    kept = {e for e, r in checks(s).items() if r["print"] is not None}
    assert kept == {*birds[:5], *gates[:5]}


def test_what_each_answer_says_about_the_sound(tmp_path):
    s = Station(tmp_path)
    given = {
        "yes": {"verdict": "yes"},
        "named": {"verdict": "no", "species_id": s.repo.ensure_species(*ROBIN)},
        "other": {"verdict": "no", "reason": "other_bird"},
        "not": {"verdict": "no", "reason": "not_bird"},
        "tv": {"verdict": "no", "reason": "not_wild"},  # a bird's sound, though no bird was there
        "plain": {"verdict": "no"},  # not that bird: a gate, or another bird
        "unsure": {"verdict": "unsure"},
    }
    events = {k: recorded(s, OWL, at(f"2026-09-0{i + 1}", "02:00"), [4, 4]) for i, k in enumerate(given)}
    soundcheck.run(s.data, load=Loader(), clock=lambda: NOW)
    for name, answer in given.items():
        s.repo.record_review(events[name], answer.pop("verdict"), **answer)
    said = {r.event_id: r.said for r in soundcheck.checked(s.con)}
    assert {k: said[e] for k, e in events.items()} == {
        "yes": BIRD, "named": BIRD, "other": BIRD, "not": NOISE, "tv": None, "plain": None, "unsure": "unsure",
    }  # fmt: skip
    # Whatever it says of the sound, a no is a no to the bird.
    status = dict(s.con.execute("SELECT id, status FROM events"))
    assert [status[events[k]] for k in ("other", "not", "tv", "plain")] == ["rejected"] * 4
    flags = dict(s.con.execute("SELECT id, flags FROM events"))
    assert flags[events["not"]] == "" and flags[events["tv"]] == "not_wild"
    with pytest.raises(ValueError):
        s.repo.record_review(events["yes"], "yes", reason="not_bird")


def test_a_detection_that_goes_takes_its_check_with_it(tmp_path):
    s = Station(tmp_path)
    one = recorded(s, OWL, at("2026-09-02", "02:00"), [3, 3])
    recorded(s, OWL, at("2026-09-03", "02:00"), [3, 3])
    soundcheck.run(s.data, load=Loader(), clock=lambda: NOW)
    s.repo.move_to_deleted([one], user_id=None, now_ms=NOW)
    assert one not in checks(s) and len(checks(s)) == 1
    startover.start_over(s.data)
    assert checks(s) == {}


# -- when it runs ----------------------------------------------------------------------------------------------


def on(s: Station, app=None) -> None:
    s.data.save(s.data.load().model_copy(update={"sound_check": True}))
    if app is not None:
        app.state.wrennie.settings = s.data.load()


def test_the_job_runs_when_it_is_on_and_there_is_something_to_do(tmp_path, monkeypatch):
    s = Station(tmp_path)
    recorded(s, OWL, at("2026-09-02", "02:00"), [3, 3])
    said: list = [{"report": {"checked": 1, "labelled": 1, "birdnet_s": 1.4, "birdnet_mb": 700}}]
    asked: list = []

    def spawn(data):
        asked.append(data)
        return said[-1]

    def tick() -> str:
        return soundcheck.tick(s.data, spawn=spawn, clock=lambda: NOW)

    assert tick() == "the sound check is off" and not asked
    on(s)
    assert "hasn’t been downloaded" in tick() and not asked
    monkeypatch.setattr(soundcheck, "availability", lambda settings, data: (True, None))
    # (What the trial version with Perch 2 had kept of its runs is let go.)
    s.repo.set_meta(soundcheck.FACTS, json.dumps({"perch_s": 2.0, "perch_error": "No room.", "birdnet_s": 9}))
    assert tick() == "recordings checked: 1, labels changed: 1" and len(asked) == 1
    assert soundcheck.facts(s.con) == {"birdnet_s": 1.4, "birdnet_mb": 700, "at_utc_ms": NOW}

    # Not enough memory just now: said, and tried again within the hour.
    said.append({"error": "There isn’t enough free memory."})
    assert tick() == "There isn’t enough free memory."
    assert soundcheck.facts(s.con)["error"] and soundcheck.facts(s.con)["birdnet_s"] == 1.4
    assert len(asked) == 2 and tick() and len(asked) == 3

    # Cut short by the computer: said, and by itself it waits a day; asked, it tries at once.
    said.append({"failed": "The computer stopped it."})
    with pytest.raises(RuntimeError, match="The computer stopped it"):
        tick()
    assert "waiting a day" in tick() and len(asked) == 4
    s.repo.set_meta(soundcheck.ASKED, "1")
    said.append(said[0])
    assert tick().startswith("recordings checked") and len(asked) == 5
    assert "error" not in soundcheck.facts(s.con)


def test_an_old_error_goes_once_there_is_nothing_left_to_check(tmp_path, monkeypatch):
    """What went wrong the last time stood under "Every recording is checked" for as long as no new
    recording came."""
    monkeypatch.setattr(soundcheck, "availability", lambda settings, data: (True, None))
    s = Station(tmp_path)
    on(s)
    recorded(s, OWL, at("2026-09-02", "02:00"), [3, 3])
    soundcheck.run(s.data, load=Loader(), clock=lambda: NOW)
    s.repo.set_meta(soundcheck.FACTS, json.dumps({"error": soundcheck.BUSY, "birdnet_s": 1.4}))

    def tick(now: int) -> str:
        return soundcheck.tick(s.data, spawn=lambda data: pytest.fail("nothing waits"), clock=lambda: now)

    assert tick(NOW).startswith("nothing new to check") and soundcheck.facts(s.con) == {"birdnet_s": 1.4}
    # One that was cut short stands for its day: what waits hasn't been tried again yet.
    recorded(s, OWL, at("2026-09-03", "02:00"), [3, 3])
    s.repo.set_meta(soundcheck.FACTS, json.dumps({"error": "The computer stopped it.", "failed_utc_ms": NOW}))
    assert tick(NOW + HOUR).startswith("waiting a day") and soundcheck.facts(s.con)["error"]


class Holding(Loader):
    """The model, and someone else who takes the database, and keeps it, as it listens."""

    def __init__(self, s: Station, seconds: float) -> None:
        super().__init__()
        self.s, self.seconds = s, seconds

    def __call__(self):
        if self.seconds:
            other = connect(self.s.data.db_path)
            other.execute("BEGIN IMMEDIATE")

            def let_go() -> None:
                time.sleep(self.seconds)
                other.execute("ROLLBACK")
                other.close()

            threading.Thread(target=let_go).start()
        return super().__call__()


@pytest.fixture
def impatient(monkeypatch):
    """SQLite itself gives up at once here: what waits any longer is the sound check."""

    def quick(path, **how):
        con = connect(path, **how)
        con.execute("PRAGMA busy_timeout=20")
        return con

    monkeypatch.setattr("wrennie.store.connect", quick)
    monkeypatch.setattr(db, "AGAIN_S", 0.02)


def test_a_database_that_is_busy_for_long_is_waited_for(tmp_path, impatient, monkeypatch):
    """(A station's first check ended with "database is locked", while a large download
    was being written to its memory card.)"""
    monkeypatch.setattr(soundcheck, "SAY_EVERY_S", 0.0)  # (how far it has got can't be written either)
    s = Station(tmp_path)
    for hour in ("02:00", "03:00", "04:00"):
        recorded(s, OWL, at("2026-09-02", hour), [3, 3])
    load = Holding(s, 0.6)
    report = soundcheck.run(s.data, load=load, clock=lambda: NOW)
    assert load.loaded == 1 and report["checked"] == 3 and len(checks(s)) == 3
    assert s.repo.get_meta(soundcheck.RUN) is None


def test_a_database_that_stays_busy_ends_the_run_and_it_goes_on_within_the_hour(
    tmp_path, impatient, monkeypatch
):
    monkeypatch.setattr(soundcheck, "WAIT_S", 0.1)
    monkeypatch.setattr(soundcheck, "availability", lambda settings, data: (True, None))
    s = Station(tmp_path)
    on(s)
    recorded(s, OWL, at("2026-09-02", "02:00"), [3, 3])
    load = Holding(s, 1.5)
    monkeypatch.setattr(soundcheck, "listener", lambda settings, data: load())
    said: list = []

    def spawn(data):
        """The command as the job runs it, in this process: what it prints is what comes back."""
        shown = io.StringIO()
        with contextlib.redirect_stdout(shown):
            assert soundcheck.main(data, as_json=True) == 0
        time.sleep(1.6)  # (the other one has let go)
        said.append(json.loads(shown.getvalue()))
        return said[-1]

    line = soundcheck.tick(s.data, spawn=spawn, clock=lambda: NOW)
    assert line == soundcheck.BUSY and said == [{"error": soundcheck.BUSY}]
    facts = soundcheck.facts(s.con)
    assert facts["error"] == soundcheck.BUSY and "failed_utc_ms" not in facts and checks(s) == {}
    # Not a day later: at the next round, from where it got to.
    load.seconds = 0
    assert soundcheck.tick(s.data, spawn=spawn, clock=lambda: NOW + HOUR).startswith("recordings checked: 1")
    assert "error" not in soundcheck.facts(s.con) and len(checks(s)) == 1


def test_a_run_shows_from_the_moment_it_is_taken_up(tmp_path, monkeypatch):
    """Between "Check now" and the first word from the process that does it, the page went back to
    offering "Check now", with what had gone wrong the last time."""
    monkeypatch.setattr(soundcheck, "availability", lambda settings, data: (True, None))
    s = Station(tmp_path)
    on(s)
    recorded(s, OWL, at("2026-09-02", "02:00"), [3, 3])
    recorded(s, OWL, at("2026-09-02", "03:00"), [3, 3])
    s.repo.set_meta(soundcheck.ASKED, "1")
    seen: list = []

    def spawn(data):
        seen.append((soundcheck.running(s.con, NOW), s.repo.get_meta(soundcheck.ASKED)))
        if len(seen) == 2:
            raise OSError("no such program")
        return {"report": {"checked": 0}}

    soundcheck.tick(s.data, spawn=spawn, clock=lambda: NOW)
    going, asked = seen[0]
    assert (going["done"], going["total"]) == (0, 2) and asked is None
    assert soundcheck.running(s.con, NOW) is None
    with pytest.raises(OSError):
        soundcheck.tick(s.data, spawn=spawn, clock=lambda: NOW)
    assert soundcheck.running(s.con, NOW) is None  # (however it ended, it has)


def test_the_real_command_ends_with_its_reason(tmp_path):
    s = Station(tmp_path)
    on(s)
    recorded(s, OWL, at("2026-09-02", "02:00"), [3, 3])
    said = soundcheck._spawn(s.data)
    assert "BirdNET model hasn’t been downloaded" in said["error"] and checks(s) == {}


def test_too_little_memory_is_said_in_numbers(tmp_path):
    info = tmp_path / "meminfo"
    info.write_text("MemTotal: 4000000 kB\nMemAvailable: 512000 kB\n", encoding="ascii")
    said = soundcheck.short_of_memory("full", info)
    assert "a second copy of the BirdNET model just now: about 900 MB is needed and 500 MB is free" in said
    assert "about 600 MB is needed" in soundcheck.short_of_memory("light", info)
    info.write_text("MemAvailable: 6000000 kB\n", encoding="ascii")
    assert soundcheck.short_of_memory("full", info) is None
    assert soundcheck.short_of_memory("full", tmp_path / "nowhere") is None


def test_it_has_a_thread_of_its_own(tmp_path):
    s = Station(tmp_path)
    job = next(j for j in jobs.default_jobs(s.data) if j.name == "sound_check")
    assert job.thread == "sound" and job.every_s == 3600 and job.run() == "the sound check is off"


# -- from the app ------------------------------------------------------------------------------------------------


@pytest.fixture
def app_and_station(tmp_path, monkeypatch):
    s = Station(tmp_path)
    s.data.save(s.data.load().model_copy(update={"model_dir": str(tmp_path / "models")}))
    with_labels(
        tmp_path / "models", {**dict([CARDINAL, OWL, WREN, ROBIN]), "Canis familiaris": "Domestic Dog"}
    )
    app = create_app(s.data, clock=lambda: NOW, web_dir=None, run_jobs=False)
    monkeypatch.setattr(soundcheck, "availability", lambda settings, data: (True, None))
    return app, s


def test_only_admins_run_it(app_and_station):
    app, s = app_and_station
    member = signed_in(app, s.data, "member")
    for method, path in (
        ("get", ""), ("post", ""), ("post", "/now"), ("get", "/next"), ("get", "/results"), ("get", "/results.csv"),
    ):  # fmt: skip
        assert getattr(member, method)(f"/api/v2/sound-check{path}").status_code == 403, path


def test_turning_it_on_starts_it_and_downloads_nothing(app_and_station, monkeypatch):
    app, s = app_and_station
    admin = signed_in(app, s.data)
    recorded(s, OWL, at("2026-09-02", "02:00"), [3, 3])
    state = admin.get("/api/v2/sound-check").json()
    assert (state["available"], state["on"], state["running"], state["waiting"]) == (True, False, None, 0)
    assert (state["checked"], state["left"], state["wanted"]) == (0, 0, 150)
    assert admin.post("/api/v2/sound-check/now").status_code == 409
    with monkeypatch.context() as m:
        m.setattr(soundcheck, "availability", lambda settings, data: (False, "Not on this computer."))
        refused = admin.post("/api/v2/sound-check", json={"on": True})
        assert refused.status_code == 409 and refused.json()["detail"] == "Not on this computer."
    assert s.data.load().sound_check is False

    state = admin.post("/api/v2/sound-check", json={"on": True}).json()
    assert (state["on"], state["waiting"], state["asked"]) == (True, 1, True)
    assert s.data.load().sound_check is True and not app.state.wrennie.models.state()["running"]
    keys = {r[0] for r in s.con.execute("SELECT key FROM meta WHERE key LIKE '%sound%'")}
    assert keys == {"soundcheck.asked", "jobs.poke.sound_check"}
    # A run going on is said, and one that has said nothing for a while isn't.
    s.repo.set_meta(
        soundcheck.RUN, json.dumps({"done": 3, "total": 9, "started_utc_ms": NOW, "updated_utc_ms": NOW})
    )
    assert admin.get("/api/v2/sound-check").json()["running"]["done"] == 3
    s.repo.set_meta(soundcheck.RUN, json.dumps({"done": 3, "total": 9, "updated_utc_ms": NOW - HOUR}))
    assert admin.get("/api/v2/sound-check").json()["running"] is None
    assert admin.post("/api/v2/sound-check", json={"on": False}).json()["on"] is False


def test_marking_by_ear_and_what_comes_of_it(app_and_station):
    app, s = app_and_station
    on(s, app)
    admin = signed_in(app, s.data)
    dogs = [recorded(s, OWL, at(f"2026-09-0{d}", "02:00"), [3, 3], status="unconfirmed") for d in range(1, 4)]
    clear = [recorded(s, CARDINAL, at(f"2026-09-0{d}", "07:00"), [2, 2, 1, 1]) for d in range(1, 4)]
    aside = recorded(s, OWL, at("2026-09-09", "02:00"), [4, 4], status="unconfirmed", flags="out_of_range")
    assert admin.get("/api/v2/sound-check/next").json() == {"item": None, "left": 0}
    soundcheck.run(s.data, load=Loader(), clock=lambda: NOW)

    seen: list[int] = []
    while (
        item := admin.get(f"/api/v2/sound-check/next?skip={','.join(map(str, seen))}").json()["item"]
    ) is not None:
        seen.append(item["id"])
        if item["id"] in clear:
            # The other birds BirdNET heard there, for saying which it was.
            assert [o["common_name"] for o in item["others"]] == ["American Robin", "Carolina Wren"]
            assert item["check"]["label"] is False and item["check"]["reasons"] == []
    assert (
        sorted(seen) == sorted([*dogs, *clear, aside]) and seen[-1] == aside
    )  # (one that can't be here: last)
    assert admin.get("/api/v2/sound-check/next?skip=x").status_code == 422
    first = admin.get("/api/v2/sound-check/next").json()
    assert first["item"]["id"] == seen[0] and first["left"] == 7  # (the same order every time)

    def say(event, verdict, reason=None):
        body = {"event_id": event, "verdict": verdict, "reason": reason, "request_id": f"r{event}"}
        answer = admin.post("/api/v2/reviews", json=body)
        assert answer.status_code == 200, answer.text

    say(dogs[0], "no", "not_bird")
    say(dogs[1], "yes")  # (it was an owl after all: the check would have lost it)
    say(clear[0], "yes")
    say(clear[1], "no", "other_bird")
    say(clear[2], "no", "not_bird")
    say(aside, "unsure")
    body = {"event_id": aside, "verdict": "yes", "reason": "not_bird"}
    assert admin.post("/api/v2/reviews", json=body).status_code == 422
    # The answer asks for the labels to be worked out again shortly.
    assert s.con.execute("SELECT 1 FROM meta WHERE key = 'jobs.poke.sound_check'").fetchone()

    out = admin.get("/api/v2/sound-check/results").json()
    assert (out["marked"], out["birds"], out["noises"], out["unsure"], out["wanted"]) == (6, 3, 2, 1, 150)
    assert out["parts"]["together"] == {"caught": 1, "lost": 1}
    assert out["parts"]["birdnet"] == {"caught": 1, "lost": 1}
    assert out["parts"]["alike"] == {"caught": 0, "lost": 0}
    assert out["learning"] is False and out["learn_from"] == 5
    assert [i["id"] for i in out["lost"]] == [dogs[1]]
    assert out["lost"][0]["check"]["sounds_like"] == "a dog"
    assert [i["id"] for i in out["missed"]] == [clear[2]] and out["missed"][0]["clip"]["url"]
    state = admin.get("/api/v2/sound-check").json()
    assert (state["checked"], state["labelled"], state["left"]) == (7, 3, 1)
    assert state["labelled_counting"] == 2  # (the owl confirmed by ear, and with it the last one)

    sheet = list(csv.DictReader(io.StringIO(admin.get("/api/v2/sound-check/results.csv").text)))
    assert len(sheet) == 7 and list(sheet[0]) == list(routes.EXPORT)
    line = next(r for r in sheet if r["detection"] == str(dogs[0]))
    assert (line["marked"], line["label"], line["why"], line["birdnet_other"]) == (
        "noise", "1", "birdnet", "Canis familiaris",
    )  # fmt: skip
    assert line["print"] and "latitude" not in " ".join(sheet[0])
    assert next(r for r in sheet if r["detection"] == str(dogs[2]))["print"] == ""

    # What was said is told as it was said, and a no is among the noes whatever it was.
    said = {i["id"]: i["answer"]["said"] for i in admin.get("/api/v2/reviews").json()["items"]}
    assert (said[dogs[0]], said[clear[1]], said[clear[0]]) == ("not_bird", "other_bird", "yes")
    noes = {i["id"] for i in admin.get("/api/v2/reviews?said=no").json()["items"]}
    assert noes == {dogs[0], clear[1], clear[2]}
    assert {i["id"] for i in admin.get("/api/v2/reviews?said=not_bird").json()["items"]} == {
        dogs[0],
        clear[2],
    }


def test_a_detection_and_the_recordings_say_what_the_check_heard(app_and_station):
    app, s = app_and_station
    admin, viewer = signed_in(app, s.data), signed_in(app, s.data, "viewer")
    dog = recorded(s, OWL, at("2026-09-02", "02:00"), [3, 3], status="unconfirmed")
    bird = recorded(s, CARDINAL, at("2026-09-02", "07:00"), [2, 2])
    soundcheck.run(s.data, load=Loader(), clock=lambda: NOW)
    # Off, it says nothing anywhere.
    assert admin.get(f"/api/v2/detections/{dog}").json()["sound_check"] is None
    assert all(i["might_not"] is None for i in admin.get("/api/v2/recordings").json()["items"])
    on(s, app)
    said = viewer.get(f"/api/v2/detections/{dog}").json()["sound_check"]
    assert said["label"] is True and said["sounds_like"] == "a dog"
    assert said["reasons"] == [{"part": "birdnet", "score": 0.95, "sound": "a dog"}]
    assert admin.get(f"/api/v2/detections/{bird}").json()["sound_check"]["label"] is False
    page = admin.get("/api/v2/recordings").json()
    assert page["sound_check"] is True
    assert {i["id"]: i["might_not"] for i in page["items"]} == {
        dog: {"sounds_like": "a dog"},
        bird: None,
    }
    only = admin.get("/api/v2/recordings?answer=not_bird").json()
    assert [i["id"] for i in only["items"]] == [dog] and only["total"]["recordings"] == 1
    # Its owner's word stands, whatever the check says.
    admin.post("/api/v2/reviews", json={"event_id": dog, "verdict": "yes"})
    assert admin.get("/api/v2/recordings?answer=not_bird").json()["items"] == []


def test_a_label_says_what_it_is_like_and_whether_there_is_a_real_one_to_go_by(app_and_station):
    app, s = app_and_station
    on(s, app)
    admin = signed_in(app, s.data)
    birds = [recorded(s, CARDINAL, at(f"2026-09-{d:02}", "07:00"), [2, 2]) for d in range(1, 7)]
    hums = [recorded(s, OWL, at(f"2026-09-{d:02}", "02:00"), [1, 1]) for d in range(1, 8)]
    soundcheck.run(s.data, load=Loader(), clock=lambda: NOW)
    owl = s.repo.ensure_species(*OWL)

    def without() -> list[tuple]:
        listed = admin.get("/api/v2/sound-check/results").json()["without_a_yes"]
        return [(b["common_name"], b["noes"]) for b in listed]

    assert without() == [] and soundcheck.taught(s.con) == {}
    for event in birds[:5]:
        s.repo.record_review(event, "yes")
    s.repo.record_review(hums[0], "no", reason="not_bird")
    assert without() == []  # (once can happen to any bird)
    for event in hums[1:5]:
        s.repo.record_review(event, "no", reason="not_bird")
    soundcheck.relabel(s.con, now_ms=NOW)
    assert without() == [("Barred Owl", 5)]
    assert soundcheck.taught(s.con) == {s.repo.ensure_species(*CARDINAL): (5, 0), owl: (0, 5)}

    said = admin.get(f"/api/v2/detections/{hums[6]}").json()["sound_check"]
    assert said["label"] is True and said["sounds_like"] is None and said["real"] == 0
    (why,) = said["reasons"]
    like = admin.get(f"/api/v2/detections/{why['to']}").json()["event"]
    assert why["part"] == "alike" and why["to"] in hums[:5]
    assert why["like"] == {
        "id": why["to"], "sci_name": OWL[0], "common_name": OWL[1],
        "local_date": like["local_date"], "start_utc_ms": like["start_utc_ms"],
    }  # fmt: skip

    # A bird that is never counted here isn't asked for; nor one with nothing left to listen to.
    s.repo.set_pref(owl, rule="never")
    assert without() == []
    s.repo.set_pref(owl, rule="auto")
    assert without() == [("Barred Owl", 5)]
    # One real one, moved there from another bird or said yes to: it has something to go by.
    moved = s.repo.record_review(birds[5], "no", species_id=owl)
    assert without() == [] and soundcheck.taught(s.con)[owl] == (1, 5)
    s.repo.undo_review(moved.review_id)
    assert without() == [("Barred Owl", 5)]
    # "Another bird", nobody knows which, says nothing of either.
    s.repo.record_review(hums[5], "no", reason="other_bird")
    assert soundcheck.taught(s.con)[owl] == (0, 5)
    s.repo.record_review(hums[6], "yes")
    assert without() == [] and admin.get(f"/api/v2/detections/{hums[6]}").json()["sound_check"]["real"] == 1


def test_the_words_for_a_run_going_on_are_quick_to_ask(app_and_station):
    """The page asks every few seconds while a run goes on: it must not cost a look at every row."""
    app, s = app_and_station
    sql = f"EXPLAIN QUERY PLAN SELECT count(*) {soundcheck._WAITING}"
    plan = " ".join(r[3] for r in s.con.execute(sql))
    assert "events_own" in plan
    t0 = time.monotonic()
    assert signed_in(app, s.data).get("/api/v2/sound-check").status_code == 200
    assert time.monotonic() - t0 < 5
