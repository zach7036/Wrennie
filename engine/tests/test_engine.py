import threading
import time

import numpy as np
import soundfile as sf

from wrennie.audio.sources import ArraySource, FileSource
from wrennie.bus import Bus
from wrennie.clips import ClipStore
from wrennie.detect import DetectorConfig
from wrennie.engine import SLOW_START_S, Engine
from wrennie.models.fake import FakeClassifier
from wrennie.timeutil import local_stamp, local_to_utc_ms, zone

from .conftest import RATE, scene

NAMES = {"Cardinalis cardinalis": "Northern Cardinal", "Thryothorus ludovicianus": "Carolina Wren"}


def make_engine(repo, data, **kw):
    return Engine(
        repo,
        FakeClassifier(),
        DetectorConfig(),
        timezone="America/Chicago",
        clips=ClipStore(data.clips),
        names=NAMES,
        **kw,
    )


def test_recording_to_stored_events_and_clips(tmp_path, repo, data):
    path = tmp_path / "morning.wav"
    sf.write(path, scene(30, [(4, 12, 2000, 0.2), (18, 24, 3000, 0.2)]), RATE, subtype="PCM_16")
    heard = []
    bus = Bus()
    bus.subscribe(heard.append)
    engine = make_engine(repo, data, bus=bus)
    start = local_to_utc_ms("2026-09-28", "06:30:00", zone("America/Chicago"))
    report = engine.analyze(FileSource("morning.wav", path, RATE), start)
    assert report.events == 2 and report.confirmed == 2 and report.clips == 2
    assert abs(report.audio_seconds - 30) < 0.01
    rows = repo.con.execute(
        "SELECT e.*, s.common_name, c.path FROM events e JOIN species s ON s.id = e.species_id "
        "JOIN clips c ON c.event_id = e.id ORDER BY e.start_utc_ms"
    ).fetchall()
    assert [r["common_name"] for r in rows] == ["Northern Cardinal", "Carolina Wren"]
    first = rows[0]
    assert first["local_date"] == "2026-09-28" and first["local_hour"] == 6 and first["tz_offset_min"] == -300
    # The song starts at 4 s; the window from 1.5 s already overlaps it, so the event starts there.
    assert 1500 <= first["start_utc_ms"] - start <= 4000
    assert (data.clips / first["path"]).exists()
    assert [m["common_name"] for m in heard] == ["Northern Cardinal", "Carolina Wren"]


def test_recordings_at_other_sample_rates_are_resampled(tmp_path, repo, data):
    path = tmp_path / "cd-quality.wav"
    samples = scene(12, [(3, 9, 2000, 0.2)])
    sf.write(
        path,
        np.interp(np.arange(0, len(samples), 48000 / 44100), np.arange(len(samples)), samples).astype(
            np.float32
        ),
        44100,
        subtype="PCM_16",
    )
    report = make_engine(repo, data).analyze(FileSource("cd.wav", path, RATE), 0)
    assert report.events == 1


def test_the_end_of_a_recording_is_still_heard(repo, data):
    """A bird in the last 2 seconds falls in a zero-padded final window, as in BirdNET-Pi."""
    audio = scene(10, [(8.2, 10, 2000, 0.25)])
    report = make_engine(repo, data).analyze(ArraySource("tail", audio, RATE), 0)
    assert report.events == 1


def test_live_mode_with_a_scripted_source(repo, data):
    class Scripted(ArraySource):
        live = True

        def read(self, frames):
            block = super().read(frames)
            if block is None:
                stop.set()
                return np.zeros(frames, np.float32)
            return block

    stop = threading.Event()
    engine = make_engine(repo, data)
    source = Scripted("scripted", scene(15, [(3, 9, 2000, 0.2)]), RATE)
    worker = threading.Thread(
        target=engine.run_live, args=([source], stop), kwargs={"heartbeat_seconds": 0.1}
    )
    worker.start()
    worker.join(timeout=30)
    assert not worker.is_alive()
    assert repo.con.execute("SELECT count(*) FROM events").fetchone()[0] == 1
    status = repo.get_meta("engine.status")
    assert status and '"running": false' in status


