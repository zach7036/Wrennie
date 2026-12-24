"""A deterministic stand-in classifier for development and tests.

Each "species" is a pure tone at a fixed frequency; the score is how far that tone's
band rises above the window's noise floor. Paired with synthetic audio it makes the
whole pipeline testable without the real model.
"""

from __future__ import annotations

import numpy as np

from .base import ModelInfo

DEFAULT_TONES: dict[str, float] = {
    "Cardinalis cardinalis": 2000.0,
    "Thryothorus ludovicianus": 3000.0,
    "Cyanocitta cristata": 4000.0,
    "Zonotrichia albicollis": 5000.0,
    "Baeolophus bicolor": 6000.0,
    "Sitta canadensis": 7000.0,
    "Human vocal": 400.0,
    "Dog": 900.0,
}


class FakeClassifier:
    def __init__(
        self,
        tones: dict[str, float] | None = None,
        sample_rate: int = 48000,
        window_seconds: float = 3.0,
        bandwidth_hz: float = 60.0,
    ) -> None:
        self.tones = dict(tones or DEFAULT_TONES)
        self.labels = list(self.tones)
        self.bandwidth_hz = bandwidth_hz
        self.info = ModelInfo("fake", "1", sample_rate, window_seconds, None, {"tones": self.tones})

    def scores(self, windows: np.ndarray) -> np.ndarray:
        windows = np.atleast_2d(np.asarray(windows, dtype=np.float32))
        n = windows.shape[1]
        spectrum = np.abs(np.fft.rfft(windows * np.hanning(n)[None, :], axis=1)) ** 2
        freqs = np.fft.rfftfreq(n, 1.0 / self.info.sample_rate)
        floor = np.median(spectrum, axis=1) + 1e-20
        out = np.empty((windows.shape[0], len(self.labels)), dtype=np.float32)
        for j, label in enumerate(self.labels):
            band = np.abs(freqs - self.tones[label]) <= self.bandwidth_hz
            ratio = spectrum[:, band].sum(axis=1) / (floor * band.sum())
            snr_db = 10.0 * np.log10(ratio + 1e-12)
            out[:, j] = 1.0 / (1.0 + np.exp(-(snr_db - 14.0) / 2.0))
        return out


def tone(frequency: float, seconds: float, sample_rate: int = 48000, amplitude: float = 0.2) -> np.ndarray:
    t = np.arange(round(seconds * sample_rate)) / sample_rate
    ramp = np.minimum(1.0, np.minimum(t, t[::-1]) / 0.01)  # 10 ms fades to avoid clicks
    return (amplitude * ramp * np.sin(2 * np.pi * frequency * t)).astype(np.float32)


def noise(seconds: float, sample_rate: int = 48000, level: float = 0.004, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return (level * rng.standard_normal(round(seconds * sample_rate))).astype(np.float32)
