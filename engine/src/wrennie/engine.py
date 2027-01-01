"""The engine: audio in, stored events and clips out.

One analysis thread serves every source (TensorFlow Lite interpreters are not thread
safe); each live source has its own capture thread writing into its own ring buffer,
so a slow or failing source never stalls the others, and capture never waits on the
model, the database or the network.

A computer that can't analyse as fast as the sound comes in falls behind. The last
``RING_SECONDS`` of sound are held for it, and while it is far behind it listens in windows that
don't overlap, which is half the work, until it has caught up (``_Stream.next_window``).

What the sources hear is put together in one place (``detect.Joiner``), so that a bird two
microphones hear is counted once, unless the station is set to count each apart.

Given the station's folder, the engine also watches its settings (``wrennie.json`` and
``secrets.json``) and applies a change between analysis windows: new thresholds, a new
location or recording format, a reloaded model (the old one stays if the new one can't
load), and only the microphones and streams that changed restart (``reload``).

A detection that can't be saved (the database held by a long piece of work, a disk that is full)
is kept and tried again every few seconds, with its recording, and never ends the listening. Should
``run_live`` end for any other reason, ``runtime.Listener`` starts the engine afresh.

Recordings are kept only while there is room for them: with less free space than the station
asks for, new recordings stop being kept (unless it is set to make room by thinning old ones),
and below a hard floor they always do. Detections are stored either way.
"""

from __future__ import annotations

import json
import logging
import shutil
import sqlite3
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field, replace

import numpy as np

from .audio.ring import AudioGone, RingBuffer
from .audio.sources import AudioSource, SourceError
from .bus import Bus
from .clips import ClipStore
from .config import SecretStore, plan, redact
from .detect import DetectedEvent, Detector, DetectorConfig, Joiner, SpeciesFilter, Windower
from .detect.events import settle
from .jobs.runner import poke
from .likely import MARKS, NEAR_KM, NEAR_WEEKS, Lines, absent, places_around
from .models.base import HUMAN_CLASSES, NON_BIRD_CLASSES, Classifier
from .settings import DataDir, Location, Settings
from .store import Repository
from .store.queries import Standing, species_standing
from .store.repo import RULES_VERSION
from .timeutil import from_utc_ms, local_stamp, now_utc_ms, zone

log = logging.getLogger("wrennie.engine")

RING_SECONDS = 180
# With this much sound waiting, for this long, a source is behind: it is listened to in windows that
# don't overlap until less than CAUGHT_UP_S waits. (A computer that keeps up can be this far behind
# for a moment, after a change of location, say. It catches up by itself, listening as ever.)
BEHIND_S = 20.0
BEHIND_FOR_S = 10.0
CAUGHT_UP_S = 6.0
# One so far behind that sound is lost skips this much more at once, so that the recordings of what it
# hears next still find their sound (it loses no more in the long run: it does as much as it can).
SPARE_S = 15.0
CLOCK_STEP_MS = 1500  # the computer's clock was put forward or back by more than this
# A microphone or stream that gives nothing but a flat line for this long is said to be silent. (A
# camera that takes noise out of its sound can be quite silent for a while on a quiet night.)
FLAT = 4 / 32768
SILENT_AFTER_S = {"stream": 3600.0}
SILENT_S = 600.0
FINISH_S = 15.0  # how long sources that stop may take over the sound that still waits
STANDING_TTL_S = 300  # how often the birds' standing here is looked up again
WATCH_S = 2.0  # how often the settings files are checked for a change
FRESH_S = 10.0  # how long after a save its revision is checked too (see Engine._check_settings)
SPACE_CHECK_S = 30.0  # how often the free space is looked at before keeping a recording
SLOW_START_S = 120.0  # a microphone or stream that hasn't started by then is said to be in trouble
RESTART_KEY = "engine.restart"  # a counter in ``meta``: the app bumps it to have every source started again
# With less free space than this no recording is kept, whatever the settings say: a full disk
# stops the database too, and then detections would be lost as well.
HARD_FLOOR_BYTES = 256 * 1024 * 1024
# Detections that couldn't be saved wait in memory, oldest first, and are tried again this often. The
# newest few keep their recordings (about a megabyte each); past the most that wait, the oldest go.
RETRY_S = 5.0
UNSAVED_CLIPS = 40
UNSAVED_MAX = 5000
# How many recordings of one kind of sound that isn't a bird are kept in an hour: the clearest.
SOUND_RECORDINGS_AN_HOUR = 3
# How likely each bird is here is stored down to this: under it, a bird is unlikely wherever the
# station draws its lines (``settings.detection.lines``).
EXPECTED_FLOOR = 0.01


# Which birds are of this part of the world is asked of the location model a little at a time, while
# the station listens and has nothing else to do: this long, and then a rest of about as long.
SURVEY_SLICE_S = 0.05


class _Survey:
    """The location model asked, place by place around the station and week by week, which birds it
    expects there (``likely.places_around``): some fifteen thousand questions, a few minutes of a
    Raspberry Pi's idle time, once for a place."""

    def __init__(self, key: str, latitude: float, longitude: float, classes: int) -> None:
        self.key = key
        self.asks = iter([(p, w) for p in places_around(latitude, longitude) for w in NEAR_WEEKS])
        self.seen = np.zeros(classes, dtype=bool)
        self.done = False
        self.took = 0.0

    def go_on(self, model, seconds: float) -> None:
        """Ask for about ``seconds``."""
        began = time.perf_counter()
        while time.perf_counter() - began < seconds:
            ask = next(self.asks, None)
            if ask is None:
                self.done = True
                break
            place, week = ask
            self.seen |= model.occurrence(*place, week) >= EXPECTED_FLOOR
        self.took += time.perf_counter() - began


@dataclass
class AnalysisReport:
    audio_seconds: float = 0.0
    windows: int = 0
    events: int = 0
    confirmed: int = 0
    unconfirmed: int = 0
    clips: int = 0
    other_sounds: int = 0
    speech_windows: int = 0
    suppressed_hits: int = 0
    elapsed_seconds: float = 0.0
    event_ids: list[int] = field(default_factory=list)