def test_a_microphone_that_takes_too_long_to_start_is_in_trouble(repo, data, monkeypatch):
    """Starting is no trouble for two minutes. After that it is, and is said to be one."""
    opened, stop = threading.Event(), threading.Event()

    class Slow(ArraySource):
        def open(self):
            opened.wait(20)
            super().open()

    engine = make_engine(repo, data)
    worker = threading.Thread(target=engine.run_live, args=([Slow("slow", scene(600, []), RATE)], stop))
    worker.start()
    try:
        deadline = time.monotonic() + 20
        while not engine.status()["sources"] and time.monotonic() < deadline:
            time.sleep(0.01)
        slow = engine.status()["sources"][0]
        assert (slow["state"], slow["message"]) == ("starting", "")
        engine._streams[0].born -= SLOW_START_S + 1  # as if it had begun that long ago
        slow = engine.status()["sources"][0]
        assert slow["state"] == "error" and "hasn’t started after two minutes" in slow["message"]
        # It is only called that: it goes on trying, and is well once it has started.
        opened.set()
        while engine.status()["sources"][0]["state"] != "running" and time.monotonic() < deadline:
            time.sleep(0.01)
        assert engine.status()["sources"][0]["message"] == ""
        assert engine.status()["sources"][0]["state"] == "running"
    finally:
        opened.set()
        stop.set()
        worker.join(timeout=30)
    assert not worker.is_alive()


def _listened(repo) -> float:
    return repo.con.execute("SELECT coalesce(sum(seconds), 0) FROM listening_hourly").fetchone()[0]


def test_listening_time_counts_each_second_of_audio_once(repo, data):
    """Windows overlap, but the listening log counts new audio only."""
    audio = scene(60, [(10, 16, 2000, 0.2)])
    make_engine(repo, data).analyze(
        ArraySource("minute", audio, RATE), local_to_utc_ms("2026-09-28", "06:59:30", zone("America/Chicago"))
    )
    assert abs(_listened(repo) - 60) < 0.01
    hours = dict(
        repo.con.execute("SELECT local_hour, sum(seconds) FROM listening_hourly GROUP BY local_hour")
    )
    assert set(hours) == {6, 7} and abs(hours[6] - 30) < 1.6


def test_live_listening_time_is_recorded(repo, data):
    class Scripted(ArraySource):
        live = True

        def read(self, frames):
            block = super().read(frames)
            if block is None:
                stop.set()
                return np.zeros(frames, np.float32)
            return block

    stop = threading.Event()
    engine = make_engine(repo, data)
    worker = threading.Thread(
        target=engine.run_live,
        args=([Scripted("scripted", scene(20, []), RATE)], stop),
        kwargs={"heartbeat_seconds": 0.1},
    )
    worker.start()
    worker.join(timeout=30)
    assert 15 <= _listened(repo) <= 21


def test_only_a_bird_said_never_to_be_here_is_held_back(tmp_path, repo, data):
    """A no is about one recording: the bird counts the next morning as before. Said never to be
    here, nothing of it counts, however sure the model is, and nothing is asked of it."""
    path = tmp_path / "morning.wav"
    sf.write(path, scene(30, [(4, 12, 2000, 0.2), (18, 24, 3000, 0.2)]), RATE, subtype="PCM_16")
    start = local_to_utc_ms("2026-09-27", "06:30:00", zone("America/Chicago"))
    make_engine(repo, data).analyze(FileSource("morning.wav", path, RATE), start)
    cardinal = repo.con.execute(
        "SELECT e.id FROM events e JOIN species s ON s.id = e.species_id WHERE s.sci_name = 'Cardinalis cardinalis'"
    ).fetchone()[0]
    repo.record_review(cardinal, "no")

    def heard_on(local_date: str) -> dict:
        return {
            r["sci_name"]: r
            for r in repo.con.execute(
                "SELECT s.sci_name, e.status, e.flags FROM events e JOIN species s ON s.id = e.species_id "
                "WHERE e.local_date = ?",
                (local_date,),
            )
        }

    make_engine(repo, data).analyze(FileSource("morning.wav", path, RATE), start + 86_400_000)
    assert heard_on("2026-09-28")["Cardinalis cardinalis"]["status"] == "confirmed"

    species_id = repo.ensure_species("Cardinalis cardinalis", "Northern Cardinal")
    repo.set_verdict(species_id, "not_here", user_id=None, now_ms=start)
    make_engine(repo, data).analyze(FileSource("morning.wav", path, RATE), start + 2 * 86_400_000)
    rows = heard_on("2026-09-29")
    assert (
        rows["Cardinalis cardinalis"]["status"] == "unconfirmed"
        and "doubted" in rows["Cardinalis cardinalis"]["flags"]
    )
    assert rows["Thryothorus ludovicianus"]["status"] == "confirmed"


# -- following settings changes ------------------------------------------------------------------


class Endless:
    """A live source that never runs out: quiet noise, a little faster than real time."""

    kind = "test"
    live = True
    delay_ms = 0  # as every real source says: this one isn't behind real time
    device = opened = None  # nor a microphone of the computer's

    def __init__(self, name, key=None):
        self.name, self.sample_rate, self.settings_key = name, RATE, key
        self.closed = False

    def open(self):
        self.closed = False

    def read(self, frames):
        import time

        time.sleep(frames / RATE / 10)
        return np.zeros(frames, np.float32) + np.float32(0.001)

    def close(self):
        self.closed = True

    def describe(self):
        return {"name": self.name, "kind": self.kind}


