import datetime as dt

import numpy as np

from wrennie.audio.sources import ArraySource
from wrennie.clips import ClipStore
from wrennie.demo import seed_demo
from wrennie.demo_live import MARKERS, NAMES, RATE, SynthMicrophone, demo_classifier
from wrennie.detect import DetectorConfig
from wrennie.engine import Engine
from wrennie.models.base import ModelInfo
from wrennie.settings import DataDir
from wrennie.store import Repository, connect, migrate
from wrennie.timeutil import local_stamp, now_utc_ms, to_utc_ms, zone

MORNING = to_utc_ms(dt.datetime(2026, 9, 28, 8, 0, tzinfo=zone("America/Chicago")))


def _audio(seconds: int, seed: int = 3) -> np.ndarray:
    # A fixed morning: the demo's night chorus is smaller, so the time of day must not decide the test.
    mic = SynthMicrophone(
        seed=seed, realtime=False, mean_gap_seconds=6, timezone="America/Chicago", clock=lambda: MORNING
    )
    mic.open()
    return np.concatenate([mic.read(12000) for _ in range(seconds * RATE // 12000)])


def test_markers_sit_above_what_the_app_draws_and_most_people_hear():
    assert min(MARKERS.values()) >= 18000 and max(MARKERS.values()) < RATE / 2


def test_simulated_microphone_drives_the_real_engine(tmp_path):
    con = connect(tmp_path / "t.db")
    migrate(con)
    engine = Engine(
        Repository(con),
        demo_classifier(),
        DetectorConfig(),
        timezone="America/Chicago",
        clips=ClipStore(tmp_path / "clips"),
        names=NAMES,
    )
    report = engine.analyze(ArraySource("synth", _audio(120), RATE), now_utc_ms() - 120_000, origin="file")
    assert report.events >= 5 and report.clips == report.events
    named = {r[0] for r in con.execute("SELECT common_name FROM species")}
    assert named <= set(NAMES.values())


def test_reseeding_the_demo_clears_simulated_detections(tmp_path):
    data = DataDir(tmp_path)
    seed_demo(data, days=3, with_clips=False)
    con = connect(data.db_path)
    repo = Repository(con)
    start = now_utc_ms() - 60_000
    repo.insert_event(
        species_id=repo.ensure_species("Cardinalis cardinalis", "Northern Cardinal"),
        source_id=repo.ensure_source("Demo microphone", "demo"),
        model_id=repo.ensure_model(ModelInfo("fake", "1", RATE, 3.0)),
        start_ms=start,
        end_ms=start + 4500,
        stamp=local_stamp(start, zone("America/Chicago")),
        max_conf=0.9,
        mean_conf=0.85,
        hits=2,
        status="confirmed",
        origin="live",
    )
    con.close()
    seed_demo(data, days=3, with_clips=False)  # must not refuse: that detection came from the demo microphone
    con = connect(data.db_path)
    assert con.execute("SELECT count(*) FROM events WHERE origin = 'live'").fetchone()[0] == 0
    con.close()


def test_a_demo_shows_photos_every_time_it_is_made(tmp_path):
    data = DataDir(tmp_path / "demo")
    seed_demo(data, days=2, with_clips=False)
    assert data.load().photos is True  # as a station comes
    # Made afresh it goes back to how a demo starts, its photos too: nothing leaves them off.
    chosen = data.load()
    chosen.photos = False
    chosen.station_name = "Renamed for a moment"
    data.save(chosen)
    seed_demo(data, days=2, with_clips=False)
    again = data.load()
    assert again.photos is True and again.station_name == "Maple Lane"
    # A demo for tests fetches nothing (wrennie demo --no-photos).
    seed_demo(data, days=2, with_clips=False, photos=False)
    assert data.load().photos is False
    assert DataDir(tmp_path / "fresh").load().photos is True  # (and a station that was never set up)
