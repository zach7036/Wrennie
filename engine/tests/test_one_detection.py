"""What is one detection: a song with short pauses, one that never pauses, one that two microphones
hear, and what a changed clock, a microphone that cuts out and a slow computer do to it."""

from __future__ import annotations

import threading
import time

import numpy as np
import pytest

from wrennie import engine as engine_module
from wrennie.audio.sources import AudioSource, SourceError
from wrennie.clips import ClipStore
from wrennie.detect import Detector, DetectorConfig, Joiner
from wrennie.engine import Engine
from wrennie.models.base import ModelInfo
from wrennie.models.fake import FakeClassifier
from wrennie.settings import Settings

from .conftest import RATE, scene

ROBIN, WREN, HUMAN = "Turdus migratorius", "Thryothorus ludovicianus", "Homo sapiens"
HOP = 1.5


class Scores:
    """A model that is told how each window scores, by the second it starts at."""

    labels = [ROBIN, WREN, HUMAN]
    info = ModelInfo("told", "1", 1000, 3.0, params={})

    def __init__(self, robin, *, wren=lambda t: 0.0, voice=lambda t: 0.0):
        self.says, self.at = (robin, wren, voice), 0.0

    def scores(self, batch):
        return np.array([[say(self.at) for say in self.says]], dtype=np.float32)


class Ear:
    """One microphone, heard a window at a time. A thousand samples are a second, and each sample is
    its own number, so a recording says where it was cut from."""

    def __init__(self, robin, *, key=1, joiner=None, config=None, clock=None, late=0.0, **said):
        self.model = Scores(robin, **said)
        self.late = late  # how many seconds behind the sound arrives (dated back by as much)
        self.det = Detector(
            self.model,
            config or DetectorConfig(),
            clock=clock or (lambda s: s),
            audio=lambda a, b: np.arange(a, b),
            key=key,
            joiner=joiner,
        )
        self.next = 0

    def hear(self, *, hop=HOP) -> list:
        """The next window."""
        at, self.model.at = self.next, self.next / 1000
        self.next += round(hop * 1000)
        return self.det.push(at, np.zeros(3000), self.next)

    def until(self, seconds: float) -> list:
        out = []
        while self.next / 1000 + 3 <= seconds:
            out += self.hear()
        return out


def at(*starts, conf=0.78):
    """A bird that is heard in the windows starting at these seconds."""
    return lambda t: conf if t in starts else 0.0


def between(*spans, conf=0.9):
    return lambda t: conf if any(a <= t < b for a, b in spans) else 0.0


# -- a pause, by the setting ---------------------------------------------------------------------


@pytest.mark.parametrize(("pause", "count"), [(4.5, 1), (7.5, 1), (9.0, 1), (10.5, 2), (12.0, 2)])
def test_a_detection_ends_after_the_quiet_the_setting_says(pause, count):
    ear = Ear(at(9.0, 9.0 + 3 + pause))
    events = ear.until(60) + ear.det.flush()
    assert len(events) == count
    # Two faint calls are enough together, and one alone isn't.
    assert {ev.status for ev in events} == {"confirmed" if count == 1 else "unconfirmed"}


def test_the_quiet_is_the_same_however_often_the_station_listens():
    for hop in (0.75, 1.0, 1.5, 2.0, 3.0):
        for pause, count in ((9.0, 1), (15.0, 2)):
            ear = Ear(at(12.0, 12.0 + 3 + pause), config=DetectorConfig(hop_seconds=hop))
            out = []
            while ear.next < 60_000:
                out += ear.hear(hop=hop)
            assert len(out + ear.det.flush()) == count, (hop, pause)


# -- a bird that never pauses --------------------------------------------------------------------


def test_a_bird_that_never_pauses_gets_a_detection_every_five_minutes():
    ear = Ear(between((30, 30 + 20 * 60)))
    saved = []
    while ear.next < 1300_000:
        saved += [(ear.next / 1000 + 3 - HOP, ev) for ev in ear.hear()]
    assert len(saved) == 5 and ear.det.flush() == []
    first_at, first = saved[0]
    assert first_at < 30 + 300 + 6  # saved after five minutes, not once it stopped
    for _, ev in saved:
        assert ev.end_ms - ev.start_ms <= 300_000
        assert ev.status == "confirmed" and len(ev.clip) == 6000
    # Nothing between them is missing: each begins where the one before it ends.
    for (_, a), (_, b) in zip(saved, saved[1:], strict=False):
        assert 0 <= a.end_ms - b.start_ms <= 1500
    # Each recording is of its own five minutes.
    for _, ev in saved:
        assert ev.start_ms <= ev.best_start_ms and ev.best_start_ms + 3000 <= ev.end_ms