def _station(data):
    from wrennie.config import SettingsStore
    from wrennie.settings import Detection, Settings

    data.save(Settings(detection=Detection(model="fake")))
    return SettingsStore(data)


def test_the_engine_follows_settings_changes_while_it_listens(repo, data):
    import time

    from wrennie.runtime import build_engine
    from wrennie.store import Repository, connect

    store = _station(data)
    engine = build_engine(store.current(), data, repo)
    stop = threading.Event()
    worker = threading.Thread(
        target=engine.run_live, args=([Endless("Yard")], stop), kwargs={"heartbeat_seconds": 0.2}
    )
    worker.start()
    watching = connect(data.db_path)  # (a connection of the test's own: the engine's is in use on its thread)

    def said() -> str:
        return Repository(watching).get_meta("engine.status") or ""

    try:
        body = {k: v for k, v in store.current().model_dump(mode="json").items() if k != "revision"}
        body["station_name"] = "Oak Hill"
        body["detection"]["min_conf"] = 0.8
        body["storage"]["clip_codec"] = "flac"
        store.update(body, 0)
        deadline = time.monotonic() + 8
        while engine.applied_revision != 1 and time.monotonic() < deadline:
            time.sleep(0.1)
        assert engine.applied_revision == 1 and engine.settings_error is None
        assert engine.config.min_conf == 0.8 and engine.clips.preferred == "flac"
        # (It says so the next time it says how it is: a heartbeat later.)
        while '"settings_revision": 1' not in said() and time.monotonic() < deadline:
            time.sleep(0.1)
        assert '"settings_revision": 1' in said()
    finally:
        stop.set()
        worker.join(timeout=15)
        watching.close()


def test_the_microphone_it_records_from_is_known_while_it_gives_sound(repo, data):
    """So that "Test it" can hear it through the engine; not once it stopped, when it can be opened."""
    import time

    from wrennie.audio.probe import listen_along
    from wrennie.runtime import build_engine

    engine = build_engine(_station(data).current(), data, repo)
    microphone = Endless("Yard")
    microphone.device = microphone.opened = "plughw:CARD=Yard,DEV=0"
    stop = threading.Event()
    worker = threading.Thread(target=engine.run_live, args=([microphone, Endless("Camera")], stop))
    worker.start()
    try:
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            on = {s.name: s for s in engine.live_sources()}
            if on and all(st.state == "running" for st in engine._streams):
                break
            time.sleep(0.05)
        assert on["Yard"].device == on["Yard"].opened == microphone.device
        assert on["Camera"].device is None and on["Camera"].opened is None
        assert listen_along(on["Yard"].ring, on["Yard"].rate, seconds=0.5) is not None
        (yard, _) = engine._streams
        yard.state = "error"
        assert engine.live_sources()[0].device is None
    finally:
        stop.set()
        worker.join(timeout=15)


def test_a_save_in_the_same_clock_tick_is_still_noticed(repo, data):
    """Two saves can carry the same file time (clocks tick as coarsely as 16 ms): the revision tells."""
    from wrennie.runtime import build_engine

    store = _station(data)
    engine = build_engine(store.current(), data, repo)
    body = {k: v for k, v in store.current().model_dump(mode="json").items() if k != "revision"}
    body["detection"]["min_conf"] = 0.8
    store.update(body, 0)
    engine._watched = engine._settings_stamp()  # as if both saves landed in one tick
    engine._check_settings()
    assert engine.applied_revision == 1 and engine.config.min_conf == 0.8
    engine._check_settings()  # and nothing is redone while nothing changes
    assert engine.applied_revision == 1


def test_a_rule_changed_in_the_app_applies_within_seconds(repo, data):
    """The rules are read again as soon as someone changes one, not at the next regular reload."""
    import time

    from wrennie.runtime import build_engine
    from wrennie.store import Repository, connect

    store = _station(data)
    wren = repo.ensure_species("Thryothorus ludovicianus", "Carolina Wren")
    engine = build_engine(store.current(), data, repo)
    stop = threading.Event()
    worker = threading.Thread(
        target=engine.run_live,
        args=([Endless("Yard")], stop),
        kwargs={"heartbeat_seconds": 0.2, "rules_seconds": 3600},
    )
    worker.start()
    try:
        time.sleep(0.3)
        assert not engine._never
        app = connect(data.db_path)  # as the app does: another connection
        Repository(app).set_pref(wren, rule="never")
        app.close()
        deadline = time.monotonic() + 8
        while not engine._never and time.monotonic() < deadline:
            time.sleep(0.1)
        assert engine._never == {"Thryothorus ludovicianus"}
    finally:
        stop.set()
        worker.join(timeout=15)


