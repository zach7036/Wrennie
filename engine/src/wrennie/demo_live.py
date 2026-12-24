"""A simulated microphone for the demo station, so the Live page works without hardware.

It plays the demo species' synthesized songs in real time over a soft outdoor hiss. Under
each song runs a faint marker tone between 18 and 21.5 kHz: above anything the app draws
and above what most adults can hear. The demo classifier listens for those markers, and
everything after it is the real pipeline: windows, events, clips, the database and the
live feed.
"""

from __future__ import annotations

import time
from collections.abc import Callable

import numpy as np

from .audio.sources import AudioSource
from .demo import PROFILES
from .models.fake import FakeClassifier
from .songs import SPECIES_PATTERN, render_song
from .timeutil import from_utc_ms, now_utc_ms, zone

RATE = 48000
SINGERS = [p for p in PROFILES if p.sci in SPECIES_PATTERN]
MARKERS = {p.sci: 18000.0 + 250.0 * i for i, p in enumerate(SINGERS)}
NAMES = {p.sci: p.common for p in PROFILES}


def demo_classifier() -> FakeClassifier:
    """The classifier that hears the simulated microphone's markers."""
    return FakeClassifier(tones=MARKERS, sample_rate=RATE)


class SynthMicrophone(AudioSource):
    """Real-time synthetic birdsong: a visit every ``mean_gap_seconds`` on average."""

    kind = "demo"
    live = True

    def __init__(
        self,
        name: str = "Demo microphone",
        sample_rate: int = RATE,
        *,
        timezone: str = "UTC",
        mean_gap_seconds: float = 10.0,
        seed: int | None = None,
        realtime: bool = True,
        clock: Callable[[], int] = now_utc_ms,
    ) -> None:
        super().__init__(name, sample_rate)
        self._rng = np.random.default_rng(seed)
        self._clock = clock  # which birds sing depends on the hour
        self._tz = zone(timezone)
        self._gap = mean_gap_seconds
        self._realtime = realtime
        self._pos = 0
        self._began = 0.0
        self._next = 0
        self._active: list[tuple[int, np.ndarray]] = []

    def open(self) -> None:
        self._began = time.monotonic()
        self._pos = 0
        self._next = round(self._rng.uniform(1.0, 4.0) * self.sample_rate)
        self._active = []

    def read(self, frames: int) -> np.ndarray:
        if self._realtime:
            wait = self._began + (self._pos + frames) / self.sample_rate - time.monotonic()
            if wait > 0:
                time.sleep(wait)
        block = (0.002 * self._rng.standard_normal(frames)).astype(np.float32)
        end = self._pos + frames
        while self._next < end:
            visit = self._visit()
            self._active.append((self._next, visit))
            self._next += len(visit) + round(self._rng.exponential(self._gap) * self.sample_rate)
        still = []
        for start, audio in self._active:
            a, b = max(start, self._pos), min(start + len(audio), end)
            if b > a:
                block[a - self._pos : b - self._pos] += audio[a - start : b - start]
            if start + len(audio) > end:
                still.append((start, audio))
        self._active = still
        self._pos = end
        return block

    def _visit(self) -> np.ndarray:
        """One bird singing one to three times, each song over its marker tone."""
        hour = from_utc_ms(self._clock(), self._tz).hour
        night = hour >= 21 or hour < 5
        pool = [p for p in SINGERS if p.night == night] or SINGERS
        weights = np.array([p.presence for p in pool])
        bird = pool[int(self._rng.choice(len(pool), p=weights / weights.sum()))]
        loudness = float(self._rng.uniform(0.3, 1.0))
        marker = float(self._rng.uniform(0.0016, 0.0036))  # sets how sure the demo model is (about 0.65-0.98)
        parts = []
        for _ in range(int(self._rng.integers(1, 4))):
            song = render_song(
                SPECIES_PATTERN[bird.sci],
                self.sample_rate,
                pad_seconds=0.3,
                seed=int(self._rng.integers(1 << 30)),
            )
            t = np.arange(len(song)) / self.sample_rate
            fade = np.minimum(1.0, np.minimum(t, t[::-1]) / 0.05)
            parts.append(
                (song * loudness + marker * fade * np.sin(2 * np.pi * MARKERS[bird.sci] * t)).astype(
                    np.float32
                )
            )
            parts.append(np.zeros(round(self._rng.uniform(0.6, 2.5) * self.sample_rate), dtype=np.float32))
        return np.concatenate(parts)