def test_a_song_shorter_than_five_minutes_is_one_detection():
    ear = Ear(between((10, 10 + 295)))
    (ev,) = ear.until(400) + ear.det.flush()
    assert ev.end_ms - ev.start_ms <= 300_000


def test_what_is_left_of_a_clear_song_counts_like_the_rest_of_it():
    """Five minutes and a moment: the last bit is one faint window, of a bird heard clearly."""
    ear = Ear(lambda t: 0.9 if 0 <= t <= 297 else 0.72 if t == 298.5 else 0.0)
    first, rest = ear.until(400) + ear.det.flush()
    assert (first.status, rest.status) == ("confirmed", "confirmed") and rest.hits == 1
    # A song that never was clear has no clear rest either.
    ear = Ear(at(0, 10.5), config=DetectorConfig(longest_seconds=12, min_hits=5))
    assert [ev.status for ev in ear.until(60) + ear.det.flush()] == ["unconfirmed"] * 2


def test_other_sounds_that_go_on_stay_one_note():
    """A generator that runs for an hour is one line in the log of other sounds, as before."""

    class Generator(Scores):
        labels = [ROBIN, "Engine", HUMAN]

    from wrennie.detect import SpeciesFilter

    model = Generator(lambda t: 0.0, wren=between((0, 1200)))
    det = Detector(
        model,
        DetectorConfig(other_sounds=True),
        clock=lambda s: s,
        audio=lambda a, b: np.arange(a, b),
        species=SpeciesFilter(Generator.labels, other_sounds=True),
    )
    if not len(det.species.others):
        pytest.skip("the model has no such class")
    out = []
    for i in range(900):
        model.at = i * 1.5
        out += det.push(i * 1500, np.zeros(3000))
    assert len(out + det.flush()) == 1


# -- two microphones -----------------------------------------------------------------------------


def together(*ears) -> list:
    """Every ear a window at a time in turn, each as late as it says it is."""
    out = []
    for i in range(400):
        for ear in ears:
            if i * HOP >= ear.late:
                out += ear.hear()
    for ear in ears:
        out += ear.det.wind_up()
    for ear in ears:
        out += ear.det.flush()
    return out


@pytest.mark.parametrize("late", [0.0, 6.0, 30.0, 60.0])
def test_a_bird_two_microphones_hear_is_one_detection_with_the_clearest_recording(late):
    config = DetectorConfig()
    joiner = Joiner(config)
    yard = Ear(between((30, 60), conf=0.8), key=1, joiner=joiner)
    pond = Ear(between((36, 66), conf=0.95), key=2, joiner=joiner, late=late)
    (ev,) = together(yard, pond)
    assert ev.source == 2 and round(ev.max_conf, 2) == 0.95
    assert (ev.start_ms, ev.end_ms) == (30_000, 67_500)
    assert ev.best_start_ms >= 36_000 and len(ev.clip) == 6000 and ev.clip_start_ms == int(ev.clip[0])