def test_a_model_that_wont_load_is_kept(repo, data):
    from wrennie.runtime import build_engine

    store = _station(data)
    engine = build_engine(store.current(), data, repo)
    before = engine.classifier
    new = store.current().model_copy(
        update={
            "revision": 1,
            "detection": store.current().detection.model_copy(update={"model": "birdnet-3.0"}),
        }
    )
    effects = engine.reload(new)
    assert "model" in effects and engine.classifier is before
    assert engine.settings_error.startswith("Kept the previous model") and engine.applied_revision == 1


def test_only_the_sources_that_changed_restart(repo, data, monkeypatch):
    import wrennie.runtime
    from wrennie.runtime import build_engine
    from wrennie.settings import Source

    store = _station(data)
    engine = build_engine(store.current(), data, repo)
    monkeypatch.setattr(
        wrennie.runtime,
        "live_sources",
        lambda settings, rate, secrets=None: [Endless(s.name, key=(s.kind, s.url)) for s in settings.sources],
    )
    first = store.current().model_copy(
        update={
            "revision": 1,
            "sources": [
                Source(name="Roof", kind="stream", url="rtsp://roof.local/a"),
                Source(name="Pond", kind="stream", url="rtsp://pond.local/a"),
            ],
        }
    )
    engine._streams = [engine._start_stream(Endless(s.name, key=(s.kind, s.url))) for s in first.sources]
    engine.settings = first
    roof, pond = engine._streams
    second = first.model_copy(
        update={
            "revision": 2,
            "sources": [
                Source(name="Roof", kind="stream", url="rtsp://roof.local/a"),  # the same
                Source(name="Pond", kind="stream", url="rtsp://pond.local/b"),  # moved
                Source(name="Gate", kind="stream", url="rtsp://gate.local/a"),  # new
            ],
        }
    )
    assert engine.reload(second) == ["sources"]
    names = [st.source.name for st in engine._streams]
    assert names == ["Roof", "Pond", "Gate"] and engine._streams[0] is roof and engine._streams[1] is not pond
    assert pond.source.closed and pond.stop.is_set() and not roof.stop.is_set()
    for st in engine._streams:
        engine._stop_stream(st)


# -- which birds count, sounds that aren't birds, and room for recordings --------------------------


def _heard(repo) -> list[str]:
    return [
        r[0]
        for r in repo.con.execute(
            "SELECT s.common_name FROM events e JOIN species s ON s.id = e.species_id ORDER BY e.start_utc_ms"
        )
    ]


def test_listening_only_for_some_birds_and_a_birds_own_threshold(repo, data):
    cardinal = repo.ensure_species("Cardinalis cardinalis", "Northern Cardinal")
    wren = repo.ensure_species("Thryothorus ludovicianus", "Carolina Wren")
    both = scene(30, [(4, 12, 2000, 0.2), (18, 24, 3000, 0.2)])
    repo.set_pref(wren, rule="only")
    engine = make_engine(repo, data)
    assert engine._only == {"Thryothorus ludovicianus"}
    engine.analyze(ArraySource("morning", both, RATE), 0)
    assert _heard(repo) == ["Carolina Wren"]  # the cardinal sang too, and wasn't listened for
    # A faint cardinal counts once it has its own, lower score to count from.
    repo.set_pref(wren, rule="auto")
    faint = scene(12, [(2, 9, 2000, 0.0015)])
    assert make_engine(repo, data).analyze(ArraySource("faint", faint, RATE), 100_000_000).events == 0
    repo.set_pref(cardinal, min_conf=0.2)
    assert make_engine(repo, data).analyze(ArraySource("faint", faint, RATE), 200_000_000).events == 1
    assert _heard(repo) == ["Carolina Wren", "Northern Cardinal"]
    repo.set_pref(cardinal, min_conf=None)  # back to the station's
    assert make_engine(repo, data)._thresholds == {}


