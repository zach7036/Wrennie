"""Synthesized stand-ins for real songs, drawn from each species' song pattern.

Used for the demo station so every clip in the app plays, and matches the patterns the
design prototype draws. Each note is (start s, end s, start kHz, end kHz, shape, soft,
harmonic). Shapes: 'e' a smooth slur, 'a' an arch up and back, 'f' a flat whistle,
'n' a harsh noisy band.
"""

from __future__ import annotations

import numpy as np

Note = tuple[float, float, float, float, str, int, float]


def _phrase(offsets: list[float], make) -> list[Note]:
    return [note for o in offsets for note in make(o)]


PATTERNS: dict[str, tuple[float, list[Note]]] = {
    "cardinal": (
        3.0,
        [(0.15 + 0.3 * i, 0.35 + 0.3 * i, 4.3, 2.3, "e", 0, 0.3) for i in range(5)]
        + [(1.8 + 0.15 * i, 1.89 + 0.15 * i, 2.6, 4.0, "e", 1, 0.0) for i in range(6)],
    ),
    "carolinawren": (
        3.0,
        _phrase(
            [0.2, 0.85, 1.5, 2.15],
            lambda o: [
                (o, o + 0.14, 3.2, 5.4, "a", 0, 0.25),
                (o + 0.18, o + 0.28, 5.0, 3.0, "e", 0, 0.2),
                (o + 0.33, o + 0.43, 3.4, 2.9, "e", 1, 0.0),
            ],
        ),
    ),
    "bluejay": (3.0, [(s, s + 0.42, 3.9, 2.7, "n", 0, 0.35) for s in (0.25, 1.1, 1.95)]),
    # Olive-sided Flycatcher: a whistled "quick, three beers".
    "flycatcher": (
        2.6,
        [
            (0.3, 0.44, 3.1, 3.2, "f", 0, 0.1),
            (0.78, 1.16, 4.5, 4.0, "e", 0, 0.1),
            (1.34, 1.9, 3.7, 2.9, "e", 0, 0.1),
        ],
    ),
    # Evening Grosbeak: loud, burry "cleer" calls, each sliding down.
    "grosbeak": (3.0, [(s, s + 0.28, 3.4, 2.7, "e", 0, 0.45) for s in (0.2, 1.0, 1.8)]),
    "titmouse": (
        3.0,
        _phrase(
            [0.2, 0.85, 1.5, 2.15],
            lambda o: [(o, o + 0.14, 3.9, 3.0, "e", 0, 0.25), (o + 0.2, o + 0.32, 3.05, 2.95, "f", 0, 0.2)],
        ),
    ),
    "chickadee": (
        3.0,
        [
            (0.2, 0.5, 6.4, 6.1, "e", 0, 0.0),
            (0.62, 0.92, 4.3, 4.2, "f", 0, 0.0),
            (1.2, 1.5, 6.0, 5.8, "e", 0, 0.0),
            (1.62, 1.92, 3.9, 3.8, "f", 0, 0.0),
            (2.3, 2.42, 4.3, 3.6, "n", 1, 0.3),
            (2.5, 2.62, 4.3, 3.6, "n", 1, 0.3),
        ],
    ),
    "wtsparrow": (
        3.2,
        [(0.15, 0.75, 3.3, 3.3, "f", 0, 0.0), (0.9, 1.4, 4.3, 4.3, "f", 0, 0.0)]
        + [(s, s + 0.14, 4.05, 4.0, "f", 0, 0.0) for s in (1.55, 1.76, 1.96, 2.22, 2.43, 2.63)],
    ),
    "robin": (
        3.0,
        [
            (0.2, 0.4, 2.4, 3.4, "a", 0, 0.25),
            (0.5, 0.68, 3.0, 2.2, "e", 0, 0.25),
            (0.85, 1.05, 2.6, 3.6, "a", 0, 0.25),
            (1.15, 1.33, 3.2, 2.4, "e", 0, 0.25),
            (1.6, 1.8, 2.8, 3.3, "a", 0, 0.25),
            (1.9, 2.1, 3.4, 2.5, "e", 0, 0.25),
            (2.3, 2.5, 2.5, 3.5, "a", 0, 0.25),
        ],
    ),
    "goldfinch": (
        2.4,
        [
            (0.2, 0.27, 3.6, 5.2, "e", 0, 0.0),
            (0.31, 0.38, 5.4, 4.0, "e", 0, 0.0),
            (0.42, 0.49, 3.8, 5.6, "e", 0, 0.0),
            (0.53, 0.62, 5.8, 3.4, "e", 0, 0.0),
            (1.1, 1.17, 3.6, 5.2, "e", 0, 0.0),
            (1.21, 1.28, 5.4, 4.0, "e", 0, 0.0),
            (1.32, 1.39, 3.8, 5.6, "e", 0, 0.0),
            (1.43, 1.52, 5.8, 3.4, "e", 0, 0.0),
        ],
    ),
    "rbnuthatch": (3.0, [(o, o + 0.13, 1.55, 1.5, "f", 0, 0.6) for o in (0.2, 0.55, 0.9, 1.4, 1.75, 2.1)]),
    "swainsons": (2.0, [(0.3, 0.42, 2.9, 3.7, "e", 0, 0.15), (1.3, 1.42, 2.9, 3.7, "e", 0, 0.15)]),
    "catbird": (
        3.0,
        [
            (0.3, 0.62, 3.2, 2.1, "e", 0, 0.4),
            (1.1, 1.2, 2.5, 4.2, "e", 1, 0.2),
            (1.3, 1.4, 4.5, 3.0, "e", 1, 0.2),
            (1.55, 1.7, 2.2, 2.9, "a", 1, 0.2),
            (1.85, 1.95, 3.8, 2.6, "e", 1, 0.2),
            (2.1, 2.25, 2.7, 4.4, "e", 1, 0.2),
        ],
    ),
    "kinglet": (
        3.0,
        [(s, s + 0.12, 7.2, 7.6, "e", 1, 0.0) for s in (0.2, 0.38, 0.56)]
        + [(s, s + 0.08, 5.0, 4.2, "e", 1, 0.0) for s in (0.9, 1.05, 1.2, 1.35, 1.5)]
        + [(s, s + 0.2, 4.0, 5.3, "a", 0, 0.0) for s in (1.95, 2.25, 2.55)],
    ),
    "housefinch": (
        3.0,
        [
            (0.15, 0.23, 3.2, 4.6, "e", 0, 0.2),
            (0.27, 0.33, 4.8, 3.6, "e", 0, 0.2),
            (0.38, 0.46, 2.8, 4.0, "a", 0, 0.2),
            (0.6, 0.68, 3.4, 5.0, "e", 0, 0.2),
            (0.72, 0.8, 4.6, 3.0, "e", 0, 0.2),
            (1.08, 1.16, 3.6, 5.2, "e", 0, 0.2),
            (1.2, 1.28, 4.4, 2.9, "e", 0, 0.2),
            (1.34, 1.42, 3.2, 4.8, "a", 0, 0.2),
            (1.56, 1.64, 2.9, 4.1, "e", 0, 0.2),
            (1.68, 1.76, 4.8, 3.4, "e", 0, 0.2),
            (2.0, 2.4, 5.8, 3.1, "e", 0, 0.25),
        ],
    ),
    "pileated": (
        3.0,
        [(0.15 + 0.2 * i, 0.27 + 0.2 * i, 1.05 + 0.04 * i, 1.65 - 0.02 * i, "a", 0, 0.5) for i in range(13)],
    ),
    "bunting": (
        2.8,
        [
            (0.2, 0.29, 3.4, 4.9, "e", 0, 0.1),
            (0.33, 0.44, 5.2, 3.8, "e", 0, 0.1),
            (0.52, 0.6, 3.1, 4.4, "a", 0, 0.1),
            (0.66, 0.8, 4.8, 5.9, "e", 0, 0.1),
            (0.9, 0.98, 5.4, 3.6, "e", 0, 0.1),
            (1.04, 1.18, 3.3, 4.6, "a", 0, 0.1),
            (1.26, 1.36, 4.9, 3.5, "e", 0, 0.1),
            (1.42, 1.58, 3.7, 5.3, "e", 0, 0.1),
            (1.66, 1.78, 5.0, 4.1, "e", 0, 0.1),
            (1.86, 2.1, 4.2, 5.6, "a", 0, 0.1),
        ],
    ),
    "barredowl": (
        3.2,
        [
            (0.1, 0.3, 0.55, 0.66, "a", 0, 0.35),
            (0.38, 0.52, 0.62, 0.55, "e", 0, 0.35),
            (0.6, 0.74, 0.63, 0.56, "e", 0, 0.35),
            (0.85, 1.25, 0.7, 0.42, "e", 0, 0.35),
            (1.5, 1.7, 0.55, 0.66, "a", 0, 0.35),
            (1.78, 1.92, 0.62, 0.55, "e", 0, 0.35),
            (2.0, 2.14, 0.63, 0.56, "e", 0, 0.35),
            (2.25, 2.95, 0.72, 0.38, "e", 0, 0.35),
        ],
    ),
}