@dataclass(frozen=True)
class LiveSource:
    """Read access to one live source's recent audio, for listening in from the web app."""

    name: str
    rate: int
    ring: RingBuffer
    clock: Callable[[int], int]  # absolute sample index -> UTC milliseconds
    # A microphone that is being recorded from: as it is set, and as it was opened (another name,
    # where none was chosen). None for a stream, and for one that isn't giving sound.
    device: str | None = None
    opened: str | None = None


class _Stream:
    """Everything the engine tracks for one source."""

    def __init__(
        self, engine: Engine, source: AudioSource, source_id: int, joiner: Joiner | None = None
    ) -> None:
        self.source = source
        self.source_id = source_id
        rate = engine.classifier.info.sample_rate
        self.rate = rate
        self.ring = RingBuffer(rate * RING_SECONDS)
        self.windower = Windower(
            engine.classifier.info.window_samples, round(engine.config.hop_seconds * rate)
        )
        # Where the capture was broken off and went on, and where the computer's clock was changed:
        # noted as the sound comes in, and dealt with when the analysis gets there.
        self.breaks: deque[int] = deque()
        self.clock_changes: deque[int] = deque()
        self.clock_ahead: float | None = None  # the computer's clock, less the time it has been running
        self.flat_since: float | None = None  # it has given nothing but silence since then
        self.behind_since: float | None = None
        self.catching_up = False  # so far behind that it is listened to in windows that don't overlap
        self.anchors: list[tuple[int, int]] = [(0, now_utc_ms())]  # (sample index, utc ms) pairs
        self.detector = Detector(
            engine.classifier,
            engine.config,
            clock=self.clock,
            audio=self.audio,
            species=engine.species_filter(),
            key=source_id,
            joiner=joiner,
        )
        self.covered_until = 0  # absolute sample index up to which audio has been analysed
        self.stop = threading.Event()  # this source alone (a settings change can restart it)
        self.thread: threading.Thread | None = None
        self.key = getattr(source, "settings_key", None)  # what it was built from, to spot changes
        self.state = "starting"
        self.born = time.monotonic()
        self.message = ""
        self.restarts = 0
        self.dropped_seconds = 0.0
        self.last_audio_ms: int | None = None
        self.local_date: str | None = None

    def clock(self, sample: int) -> int:
        index, ms = self.anchors[0]
        for candidate in reversed(self.anchors):
            if candidate[0] <= sample:
                index, ms = candidate
                break
        return ms + round((sample - index) * 1000 / self.rate)

    def anchor(self, sample: int, utc_ms: int) -> None:
        self.anchors = (self.anchors + [(sample, utc_ms)])[-64:]

    def audio(self, start: int, stop: int) -> np.ndarray | None:
        start, stop = max(start, self.ring.start), min(stop, self.ring.end)
        return self.ring.read(start, stop) if stop > start else None

    def next_window(self) -> tuple[int, np.ndarray] | None:
        """The next stretch of sound to analyse, and where it starts (None: it hasn't come in yet)."""
        window = self.windower.window
        while True:
            end = self.ring.end  # (looked at first: a break is noted before the sound that follows it)
            start = self.windower.next_start
            if self.breaks and start + window > self.breaks[0]:
                self.windower.skip_to(self.breaks.popleft())  # never one window over both sides of it
                continue
            if start + window > end:
                return None
            self._keep_pace((end - start) / self.rate)
            try:
                samples = self.ring.read(start, start + window)
            except AudioGone:
                go_on = min(self.ring.start + round(SPARE_S * self.rate), end - window)
                lost = max(go_on, self.ring.start) - start
                self.dropped_seconds += lost / self.rate
                self.windower.skip_to(start + lost)
                log.warning("%s: analysis fell behind; skipped %.1f s", self.source.name, lost / self.rate)
                continue
            changed = False
            while self.clock_changes and self.clock_changes[0] <= start:
                self.clock_changes.popleft()
                changed = True
            if changed:
                self.detector.clock_changed()
            return self.windower.take(), samples

    def _keep_pace(self, waiting_s: float) -> None:
        """Listen in windows that don't overlap while far behind, and as ever once caught up."""
        now = time.monotonic()
        if waiting_s < BEHIND_S:
            self.behind_since = None
        elif self.behind_since is None:
            self.behind_since = now
        elif not self.catching_up and now - self.behind_since >= BEHIND_FOR_S:
            self.catching_up = True
            log.warning(
                "%s: analysis is %.0f s behind; checking every %.0f s of sound once until it has caught up",
                self.source.name,
                waiting_s,
                self.windower.window / self.rate,
            )
        if self.catching_up and waiting_s < CAUGHT_UP_S:
            self.catching_up = False
            log.info("%s: analysis has caught up", self.source.name)
        self.windower.hop = (
            max(self.windower.window, self.detector.hop_samples)
            if self.catching_up
            else self.detector.hop_samples
        )

    def listen_for_silence(self, samples: np.ndarray) -> None:
        """Note whether this is a flat line: a microphone that is muted, or has come loose."""
        if len(samples) and float(samples.max() - samples.min()) > FLAT:
            self.flat_since = None
        elif self.flat_since is None:
            self.flat_since = time.monotonic()

    @property
    def silent_s(self) -> float | None:
        """For how long there has been no sound in what it gives, once that is long enough to say."""
        if self.flat_since is None or self.state != "running":
            return None
        silent = time.monotonic() - self.flat_since
        return silent if silent >= SILENT_AFTER_S.get(self.source.kind, SILENT_S) else None

    def describe(self) -> dict:
        lag = (self.ring.end - self.windower.next_start) / self.rate
        state, message = self.state, self.message
        if state == "starting" and time.monotonic() - self.born > SLOW_START_S:
            # Starting takes a moment, and is no trouble. This long is.
            state, message = "error", "it still hasn’t started after two minutes"
        return {
            **self.source.describe(),
            "state": state,
            "message": message,
            "restarts": self.restarts,
            "lag_seconds": round(max(0.0, lag), 2),
            "dropped_seconds": round(self.dropped_seconds, 1),
            "catching_up": self.catching_up,
            "last_audio_utc_ms": self.last_audio_ms,
            "silent_minutes": None if (silent := self.silent_s) is None else int(silent // 60),
        }


class Engine:
    def __init__(
        self,
        repo: Repository,
        classifier: Classifier,
        config: DetectorConfig,
        *,
        timezone: str = "UTC",
        clips: ClipStore | None = None,
        names: dict[str, str] | None = None,
        location: Location | None = None,
        range_model=None,
        bus: Bus | None = None,
        data: DataDir | None = None,
        settings: Settings | None = None,
        secrets: SecretStore | None = None,
    ) -> None:
        self.repo = repo
        # The station's folder and settings, when the engine should follow changes to them.
        self.data = data
        self.settings = settings
        self.secrets = secrets or (SecretStore(data.root) if data is not None else None)
        self.applied_revision = settings.revision if settings is not None else None
        self.settings_error: str | None = None
        self._watched = self._settings_stamp()
        self.classifier = classifier
        self.config = config
        self.tz = zone(timezone)
        self.clips = clips
        self.names = names or {}
        self.location = location
        self.range_model = range_model
        self.bus = bus or Bus()
        self.model_id = repo.ensure_model(classifier.info)
        self._never: set[str] = set()
        self._always: set[str] = set()
        self._only: set[str] = set()
        self._thresholds: dict[str, float] = {}
        self._absent: set[str] = set()  # birds never expected here, which the station doesn't listen for
        self._rules_seen: str | None = None  # the rules counter when they were last read
        # Whether there is room to keep recordings: (when looked, free bytes, keeping).
        self._space: tuple[float, int | None, bool] | None = None
        self.free_bytes: Callable[[], int] | None = (
            (lambda: shutil.disk_usage(data.root).free) if data is not None else None
        )
        self._streams: list[_Stream] = []
        self._joiner: Joiner | None = None  # where the sources' detections are put together
        # Why nothing is captured ("pause", "sources" or "none"), or None while the station listens.
        self._idle: str | None = None
        self._restart_seen: str | None = None  # the restart counter when it was last looked at
        self._run_stop: threading.Event | None = None  # set by run_live
        self._listening: dict[tuple[str, int, int], float] = {}
        self._standing_cache: tuple[float, Standing] | None = None
        self._unsaved: deque[tuple[DetectedEvent, int, str]] = deque()  # (what, its source, its origin)
        self._retry_at = 0.0  # when to try them again (``time.monotonic``)
        self._survey: _Survey | None = None  # which birds are within reach, while it is worked out
        self._survey_at = 0.0  # (not before this: writing it down didn't work a moment ago)
        self.reload_rules()
        self._started_ms = now_utc_ms()
        self._infer_ms: list[float] = []

    # -- configuration --------------------------------------------------------------

    def _rules_changed(self) -> bool:
        """Whether someone changed which birds count since the rules were last read (a bird's page
        and Settings bump a counter), so a change applies within seconds, not at the next reload."""
        try:
            return self.repo.get_meta(RULES_VERSION) != self._rules_seen
        except Exception:  # the database is busy: the regular reload will catch it
            return False

    def reload_rules(self) -> None:
        """Read which birds count: those never counted, the ones that count however unlikely they
        are here, the ones listened for when the station listens only for some, each bird's own score
        to count from, and the birds left out because they are never expected here (which changes
        with the owner's yes to one of them, so it is read as often as the rest: every minute)."""
        self._rules_seen = self.repo.get_meta(RULES_VERSION)
        self._absent = self._left_out()
        rows = self.repo.con.execute(
            "SELECT s.sci_name, p.rule, p.min_conf FROM species_prefs p JOIN species s ON s.id = p.species_id "
            "WHERE p.rule != 'auto' OR p.min_conf IS NOT NULL"
        ).fetchall()
        self._never = {r["sci_name"] for r in rows if r["rule"] == "never"}
        self._always = {r["sci_name"] for r in rows if r["rule"] == "always"}
        self._only = {r["sci_name"] for r in rows if r["rule"] == "only"}
        self._thresholds = {r["sci_name"]: r["min_conf"] for r in rows if r["min_conf"] is not None}
        for stream in self._streams:
            stream.detector.species = self.species_filter(stream.detector.species.chances)

    def species_filter(self, chances: np.ndarray | None = None) -> SpeciesFilter:
        return SpeciesFilter(
            self.classifier.labels,
            never=self._never,
            always=self._always,
            chances=chances,
            lines=self.lines,
            only=self._only,
            thresholds=self._thresholds,
            other_sounds=self.config.other_sounds,
            absent=self._absent,
        )

    def _left_out(self) -> set[str]:
        """The birds the station doesn't listen for because the location model never expects them
        here (``likely.absent``). None where the station sets no bird aside, or was told to leave
        none out."""
        if not (self.settings or Settings()).detection.leaves_out:
            return set()
        try:
            return absent(self.repo.con)
        except Exception as exc:  # the database is busy: as they were, until the next look
            log.warning("could not read which birds are never expected here: %s", exc)
            return self._absent

    @property
    def lines(self) -> Lines:
        """From how likely a bird counts by itself, and under what it is set aside."""
        return (self.settings or Settings()).detection.lines

    def _update_range(self, stream: _Stream, window_start_ms: int) -> None:
        if self.range_model is None or self.location is None or not self.location.is_set:
            return
        local_day = from_utc_ms(window_start_ms, self.tz).date()
        if stream.local_date == local_day.isoformat():
            return
        stream.local_date = local_day.isoformat()
        stream.detector.species.chances = self.range_model.on(
            self.location.latitude, self.location.longitude, local_day
        )

    # -- analysis -------------------------------------------------------------------

    def _process(
        self,
        stream: _Stream,
        start: int,
        samples: np.ndarray,
        origin: str,
        report: AnalysisReport | None = None,
    ) -> None:
        self._update_range(stream, stream.clock(start))
        self._account(stream, start, len(samples))
        t0 = time.perf_counter()
        events = stream.detector.push(start, samples, stream.windower.next_start)
        self._infer_ms = (self._infer_ms + [(time.perf_counter() - t0) * 1000])[-50:]
        for ev in events:
            if report is None:
                self._keep(ev, ev.source, origin)
            else:  # a recording gone through on its own: whoever asked is told that it didn't work
                self._store(ev, stream.source_id, origin, report)

    def _keep(self, ev: DetectedEvent, source_id: int, origin: str = "live") -> None:
        """Save a detection heard live, now or as soon as it can be: one that can't be saved waits its
        turn (``_save_waiting``), and listening goes on."""
        if self._unsaved:  # (in the order they were heard, and without holding listening up for each)
            self._put_off(ev, source_id, origin)
            return
        try:
            self._store(ev, source_id, origin, None)
        except (sqlite3.Error, OSError) as exc:
            log.warning("a detection couldn't be saved (%s): it is kept, and tried again", exc)
            self._put_off(ev, source_id, origin)
            self._retry_at = time.monotonic() + RETRY_S

    def _put_off(self, ev: DetectedEvent, source_id: int, origin: str) -> None:
        self._unsaved.append((ev, source_id, origin))
        if len(self._unsaved) > UNSAVED_MAX:
            self._unsaved.popleft()
        if len(self._unsaved) > UNSAVED_CLIPS:  # the sound of one that has waited long isn't held
            i = len(self._unsaved) - UNSAVED_CLIPS - 1
            old, source, where = self._unsaved[i]
            self._unsaved[i] = (replace(old, clip=None, clip_start_ms=None), source, where)

    def _save_waiting(self) -> None:
        """Try the detections that couldn't be saved, oldest first, until one still can't be."""
        if not self._unsaved:
            return
        waited = len(self._unsaved)
        while self._unsaved:
            ev, source_id, origin = self._unsaved[0]
            try:
                self._store(ev, source_id, origin, None)
            except (sqlite3.Error, OSError) as exc:
                self._retry_at = time.monotonic() + RETRY_S
                log.warning("%d detections still can't be saved: %s", len(self._unsaved), exc)
                return
            self._unsaved.popleft()
        log.info("saved the %d detections that had waited", waited)

    def _account(self, stream: _Stream, start: int, n: int) -> None:
        """Log the part of [start, start + n) not analysed before, against its local hour.

        Windows overlap, so only new audio counts; skipped or lost audio never does.
        """
        fresh = max(start, stream.covered_until)
        end = start + n
        if end <= fresh:
            return
        stream.covered_until = end
        stamp = local_stamp(stream.clock(fresh), self.tz)
        key = (stamp.local_date, stamp.local_hour, stream.source_id)
        self._listening[key] = self._listening.get(key, 0.0) + (end - fresh) / stream.rate

    def _flush_listening(self) -> None:
        if not self._listening:
            return
        rows = [(d, h, s, round(sec, 2)) for (d, h, s), sec in self._listening.items()]
        self._listening = {}
        try:
            self.repo.add_listening(rows)
        except Exception as exc:  # it is added to what comes next, and written with that
            for d, h, s, sec in rows:
                self._listening[(d, h, s)] = self._listening.get((d, h, s), 0.0) + sec
            log.warning("could not record listening time yet: %s", exc)

    def refresh_expected(self) -> int:
        """Store how likely each bird is here in each of the year's 48 BirdNET weeks (once for a
        place), and have what was heard before gone through again by it (``wrennie.likely``)."""
        if self.range_model is None or self.location is None or not self.location.is_set:
            return 0
        lat, lon = self.location.latitude, self.location.longitude
        info = self.classifier.info
        key = (
            f"{lat:.3f},{lon:.3f},{info.name}{info.version},v{self.range_model.version},from{EXPECTED_FLOOR}"
        )
        self._plan_survey(key, lat, lon)
        if self.repo.get_meta("expected.key") == key:
            return 0
        labels = self.classifier.labels
        rows, known = [], set()
        for week in range(1, 49):
            occurrence = self.range_model.occurrence(lat, lon, week)
            if week == 1:
                known = {labels[i] for i in np.flatnonzero(~np.isnan(occurrence))} - NON_BIRD_CLASSES
            for i in np.flatnonzero(occurrence >= EXPECTED_FLOOR):
                sci = labels[i]
                if sci not in NON_BIRD_CLASSES:
                    rows.append((week, sci, self.names.get(sci, sci), round(float(occurrence[i]), 4)))
        with self.repo.transaction():
            self.repo.replace_expected(rows, known)
            self.repo.set_meta("near.key", "")  # (another place has other birds within reach)
            self.repo.set_meta("expected.key", key)
        self._plan_survey(key, lat, lon)
        self._absent = self._left_out()
        poke(self.repo.con, "likely", now_utc_ms())
        return len(rows)

    def _plan_survey(self, place: str, latitude: float, longitude: float) -> None:
        """Have the birds of this part of the world worked out while the station listens, unless
        they are for this place already. The rest aren't listened for (``likely.absent``); until it
        is known which they are, none is left out."""
        key = f"{place},near{NEAR_KM}km{len(places_around(latitude, longitude))}x{len(NEAR_WEEKS)}"
        if self.repo.get_meta("near.key") == key:
            self._survey = None
        elif self._survey is None or self._survey.key != key:
            self._survey = _Survey(key, latitude, longitude, len(self.classifier.labels))

    def _go_on_with_survey(self) -> bool:
        """A little more of it, in a moment with nothing to analyse. Returns whether there is more."""
        survey = self._survey
        if survey is None or self.range_model is None or time.monotonic() < self._survey_at:
            return False
        try:
            survey.go_on(self.range_model, SURVEY_SLICE_S)
            if not survey.done:
                return True
            labels = self.classifier.labels
            near = {labels[i] for i in np.flatnonzero(survey.seen)} - NON_BIRD_CLASSES
            with self.repo.transaction():
                birds = self.repo.replace_near(near)
                self.repo.set_meta("near.key", survey.key)
            self._survey = None
            self.reload_rules()
            log.info(
                "the location model expects %d birds within %d km in some week (%.0f s of work): "
                "the %d others it knows aren't listened for",
                birds,
                NEAR_KM,
                survey.took,
                len(self._absent),
            )
        except sqlite3.Error as exc:  # what was worked out is kept, and written down a little later
            self._survey_at = time.monotonic() + RETRY_S
            log.warning("could not write down which birds are within reach yet: %s", exc)
        except Exception as exc:  # it is a nicety: every bird is listened for without it
            self._survey = None
            log.warning("could not work out which birds are within reach: %s", exc)
        return False

    def _standing(self) -> Standing:
        """Which birds are on the list, which are known here, which their owner has said are never
        here, and which unlikely ones they have said yes to; looked up again every few minutes. A
        bird that has come to be any of these since the last look has what was held back of it
        counted now. And one its owner has had a word on since (never here, or a yes to it after
        all) has what was heard of it in between, settled by the old word, settled by the new."""
        now = time.monotonic()
        if self._standing_cache is None or now - self._standing_cache[0] > STANDING_TTL_S:
            evidence = {"min_hits": self.config.min_hits, "single_hit_conf": self.config.single_hit_conf}
            today = from_utc_ms(now_utc_ms(), self.tz).date()  # (a yes to an unlikely bird has a season)
            fresh = species_standing(self.repo.con, today=today, **evidence)
            if self._standing_cache is not None:
                before = self._standing_cache[1]
                moved = (
                    (fresh.established - before.established)
                    | (fresh.allowed - before.allowed)
                    | (fresh.listed ^ before.listed)
                    | (fresh.doubted ^ before.doubted)
                )
                for species_id in moved:
                    self._count_what_waited(species_id)
            self._standing_cache = (now, fresh)
        return self._standing_cache[1]

    def _count_what_waited(self, species_id: int) -> None:
        """Settle what was heard of a bird before by how it stands now."""
        try:
            self.repo.resettle(
                species_id,
                self.config.min_conf,
                min_hits=self.config.min_hits,
                single_hit_conf=self.config.single_hit_conf,
            )
        except Exception as exc:  # never let it stop listening: the next answer settles it
            log.error("could not count what was held back of species %s: %s", species_id, exc)

    def keeping_recordings(self) -> bool:
        """Whether there is room to keep a new recording (looked up every half minute)."""
        if self.free_bytes is None:
            return True
        now = time.monotonic()
        if self._space is not None and now - self._space[0] < SPACE_CHECK_S:
            return self._space[2]
        try:
            free = int(self.free_bytes())
        except OSError:
            self._space = (now, None, True)  # can't tell: carry on as before
            return True
        floor = HARD_FLOOR_BYTES
        store = self.settings.storage if self.settings is not None else None
        if store is not None and store.when_full == "stop":
            floor = max(floor, int(store.min_free_gb * 1024**3))
        keeping = free >= floor
        if self._space is None or self._space[2] != keeping:
            if keeping:
                log.info("there is room again: keeping recordings (%.1f GB free)", free / 1e9)
            else:
                log.warning(
                    "only %.1f GB free: not keeping new recordings until there is more room "
                    "(detections carry on)",
                    free / 1e9,
                )
        self._space = (now, free, keeping)
        return keeping

    def _store_sound(self, ev: DetectedEvent, source_id: int, report: AnalysisReport | None) -> int | None:
        """Note a sound that isn't a bird in its own log. Never a voice, and only one heard clearly
        (twice, or once strongly: the same bar a bird has to clear)."""
        if ev.sci_name in HUMAN_CLASSES or ev.status != "confirmed":
            return None
        try:
            sound_id = self.repo.add_other_sound(
                ev.sci_name,
                source_id=source_id,
                start_ms=ev.start_ms,
                end_ms=ev.end_ms,
                stamp=local_stamp(ev.start_ms, self.tz),
                max_conf=ev.max_conf,
                hits=ev.hits,
            )
        except Exception as exc:  # the log of other sounds is a nicety: never let it stop listening
            log.error("could not note a %s: %s", ev.sci_name, exc)
            return None
        if report is not None:
            report.other_sounds += 1
        self._keep_sound_recording(sound_id, ev)
        return sound_id

    def _keep_sound_recording(self, sound_id: int, ev: DetectedEvent) -> None:
        """Keep the sound's recording if it is among the clearest few of its kind this hour (the
        one it pushes out goes), so that a day's other sounds can be listened to without an engine
        that runs all afternoon filling the disk."""
        if ev.clip is None or self.clips is None or not self.keeping_recordings():
            return
        stamp = local_stamp(ev.start_ms, self.tz)
        try:
            kept = self.repo.sound_recordings_in_hour(ev.sci_name, stamp.local_date, stamp.local_hour)
            if len(kept) >= SOUND_RECORDINGS_AN_HOUR:
                faintest_id, faintest_conf, path = kept[0]
                if ev.max_conf <= faintest_conf:
                    return
                self.repo.forget_sound_recordings([faintest_id])
                self.clips.remove(path)
            rel, codec, size, duration = self.clips.save_sound(
                sound_id, stamp.local_date, ev.clip, ev.sample_rate
            )
            self.repo.set_sound_recording(sound_id, rel, codec=codec, duration_ms=duration, size_bytes=size)
        except Exception as exc:  # a recording that couldn't be kept never loses the note of the sound
            log.error("could not keep the recording of a %s: %s", ev.sci_name, exc)

    def _store(
        self, ev: DetectedEvent, source_id: int, origin: str, report: AnalysisReport | None
    ) -> int | None:
        if ev.kind != "bird":
            return self._store_sound(ev, source_id, report)
        species_id = self.repo.ensure_species(ev.sci_name, self.names.get(ev.sci_name))
        stamp = local_stamp(ev.start_ms, self.tz)
        standing = self._standing()
        status, flags = settle(ev.status, tuple(ev.flags), species_id, standing, strong=ev.strong)
        keep = ev.clip is not None and self.clips is not None and self.keeping_recordings()
        has_clip = False
        # The detection and its recording arrive together, so whoever reads the database (alerts,
        # the upload to BirdWeather, Review) never finds a detection whose recording is still to come.
        with self.repo.transaction():
            event_id = self.repo.insert_event(
                species_id=species_id,
                source_id=source_id,
                model_id=self.model_id,
                start_ms=ev.start_ms,
                end_ms=ev.end_ms,
                stamp=stamp,
                max_conf=ev.max_conf,
                mean_conf=ev.mean_conf,
                hits=ev.hits,
                best_offset_ms=ev.best_start_ms - ev.start_ms,
                status=status,
                flags=flags,
                origin=origin,
            )
            if keep:
                try:
                    rel, codec, size, duration = self.clips.save(
                        event_id, stamp.local_date, ev.clip, ev.sample_rate
                    )
                    self.repo.add_clip(
                        event_id,
                        rel,
                        codec=codec,
                        sample_rate=ev.sample_rate,
                        duration_ms=duration,
                        size_bytes=size,
                        start_offset_ms=(ev.clip_start_ms or ev.start_ms) - ev.start_ms,
                    )
                    has_clip = True
                except Exception as exc:  # a failed clip never loses the detection
                    log.error("could not save clip for event %s: %s", event_id, exc)
        if status == "confirmed" and species_id not in standing.listed and not set(flags) & set(MARKS):
            # Heard while it is likely here: on the list from now, with what waited of it before.
            standing.listed.add(species_id)
            self._count_what_waited(species_id)
        if report is not None:
            report.events += 1
            report.confirmed += status == "confirmed"
            report.unconfirmed += status == "unconfirmed"
            report.clips += has_clip
            report.event_ids.append(event_id)
        self.bus.publish(
            {
                "type": "detection",
                "event_id": event_id,
                "sci_name": ev.sci_name,
                "common_name": self.names.get(ev.sci_name, ev.sci_name),
                "start_utc_ms": ev.start_ms,
                "max_conf": ev.max_conf,
                "status": status,
            }
        )
        return event_id

    def analyze(
        self, source: AudioSource, start_utc_ms: int, *, origin: str = "file", block_seconds: float = 1.0
    ) -> AnalysisReport:
        """Analyse a finite source (a recording) as fast as possible."""
        began = time.perf_counter()
        report = AnalysisReport()
        source_id = self.repo.ensure_source(source.name, source.kind, source.describe())
        stream = _Stream(self, source, source_id)
        stream.anchors = [(0, start_utc_ms)]
        window = self.classifier.info.window_samples
        block = max(1, round(block_seconds * stream.rate))
        source.open()
        try:
            while (samples := source.read(block)) is not None:
                stream.ring.write(samples)
                for start in stream.windower.ready(stream.ring.end):
                    self._process(stream, start, stream.ring.read(start, start + window), origin, report)
            tail = stream.windower.tail(stream.ring.end, round(self.config.tail_min_seconds * stream.rate))
            if tail is not None:
                self._process(stream, tail, stream.ring.read(tail, stream.ring.end), origin, report)
            for ev in stream.detector.flush():
                self._store(ev, source_id, origin, report)
            self._flush_listening()
        finally:
            source.close()
        report.audio_seconds = stream.ring.end / stream.rate
        report.windows = stream.detector.stats["windows"]
        report.speech_windows = stream.detector.stats["speech_windows"]
        report.suppressed_hits = stream.detector.stats["suppressed_hits"]
        report.elapsed_seconds = time.perf_counter() - began
        return report

    # -- live -----------------------------------------------------------------------

    def run_live(
        self,
        sources: list[AudioSource],
        stop: threading.Event,
        *,
        heartbeat_seconds: float = 10.0,
        rules_seconds: float = 60.0,
    ) -> None:
        """Capture and analyse until ``stop`` is set. Sources restart themselves with backoff."""
        try:
            self.refresh_expected()
        except Exception as exc:  # expectations are a nicety; never let them stop listening
            log.warning("could not store the location model's expectations: %s", exc)
        self._run_stop = stop
        self._streams = [self._start_stream(s) for s in sources]
        if self.settings is not None:
            from .runtime import not_listening

            self._idle = not_listening(self.settings)
        self._restart_seen = self._restart_asked()
        next_beat = next_rules = next_watch = time.monotonic()
        try:
            while not stop.is_set():
                worked = self._listen_once()
                now = time.monotonic()
                if self._unsaved and now >= self._retry_at:
                    self._save_waiting()
                    now = time.monotonic()
                if now >= next_beat:
                    self._heartbeat()
                    next_beat = now + heartbeat_seconds
                if now >= next_rules:
                    self.reload_rules()
                    next_rules = now + rules_seconds
                if now >= next_watch:
                    self._check_settings()
                    self._check_listening()
                    if self._rules_changed():
                        self.reload_rules()
                        next_rules = now + rules_seconds
                    next_watch = now + WATCH_S
                if not worked:
                    self._go_on_with_survey()
                    stop.wait(0.05)
        finally:
            # Stop capturing, then finish analysing what is already buffered so a bird singing
            # at the moment of a restart or shutdown is still recorded.
            for st in self._streams:
                st.stop.set()
            for st in self._streams:
                if st.thread is not None:
                    st.thread.join(timeout=5)
            self._finish(self._streams)
            self._save_waiting()  # (once more: what still can't be saved now is lost with the engine)
            self._flush_listening()
            self._heartbeat(stopped=True)

    def _start_stream(self, source: AudioSource) -> _Stream:
        source_id = self.repo.ensure_source(source.name, source.kind, source.describe())
        st = _Stream(self, source, source_id, self._one_joiner())
        st.thread = threading.Thread(
            target=self._capture, args=(st,), name=f"capture-{source.name}", daemon=True
        )
        st.thread.start()
        return st

    def _one_joiner(self) -> Joiner | None:
        """Where the station's sources are put together (None: each is counted apart)."""
        if not self.config.count_together:
            return None
        if self._joiner is None:
            self._joiner = Joiner(self.config)
        return self._joiner

    def _listen_once(self) -> bool:
        """Analyse a window from each source that has one. Returns whether any had."""
        for st in self._streams:
            st.detector.listening = st.state == "running"  # (one that has stopped isn't waited for)
        return self._a_window_of_each(self._streams)

    def _a_window_of_each(self, streams: list[_Stream]) -> bool:
        """(In turn, so that none gets far ahead of the others: they are put together.)"""
        worked = False
        for st in streams:
            if (found := st.next_window()) is not None:
                self._process(st, *found, "live")
                worked = True
        return worked

    def _finish(self, streams: list[_Stream]) -> None:
        """Analyse what's left in the buffers of sources that stopped, and store their last events.
        A computer that is far behind doesn't keep whoever stopped it waiting for all of it."""
        until = time.monotonic() + FINISH_S
        try:
            while time.monotonic() < until and self._a_window_of_each(streams):
                pass
        except Exception as exc:
            log.error("could not finish the sound that was left: %s", exc)
        self._flush(streams)

    def _flush(self, streams: list[_Stream]) -> None:
        """Finish and store what these sources have under way."""
        for step in ("wind_up", "flush"):
            for st in streams:
                for ev in getattr(st.detector, step)():
                    self._keep(ev, ev.source)

    def _stop_stream(self, st: _Stream) -> None:
        st.stop.set()
        st.source.close()  # a capture tool waiting for audio lets go at once
        if st.thread is not None:
            st.thread.join(timeout=5)
        self._finish([st])

    def _capture(self, st: _Stream) -> None:
        block = st.rate // 4
        backoff = 1.0
        stop = st.stop
        run = self._run_stop  # the whole station stopping ends every capture at once

        def halted() -> bool:
            return stop.is_set() or (run is not None and run.is_set())

        while not halted():
            try:
                st.source.open()
                st.state, st.message = "running", ""
                opened = True
                while not halted():
                    samples = st.source.read(block)
                    if samples is None:
                        raise SourceError("stream ended")
                    arrived_ms = now_utc_ms()
                    now = arrived_ms - st.source.delay_ms  # when the sound was made, not when it arrived
                    arrived_at = st.ring.end
                    # (The time the computer has been running goes on evenly when its clock is changed.)
                    ahead = arrived_ms - time.monotonic() * 1000
                    if st.clock_ahead is not None and abs(ahead - st.clock_ahead) > CLOCK_STEP_MS:
                        log.info("the clock was changed by %.0f s", (ahead - st.clock_ahead) / 1000)
                        st.clock_changes.append(arrived_at)
                    st.clock_ahead = ahead
                    if opened:
                        # Start a new time anchor after every (re)open; never glue across a restart.
                        st.anchor(arrived_at, now - round(len(samples) * 1000 / st.rate))
                        st.breaks.append(arrived_at)
                        opened = False
                    elif abs(st.clock(arrived_at + len(samples)) - now) > 1500:
                        st.anchor(arrived_at, now - round(len(samples) * 1000 / st.rate))
                    st.ring.write(samples)
                    st.listen_for_silence(samples)
                    st.last_audio_ms = arrived_ms
                    backoff = 1.0
            except Exception as exc:
                if halted():
                    break
                st.state, st.message = "error", redact(str(exc))  # never a stream's password
                st.restarts += 1
                log.warning("%s: %s (retrying in %.0f s)", st.source.name, st.message, backoff)
            finally:
                st.source.close()
            stop.wait(backoff)
            backoff = min(60.0, backoff * 2)
        st.state = "stopped"

    def _restart_asked(self) -> str | None:
        try:
            return self.repo.get_meta(RESTART_KEY)
        except Exception:  # the database busy for a moment: look again at the next tick
            return self._restart_seen

    def _check_listening(self) -> None:
        """Start or stop capturing when a pause begins or runs out by itself, and start every source
        afresh when the app asks for it (Station → Restart listening)."""
        if self.settings is None:
            return
        from .runtime import not_listening

        asked = self._restart_asked()
        restart = asked != self._restart_seen
        self._restart_seen = asked
        if restart or not_listening(self.settings) != self._idle:
            if restart:
                log.info("restarting every microphone and stream, as asked")
            self._apply_sources(self.settings, restart_all=restart)
            self._heartbeat()

    def _apply_sources(self, settings: Settings, *, restart_all: bool = False) -> None:
        """Capture what ``settings`` say to: sources that changed (or all, with ``restart_all``)
        start again, the others keep listening, and none run while listening is paused."""
        from .runtime import live_sources, not_listening

        wanted = {
            src.name: src for src in live_sources(settings, self.classifier.info.sample_rate, self.secrets)
        }
        keep = []
        for st in self._streams:
            same = st.key is not None and st.key == getattr(wanted.get(st.source.name), "settings_key", None)
            if same and not restart_all:
                keep.append(st)
                wanted.pop(st.source.name)
            else:
                self._stop_stream(st)
        if not keep:
            self._joiner = None  # (another model has other birds: its sources begin afresh)
        self._streams = keep + [self._start_stream(src) for src in wanted.values()]
        self._idle = not_listening(settings)

    def live_sources(self) -> list[LiveSource]:
        """The sources currently capturing, empty until ``run_live`` has started."""
        return [
            LiveSource(
                st.source.name,
                st.rate,
                st.ring,
                st.clock,
                *((st.source.device, st.source.opened) if st.state == "running" else ()),
            )
            for st in self._streams
        ]

    def status(self) -> dict:
        infer = self._infer_ms
        return {
            "started_utc_ms": self._started_ms,
            "updated_utc_ms": now_utc_ms(),
            "model": {
                "name": self.classifier.info.name,
                "version": self.classifier.info.version,
                # (BirdNET+ V3.0 comes whole or as a light build: the app says which is listening.)
                "size": self.classifier.info.params.get("size"),
            },
            "inference_ms": round(sum(infer) / len(infer), 1) if infer else None,
            "sources": [st.describe() for st in self._streams],
            # Not capturing on purpose: on hold from the app (until when), or every source turned off.
            "paused": {
                "by": self._idle,
                "until_utc_ms": self.settings.pause.until_utc_ms
                if self._idle == "pause" and self.settings is not None and self.settings.pause is not None
                else None,
            }
            if self._idle
            else None,
            # Whether new recordings are being kept (not while the disk is short of room).
            "recordings": {
                "keeping": self._space[2] if self._space is not None else True,
                "free_bytes": self._space[1] if self._space is not None else None,
            },
            "rules": {"only": len(self._only), "never": len(self._never)},
            "unsaved": len(self._unsaved),  # detections waiting for the database (none, as a rule)
            "settings_revision": self.applied_revision,
            "settings_error": self.settings_error,
        }

    # -- settings changes ----------------------------------------------------------------

    def _settings_stamp(self) -> tuple[float, float]:
        if self.data is None:
            return (0.0, 0.0)
        try:
            settings = self.data.settings_path.stat().st_mtime
        except FileNotFoundError:
            settings = 0.0
        return (settings, self.secrets.mtime() if self.secrets is not None else 0.0)

    def _check_settings(self) -> None:
        """Apply the settings if either file changed since last time. A file's time only moves with
        the system clock's tick (as coarse as 16 ms on Windows), so a second save in the same tick
        looks unchanged: while the file is fresh, its revision is compared as well. (Fresh either
        side of now: a file's time can run a few milliseconds ahead of the clock that reads it.)"""
        if self.data is None or self.settings is None:
            return
        stamp = self._settings_stamp()
        fresh = abs(time.time() - stamp[0]) < FRESH_S
        if stamp == self._watched and not fresh:
            return
        secrets_changed = stamp[1] != self._watched[1]
        unchanged = stamp == self._watched
        self._watched = stamp
        try:
            new = self.data.load()
        except Exception as exc:  # a half-written or hand-broken file: keep going as we are
            self.settings_error = f"Couldn't read the settings: {exc}"
            log.warning("%s", self.settings_error)
            return
        if unchanged and new.revision == self.applied_revision:
            return
        self.reload(new, secrets_changed=secrets_changed)

    def reload(self, new: Settings, *, secrets_changed: bool = False) -> list[str]:
        """Apply ``new`` settings over the current ones; returns what it changed (see ``config.plan``)."""
        from .runtime import detector_config, load_detection, location_model

        old = self.settings or new
        effects = plan(old, new, secrets_changed=secrets_changed)
        self.settings_error = None
        if "location" in effects:
            self.tz = zone(new.location.timezone)
            self.location = new.location
            for st in self._streams:
                st.local_date = None  # how likely each bird is here is worked out for the new place
            if self.range_model is None and self.data is not None and "model" not in effects:
                self.range_model = location_model(new, self.data, self.classifier)  # (it has a place now)
            try:
                self.refresh_expected()
            except Exception as exc:
                log.warning("could not store the location model's expectations: %s", exc)
        if "clips" in effects and self.clips is not None and self.data is not None:
            self.clips = ClipStore(self.data.clips, new.storage.clip_codec)
        restart_all = False
        if "model" in effects and self.data is not None:
            try:
                classifier, names, range_model = load_detection(new, self.data)
            except Exception as exc:
                self.settings_error = f"Kept the previous model: {redact(str(exc))}"
                log.warning("%s", self.settings_error)
            else:
                self.classifier, self.names, self.range_model = classifier, names, range_model
                self.model_id = self.repo.ensure_model(classifier.info)
                restart_all = True
                try:
                    self.refresh_expected()  # another model names other birds
                except Exception as exc:
                    log.warning("could not store the location model's expectations: %s", exc)
        elif "names" in effects and new.detection.model != "fake" and self.data is not None:
            from .models.labels import common_names

            try:
                self.names = common_names(
                    new.detection.model, self.data.model_dir(new), new.detection.language
                )
            except Exception as exc:
                self.settings_error = f"Kept the bird names as they were: {exc}"
            else:
                renamed = self.repo.rename_species(self.names)  # birds heard before the change too
                log.info("bird names now in %s: %d renamed", new.detection.language, renamed)
        if "detector" in effects or restart_all:
            self.config = detector_config(new)
            self._joiner = None  # (what is under way is finished by the settings it began with)
            if not restart_all:
                self._flush(self._streams)
                for st in self._streams:
                    self._fresh_detector(st)
        if "sources" in effects or restart_all:
            self._apply_sources(new, restart_all=restart_all)
        if new.detailed_logs != old.detailed_logs:
            from . import logs

            logs.set_detailed(new.detailed_logs)  # for a station whose engine runs on its own
        self.settings = new
        if {"lines", "leaves_out", "location"} & set(effects):
            # Where the lines are drawn, and which birds are left out for never being expected
            # here: read again, and every stream's listener told.
            self.reload_rules()
        self._space = None  # how much room recordings need may have changed: look again
        self.applied_revision = new.revision
        log.info("settings revision %s applied (%s)", new.revision, ", ".join(effects) or "nothing to change")
        self._heartbeat()
        return effects

    def _fresh_detector(self, st: _Stream) -> None:
        """New thresholds for a stream, whose events were finished just now: carry on from here."""
        st.detector = Detector(
            self.classifier,
            self.config,
            clock=st.clock,
            audio=st.audio,
            species=self.species_filter(st.detector.species.chances),
            key=st.source_id,
            joiner=self._one_joiner(),
        )
        st.catching_up = False
        st.windower = Windower(self.classifier.info.window_samples, round(self.config.hop_seconds * st.rate))
        st.windower.skip_to(st.ring.end)

    def _heartbeat(self, stopped: bool = False) -> None:
        self._flush_listening()
        status = self.status()
        status["running"] = not stopped
        try:
            self.repo.set_meta("engine.status", json.dumps(status))
        except Exception as exc:
            log.error("could not write heartbeat: %s", exc)