def test_other_sounds_go_to_their_own_log_never_among_the_birds(repo, data):
    from wrennie.store.queries import other_sounds

    yard = scene(14, [(2, 8, 2000, 0.2), (3, 9, 900, 0.2)])  # a cardinal, and a dog barking
    start = local_to_utc_ms("2026-09-28", "06:30:00", zone("America/Chicago"))
    assert (
        make_engine(repo, data).analyze(ArraySource("quiet", yard, RATE), start - 3_600_000).other_sounds == 0
    )
    engine = Engine(
        repo,
        FakeClassifier(),
        DetectorConfig(other_sounds=True),
        timezone="America/Chicago",
        clips=ClipStore(data.clips),
        names=NAMES,
    )
    report = engine.analyze(ArraySource("yard", yard, RATE), start)
    assert report.events == 1 and report.other_sounds == 1 and report.clips == 1
    assert _heard(repo) == ["Northern Cardinal", "Northern Cardinal"]
    assert repo.con.execute("SELECT count(*) FROM species WHERE sci_name = 'Dog'").fetchone()[0] == 0
    (dog,) = other_sounds(repo.con, "2026-09-28")
    assert (dog["name"], dog["times"], dog["hours"][6]) == ("Dog", 1, 1)
    assert dog["first_utc_ms"] >= start and dog["last_utc_ms"] <= start + 14_000
    # What was taken for a dog can be listened to: its recording is kept apart from the birds'.
    assert dog["recorded"][6] == 1 and sum(dog["recorded"]) == 1
    (path,) = [row[0] for row in repo.con.execute("SELECT clip_path FROM other_sounds")]
    assert path.startswith("sounds/2026/09/28/") and (data.clips / path).is_file()
    # (never among the birds' recordings)
    assert repo.con.execute("SELECT count(*) FROM clips WHERE path LIKE 'sounds/%'").fetchone()[0] == 0


def test_only_the_clearest_few_recordings_of_a_sound_are_kept_each_hour(repo, data):
    import numpy as np

    from wrennie.detect.pipeline import DetectedEvent
    from wrennie.engine import SOUND_RECORDINGS_AN_HOUR

    engine = Engine(
        repo,
        FakeClassifier(),
        DetectorConfig(other_sounds=True),
        timezone="America/Chicago",
        clips=ClipStore(data.clips),
        names=NAMES,
    )
    source = repo.ensure_source("yard", "test", "")
    start = local_to_utc_ms("2026-09-28", "14:00:00", zone("America/Chicago"))

    def engine_runs(k: int, conf: float, label: str = "Engine", clip: bool = True) -> int:
        at = start + k * 60_000
        return engine._store_sound(
            DetectedEvent(
                sci_name=label,
                start_ms=at,
                end_ms=at + 4500,
                hits=3,
                max_conf=conf,
                mean_conf=conf,
                best_start_ms=at,
                status="confirmed",
                flags=(),
                clip=np.zeros(RATE * 3, dtype=np.float32) if clip else None,
                clip_start_ms=at if clip else None,
                sample_rate=RATE,
                kind="other",
            ),
            source,
            None,
        )

    # An engine that runs all afternoon: each time is noted, its three clearest are recorded.
    ids = [engine_runs(k, conf) for k, conf in enumerate([0.75, 0.95, 0.8, 0.9, 0.72, 0.99])]
    kept = dict(repo.con.execute("SELECT id, clip_path FROM other_sounds WHERE clip_path IS NOT NULL"))
    assert SOUND_RECORDINGS_AN_HOUR == 3 and set(kept) == {ids[1], ids[3], ids[5]}
    assert repo.con.execute("SELECT count(*) FROM other_sounds").fetchone()[0] == 6
    on_disk = sorted(p.name for p in (data.clips / "sounds").rglob("*") if p.is_file())
    assert on_disk == sorted(path.rsplit("/", 1)[1] for path in kept.values())  # the others' files went too
    # Another kind of sound, and another hour, have their own three; one with no sound cut has none.
    dog = engine_runs(7, 0.71, label="Dog")
    later = engine_runs(61, 0.71)
    silent = engine_runs(62, 0.99, clip=False)
    recorded = {row[0] for row in repo.con.execute("SELECT id FROM other_sounds WHERE clip_path IS NOT NULL")}
    assert recorded == {ids[1], ids[3], ids[5], dog, later} and silent not in recorded
    # With the disk short of room nothing more is kept (the sound is still noted).
    engine.free_bytes = lambda: 1
    engine._space = None
    assert engine_runs(63, 0.999) not in {
        row[0] for row in repo.con.execute("SELECT id FROM other_sounds WHERE clip_path IS NOT NULL")
    }


