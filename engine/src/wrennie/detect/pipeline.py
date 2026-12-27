"""Score windows, apply the privacy gate and species rules, and build events.

Each window is held back by one step before its hits are committed, so that its
neighbours' speech flags are known: a window is dropped if it, or the window on either
side, contains human speech.

A clip is the event's clearest window with some sound before and after it. It is cut only
once every window it reaches into has been scored, and is cut short of any window a voice
was heard in, so no saved audio comes from a moment speech was detected, however long the
clip is asked to be. An event that closes before then (or at shutdown) gets what has been
scored that far, never audio a window has still to hear. An event whose clearest window has a
voice reaching into it (possible where windows start less than half a window apart: then more
than its two neighbours overlap it) still counts, and that window isn't kept.

What a voice scores is taken as the model gave it. The station's sensitivity bends every score,
for the birds' sake, and mustn't turn the voice filter down (or up) with them.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass

import numpy as np

from ..likely import Lines, mark
from ..models.base import HUMAN_CLASSES, NON_BIRD_CLASSES, Classifier, sharpen
from .events import ClosedEvent, EventBuilder


@dataclass(frozen=True)
class DetectorConfig:
    min_conf: float = 0.7
    hop_seconds: float = 1.5
    gap_seconds: float = 10.0
    min_hits: int = 2
    single_hit_conf: float = 0.85
    privacy_threshold: float = 0.1
    # How long a kept recording is: the clearest window with the same again before and after, as
    # far as this allows (6 seconds: a three-second window with a second and a half either side).
    clip_seconds: float = 6.0
    tail_min_seconds: float = 1.5
    # Note sounds that aren't birds (dogs, engines, sirens) as events of their own kind.
    other_sounds: bool = False


class SpeciesFilter:
    """Which classes can become detections, from what score, and how likely each is here this week.

    ``never`` birds are not counted at all. With ``only`` given, the station listens for those
    birds alone. ``chances`` is how likely each class is (``models.base.LocationModel``; None while
    the station doesn't know), and ``lines`` where the station draws its two lines through them;
    ``always`` (and ``only``) birds count however unlikely they are. ``thresholds`` gives a bird its
    own score to count from, in place of the station's. ``absent`` birds (``likely.absent``: the
    location model never expects them here) are not listened for at all, unless they are on
    ``always`` or ``only``.
    """

    def __init__(
        self,
        labels: list[str],
        never: Iterable[str] = (),
        always: Iterable[str] = (),
        chances: np.ndarray | None = None,
        *,
        lines: Lines = (0.5, 0.1),
        only: Iterable[str] = (),
        thresholds: dict[str, float] | None = None,
        other_sounds: bool = False,
        absent: Iterable[str] = (),
    ) -> None:
        self.labels = labels
        never_set, only_set = set(never), set(only)
        self.always = set(always) | only_set
        left_out = set(absent) - self.always
        self.candidates = np.array(
            [
                i
                for i, lab in enumerate(labels)
                if lab not in NON_BIRD_CLASSES
                and lab not in never_set
                and lab not in left_out
                and (not only_set or lab in only_set)
            ],
            dtype=int,
        )
        self.human = np.array([i for i, lab in enumerate(labels) if lab in HUMAN_CLASSES], dtype=int)
        self.others = np.array(
            [i for i, lab in enumerate(labels) if lab in NON_BIRD_CLASSES and lab not in HUMAN_CLASSES]
            if other_sounds
            else [],
            dtype=int,
        )
        self.thresholds = dict(thresholds or {})
        self.chances = chances
        self.lines = lines
        self._floors: tuple[float, np.ndarray] | None = None

    def floors(self, default: float) -> np.ndarray:
        """The score each candidate counts from: its own, or the station's."""
        if self._floors is None or self._floors[0] != default:
            values = np.full(len(self.candidates), default, dtype=np.float32)
            if self.thresholds:
                for k, i in enumerate(self.candidates):
                    own = self.thresholds.get(self.labels[i])
                    if own is not None:
                        values[k] = own
            self._floors = (default, values)
        return self._floors[1]

    def mark(self, idx: int) -> str:
        """The mark a detection of this class gets now ("" for a bird that is likely here)."""
        if self.chances is None or self.labels[idx] in self.always:
            return ""
        return mark(float(self.chances[idx]), self.lines)


@dataclass(frozen=True)
class DetectedEvent:
    """A finished event, ready to store."""

    sci_name: str
    start_ms: int
    end_ms: int
    hits: int
    max_conf: float
    mean_conf: float
    best_start_ms: int
    status: str
    flags: tuple[str, ...]
    clip: np.ndarray | None
    clip_start_ms: int | None
    sample_rate: int
    kind: str = "bird"  # or "other": a sound that isn't a bird (never stored among the birds)
    strong: bool = False  # clear by itself, whether or not the location model expects the bird