def test_different_birds_and_different_times_stay_apart():
    joiner = Joiner(DetectorConfig())
    yard = Ear(between((30, 60), (200, 210)), key=1, joiner=joiner)
    pond = Ear(lambda t: 0.0, wren=between((30, 60)), key=2, joiner=joiner, late=12)
    gate = Ear(between((100, 110)), key=3, joiner=joiner)
    got = sorted((ev.sci_name, ev.start_ms // 1000, ev.source) for ev in together(yard, pond, gate))
    assert got == [(WREN, 30, 2), (ROBIN, 30, 1), (ROBIN, 100, 3), (ROBIN, 201, 1)]


def test_two_microphones_that_each_heard_one_faint_call_heard_one_faint_call():
    """What a detection needs to count is what it was: two windows of one microphone, or a sure one."""
    joiner = Joiner(DetectorConfig())
    (ev,) = together(Ear(at(30), key=1, joiner=joiner), Ear(at(30, conf=0.8), key=2, joiner=joiner))
    assert (ev.status, ev.hits, ev.source) == ("unconfirmed", 1, 2)


def test_a_bird_that_never_pauses_is_counted_once_every_five_minutes_by_two_microphones():
    joiner = Joiner(DetectorConfig())
    # The second begins to hear it two and a half minutes later: still one bird, not two.
    events = together(
        Ear(between((0, 540)), key=1, joiner=joiner),
        Ear(between((150, 540), conf=0.95), key=2, joiner=joiner, late=9),
    )
    assert len(events) == 2


def test_a_microphone_that_falls_silent_holds_nothing_up():
    joiner = Joiner(DetectorConfig())
    yard = Ear(between((30, 60), (300, 320)), key=1, joiner=joiner)
    pond = Ear(between((30, 45)), key=2, joiner=joiner)
    for _ in range(30):  # both, for 45 seconds
        assert yard.hear() + pond.hear() == []
    # One stops without a word (its state still says it runs): it isn't waited for long.
    heard = [(yard.next / 1000, ev) for _ in range(150) for ev in yard.hear()]
    (when, first) = heard[0]
    assert (first.start_ms, first.end_ms) == (30_000, 61_500) and when < 45 + 90
    # And one known to have stopped isn't waited for at all.
    joiner = Joiner(DetectorConfig())
    yard = Ear(between((30, 60)), key=1, joiner=joiner)
    pond = Ear(between((30, 45)), key=2, joiner=joiner)
    for _ in range(30):
        yard.hear(), pond.hear()
    pond.det.listening = False
    heard = [(yard.next / 1000, ev) for _ in range(60) for ev in yard.hear()]
    assert len(heard) == 1 and heard[0][0] < 61.5 + 10 + 6


def test_a_microphone_taken_away_finishes_what_is_under_way():
    joiner = Joiner(DetectorConfig())
    yard = Ear(between((0, 300), conf=0.8), key=1, joiner=joiner)
    pond = Ear(between((0, 300), conf=0.95), key=2, joiner=joiner)
    for _ in range(40):
        yard.hear(), pond.hear()
    (ev,) = pond.det.flush()
    assert ev.source == 2 and ev.clip is not None
    (rest,) = yard.until(330) + yard.det.flush()
    assert rest.source == 1 and rest.start_ms >= ev.end_ms - 3000 and len(rest.clip) == 6000


def test_a_voice_at_one_microphone_is_in_no_recording_of_it():
    joiner = Joiner(DetectorConfig())
    voice = between((36, 39), conf=0.5)
    yard = Ear(between((30, 60), conf=0.95), key=1, joiner=joiner, voice=voice)
    pond = Ear(between((30, 60), conf=0.8), key=2, joiner=joiner)
    (ev,) = together(yard, pond)
    assert ev.source == 1 and (ev.clip[-1] < 36_000 or ev.clip[0] >= 40_500)


# -- the clock is changed ------------------------------------------------------------------------


@pytest.mark.parametrize("jump", [-3600, -20, 20, 3600])
def test_a_clock_that_is_changed_while_a_bird_sings_ends_that_detection(jump):
    base = 10_000_000
    ear = Ear(
        between((30, 120), (600, 620)),
        clock=lambda s: base + s + (jump * 1000 if s >= 60_000 else 0),
    )
    events = []
    while ear.next < 700_000:
        if ear.next == 60_000:
            ear.det.clock_changed()
        events += [(ear.next / 1000, ev) for ev in ear.hear()]
    assert ear.det.flush() == []
    lengths = [(ev.end_ms - ev.start_ms) // 1000 for _, ev in events]
    assert lengths == [31, 61, 22]  # what it sang before, after, and ten minutes on
    assert [round(when) for when, _ in events] == [62, 134, 634]  # each saved as soon as ever
    before, after, later = (ev for _, ev in events)
    assert before.start_ms == base + 30_000 and after.start_ms == base + 60_000 + jump * 1000
    assert later.start_ms == base + 600_000 + jump * 1000


# -- a microphone that cuts out ------------------------------------------------------------------


def test_a_recording_never_holds_sound_from_both_sides_of_a_break():
    # Heard up to 40 s; the next window starts at 41 s, on the other side of a break.
    for clearest in (37.5, 41.0):
        ear = Ear(lambda t, c=clearest: 0.99 if t == c else 0.8 if 30 <= t < 60 else 0.0)
        events = ear.until(40.5)
        assert ear.next == 39_000
        ear.next = 41_000
        events += ear.until(90) + ear.det.flush()
        (ev,) = events  # the bird counts as it would have: once
        assert ev.best_start_ms == clearest * 1000
        first, last = int(ev.clip[0]), int(ev.clip[-1])
        assert (first >= 41_000) if clearest == 41.0 else (last < 40_500), (first, last)
        assert len(ev.clip) == (4500)


class Mic(AudioSource):
    """A microphone that gives this sound, a quarter of a second at a time, as fast as it is asked.
    ``breaks`` are the seconds of its sound at which it cuts out."""

    kind, live = "alsa", True

    def __init__(self, sound, *, name="Mic", breaks=(), pace=0.0, clock=None):
        super().__init__(name, RATE)
        self.sound, self.at, self.breaks, self.pace = sound, 0, list(breaks), pace
        self.clock = clock
        self.done = threading.Event()

    def read(self, frames):
        if self.breaks and self.at >= self.breaks[0] * RATE:
            self.breaks.pop(0)
            raise SourceError("unplugged")
        out = self.sound[self.at : self.at + frames]
        if len(out) < frames:
            self.done.set()
            time.sleep(0.01)
            return np.zeros(frames, np.float32)
        self.at += frames
        if self.clock:
            self.clock.at += frames / RATE
        time.sleep(self.pace)
        return out


class Clock:
    """The station's clock, going by the sound that has come in, and put forward or back at will."""

    def __init__(self, monkeypatch):
        self.at, self.ahead = 0.0, 0.0
        real = time.monotonic
        monkeypatch.setattr(engine_module, "now_utc_ms", self.now)
        monkeypatch.setattr(engine_module.time, "monotonic", lambda: real())

    def now(self) -> int:
        return 1_790_000_000_000 + round((self.at + self.ahead) * 1000)


def make(repo, data, **config) -> Engine:
    return Engine(repo, FakeClassifier(), DetectorConfig(**config), clips=ClipStore(data.clips))


def capture(engine, *mics) -> list:
    """Take in all of each microphone's sound, before any of it is analysed."""
    engine._run_stop = threading.Event()
    engine._streams = [engine._start_stream(mic) for mic in mics]
    for mic in mics:
        assert mic.done.wait(20)
    engine._run_stop.set()
    for st in engine._streams:
        st.thread.join(5)
    return engine._streams


def saved(repo) -> list:
    return repo.con.execute(
        "SELECT e.start_utc_ms, e.end_utc_ms, e.hits, src.name, c.duration_ms FROM events e "
        "JOIN sources src ON src.id = e.source_id LEFT JOIN clips c ON c.event_id = e.id "
        "ORDER BY e.start_utc_ms, src.name"
    ).fetchall()


def test_sound_before_a_microphone_cut_out_is_analysed_and_no_window_holds_both_sides(
    repo, data, monkeypatch
):
    Clock(monkeypatch)
    engine = make(repo, data)
    (st,) = capture(engine, Mic(scene(40, [(5, 35, 2000, 0.2)]), breaks=[20.25]))
    assert st.restarts == 1 and list(st.breaks) == [0, round(20.25 * RATE)]
    starts = []
    while (found := st.next_window()) is not None:
        starts.append(found[0] / RATE)
        engine._process(st, *found, "live")
    before = [s for s in starts if s < 20.25]
    after = [s for s in starts if s >= 20.25]
    assert max(before) + 3 <= 20.25 and before[-1] == 16.5  # all there was before it
    assert after[0] == 20.25  # and from the very start of what came after


def test_two_microphones_of_a_station_count_a_bird_once_unless_told_to_count_each(repo, data, monkeypatch):
    clock = Clock(monkeypatch)
    song = scene(40, [(5, 15, 2000, 0.2)])
    for count_together, count in ((True, 1), (False, 2)):
        repo.con.execute("DELETE FROM events")
        repo.con.commit()
        engine = make(repo, data, count_together=count_together)
        clock.at = 0
        quiet = Mic(song * 0.3, name="Pond")
        streams = capture(engine, Mic(song, name="Yard", clock=clock), quiet)
        for st in streams:  # (both began at the same moment, by a clock that ran evenly)
            st.anchors = [(0, clock.now())]
            st.clock_changes.clear()
        engine._finish(streams)
        rows = saved(repo)
        assert len(rows) == count and all(r["duration_ms"] == 6000 for r in rows)


def test_adding_a_microphone_and_turning_the_setting_off_apply_while_listening(repo, data):
    from wrennie.runtime import detector_config

    engine = make(repo, data)
    engine.settings = Settings.model_validate({"detection": {"model": "fake"}})
    engine._run_stop = threading.Event()
    quiet = np.zeros(RATE * 600, np.float32)
    engine._streams = [engine._start_stream(Mic(quiet, name=n, pace=0.02)) for n in ("Yard", "Pond")]
    yard, pond = engine._streams
    try:
        assert yard.detector.joiner is pond.detector.joiner
        assert set(yard.detector.joiner.members) == {yard.source_id, pond.source_id}
        body = {"revision": 1, "detection": {"model": "fake", "count_together": False}}
        assert engine.reload(Settings.model_validate(body)) == ["detector"]
        assert yard.detector.joiner is not pond.detector.joiner
        body = {"revision": 2, "detection": {"model": "fake", "count_together": True}}
        engine.reload(Settings.model_validate(body))
        assert yard.detector.joiner is pond.detector.joiner and len(yard.detector.joiner.members) == 2
        assert detector_config(engine.settings).count_together
    finally:
        engine._run_stop.set()
        for st in engine._streams:
            engine._stop_stream(st)


def test_a_change_of_the_computers_clock_is_noticed_as_the_sound_comes_in(repo, data, monkeypatch):
    clock = Clock(monkeypatch)
    engine = make(repo, data)

    class Turned(Mic):
        def read(self, frames):
            if self.at == 20 * RATE:
                clock.ahead = 3600.0
            return super().read(frames)

    mic = Turned(scene(60, [(5, 35, 2000, 0.2)]), clock=clock)
    # (Sound that comes in faster than life is no change of the clock.)
    (st,) = capture(engine, mic)
    assert [n / RATE for n in st.clock_changes] == [20.0]
    engine._finish([st])
    first, second = saved(repo)
    assert first["end_utc_ms"] - first["start_utc_ms"] < 20_000
    assert 3_590_000 < second["start_utc_ms"] - first["start_utc_ms"] < 3_620_000


# -- a computer that can't keep up ---------------------------------------------------------------


class Slow:
    """A computer whose clock and sound go on while it works: ``cost`` seconds for each window."""

    def __init__(self, engine, monkeypatch, sound_s=0.0):
        self.engine, self.now = engine, 1000.0
        monkeypatch.setattr(engine_module.time, "monotonic", lambda: self.now)
        mic = Mic(np.zeros(RATE, np.float32))
        self.st = engine_module._Stream(engine, mic, engine.repo.ensure_source("Mic", "alsa"))

    def hear(self, seconds: float) -> None:
        self.st.ring.write(np.zeros(round(seconds * RATE), np.float32))
        self.now += seconds

    def work(self, cost: float, seconds: float) -> list[float]:
        """Analyse for so long; returns the hop taken after each window."""
        hops, until = [], self.now + seconds
        while self.now < until:
            found = self.st.next_window()
            if found is None:
                self.hear(0.25)
                continue
            hops.append((self.st.windower.next_start - found[0]) / RATE)
            self.hear(cost)
        return hops


@pytest.fixture
def small(repo, data, monkeypatch):
    """An engine on a made-up slow computer (its sound held at a lower rate, to be quick)."""
    return Slow(make(repo, data), monkeypatch)


def test_a_computer_that_keeps_up_listens_as_ever(small):
    assert set(small.work(0.3, 300)) == {1.5}
    # One busy with something else for half a minute catches up by itself, listening as ever.
    small.hear(35)
    assert set(small.work(0.3, 60)) == {1.5} and not small.st.catching_up


def test_one_that_cant_keep_up_checks_each_moment_once_until_it_has(small):
    hops = small.work(2.0, 400)  # two seconds of work for every second and a half of sound
    assert hops[0] == 1.5 and 3.0 in hops
    assert hops.index(3.0) * 1.5 >= 20  # not at the first sign of it
    assert small.st.dropped_seconds == 0  # nothing went unheard
    assert small.st.describe()["lag_seconds"] < 35
    # Once it is quick enough again it goes back to listening as ever.
    after = small.work(0.3, 120)
    assert after[-1] == 1.5 and not small.st.catching_up and small.st.describe()["catching_up"] is False


def test_one_that_can_never_keep_up_still_has_the_sound_of_what_it_hears(small):
    small.work(5.0, 900)
    st = small.st
    assert st.dropped_seconds > 0
    found = st.next_window()
    # The sound before the window being analysed is still held, for the recording of a bird in it.
    assert found is not None and st.ring.start <= found[0]
    gone = [n for _ in range(12) if (n := st.next_window()) and st.audio(n[0] - RATE, n[0]) is None]
    assert gone == []


def test_a_far_behind_computer_doesnt_keep_whoever_stops_it_waiting(repo, data, monkeypatch):
    engine = make(repo, data)
    st = engine_module._Stream(engine, Mic(np.zeros(1)), repo.ensure_source("Mic", "alsa"))
    st.ring.write(np.zeros(RATE * 170, np.float32))
    monkeypatch.setattr(engine_module, "FINISH_S", 0.3)
    real = engine.classifier.scores
    monkeypatch.setattr(engine.classifier, "scores", lambda b: (time.sleep(0.1), real(b))[1])
    began = time.monotonic()
    engine._finish([st])
    assert time.monotonic() - began < 3
