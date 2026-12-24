import numpy as np

from wrennie.audio.ring import RingBuffer
from wrennie.detect import Detector, DetectorConfig, EventBuilder, SpeciesFilter, Windower
from wrennie.models.fake import FakeClassifier

from .conftest import RATE, scene

CARDINAL, WREN, JAY = "Cardinalis cardinalis", "Thryothorus ludovicianus", "Cyanocitta cristata"


# -- event builder --------------------------------------------------------------------


def test_hits_within_the_gap_become_one_event():
    b = EventBuilder(gap_ms=10_000, min_hits=2)
    for i in range(4):
        assert b.add(0, i * 1500, i * 1500 + 3000, 0.8) == []
    assert b.close_due(7500 + 10_000) == []
    (ev,) = b.close_due(7500 + 10_001)
    assert (ev.start_ms, ev.end_ms, ev.hits, ev.status) == (0, 7500, 4, "confirmed")
    assert abs(ev.mean_conf - 0.8) < 1e-9


def test_a_long_silence_starts_a_new_event():
    b = EventBuilder(gap_ms=10_000)
    b.add(0, 0, 3000, 0.9)
    closed = b.add(0, 20_000, 23_000, 0.9)
    assert len(closed) == 1 and closed[0].end_ms == 3000
    assert b.open_count == 1


def test_one_weak_hit_is_unconfirmed_but_one_strong_hit_counts():
    b = EventBuilder(min_hits=2, single_hit_conf=0.85)
    b.add(0, 0, 3000, 0.75)
    b.add(1, 0, 3000, 0.9)
    statuses = {ev.label_idx: ev.status for ev in b.close_all()}
    assert statuses == {0: "unconfirmed", 1: "confirmed"}


def test_the_clip_follows_the_best_hit():
    b = EventBuilder()
    for i, conf in enumerate([0.72, 0.95, 0.8]):
        b.add(0, i * 1500, i * 1500 + 3000, conf, snapshot=lambda i=i: (np.full(3, i, np.float32), i * 1500))
    (ev,) = b.close_all()
    assert ev.best_start_ms == 1500 and ev.clip_start_ms == 1500 and ev.clip[0] == 1


def test_events_of_birds_that_are_not_likely_here_wait():
    b = EventBuilder()
    for label, mark in enumerate(("out_of_range", "less_likely", "")):
        b.add(label, 0, 3000, 0.99, mark=mark)
        b.add(label, 1500, 4500, 0.99, mark=mark)
    got = [(ev.status, ev.flags, ev.strong) for ev in b.close_all()]
    assert got == [
        ("unconfirmed", ("out_of_range",), True),
        ("unconfirmed", ("less_likely",), True),
        ("confirmed", (), True),
    ]


# -- detector -------------------------------------------------------------------------


def run(samples, config=None, species=None):
    config = config or DetectorConfig()
    fake = FakeClassifier()
    ring = RingBuffer(RATE * 120)
    ring.write(samples)

    def audio(a, b):
        a, b = max(a, ring.start), min(b, ring.end)
        return ring.read(a, b) if b > a else None

    det = Detector(
        fake,
        config,
        clock=lambda s: s * 1000 // RATE,
        audio=audio,
        species=species or SpeciesFilter(fake.labels),
    )
    windows = Windower(fake.info.window_samples, round(config.hop_seconds * RATE))
    events = []
    for start in windows.ready(ring.end):
        events += det.push(start, ring.read(start, start + windows.window))
    events += det.flush()
    return events, det


def test_detects_a_singing_bird_with_a_clip():
    events, det = run(scene(15, [(3, 9, 2000, 0.2)]))
    (ev,) = events
    assert ev.sci_name == CARDINAL and ev.status == "confirmed"
    assert 1500 <= ev.start_ms <= 3000 and 9000 <= ev.end_ms <= 10_500
    assert ev.hits >= 3 and ev.max_conf > 0.9
    assert ev.clip is not None and abs(len(ev.clip) - 6 * RATE) <= 1  # the window plus 1.5 s either side
    assert det.stats["windows"] == 9


def test_two_birds_singing_together():
    events, _ = run(scene(12, [(2, 8, 2000, 0.2), (4, 10, 3000, 0.2)]))
    assert {ev.sci_name for ev in events} == {CARDINAL, WREN}


def test_speech_drops_nearby_windows_and_never_reaches_a_clip():
    audio = scene(15, [(0, 15, 2000, 0.2), (6, 7.5, 400, 0.3)])
    events, det = run(audio, DetectorConfig(gap_seconds=2.0))
    assert det.stats["speech_windows"] == 2 and det.stats["suppressed_hits"] >= 4
    assert len(events) == 2
    for ev in events:
        clip_start = ev.clip_start_ms
        clip_end = clip_start + len(ev.clip) * 1000 // RATE
        assert clip_end <= 6000 or clip_start >= 7500, (clip_start, clip_end)


