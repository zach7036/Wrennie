"""Listening goes on whatever happens to the database: what can't be saved waits and is saved later,
an engine that ends is started again, and long pieces of work let others write in between."""

from __future__ import annotations

import json
import sqlite3
import threading
import time

import numpy as np
import pytest

from wrennie import engine as engine_module
from wrennie import likely, runtime
from wrennie.audio.sources import AudioSource
from wrennie.clips import ClipStore
from wrennie.detect import DetectedEvent, DetectorConfig
from wrennie.engine import Engine
from wrennie.models.fake import FakeClassifier
from wrennie.runtime import Listener
from wrennie.settings import Settings
from wrennie.store import connect
from wrennie.store import repo as repo_module

from .conftest import RATE, likely_here, scene

CARDINAL, WREN = "Cardinalis cardinalis", "Thryothorus ludovicianus"


def detection(at_ms: int, *, sound: bool = True) -> DetectedEvent:
    return DetectedEvent(
        sci_name=CARDINAL,
        start_ms=at_ms,
        end_ms=at_ms + 3000,
        hits=2,
        max_conf=0.93,
        mean_conf=0.9,
        best_start_ms=at_ms,
        status="confirmed",
        flags=(),
        clip=np.zeros(RATE, dtype=np.float32) if sound else None,
        clip_start_ms=at_ms if sound else None,
        sample_rate=RATE,
        strong=True,
    )


@pytest.fixture
def station(repo, data, monkeypatch):
    """An engine whose saving can be made to fail."""
    e = Engine(repo, FakeClassifier(), DetectorConfig(), clips=ClipStore(data.clips))
    e.source = repo.ensure_source("yard", "alsa")
    e.broken = False
    real = repo.insert_event

    def insert(**kw):
        if e.broken:
            raise sqlite3.OperationalError("database is locked")
        return real(**kw)

    monkeypatch.setattr(repo, "insert_event", insert)
    return e


def starts(repo) -> list[int]:
    return [r[0] for r in repo.con.execute("SELECT start_utc_ms FROM events ORDER BY id")]


def test_what_cant_be_saved_is_saved_later_in_the_order_it_was_heard(station, repo):
    e = station
    e._keep(detection(1_000_000), e.source)
    e.broken = True
    e._keep(detection(2_000_000), e.source)
    e._keep(detection(3_000_000), e.source)
    assert starts(repo) == [1_000_000] and e.status()["unsaved"] == 2
    e._save_waiting()  # (still held)
    assert e.status()["unsaved"] == 2
    e.broken = False
    # One heard once saving works again still comes after those that wait.
    e._keep(detection(4_000_000), e.source)
    assert starts(repo) == [1_000_000]
    e._save_waiting()
    assert starts(repo) == [1_000_000, 2_000_000, 3_000_000, 4_000_000] and e.status()["unsaved"] == 0
    assert repo.con.execute("SELECT count(*) FROM clips").fetchone()[0] == 4  # each with its recording
    assert repo.con.execute("SELECT events FROM daily_species").fetchone()[0] == 4