SPECIES_PATTERN = {
    "Cardinalis cardinalis": "cardinal",
    "Thryothorus ludovicianus": "carolinawren",
    "Cyanocitta cristata": "bluejay",
    "Coccothraustes vespertinus": "grosbeak",
    "Contopus cooperi": "flycatcher",
    "Baeolophus bicolor": "titmouse",
    "Poecile carolinensis": "chickadee",
    "Zonotrichia albicollis": "wtsparrow",
    "Turdus migratorius": "robin",
    "Spinus tristis": "goldfinch",
    "Sitta canadensis": "rbnuthatch",
    "Catharus ustulatus": "swainsons",
    "Catharus minimus": "swainsons",
    "Dumetella carolinensis": "catbird",
    "Regulus calendula": "kinglet",
    "Haemorhous mexicanus": "housefinch",
    "Haemorhous purpureus": "housefinch",  # (the demo's Purple Finch is its House Finch, named twice)
    "Strix varia": "barredowl",
    "Dryocopus pileatus": "pileated",
    "Passerina ciris": "bunting",
    "Limnothlypis swainsonii": "bunting",
}


def _freq(shape: str, f0: float, f1: float, u: np.ndarray) -> np.ndarray:
    if shape == "a":
        return f0 + (f1 - f0) * np.sin(np.pi * u)
    if shape == "f":
        return f0 + (f1 - f0) * u + 0.035 * np.sin(u * np.pi * 6)
    if shape == "n":
        return f0 + (f1 - f0) * u
    return f0 + (f1 - f0) * (1 - np.cos(np.pi * u)) / 2


