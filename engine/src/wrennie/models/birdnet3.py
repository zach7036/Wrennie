"""BirdNET+ V3.0: the sound classifier and its location model.

BirdNET+ is made by the K. Lisa Yang Center for Conservation Bioacoustics at the Cornell Lab of
Ornithology and Chemnitz University of Technology. The V3.0 model files and their labels are
licensed Apache 2.0; a station fetches them at setup, and they are never committed here.

    Lasseck, M., Eibl, M., Klinck, H., & Kahl, S. (2026). BirdNET+ V3.0 model files (Version 3.0.1).
    Zenodo. https://doi.org/10.5281/zenodo.24362980

The location model is a later one than the archive's: Geomodel V4.1 (released 2026-12-10 at
https://github.com/birdnet-team/geomodel, Apache 2.0), which knows nearly every bird the classifier
does and follows the seasons more closely.

The model hears 32 kHz audio, three seconds at a time, and gives each of its 11,725 classes a score
from 0 to 1: birds, and insects, frogs, mammals and a few sounds that are not animals besides.
Wrennie records at 48 kHz (what people play back, and what the spectrograms show), so each window
is brought down to 32 kHz on its way in.
"""

from __future__ import annotations

import csv
import json
import os
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from ..audio.resample import resample
from .base import LocationModel, ModelInfo, sha256_file, sharpen
from .runtime import TFLiteRunner, tflite_interpreter

__all__ = [
    "BirdNetV3",
    "GeoModel",
    "common_names",
    "gone",
    "now_called",
    "places_of",
    "read_classes",
    "renamed",
    "split",
]

HEARS_AT = 32000  # the sample rate the model was trained on
PRINT_SIZE = 1280  # how many numbers its own description of a sound has (its "embedding")
MODEL_FILES = {
    # Every classifier head: the scores the model was published with.
    "full": "BirdNET+_V3.0_Global_12K_FP16.tflite",
    # One head of the three: under half the size and a little quicker; its scores differ from the
    # full model's by up to about 0.14, and it is surer of itself on silence.
    "light": "BirdNET+_V3.0_Global_12K_FP16_pruned.tflite",
}
LABELS_FILE = "BirdNET+_V3.0_Global_12K_Labels.csv"
GEO_FILE = "BirdNET+_Geomodel_V4.1_Global_17K_FP16.tflite"
GEO_LABELS_FILE = "BirdNET+_Geomodel_V4.1_Global_17K_Labels.txt"
GEO_VERSION = "4.1"

# The languages a station can have its birds named in. The labels have a column for each; their
# English is the international kind ("Grey Catbird", "Common Starling", "Sand Martin"), which is
# "en_UK" here, and "en" is English as BirdNET-Pi's stations have always had it, with the eBird
# checklist's names where those differ ("Gray Catbird", "European Starling", "Bank Swallow").
LANGUAGES = (
    "en", "en_UK", "ar", "bg", "ca", "cs", "cy", "da", "de", "es", "es_EC", "es_ES", "es_MX", "et", "fa",
    "fi", "fr", "he", "hr", "hu", "it", "ja", "ko", "lt", "nl", "no", "pl", "pt", "pt_PT", "ru", "sk",
    "sr", "sv", "tr", "uk", "zh_CN",
)  # fmt: skip
# The column each is read from where it isn't the code itself. Both of the file's Chinese columns
# are in simplified characters; "zh" is the fuller one, and the other fills in what it lacks.
_COLUMN = {"en_UK": "en", "zh_CN": "zh", "zh": "zh", "zh-CN": "zh", "pt_BR": "pt"}
_SECOND = {"zh": "zh-CN"}


@lru_cache(maxsize=1)
def _lined_up() -> dict:
    """``birdnet3_names.json``: how older names line up with V3.0's (see scripts/v3_names.py)."""
    return json.loads(Path(__file__).with_name("birdnet3_names.json").read_text(encoding="utf-8"))


def renamed() -> dict[str, str]:
    """A scientific name BirdNET-Pi's models used -> V3.0's name for the same bird, for every one
    V3.0 calls something else (renamed since, or counted as one with another bird now)."""
    return _lined_up()["renamed"]