def test_with_the_voice_filter_off_birds_near_voices_still_count():
    """Settings > Detection's "Leave out recordings with voices", switched off, saves a threshold of
    0: nothing is held back for a voice then (it isn't "every window has one")."""
    audio = scene(15, [(0, 15, 2000, 0.2), (6, 7.5, 400, 0.3)])
    events, det = run(audio, DetectorConfig(gap_seconds=2.0, privacy_threshold=0.0))
    assert det.stats["speech_windows"] == 0 and det.stats["suppressed_hits"] == 0
    assert len(events) == 1 and events[0].sci_name == CARDINAL


def test_never_rule_and_non_bird_classes_produce_nothing():
    fake = FakeClassifier()
    events, _ = run(
        scene(10, [(2, 8, 2000, 0.2), (2, 8, 900, 0.2)]), species=SpeciesFilter(fake.labels, never=[CARDINAL])
    )
    assert events == []  # the cardinal is excluded and "Dog" is never a species


def test_a_detection_is_marked_by_how_likely_its_bird_is_and_the_always_rule_clears_it():
    labels = FakeClassifier().labels

    def marked(chance: float, **how) -> list[tuple]:
        chances = np.full(len(labels), chance, dtype=np.float32)
        events, _ = run(scene(10, [(2, 8, 2000, 0.2)]), species=SpeciesFilter(labels, chances=chances, **how))
        return [(ev.status, ev.flags, ev.strong) for ev in events]

    assert marked(0.04) == [("unconfirmed", ("out_of_range",), True)]
    assert marked(0.3) == [("unconfirmed", ("less_likely",), True)]
    assert (
        marked(0.5) == marked(float("nan")) == [("confirmed", (), True)]
    )  # (nan: the model doesn't know it)
    assert marked(0.3, lines=(0.25, 0.1)) == [("confirmed", (), True)]
    assert marked(0.04, always=[CARDINAL]) == [("confirmed", (), True)]


def test_a_bird_can_count_from_its_own_score():
    labels = FakeClassifier().labels
    faint = scene(12, [(2, 9, 2000, 0.0015), (2, 9, 3000, 0.0015)])  # both too faint for the station's 0.7
    assert run(faint)[0] == []
    events, _ = run(faint, species=SpeciesFilter(labels, thresholds={CARDINAL: 0.2}))
    assert {ev.sci_name for ev in events} == {CARDINAL}  # the wren, just as faint, still isn't counted
    # Each candidate's floor: its own where it has one, the station's otherwise.
    floors = SpeciesFilter(labels, thresholds={CARDINAL: 0.2, WREN: 0.9}).floors(0.7)
    assert [round(float(f), 2) for f in floors[:3]] == [0.2, 0.9, 0.7]


def test_listening_only_for_some_birds():
    fake = FakeClassifier()
    both = scene(12, [(2, 8, 2000, 0.2), (4, 10, 3000, 0.2)])
    events, _ = run(both, species=SpeciesFilter(fake.labels, only=[WREN]))
    assert {ev.sci_name for ev in events} == {WREN}
    # A bird listened for by name counts however unlikely it is...
    nothing_likely = np.zeros(len(fake.labels), dtype=np.float32)
    events, _ = run(both, species=SpeciesFilter(fake.labels, only=[WREN], chances=nothing_likely))
    assert [(ev.sci_name, ev.status, ev.flags) for ev in events] == [(WREN, "confirmed", ())]
    # ...and "never" still wins over being on the list.
    events, _ = run(both, species=SpeciesFilter(fake.labels, only=[WREN, CARDINAL], never=[CARDINAL]))
    assert {ev.sci_name for ev in events} == {WREN}


def test_other_sounds_are_noted_apart_and_never_as_birds():
    fake = FakeClassifier()
    yard = scene(14, [(2, 8, 2000, 0.2), (3, 9, 900, 0.2)])  # a cardinal, and a dog barking
    assert [ev.sci_name for ev in run(yard)[0]] == [CARDINAL]  # unless asked, the dog is nothing
    config = DetectorConfig(other_sounds=True)
    events, _ = run(yard, config, species=SpeciesFilter(fake.labels, other_sounds=True))
    kinds = {ev.sci_name: ev.kind for ev in events}
    assert kinds == {CARDINAL: "bird", "Dog": "other"}
    dog = next(ev for ev in events if ev.kind == "other")
    # Noted, with a recording of its own to tell what it was: its clearest three seconds and
    # what was asked for around them.
    assert dog.hits >= 2 and dog.clip is not None
    assert 3 * RATE <= len(dog.clip) <= round(config.clip_seconds * RATE)
    # A voice is never noted as a sound, and it silences the dog around it like anything else.
    talk = scene(14, [(0, 14, 900, 0.2), (6, 7.5, 400, 0.3)])
    events, det = run(talk, config, species=SpeciesFilter(fake.labels, other_sounds=True))
    (barking,) = events
    assert (barking.sci_name, barking.kind) == ("Dog", "other")
    # The two windows with the voice in them, and the one either side, are dropped.
    assert det.stats["speech_windows"] == 2 and barking.hits == det.stats["windows"] - 4
    # Its recording, like a bird's, has nothing in it from a moment a voice was heard.
    assert barking.clip is not None
    began = barking.clip_start_ms
    ended = began + len(barking.clip) * 1000 // RATE
    assert ended <= 4500 or began >= 9000