def test_what_waits_never_fills_the_memory(station, monkeypatch):
    e = station
    monkeypatch.setattr(engine_module, "UNSAVED_CLIPS", 3)
    monkeypatch.setattr(engine_module, "UNSAVED_MAX", 6)
    e.broken = True
    for k in range(1, 10):
        e._keep(detection(k * 1_000_000), e.source)
    waiting = [(ev.start_ms // 1_000_000, ev.clip is not None) for ev, _, _ in e._unsaved]
    assert waiting == [(4, False), (5, False), (6, False), (7, True), (8, True), (9, True)]


def test_listening_time_that_couldnt_be_written_is_added_to_what_comes_next(station, repo, monkeypatch):
    e = station
    real = repo.add_listening
    monkeypatch.setattr(
        repo, "add_listening", lambda rows: (_ for _ in ()).throw(sqlite3.OperationalError("locked"))
    )
    e._listening[("2026-09-28", 6, e.source)] = 100.0
    e._flush_listening()
    e._listening[("2026-09-28", 6, e.source)] += 20.0
    monkeypatch.setattr(repo, "add_listening", real)
    e._flush_listening()
    assert repo.con.execute("SELECT seconds FROM listening_hourly").fetchone()[0] == 120.0


class Microphone(AudioSource):
    """A made-up microphone, faster than life: a cardinal, a pause, a wren, a pause. ``heard`` is how
    much sound there has been, which the station's clock goes by (``listen``)."""

    kind, live = "alsa", True
    settings_key = ("made up",)
    heard = 0

    def __init__(self) -> None:
        super().__init__("Mic", RATE)
        self.sound = scene(24, [(1, 4, 2000, 0.2), (13, 16, 3000, 0.2)]).astype(np.float32)
        self.at = 0

    def read(self, frames: int) -> np.ndarray:
        time.sleep(frames / RATE / 12)
        out = self.sound[self.at % len(self.sound) :][:frames]
        self.at += len(out)
        Microphone.heard += len(out)
        return out


def until(what, seconds: float = 25.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if what():
            return True
        time.sleep(0.05)
    return False


def listen(repo, data, monkeypatch):
    data.save(Settings.model_validate({"detection": {"model": "fake", "gap_seconds": 1}}))
    monkeypatch.setattr(runtime, "live_sources", lambda *a, **k: [Microphone()])
    monkeypatch.setattr(runtime, "AGAIN_S", (0.1,))
    monkeypatch.setattr(engine_module, "RETRY_S", 0.2)
    began = engine_module.now_utc_ms() - Microphone.heard * 1000 // RATE
    monkeypatch.setattr(engine_module, "now_utc_ms", lambda: began + Microphone.heard * 1000 // RATE)
    stop, listener = threading.Event(), Listener(data, repo)
    thread = threading.Thread(target=listener.run, args=(stop,), daemon=True)
    thread.start()
    return stop, thread, listener


def test_one_detection_that_cant_be_saved_doesnt_end_the_listening(repo, data, monkeypatch):
    real, calls = repo.insert_event, []

    def insert(**kw):
        calls.append(kw["start_ms"])
        if len(calls) in (2, 3):
            raise sqlite3.OperationalError("database is locked")
        return real(**kw)

    monkeypatch.setattr(repo, "insert_event", insert)
    stop, thread, listener = listen(repo, data, monkeypatch)
    try:
        assert until(lambda: len(starts(repo)) >= 4), "nothing more was saved"
        first = listener.engine
        assert thread.is_alive() and calls[1] in starts(repo)  # the one that failed is there too
        assert listener.engine is first  # and it was the same engine all along
    finally:
        stop.set()
        thread.join(15)
    assert not thread.is_alive()


def test_an_engine_that_ends_by_itself_is_started_again(repo, data, monkeypatch):
    real, ended = Engine._check_settings, []

    def check(self):
        if len(ended) < 2:
            ended.append(self)
            raise RuntimeError("nobody foresaw this")
        return real(self)

    monkeypatch.setattr(Engine, "_check_settings", check)
    stop, thread, listener = listen(repo, data, monkeypatch)
    try:
        assert until(lambda: len(ended) == 2 and len(starts(repo)) >= 1), "it wasn't started again"
        assert thread.is_alive() and listener.engine is not None and listener.engine not in ended
        assert until(lambda: json.loads(repo.get_meta("engine.status"))["running"])
    finally:
        stop.set()
        thread.join(15)
    assert not thread.is_alive()


def test_a_transaction_that_ended_by_itself_leaves_the_store_usable(repo):
    """A full disk makes SQLite end the transaction itself: undoing it again is an error of its own,
    which used to hide the first."""
    with pytest.raises(sqlite3.OperationalError, match="disk is full"), repo.transaction():
        repo.con.execute("ROLLBACK")
        raise sqlite3.OperationalError("database or disk is full")
    with repo.transaction():
        repo.set_meta("still", "works")
    assert repo.get_meta("still") == "works" and not repo.con.in_transaction


def test_long_work_lets_others_write_in_between(repo, data, monkeypatch):
    """A bird with very many detections is marked afresh in steps: another connection that waits to
    write gets its turn long before the work is done."""
    monkeypatch.setattr(repo_module, "STEP_ROWS", 50)
    monkeypatch.setattr(repo_module, "BREATH_S", 0.15)
    wren = repo.ensure_species(WREN, "Carolina Wren")
    source, model = repo.ensure_source("yard", "alsa"), repo.ensure_model(FakeClassifier().info)
    rows = [
        (
            wren,
            source,
            model,
            k * 60_000,
            k * 60_000 + 3000,
            "2026-09-28",
            6,
            0.9,
            0.9,
            2,
            "import" if k % 2 else "live",
        )
        for k in range(1, 401)
    ]
    repo.con.executemany(
        "INSERT INTO events (species_id, source_id, model_id, start_utc_ms, end_utc_ms, tz_offset_min, local_date, "
        "local_hour, max_conf, mean_conf, hits, auto_status, status, origin) "
        "VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, 'confirmed', 'confirmed', ?)",
        rows,
    )
    repo.rebuild_rollups()
    likely_here(repo, {(WREN, "Carolina Wren"): 0.05})
    seen = []

    def other() -> None:
        con = connect(data.db_path)
        try:
            con.execute("INSERT INTO meta (key, value) VALUES ('other', 'x')")
            seen.append(con.execute("SELECT count(*) FROM events WHERE flags = 'out_of_range'").fetchone()[0])
        finally:
            con.close()

    thread = threading.Thread(target=other)
    began = threading.Event()
    real = repo.breathe

    def breathe():
        if not began.is_set():
            began.set()
            thread.start()
        real()

    monkeypatch.setattr(repo, "breathe", breathe)
    evidence = {"min_conf": 0.7, "min_hits": 2, "single_hit_conf": 0.85}
    assert likely.look_again(repo, (0.5, 0.1), evidence) == 1
    thread.join(10)
    assert seen and 50 <= seen[0] < 400  # it wrote while the work was under way
    # And the work came out whole: every detection marked, none counted.
    assert (
        repo.con.execute("SELECT flags, status, count(*) FROM events GROUP BY 1, 2").fetchall()[0][2] == 400
    )
    assert repo.con.execute("SELECT count(*) FROM daily_species").fetchone()[0] == 0


# -- a microphone that gives only silence ----------------------------------------------------------


def test_a_microphone_that_gives_only_silence_is_said_to(repo, data, monkeypatch):
    from wrennie.engine import _Stream

    clock = [1000.0]
    monkeypatch.setattr(engine_module.time, "monotonic", lambda: clock[0])
    engine = Engine(repo, FakeClassifier(), DetectorConfig())
    st = _Stream(engine, Microphone(), 1)
    st.state = "running"
    quiet = np.random.default_rng(1).normal(0, 1e-3, RATE // 4).astype(np.float32)
    flat = np.full(RATE // 4, 0.01, np.float32)  # (a line that isn't at nothing is as flat)

    def after(minutes: float, sound) -> int | None:
        clock[0] += minutes * 60
        st.listen_for_silence(sound)
        return st.describe()["silent_minutes"]

    assert [after(1, quiet), after(30, quiet)] == [None, None]  # a quiet night is no silence
    assert [after(1, flat), after(9, flat), after(1, flat), after(60, flat)] == [None, None, 10, 70]
    assert after(1, quiet) is None  # and it is over with the first sound
    # A camera that takes the noise out of its sound may be silent for longer than that.
    st.source.kind = "stream"
    assert [after(1, flat), after(30, flat), after(30, flat)] == [None, None, 60]


@pytest.mark.parametrize(("kind", "state"), [("alsa", "problem"), ("stream", "look")])
def test_the_checkup_says_so(kind, state):
    from wrennie import checkup
    from wrennie.settings import Settings

    def item(**said) -> dict:
        source = {
            "name": "Yard",
            "kind": kind,
            "state": "running",
            "dropped_seconds": 0,
            "restarts": 0,
            **said,
        }
        status = {"running": True, "updated_utc_ms": 5, "sources": [source]}
        return next(
            i
            for i in checkup._listening("ok", status, 5, None, Settings(), False)
            if i["key"] == "source:Yard"
        )

    assert item(silent_minutes=None)["state"] == "ok"
    said = item(silent_minutes=70)
    assert said["state"] == state and "only silence for 70 minutes" in said["text"]
    assert "only silence for 5 hours" in item(silent_minutes=330)["text"]