def gone() -> frozenset[str]:
    """The birds BirdNET-Pi's models named that V3.0 has no class for."""
    return frozenset(_lined_up()["gone"])


def split() -> dict[str, tuple[str, ...]]:
    """A name BirdNET 2.4 had for what V3.0 knows as several birds -> the others it became, beside
    the one V3.0 gives that name to ("Larus argentatus" is the European Herring Gull now; the
    American one is Larus smithsonianus). Which of them a station's bird is, is told by which lives
    there (``wrennie.likely``)."""
    return {old: tuple(others) for old, others in _lined_up()["split"].items()}


def places_of(sci_name: str) -> tuple[str, ...]:
    """V3.0's names for a bird BirdNET 2.4 names: where the location model is asked about it."""
    return (now_called(sci_name), *split().get(sci_name, ()))


def now_called(sci_name: str) -> str:
    """V3.0's name for a bird an older model may have named otherwise."""
    return renamed().get(sci_name, sci_name)


def default_threads() -> int:
    """How many processor threads the model runs on when the station doesn't say. V3.0 is several
    times the work of BirdNET 2.4 and, unlike it, gets through a window in half the time on two
    threads and a little over a third on three; past four it gains nothing. One processor is left
    for recording and the app (a Raspberry Pi 4 or 5 has four, so the model gets three)."""
    return max(1, min(4, (os.cpu_count() or 1) - 1))


@dataclass(frozen=True)
class Classes:
    """The model's classes in the order it scores them."""

    names: list[str]  # scientific names (the name of the sound, for the few that are not animals)
    ids: list[str]  # BirdNET's own id for each ("BN07148"): what the location model knows them by
    groups: list[str]  # what each is: "Aves", "Mammalia", "Insecta", "Anthropogenic"...


def read_classes(path: Path) -> Classes:
    names, ids, groups = [], [], []
    with open(path, encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader)
        ix, bid, sci = (header.index(c) for c in ("ix", "birdnet_id", "scientific_name"))
        group = header.index("taxon_group") if "taxon_group" in header else None
        for row in reader:
            if not row:
                continue
            if int(row[ix]) != len(names):
                raise ValueError(f"{path.name}: class {row[ix]} is out of order")
            names.append(row[sci])
            ids.append(row[bid])
            groups.append(row[group] if group is not None else "")
    return Classes(names, ids, groups)


def language_column(language: str) -> str | None:
    """The labels column that names birds in ``language``, or None when the model has none."""
    if language in LANGUAGES or language in _COLUMN:
        return _COLUMN.get(language, language)
    return None


def common_names(model_dir: Path, language: str = "en") -> dict[str, str]:
    """Scientific name to common name for every class, in ``language`` where the labels have the
    name and in English where they do not (or do not have the language at all). English is the
    eBird checklist's unless the international names are asked for ("en_UK")."""
    code = language_column(language) or "en"
    familiar = _lined_up()["english"] if code == "en" and language != "en_UK" else {}
    names: dict[str, str] = {}
    with open(Path(model_dir) / LABELS_FILE, encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader)
        sci, english = header.index("scientific_name"), header.index("common_name")
        columns = [
            header.index("common_name_" + c)
            for c in (code, _SECOND.get(code))
            if c and "common_name_" + c in header
        ]
        for row in reader:
            if not row:
                continue
            own = next((row[c].strip() for c in columns if row[c].strip()), "")
            names[row[sci]] = familiar.get(row[sci]) or own or row[english].strip() or row[sci]
    return names


