"""The interface every classifier implements."""

from __future__ import annotations

import datetime as dt
import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import numpy as np

from ..timeutil import birdnet_week


def _listed(name: str) -> frozenset[str]:
    text = Path(__file__).with_name(name).read_text(encoding="utf-8")
    return frozenset(line.strip() for line in text.splitlines() if line.strip() and not line.startswith("#"))


# The classes that are not birds, in every model Wrennie runs. They are never reported as birds;
# the human classes feed the privacy gate. BirdNET 2.4 has a handful, named in English; BirdNET+
# V3.0 also hears insects, frogs and mammals (people among them, as "Homo sapiens"), under their
# scientific names.
HUMAN_CLASSES = frozenset({"Human vocal", "Human non-vocal", "Human whistle", "Homo sapiens"})
NON_BIRD_CLASSES = (
    HUMAN_CLASSES
    | frozenset({"Dog", "Engine", "Environmental", "Fireworks", "Gun", "Noise", "Power tools", "Siren"})
    | _listed("birdnet3_others.txt")
)


@dataclass(frozen=True)
class ModelInfo:
    name: str
    version: str
    sample_rate: int
    window_seconds: float
    sha256: str | None = None
    params: dict = field(default_factory=dict)

    @property
    def window_samples(self) -> int:
        return round(self.sample_rate * self.window_seconds)


class Classifier(Protocol):
    info: ModelInfo
    labels: list[str]

    def scores(self, windows: np.ndarray) -> np.ndarray:
        """Map a batch of windows (N, window_samples) to per-class scores (N, C) in [0, 1]."""
        ...


class LocationModel:
    """Which species are likely at a place and time of year. A model gives ``occurrence``, one
    score per class of the classifier it goes with (NaN for a class it knows nothing of), for one
    of the year's 48 "weeks"."""

    version: int | str = 0
    _cache: dict[tuple[float, float, int], np.ndarray]

    def occurrence(self, latitude: float, longitude: float, week: int) -> np.ndarray:
        raise NotImplementedError

    def on(self, latitude: float, longitude: float, day: dt.date) -> np.ndarray:
        """``occurrence`` in the week ``day`` falls in (kept until another week is asked about)."""
        key = (round(latitude, 3), round(longitude, 3), birdnet_week(day))
        cache = getattr(self, "_cache", {})
        if key not in cache:
            self._cache = cache = {key: self.occurrence(latitude, longitude, key[2])}
        return cache[key]


def sigmoid(logits: np.ndarray, slope: float = 1.0) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-slope * np.clip(logits, -15.0, 15.0)))


def sharpen(scores: np.ndarray, slope: float) -> np.ndarray:
    """Scores a model gives as 0 to 1, with the sigmoid they came through made steeper or gentler
    (``slope`` 1.0 leaves them as they are): what ``sigmoid(logits, slope)`` is to a model that
    gives logits."""
    if slope == 1.0:
        return scores
    p = np.clip(scores.astype(np.float64), 1e-7, 1.0 - 1e-7)
    return sigmoid(np.log(p / (1.0 - p)), slope).astype(np.float32)


def slope_from_birdnetpi_sensitivity(sensitivity: float) -> float:
    """BirdNET-Pi's "sensitivity" setting, as the sigmoid slope it actually applies.

    Note the inversion: BirdNET-Pi's default sensitivity of 1.25 is a slope of 0.75, which
    pulls confident scores *down*. Wrennie uses slope 1.0 and calibrates per species instead.
    """
    return max(0.5, min(1.0 - (sensitivity - 1.0), 1.5))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()