def render_song(key: str, sample_rate: int = 48000, pad_seconds: float = 1.5, seed: int = 0) -> np.ndarray:
    """Render a species' pattern as audio, padded with a quiet outdoor noise floor."""
    duration, notes = PATTERNS[key]
    rng = np.random.default_rng(seed)
    total = round((duration + 2 * pad_seconds) * sample_rate)
    out = np.zeros(total, dtype=np.float64)
    offset = round(pad_seconds * sample_rate)
    for t0, t1, f0, f1, shape, soft, harm in notes:
        n0, n1 = offset + round(t0 * sample_rate), offset + round(t1 * sample_rate)
        n = max(2, n1 - n0)
        u = np.linspace(0.0, 1.0, n)
        freq = _freq(shape, f0, f1, u) * 1000.0
        ramp = max(1, round(0.008 * sample_rate))
        env = np.minimum(1.0, np.minimum(np.arange(n), np.arange(n)[::-1]) / ramp)
        amp = 0.18 if soft else 0.28
        if shape == "n":
            noise = rng.standard_normal(n)
            spectrum = np.fft.rfft(noise)
            bins = np.fft.rfftfreq(n, 1.0 / sample_rate)
            center = (f0 + f1) * 500.0
            spectrum[np.abs(bins - center) > 1000.0] = 0
            band = np.fft.irfft(spectrum, n)
            band /= np.max(np.abs(band)) + 1e-9
            voice = band * 0.8
        else:
            phase = 2 * np.pi * np.cumsum(freq) / sample_rate
            voice = np.sin(phase) + harm * 0.35 * np.sin(2 * phase)
        out[n0 : n0 + n] += amp * env * voice
    # A soft, slightly low-weighted noise floor, like a quiet yard.
    floor = rng.standard_normal(total)
    floor = np.convolve(floor, np.ones(6) / 6, mode="same")
    out += 0.006 * floor
    return out.astype(np.float32)