def test_recordings_stop_being_kept_when_the_disk_is_short_of_room(repo, data):
    from wrennie.runtime import build_engine

    gb = 1024**3
    store = _station(data)  # keeps 2 GB free, and stops keeping recordings when there's less
    engine = build_engine(store.current(), data, repo)
    song = scene(15, [(3, 9, 2000, 0.2)])
    engine.free_bytes = lambda: gb
    report = engine.analyze(ArraySource("a", song, RATE), 0)
    assert report.events == 1 and report.clips == 0  # the detection is stored; its recording isn't
    assert engine.status()["recordings"] == {"keeping": False, "free_bytes": gb}
    # Set to make room by thinning old recordings instead, it carries on keeping new ones...
    current = store.current()
    engine.reload(
        current.model_copy(
            update={"revision": 1, "storage": current.storage.model_copy(update={"when_full": "thin"})}
        )
    )
    assert engine.analyze(ArraySource("b", song, RATE), 60_000_000).clips == 1
    assert engine.status()["recordings"]["keeping"] is True
    # ...down to the floor that keeps the database safe.
    engine.free_bytes = lambda: 100 * 1024 * 1024
    engine._space = None
    assert engine.analyze(ArraySource("c", song, RATE), 120_000_000).clips == 0
    assert repo.con.execute("SELECT count(*) FROM events").fetchone()[0] == 3