@dataclass
class _Window:
    start_sample: int
    end_sample: int
    start_ms: int
    end_ms: int
    hits: list[tuple[int, float]]
    speech: bool
    others: list[tuple[int, float]]


@dataclass
class _Want:
    """A longer clip to cut once the windows it reaches into have been scored."""

    best_start_ms: int
    best_start: int  # the best window, in samples
    best_end: int
    start: int  # the range asked for
    stop: int


class Detector:
    def __init__(
        self,
        classifier: Classifier,
        config: DetectorConfig,
        *,
        clock: Callable[[int], int],
        audio: Callable[[int, int], np.ndarray | None],
        species: SpeciesFilter | None = None,
    ) -> None:
        self.classifier = classifier
        self.config = config
        self.rate = classifier.info.sample_rate
        self.window_samples = classifier.info.window_samples
        self.slope = float(classifier.info.params.get("slope") or 1.0)  # the sensitivity its scores have
        self.hop_samples = max(1, round(config.hop_seconds * self.rate))
        # Around the best window: as much before and after as the asked-for length leaves.
        extra = max(0.0, config.clip_seconds - self.window_samples / self.rate)
        self.pre = self.post = round(extra / 2 * self.rate)
        self.clock = clock
        self.audio = audio
        self.species = species or SpeciesFilter(classifier.labels, other_sounds=config.other_sounds)
        self.builder = EventBuilder(round(config.gap_seconds * 1000), config.min_hits, config.single_hit_conf)
        self.other_builder = EventBuilder(
            round(config.gap_seconds * 1000), config.min_hits, config.single_hit_conf
        )
        self._pending: _Window | None = None
        self._prev_speech = False
        self._speech: deque[tuple[int, int]] = deque(maxlen=64)  # windows a voice was heard in
        self._first_scored: int | None = None
        self._scored_until = 0  # the end of the newest window scored
        self._wants: dict[int, _Want] = {}  # clips still to cut, by class
        self._other_wants: dict[int, _Want] = {}  # the same, for sounds that aren't birds
        self.stats = {"windows": 0, "speech_windows": 0, "suppressed_hits": 0}

    def push(self, start_sample: int, samples: np.ndarray) -> list[DetectedEvent]:
        """Score one window starting at ``start_sample``; return any events that finished."""
        if len(samples) < self.window_samples:
            padded = np.zeros(self.window_samples, dtype=np.float32)
            padded[: len(samples)] = samples
            samples = padded
        scores = self.classifier.scores(samples[None, :])[0]
        # A voice is heard by its score as the model gave it: no recording has any of this window
        # then. The birds in and beside it are dropped where the voice still scores as much with the
        # station's sensitivity in it, so turning that up never costs a bird that counted before.
        voice, bent = self._voice(scores)
        heard = voice >= self.config.privacy_threshold
        speech = heard and bent >= self.config.privacy_threshold
        cand = self.species.candidates
        hit_idx = cand[scores[cand] >= self.species.floors(self.config.min_conf)]
        others = self.species.others
        other_idx = others[scores[others] >= self.config.min_conf] if len(others) else others
        window = _Window(
            start_sample=start_sample,
            end_sample=start_sample + self.window_samples,
            start_ms=self.clock(start_sample),
            end_ms=self.clock(start_sample + self.window_samples),
            hits=[(int(i), float(scores[i])) for i in hit_idx],
            speech=speech,
            others=[(int(i), float(scores[i])) for i in other_idx],
        )
        if self._first_scored is None:
            self._first_scored = start_sample
        self._scored_until = window.end_sample
        if heard:
            self._speech.append((window.start_sample, window.end_sample))
        self.stats["windows"] += 1
        self.stats["speech_windows"] += int(heard)
        out: list[DetectedEvent] = []
        if self._pending is not None:
            out += self._commit(self._pending, next_speech=speech)
        self._pending = window
        self._serve_wants()
        return out

    def _voice(self, scores: np.ndarray) -> tuple[float, float]:
        """The window's highest score for a voice: as the model gave it, and with the station's
        sensitivity in it. (With the filter switched off, a threshold of 0, there is never one: not
        "every score is a voice".)"""
        if self.config.privacy_threshold <= 0 or not len(self.species.human):
            return -1.0, -1.0
        bent = scores[self.species.human].max()
        return float(sharpen(np.asarray(bent), 1.0 / self.slope)), float(bent)

    def flush(self) -> list[DetectedEvent]:
        """Commit the last window and close every open event (end of stream or shutdown)."""
        out: list[DetectedEvent] = []
        if self._pending is not None:
            out += self._commit(self._pending, next_speech=False)
            self._pending = None
        out += [self._finish(ev) for ev in self.builder.close_all()]
        out += [self._finish(ev, kind="other") for ev in self.other_builder.close_all()]
        return out

    def _commit(self, window: _Window, next_speech: bool) -> list[DetectedEvent]:
        out: list[DetectedEvent] = []
        closed_others: list[DetectedEvent] = []
        if window.speech or self._prev_speech or next_speech:
            self.stats["suppressed_hits"] += len(window.hits)
        else:
            for idx, conf in window.hits:
                earlier = self.builder.add(
                    idx,
                    window.start_ms,
                    window.end_ms,
                    conf,
                    mark=self.species.mark(idx),
                )
                # An earlier event of this bird that this hit closed is finished first, while the
                # clip it is still owed is its own.
                out += [self._finish(ev) for ev in earlier]
                if self.builder.best_start_ms(idx) == window.start_ms:  # the event's clearest so far
                    self._wants[idx] = _Want(
                        best_start_ms=window.start_ms,
                        best_start=window.start_sample,
                        best_end=window.end_sample,
                        start=window.start_sample - self.pre,
                        stop=window.end_sample + self.post,
                    )
            for idx, conf in window.others:
                earlier = self.other_builder.add(idx, window.start_ms, window.end_ms, conf)
                closed_others += [self._finish(ev, kind="other") for ev in earlier]
                if self.other_builder.best_start_ms(idx) == window.start_ms:
                    self._other_wants[idx] = _Want(
                        best_start_ms=window.start_ms,
                        best_start=window.start_sample,
                        best_end=window.end_sample,
                        start=window.start_sample - self.pre,
                        stop=window.end_sample + self.post,
                    )
        self._prev_speech = window.speech
        out += [self._finish(ev) for ev in self.builder.close_due(window.end_ms)]
        closed_others += [
            self._finish(ev, kind="other") for ev in self.other_builder.close_due(window.end_ms)
        ]
        return out + closed_others

    def _serve_wants(self) -> None:
        """Cut the clips whose whole span has now been heard: every window that reaches into it
        has been scored, so any voice in it is known."""
        ready = self._scored_until - self.window_samples + self.hop_samples
        for wants, builder in ((self._wants, self.builder), (self._other_wants, self.other_builder)):
            for idx in [i for i, want in wants.items() if want.stop <= ready]:
                want = wants.pop(idx)
                clip = self._cut(want)
                if clip is not None:
                    builder.replace_clip(idx, want.best_start_ms, *clip)

    def _cut(self, want: _Want) -> tuple[np.ndarray, int] | None:
        """The clip for ``want``: its clearest window with as much around it as was asked for, as
        far as windows have been scored, and short of any window a voice was heard in. None when
        one reaches into the clearest window itself (the event keeps what was cut for it before,
        if anything was), or when the audio has gone."""
        if any(a < want.best_end and b > want.best_start for a, b in self._speech):
            return None
        start = max(want.start, self._first_scored or 0, 0)
        # Only sound every window reaching into it has scored (the newest window's last stretch is
        # still to be heard by the next one), but always the clearest window itself.
        heard = max(want.best_end, self._scored_until - self.window_samples + self.hop_samples)
        stop = min(want.stop, heard)
        for a, b in self._speech:
            if b > start and a < want.best_start:  # a voice before the song: begin after it
                start = max(start, b)
            if a < stop and b > want.best_end:  # a voice after it: end before it
                stop = min(stop, a)
        start, stop = min(start, want.best_start), max(stop, want.best_end)
        samples = self.audio(start, stop)
        if samples is None or len(samples) == 0:
            return None  # the audio has gone
        return samples, self.clock(max(start, 0))

    def _finish(self, ev: ClosedEvent, kind: str = "bird") -> DetectedEvent:
        clip, clip_start_ms = ev.clip, ev.clip_start_ms
        # Closed before its clip could be cut (a short gap, or shutdown): cut it from what has been
        # scored so far.
        wants = self._wants if kind == "bird" else self._other_wants
        want = wants.get(ev.label_idx)
        if want is not None and want.best_start_ms == ev.best_start_ms:
            del wants[ev.label_idx]
            cut = self._cut(want)
            if cut is not None:
                clip, clip_start_ms = cut
        return DetectedEvent(
            sci_name=self.species.labels[ev.label_idx],
            start_ms=ev.start_ms,
            end_ms=ev.end_ms,
            hits=ev.hits,
            max_conf=round(ev.max_conf, 4),
            mean_conf=round(ev.mean_conf, 4),
            best_start_ms=ev.best_start_ms,
            status=ev.status,
            flags=ev.flags,
            clip=clip,
            clip_start_ms=clip_start_ms,
            sample_rate=self.rate,
            kind=kind,
            strong=ev.strong,
        )