def test_a_longer_clip_keeps_more_around_the_song():
    events, _ = run(scene(40, [(15, 18.2, 2000, 0.2)]), DetectorConfig(clip_seconds=15))
    (ev,) = events
    assert abs(len(ev.clip) - 15 * RATE) <= 1  # the clearest window with six seconds either side
    assert ev.clip_start_ms == ev.best_start_ms - 6000
    # At the very start of listening there is nothing before to keep.
    (first,) = run(scene(20, [(0, 3.2, 2000, 0.2)]), DetectorConfig(clip_seconds=15))[0]
    assert first.clip_start_ms == 0 and len(first.clip) == (3 + 6) * RATE


def test_a_longer_clip_stops_short_of_a_voice():
    config = DetectorConfig(clip_seconds=15)

    def span(ev):
        return ev.clip_start_ms, ev.clip_start_ms + len(ev.clip) * 1000 // RATE

    # A voice a few seconds after the song: the clip ends where the first window that heard it begins.
    (ev,), det = run(scene(40, [(15, 18.2, 2000, 0.2), (22.6, 23.4, 400, 0.3)]), config)
    heard = sorted(det._speech)
    assert heard and heard[0][0] * 1000 // RATE == 21_000
    start, end = span(ev)
    assert start == ev.best_start_ms - 6000  # the quiet before the song is all kept
    assert end == 21_000 and end >= ev.best_start_ms + 3000
    # A voice a few seconds before it: the clip begins where the last window that heard it ends.
    (ev,), det = run(scene(40, [(6.0, 6.8, 400, 0.3), (15, 18.2, 2000, 0.2)]), config)
    last = max(b for _, b in det._speech) * 1000 // RATE
    start, end = span(ev)
    assert start == last == 9000 and end == ev.best_start_ms + 3000 + 6000
    # Either way, no moment of the clip was heard by a window with a voice in it.
    for a, b in det._speech:
        assert b * 1000 // RATE <= start or a * 1000 // RATE >= end


def test_an_event_closed_early_gets_what_has_been_heard_so_far():
    # The file ends two seconds after the song: the clip has what every window reaching into it has
    # scored (the newest window's last second and a half is still to be heard by a next one), and
    # always the clearest window itself.
    (ev,), det = run(scene(11, [(6, 9, 2000, 0.2)]), DetectorConfig(clip_seconds=15))
    start, end = ev.clip_start_ms, ev.clip_start_ms + len(ev.clip) * 1000 // RATE
    scored_until = det._scored_until * 1000 // RATE
    assert start == 0 and end == max(ev.best_start_ms + 3000, scored_until - 1500)
    assert scored_until == 10_500 and end == 9000


def test_quiet_audio_produces_nothing():
    events, det = run(scene(20, []))
    assert events == [] and det.stats["windows"] > 0


def test_windower_tail_and_skip():
    w = Windower(100, 50)
    assert list(w.ready(260)) == [0, 50, 100, 150]
    assert w.tail(260, 40) == 200 and w.tail(260, 40) is None
    w.skip_to(1000)
    assert list(w.ready(1100)) == [1000]


def test_a_bird_never_expected_here_is_not_listened_for_unless_its_owner_keeps_it():
    fake = FakeClassifier()
    cardinal = scene(10, [(2, 8, 2000, 0.2)])
    events, _ = run(cardinal, species=SpeciesFilter(fake.labels, absent=[CARDINAL]))
    assert events == []  # however clearly it was named: no detection, so no recording either
    # On a list of its owner's (Always allow, Listen only for) it is heard as ever.
    for kept in ({"always": [CARDINAL]}, {"only": [CARDINAL]}):
        events, _ = run(cardinal, species=SpeciesFilter(fake.labels, absent=[CARDINAL], **kept))
        assert [ev.sci_name for ev in events] == [CARDINAL]
    # And it is that bird alone that is left out.
    events, _ = run(cardinal, species=SpeciesFilter(fake.labels, absent=[WREN]))
    assert [ev.sci_name for ev in events] == [CARDINAL]
