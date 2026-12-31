"""What the microphones of one station hear, put together.

Two microphones in one yard hear many of the same birds. Counted apart, each of those songs would be
two detections. So the station is taken for one listener with several ears: the hits of all its
microphones and streams go through one ``EventBuilder`` in the order they were made, a bird is one
detection however many of them heard it, and its recording is the clearest any of them has.

They don't hear in step. A camera's sound can arrive half a minute late (its detections are dated
back by as much), and one can fall silent. A hit waits until every microphone that is listening has
got as far as its moment, but never for one that is more than ``WAIT_MS`` behind the others.

A station with one microphone, or one told to count each apart, has a joiner for each: then nothing
waits, and a detection is what that microphone heard.
"""

from __future__ import annotations

import heapq
from itertools import count
from typing import TYPE_CHECKING

from .events import EventBuilder

if TYPE_CHECKING:
    from .pipeline import DetectedEvent, Detector, DetectorConfig, _Window

WAIT_MS = 75_000  # (a stream may be set to run up to a minute behind)
EVER = 1 << 62  # later than any moment there is


class Joiner:
    def __init__(self, config: DetectorConfig) -> None:
        self.builder = EventBuilder(
            round(config.gap_seconds * 1000),
            config.min_hits,
            config.single_hit_conf,
            round(config.longest_seconds * 1000),
        )
        self.members: dict[int, Detector] = {}
        self._waiting: list[tuple] = []  # hits by when they were made, soonest first
        self._order = count()

    def join(self, detector: Detector) -> None:
        self.members[detector.key] = detector

    def leave(self, detector: Detector) -> list[DetectedEvent]:
        """A microphone stops listening, or listens differently from now on. What is under way is
        finished first, while the sound of it is still there."""
        out = self.finish()
        if self.members.get(detector.key) is detector:
            del self.members[detector.key]
        return out

    def hear(self, detector: Detector, window: _Window) -> None:
        """Take in a window's birds."""
        for idx, conf in window.hits:
            entry = (window.start_ms, next(self._order), detector, window, idx, conf)
            heapq.heappush(self._waiting, entry)

    def settle(self) -> list[DetectedEvent]:
        """Put together what every microphone has got past; returns the detections that are over."""
        return self._settle(self._passed())

    def finish(self) -> list[DetectedEvent]:
        """Put together all there is, and end every detection."""
        out = self._settle(EVER)
        return out + [self._finished(ev) for ev in self.builder.close_all()]

    def _passed(self) -> int:
        """The moment every microphone has got to: none will hear anything earlier any more."""
        at = [d.next_ms for d in self.members.values() if d.listening and d.next_ms is not None]
        if not at:
            return EVER
        newest = max(at)
        return min(ms for ms in at if ms >= newest - WAIT_MS)

    def _settle(self, now_ms: int) -> list[DetectedEvent]:
        out: list[DetectedEvent] = []
        while self._waiting and self._waiting[0][0] <= now_ms:
            _, _, detector, window, idx, conf = heapq.heappop(self._waiting)
            earlier = self.builder.add(
                idx,
                window.start_ms,
                window.end_ms,
                conf,
                mark=detector.species.mark(idx),
                source=detector.key,
            )
            # An earlier event of this bird that this hit closed is finished first, while the clip it
            # is still owed is its own.
            out += [self._finished(ev) for ev in earlier]
            if self.builder.best(idx) == (detector.key, window.start_ms):  # the clearest so far
                detector.want_clip(idx, window)
        return out + [self._finished(ev) for ev in self.builder.close_due(now_ms)]

    def _finished(self, ev) -> DetectedEvent:
        """A detection that is over, with the recording from whichever microphone heard it best."""
        owner = self.members.get(ev.best_source) or next(iter(self.members.values()))
        return owner.finished(ev)