class BirdNetV3:
    """BirdNET+ V3.0 as a classifier for windows of the station's own audio."""

    def __init__(
        self,
        model_dir: Path,
        size: str = "full",
        slope: float = 1.0,
        num_threads: int | None = None,
        *,
        sample_rate: int = 48000,
        sha256: str | None = None,
    ) -> None:
        model_dir = Path(model_dir)
        path = model_dir / MODEL_FILES[size]
        if not path.exists():
            raise FileNotFoundError(f"BirdNET model not found: {path}")
        classes = read_classes(model_dir / LABELS_FILE)
        self.labels = classes.names
        self.ids = classes.ids
        self.groups = classes.groups
        # The model takes audio of any length, so it has no shape to be allocated with until the
        # first window arrives (TFLiteRunner sizes it then).
        self._runner = TFLiteRunner(
            tflite_interpreter(path, num_threads or default_threads(), allocate=False),
            output_size=len(self.labels),
            also_size=PRINT_SIZE,
        )
        self.slope = slope
        self.info = ModelInfo(
            name="birdnet",
            version="3.0",
            sample_rate=sample_rate,
            window_seconds=3.0,
            sha256=sha256 or sha256_file(path),
            params={"size": size, "slope": slope},
        )

    def scores(self, windows: np.ndarray) -> np.ndarray:
        windows = np.atleast_2d(windows)
        out = np.empty((len(windows), len(self.labels)), dtype=np.float32)
        for i, window in enumerate(windows):  # (the model runs one window at a time)
            heard = resample(window, self.info.sample_rate, HEARS_AT)
            out[i] = self._runner.run(heard[None, :])[0]
        return sharpen(out, self.slope)

    def scores_and_print(self, window: np.ndarray) -> tuple[np.ndarray, np.ndarray | None]:
        """One window's scores, and the model's own description of what it heard: ``PRINT_SIZE``
        numbers that come out alike for sounds that are alike, whatever it calls them. (The
        ``print`` that the sound check compares; see ``wrennie.soundcheck``.)"""
        heard = resample(window, self.info.sample_rate, HEARS_AT)
        scores, described = self._runner.run_both(heard[None, :])
        return sharpen(scores[0], self.slope), None if described is None else described[0]


class GeoModel(LocationModel):
    """BirdNET's location model (Geomodel V4.1): for a place and one of the year's 48 "weeks", a
    number from 0 to 1 for every species, higher the more often people there report it then. It is
    not a chance that the bird is there (its makers say so plainly): about 0.5 is a bird on one
    eBird checklist in forty-five, and a quiet or shy bird sits lower than it is common.

    ``classes`` says what each class of the classifier is looked up by: BirdNET's own ids (V3.0's
    classes have one) or scientific names; given several, the likeliest of them speaks for it. A
    class the model doesn't know has no number (NaN): nothing is held against it."""

    version = GEO_VERSION

    def __init__(
        self, model_dir: Path, classes: Iterable[str | Sequence[str]], num_threads: int | None = None
    ) -> None:
        model_dir = Path(model_dir)
        path = model_dir / GEO_FILE
        if not path.exists():
            raise FileNotFoundError(f"BirdNET location model not found: {path}")
        text = (model_dir / GEO_LABELS_FILE).read_text(encoding="utf-8-sig")
        row: dict[str, int] = {}
        for i, line in enumerate(filter(None, text.splitlines())):
            bird_id, sci, *_ = line.split("\t")
            row[bird_id] = row[sci] = i
        pairs, self._classes = [], 0
        for i, keys in enumerate(classes):
            keys = (keys,) if isinstance(keys, str) else keys
            pairs += [(i, row[k]) for k in dict.fromkeys(keys) if k in row]
            self._classes = i + 1
        self._to, self._from = np.array(pairs, dtype=int).reshape(-1, 2).T
        self._unknown = np.setdiff1d(np.arange(self._classes), self._to)
        self._runner = TFLiteRunner(tflite_interpreter(path, num_threads))
        self._cache = {}

    def occurrence(self, latitude: float, longitude: float, week: int) -> np.ndarray:
        if not 1 <= week <= 48:
            raise ValueError(f"BirdNET weeks run from 1 to 48, got {week}")
        sample = np.array([[latitude, longitude, week]], dtype=np.float32)
        scores = np.zeros(self._classes, dtype=np.float32)
        np.maximum.at(scores, self._to, self._runner.run(sample)[0][self._from])
        scores[self._unknown] = np.nan
        return scores