def test_a_detection_and_its_recording_arrive_together(repo, data, monkeypatch):
    """Alerts, uploads and Review read the database while the engine writes: none of them may find
    a detection whose recording hasn't been stored yet."""
    from wrennie.store import connect

    seen_mid_save = []
    real_save = ClipStore.save

    def save(self, event_id, *args, **kwargs):
        other = connect(data.db_path)  # as the alert job would look, from its own connection
        try:
            seen_mid_save.append(other.execute("SELECT count(*) FROM events").fetchone()[0])
        finally:
            other.close()
        return real_save(self, event_id, *args, **kwargs)

    monkeypatch.setattr(ClipStore, "save", save)
    report = make_engine(repo, data).analyze(ArraySource("a", scene(15, [(3, 9, 2000, 0.2)]), RATE), 0)
    assert report.events == 1 and report.clips == 1
    assert seen_mid_save == [0]  # while the recording was being written, the detection wasn't visible yet
    other = connect(data.db_path)
    assert other.execute("SELECT count(*) FROM events e JOIN clips c ON c.event_id = e.id").fetchone()[0] == 1
    other.close()

    # A recording that can't be saved still never loses its detection.
    def broken(self, *args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(ClipStore, "save", broken)
    report = make_engine(repo, data).analyze(
        ArraySource("b", scene(15, [(3, 9, 2000, 0.2)]), RATE), 60_000_000
    )
    assert report.events == 1 and report.clips == 0
    assert repo.con.execute("SELECT count(*) FROM events").fetchone()[0] == 2


def test_what_the_location_filter_holds_waits_for_its_owners_word(repo, data):
    """A bird that is unlikely here is set aside, however often it is heard clearly. Its owner's yes
    lets the bird past: the engine notices at its next look, and counts the days it held back."""
    engine = make_engine(repo, data)
    tz = zone("America/Chicago")
    wren = repo.ensure_species("Thryothorus ludovicianus", "Carolina Wren")
    source = repo.ensure_source("mic", "alsa")

    def held(local_date: str) -> int:
        ms = local_to_utc_ms(local_date, "07:00:00", tz)
        return repo.insert_event(
            species_id=wren,
            source_id=source,
            model_id=engine.model_id,
            start_ms=ms,
            end_ms=ms + 3000,
            stamp=local_stamp(ms, tz),
            max_conf=0.9,
            mean_conf=0.9,
            hits=2,
            status="unconfirmed",
            flags=("out_of_range",),
        )

    def statuses() -> list[str]:
        return [r[0] for r in repo.con.execute("SELECT status FROM events ORDER BY id")]

    def look_again():
        # The next look is due. Its clock counts from the machine's start, so "long ago" can't be
        # zero: on a machine up for less than the wait between looks, zero is still recent.
        engine._standing_cache = (float("-inf"), engine._standing_cache[1])
        return engine._standing()

    events = [held("2026-09-25"), held("2026-09-26")]
    assert engine._standing().allowed == set()
    events.append(held("2026-09-27"))
    # Three clear days, and a fourth: being heard lets no bird past, and doesn't make it known here.
    events.append(held("2026-09-28"))
    assert look_again() == (set(), set(), set(), set()) and statuses() == ["unconfirmed"] * 4
    repo.record_review(events[0], "yes")
    assert look_again().allowed == {wren}
    assert statuses() == ["verified", "confirmed", "confirmed", "confirmed"]
    counted = repo.con.execute("SELECT count(*) FROM daily_species WHERE species_id = ?", (wren,)).fetchone()[
        0
    ]
    assert counted == 4


def test_the_owners_word_reaches_what_was_heard_before_the_next_look(repo, data):
    """The engine looks up where birds stand every few minutes. What it hears of a bird between its
    owner's word on it and the next look is settled by the old word, and settled again at that
    look: a bird said never to be here stops counting, and one held back (said never to be here,
    or dropped in Review) counts once it has its yes."""
    engine = make_engine(repo, data)
    tz = zone("America/Chicago")
    wren = repo.ensure_species("Thryothorus ludovicianus", "Carolina Wren")
    source = repo.ensure_source("mic", "alsa")
    said = local_to_utc_ms("2026-09-28", "06:55:00", tz)

    def heard(local_date: str, at: str, status: str = "confirmed", flags: tuple[str, ...] = ()) -> int:
        ms = local_to_utc_ms(local_date, at, tz)
        return repo.insert_event(
            species_id=wren,
            source_id=source,
            model_id=engine.model_id,
            start_ms=ms,
            end_ms=ms + 3000,
            stamp=local_stamp(ms, tz),
            max_conf=0.9,
            mean_conf=0.9,
            hits=2,
            status=status,
            flags=flags,
        )

    def settled() -> list[tuple[str, str]]:
        return [(r[0], r[1]) for r in repo.con.execute("SELECT status, flags FROM events ORDER BY id")]

    def counted_days() -> int:
        return repo.con.execute(
            "SELECT count(*) FROM daily_species WHERE species_id = ?", (wren,)
        ).fetchone()[0]

    def look_again():
        # (The next look is due: "long ago" on a clock that counts from the machine's start.)
        engine._standing_cache = (float("-inf"), engine._standing_cache[1])
        return engine._standing()

    for local_date in ("2026-09-25", "2026-09-26", "2026-09-27"):
        heard(local_date, "07:00:00")
    assert engine._standing().doubted == set() and counted_days() == 3
    # Never here, said between two looks: what is heard next counts as before, until the look.
    repo.set_verdict(wren, "not_here", user_id=None, now_ms=said)
    heard("2026-09-28", "07:00:00")
    assert engine._standing().doubted == set() and settled()[-1] == ("confirmed", "")
    assert look_again().doubted == {wren}
    assert settled() == [("unconfirmed", "doubted")] * 4 and counted_days() == 0
    # A yes, said between two looks: what is heard next is held as before, until the look.
    repo.set_verdict(wren, "here", user_id=None, now_ms=said)
    heard("2026-09-28", "07:05:00", "unconfirmed", ("doubted",))
    assert engine._standing().doubted == {wren} and settled()[-1] == ("unconfirmed", "doubted")
    assert look_again().doubted == set()
    assert settled() == [("confirmed", "")] * 5 and counted_days() == 4
    # The same for a bird dropped in Review: no to every recording played.
    repo.set_verdict(wren, None, user_id=None, now_ms=said)
    repo.settle_question(wren, "dropped", now_ms=said)
    repo.resettle(wren)
    assert look_again().doubted == {wren} and counted_days() == 0
    repo.set_verdict(wren, "here", user_id=None, now_ms=said)
    heard("2026-09-28", "07:10:00", "unconfirmed", ("doubted",))
    assert look_again().doubted == set()
    assert settled() == [("confirmed", "")] * 6 and counted_days() == 4


def test_a_bird_never_expected_here_is_not_filed_at_all(repo, data):
    from wrennie.settings import Settings

    from .conftest import likely_here

    cardinal = repo.ensure_species("Cardinalis cardinalis", "Northern Cardinal")
    # The location model expects thirty-odd birds here, the wren among them, and knows the cardinal
    # without ever expecting it.
    locals_ = {(f"Avis localis {k}", f"Local bird {k}"): 0.4 for k in range(30)}
    WREN_ = ("Thryothorus ludovicianus", "Carolina Wren")
    likely_here(
        repo, {**locals_, ("Thryothorus ludovicianus", "Carolina Wren"): 0.8}, known=["Cardinalis cardinalis"]
    )
    both = scene(30, [(4, 12, 2000, 0.2), (18, 24, 3000, 0.2)])
    engine = make_engine(repo, data)
    assert engine._absent == {"Cardinalis cardinalis"}
    report = engine.analyze(ArraySource("morning", both, RATE), 0)
    # The cardinal sang as clearly as the wren: nothing is kept of it, not even set aside.
    assert _heard(repo) == ["Carolina Wren"] and report.events == 1 and report.clips == 1
    assert (
        repo.con.execute("SELECT count(*) FROM events WHERE species_id = ?", (cardinal,)).fetchone()[0] == 0
    )
    # "Always allow" is its owner's way to keep one: read with the other rules, within the minute.
    repo.set_pref(cardinal, rule="always")
    engine.reload_rules()
    engine.analyze(ArraySource("again", both, RATE), 100_000_000)
    assert _heard(repo) == ["Carolina Wren", "Northern Cardinal", "Carolina Wren"]
    repo.set_pref(cardinal, rule="auto")
    # So is their yes to the bird,
    repo.set_verdict(cardinal, "here", user_id=None, now_ms=0)
    assert make_engine(repo, data)._absent == set()
    repo.set_verdict(cardinal, None, user_id=None, now_ms=0)
    assert make_engine(repo, data)._absent == {"Cardinalis cardinalis"}
    # and a station told to leave none out, or to set no bird aside, leaves none out.
    for det in ({"leave_out_absent": False}, {"aside_under": 0.0}):
        assert make_engine(repo, data, settings=Settings(detection=det))._absent == set()
    # Neither is a bird left out that the model expects a few states away: it could wander in.
    likely_here(
        repo, {**locals_, WREN_: 0.8}, known=["Cardinalis cardinalis"], near=["Cardinalis cardinalis"]
    )
    assert make_engine(repo, data)._absent == set()


def test_the_station_works_out_which_birds_are_of_its_part_of_the_world(repo, data):
    from wrennie import likely
    from wrennie.models.base import LocationModel
    from wrennie.settings import Location

    labels = FakeClassifier().labels
    cardinal, wren, jay, sparrow, titmouse = (labels.index(sci) for sci in labels[:5])
    home = (38.0, -90.0)

    class Where(LocationModel):
        """A made-up location model: the cardinal lives at the station; the wren a few states to
        its west, in summer; the sparrow far to the north, in a week nobody asks about there; the
        jay nowhere near; and the titmouse it has never heard of."""

        version = "test"
        asked: list[tuple[float, float, int]] = []
        takes_s = 0.0

        def occurrence(self, latitude, longitude, week):
            time.sleep(self.takes_s)
            self.asked.append((latitude, longitude, week))
            out = np.zeros(len(labels), dtype=np.float32)
            at_home = (latitude, longitude) == home
            out[cardinal] = 0.6 if at_home else 0.0
            out[wren] = 0.3 if longitude < home[1] - 10 and 17 <= week <= 32 else 0.0
            out[sparrow] = 0.004 if at_home else 0.0  # under the least a number is kept for
            out[titmouse] = np.nan
            return out

    where = Where()
    engine = make_engine(
        repo, data, range_model=where, location=Location(latitude=home[0], longitude=home[1])
    )
    rows = engine.refresh_expected()
    assert rows == 48  # the cardinal's year: the only bird with a number at the station itself
    # That much is asked before listening starts, and no more: an update has a minute and a half to
    # show that it listens. The rest is asked a little at a time in moments with nothing to do, and
    # no bird is left out before it is known which are within reach.
    assert len(where.asked) == 48 and engine._absent == set()
    assert repo.con.execute("SELECT count(*) FROM near_species").fetchone()[0] == 0
    # (As on a Pi, where a question takes a while: a fast computer has asked them all in one go.)
    where.takes_s = 0.06
    began = time.monotonic()
    assert engine._go_on_with_survey() and time.monotonic() - began < 1.0
    where.takes_s = 0.0
    assert 48 < len(where.asked) < 48 + len(likely.places_around(*home)) * len(likely.NEAR_WEEKS)
    while engine._survey is not None:
        engine._go_on_with_survey()

    def names(table: str) -> set[str]:
        return {r[0] for r in repo.con.execute(f"SELECT sci_name FROM {table}")}

    assert names("expected_species") == {labels[cardinal]}
    assert names("placed_species") == {
        labels[cardinal],
        labels[wren],
        labels[jay],
        labels[sparrow],
        labels[5],
    }
    # Of this part of the world: the cardinal, and the wren of a few states away. Not the jay.
    assert names("near_species") == {labels[cardinal], labels[wren]}
    places = likely.places_around(*home)
    assert len(where.asked) == 48 + len(places) * len(likely.NEAR_WEEKS)
    assert {(a, b) for a, b, _ in where.asked} == {home, *places}
    # Once for a place: asked again only when the place or the model changes.
    asked = len(where.asked)
    assert engine.refresh_expected() == 0 and engine._survey is None and len(where.asked) == asked
    # A station from before this has its own numbers already: only what is around it is worked out,
    # and nothing heard there is gone through again.
    repo.con.execute("DELETE FROM meta WHERE key IN ('near.key', 'jobs.poke.likely')")
    assert engine.refresh_expected() == 0 and engine._survey is not None and len(where.asked) == asked
    assert repo.get_meta("jobs.poke.likely") is None
    # Moved elsewhere, no bird is left unheard until the birds around there are known.
    engine.location = Location(latitude=-30.0, longitude=20.0)
    engine.refresh_expected()
    assert repo.con.execute("SELECT count(*) FROM near_species").fetchone()[0] == 0
    assert engine._survey.key != repo.get_meta("near.key")
