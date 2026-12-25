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
    """A made-up microphone, faster than life: a cardinal, a pause, a wren, a pause."""

    kind, live = "alsa", True
    settings_key = ("made up",)

    def __init__(self) -> None:
        super().__init__("Mic", RATE)
        self.sound = scene(24, [(1, 4, 2000, 0.2), (13, 16, 3000, 0.2)]).astype(np.float32)
        self.at = 0

    def read(self, frames: int) -> np.ndarray:
        time.sleep(frames / RATE / 12)
        out = self.sound[self.at % len(self.sound) :][:frames]
        self.at += len(out)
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


def test_files_that_cant_be_read_for_a_while_dont_end_the_listening(repo, data, monkeypatch):
    """The engine starts again after it has ended, and just then the settings can't be read, or the
    streams' passwords can't: it looked once, gave up, and nothing listened until a restart."""
    broken = {"settings": 2, "passwords": 2}

    def failing(what, real):
        def read(*a, **k):
            if broken[what]:
                broken[what] -= 1
                raise ValueError("Expecting value: line 1 column 1 (char 0)")
            return real(*a, **k)

        return read

    monkeypatch.setattr(runtime, "WAIT_S", 0.05)
    data.save(Settings.model_validate({"detection": {"model": "fake", "gap_seconds": 1}}))
    monkeypatch.setattr(runtime, "AGAIN_S", (0.1,))
    monkeypatch.setattr(runtime, "live_sources", failing("passwords", lambda *a, **k: [Microphone()]))
    monkeypatch.setattr(type(data), "load", failing("settings", type(data).load))
    stop = threading.Event()
    thread = threading.Thread(target=Listener(data, repo).run, args=(stop,), daemon=True)
    thread.start()
    try:
        assert until(lambda: len(starts(repo)) >= 1), "it never listened"
        assert not any(broken.values())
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
