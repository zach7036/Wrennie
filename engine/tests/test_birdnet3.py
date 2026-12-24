"""BirdNET+ V3.0 in Wrennie: its labels and names, the audio brought down to the rate it hears, its
location model lined up with its classes, and a station set to it. (The model itself is run by the
golden test below, for whoever has its files.)"""

from __future__ import annotations

import datetime as dt
import os
from pathlib import Path

import numpy as np
import pytest

from tests.conftest import with_labels
from wrennie.models import birdnet3
from wrennie.models.base import HUMAN_CLASSES, NON_BIRD_CLASSES, sharpen, sigmoid
from wrennie.models.labels import common_names, names_changed
from wrennie.settings import DataDir, Location, Settings
from wrennie.timeutil import birdnet_week

NAMES = {
    "Pica pica": "Eurasian Magpie",
    "Turdus merula": "Common Blackbird",
    "Homo sapiens": "Human",
    "Acrocephalus kerearako": "Cook Reed Warbler",
    "Siren": "Siren",
}
GROUPS = {"Homo sapiens": "Mammalia", "Siren": "Anthropogenic"}


class Runner:
    """Stands in for the model: remembers what it was given and answers with fixed scores."""

    answers: dict[int | None, np.ndarray] = {}

    def __init__(self, interpreter, *, output_size: int | None = None, also_size: int | None = None) -> None:
        self.threads = interpreter[1]
        self.given: list[np.ndarray] = []
        self.answer = self.answers[output_size]

    def run(self, batch: np.ndarray) -> np.ndarray:
        self.given.append(np.array(batch))
        return self.answer[None, :]


@pytest.fixture
def model_dir(tmp_path, monkeypatch) -> Path:
    folder = tmp_path / "models"
    with_labels(folder, NAMES, GROUPS, de={"Pica pica": "Elster"}, zh={}, **{"zh-CN": {"Pica pica": "喜鹊"}})
    (folder / birdnet3.MODEL_FILES["full"]).write_bytes(b"the model")
    (folder / birdnet3.GEO_FILE).write_bytes(b"the location model")
    # The location model knows its species by BirdNET's ids, in an order of its own, and has some
    # the classifier lacks; it has no Cook Reed Warbler (BN00004), nor the sounds that aren't animals.
    (folder / birdnet3.GEO_LABELS_FILE).write_text(
        "BN99999\tGrus grus\tCommon Crane\nBN00002\tTurdus merula\tCommon Blackbird\n"
        "BN00001\tPica pica\tEurasian Magpie\nBN00003\tHomo sapiens\tHuman\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(birdnet3, "tflite_interpreter", lambda path, threads=None, **_how: (path, threads))
    monkeypatch.setattr(birdnet3, "TFLiteRunner", Runner)
    Runner.answers = {
        5: np.array([0.9, 0.2, 0.05, 0.01, 0.6], dtype=np.float32),  # the classifier, a score a class
        None: np.array([0.7, 0.02, 0.95, 0.5], dtype=np.float32),  # the location model, in its order
    }
    return folder


def test_the_classes_and_their_names_come_from_the_labels(model_dir):
    classes = birdnet3.read_classes(model_dir / birdnet3.LABELS_FILE)
    assert classes.names == list(NAMES) and classes.ids[0] == "BN00001" and len(classes.ids) == 5
    assert common_names("birdnet-3.0", model_dir)["Pica pica"] == "Eurasian Magpie"
    german = common_names("birdnet-3.0", model_dir, "de")
    # in the language where the labels have the name, in English where they don't
    assert german["Pica pica"] == "Elster" and german["Turdus merula"] == "Common Blackbird"
    assert len(german) == 5 and german["Siren"] == "Siren"
    # Chinese by either of its codes, from whichever of the file's two columns has the name; a
    # language the model has no names in is English throughout
    assert common_names("birdnet-3.0", model_dir, "zh_CN")["Pica pica"] == "喜鹊"
    assert common_names("birdnet-3.0", model_dir, "zh")["Pica pica"] == "喜鹊"
    assert common_names("birdnet-3.0", model_dir, "th")["Pica pica"] == "Eurasian Magpie"
    assert birdnet3.language_column("th") is None and birdnet3.language_column("pt_BR") == "pt"
    assert birdnet3.language_column("zh_CN") == "zh" and birdnet3.language_column("en_UK") == "en"
    # names are read again once the labels change (a station that has just fetched them)
    before = names_changed(model_dir)
    assert before == names_changed(model_dir) and before != (None,)
    assert names_changed(model_dir.parent / "nowhere") == (None,)
    with pytest.raises(ValueError, match="out of order"):
        text = (model_dir / birdnet3.LABELS_FILE).read_text(encoding="utf-8").replace("\n1,", "\n7,")
        (model_dir / "shuffled.csv").write_text(text, encoding="utf-8")
        birdnet3.read_classes(model_dir / "shuffled.csv")


def test_english_is_the_english_birdnet_pi_stations_know(tmp_path):
    """V3.0's own English is the international kind. A station set to English keeps the names the
    eBird checklist uses, as BirdNET-Pi's always had; the international ones are a choice."""
    names = {
        "Dumetella carolinensis": "Grey Catbird",
        "Sturnus vulgaris": "Common Starling",
        "Riparia riparia": "Sand Martin",
        "Turdus migratorius": "American Robin",
    }
    with_labels(tmp_path, names, de={"Sturnus vulgaris": "Star"})
    english = common_names("birdnet-3.0", tmp_path, "en")
    assert english == {
        "Dumetella carolinensis": "Gray Catbird",
        "Sturnus vulgaris": "European Starling",
        "Riparia riparia": "Bank Swallow",
        "Turdus migratorius": "American Robin",
    }
    assert common_names("birdnet-3.0", tmp_path, "en_UK") == names
    german = common_names("birdnet-3.0", tmp_path, "de")
    # another language's names are its own; a bird it lacks is in V3.0's English as the labels have it
    assert german["Sturnus vulgaris"] == "Star" and german["Riparia riparia"] == "Sand Martin"
    # a language the model doesn't have is English as the station knew it
    assert common_names("birdnet-3.0", tmp_path, "th") == english


def test_older_names_are_lined_up_with_v3s():
    """BirdNET-Pi's models named some birds otherwise: renamed since, or one with another now."""
    assert birdnet3.now_called("Accipiter cooperii") == "Astur cooperii"  # Cooper's Hawk
    assert birdnet3.now_called("Bubulcus ibis") == "Ardea ibis"  # Cattle Egret
    assert birdnet3.now_called("Acanthis hornemanni") == "Acanthis flammea"  # the redpolls are one
    assert birdnet3.now_called("Regulus calendula") == "Corthylio calendula"  # from the first model
    assert birdnet3.now_called("Turdus migratorius") == "Turdus migratorius"
    assert (
        birdnet3.now_called("Human vocal") == "Homo sapiens"
        and birdnet3.now_called("Dog") == "Canis familiaris"
    )
    table, lost = birdnet3.renamed(), birdnet3.gone()
    assert 400 < len(table) < 600 and 50 < len(lost) < 120 and not lost & set(table)
    assert not set(table) & set(table.values())  # nothing is renamed twice over
    assert all(old != new for old, new in table.items())
    # what isn't a bird stays not a bird under its new name
    assert birdnet3.now_called("Hyliola regilla") in NON_BIRD_CLASSES


def test_what_isnt_a_bird_in_v3_is_known_without_its_files():
    # (the app tells a bird from a frog or a chainsaw on a station that hasn't fetched the model yet)
    assert {"Homo sapiens", "Canis familiaris", "Lithobates catesbeianus", "Chainsaw"} <= NON_BIRD_CLASSES
    assert "Homo sapiens" in HUMAN_CLASSES and "Pica pica" not in NON_BIRD_CLASSES
    assert {"Dog", "Human vocal", "Power tools"} <= NON_BIRD_CLASSES  # BirdNET 2.4's, as before
    assert len(NON_BIRD_CLASSES) > 1900 and not any(name.startswith("#") for name in NON_BIRD_CLASSES)


def test_each_window_reaches_the_model_at_the_rate_it_hears(model_dir):
    model = birdnet3.BirdNetV3(model_dir, sha256="abc")
    assert model.info.sample_rate == 48000 and model.info.window_samples == 144000
    assert (model.info.name, model.info.version, model.info.sha256) == ("birdnet", "3.0", "abc")
    t = np.arange(144000) / 48000
    windows = np.stack([np.sin(2 * np.pi * 1000 * t), np.sin(2 * np.pi * 3000 * t)]).astype(np.float32)
    scores = model.scores(windows)
    assert scores.shape == (2, 5) and np.allclose(scores[0], Runner.answers[5])
    given = model._runner.given
    assert [g.shape for g in given] == [(1, 96000), (1, 96000)]  # one window at a time, at 32 kHz
    # the same tone, lower in rate: a 1 kHz tone still crosses zero 2,000 times a second
    crossings = np.count_nonzero(np.diff(np.signbit(given[0][0, 1000:-1000])))
    assert abs(crossings - 2000 * (94000 / 32000)) < 4
    # a station that records at the model's own rate hands its audio straight over
    same = birdnet3.BirdNetV3(model_dir, sample_rate=32000, sha256="abc")
    same.scores(np.zeros(96000, dtype=np.float32))
    assert same._runner.given[0].shape == (1, 96000) and same.info.window_samples == 96000
    with pytest.raises(FileNotFoundError):
        birdnet3.BirdNetV3(model_dir, "light")


def test_the_model_runs_on_most_of_the_processors_unless_told(model_dir, monkeypatch):
    for processors, threads in ((None, 1), (1, 1), (2, 1), (4, 3), (12, 4)):
        monkeypatch.setattr(birdnet3.os, "cpu_count", lambda n=processors: n)
        assert birdnet3.default_threads() == threads
        assert birdnet3.BirdNetV3(model_dir, sha256="abc")._runner.threads == threads
    assert birdnet3.BirdNetV3(model_dir, num_threads=2, sha256="abc")._runner.threads == 2


def test_the_slope_sharpens_scores_as_it_does_logits():
    logits = np.array([-3.0, -0.5, 0.0, 1.2, 4.0])
    scores = sigmoid(logits).astype(np.float32)
    assert sharpen(scores, 1.0) is scores
    for slope in (0.75, 1.5):
        assert np.allclose(sharpen(scores, slope), sigmoid(logits, slope), atol=1e-5)
    assert np.all(np.isfinite(sharpen(np.array([0.0, 1.0], dtype=np.float32), 1.3)))


def test_the_location_model_is_lined_up_with_the_classifiers_classes(model_dir):
    model = birdnet3.BirdNetV3(model_dir, sha256="abc")
    geo = birdnet3.GeoModel(model_dir, model.ids)
    here = geo.occurrence(50.0, 5.0, 8)
    # magpie, blackbird, people as the location model has them; no number for what it doesn't know
    assert np.allclose(here, [0.95, 0.02, 0.5, np.nan, np.nan], equal_nan=True)
    assert np.allclose(geo._runner.given[0], [[50.0, 5.0, 8.0]])
    week = geo.on(50.0, 5.0, dt.date(2024, 2, 24))
    assert geo.on(50.0, 5.0, dt.date(2024, 2, 25)) is week  # the same "week": not asked again
    assert len(geo._runner.given) == 2 and geo.version == "4.1"
    # BirdNET 2.4's classes are looked up by scientific name, each by every name its bird has now:
    # the likeliest of them speaks for it.
    by_name = birdnet3.GeoModel(model_dir, [("Grus grus", "Pica pica"), "Turdus merula", "Nothing known"])
    assert np.allclose(by_name.occurrence(50.0, 5.0, 8), [0.95, 0.02, np.nan], equal_nan=True)
    with pytest.raises(ValueError):
        geo.occurrence(50.0, 5.0, 49)


def test_a_station_set_to_v3_loads_it(model_dir, tmp_path):
    from wrennie.runtime import load_detection

    data = DataDir(tmp_path / "station")
    settings = Settings(model_dir=str(model_dir))
    settings.detection.language = "de"
    classifier, names, where = load_detection(settings, data)
    assert isinstance(classifier, birdnet3.BirdNetV3) and names["Pica pica"] == "Elster"
    assert where is None  # no place set: nothing to filter by
    settings.location = Location(latitude=50.0, longitude=5.0, timezone="Europe/Brussels")
    classifier, names, where = load_detection(settings, data)
    assert isinstance(where, birdnet3.GeoModel)
    assert np.allclose(where.on(50.0, 5.0, dt.date(2026, 5, 1))[:3], [0.95, 0.02, 0.5])
    # the detector tells its birds from people and from everything else by the same lists
    from wrennie.detect.pipeline import SpeciesFilter

    species = SpeciesFilter(classifier.labels, other_sounds=True)
    assert [classifier.labels[i] for i in species.candidates] == [
        "Pica pica",
        "Turdus merula",
        "Acrocephalus kerearako",
    ]
    assert [classifier.labels[i] for i in species.human] == ["Homo sapiens"]
    assert [classifier.labels[i] for i in species.others] == ["Siren"]
    # without the location model's files the station still listens: every bird as if it were likely
    (model_dir / birdnet3.GEO_FILE).unlink()
    assert load_detection(settings, data)[2] is None


def test_the_model_can_be_timed_on_the_computer_it_runs_on(tmp_path, capsys, monkeypatch):
    import json

    from wrennie import cli

    station = DataDir(tmp_path / "station")
    settings = Settings()
    settings.detection.model = "fake"
    station.save(settings)
    assert cli.main(["models", "speed", "--data", str(station.root), "--json", "--seconds", "0.05"]) == 0
    speed = json.loads(capsys.readouterr().out)
    assert speed["windows"] >= 5 and 0 < speed["window_seconds"] < 1
    assert speed["share"] == pytest.approx(speed["window_seconds"] / 1.5)
    # in words: whether the station keeps up, and what would help when it can't
    told = {"window_seconds": 0.2, "windows": 9, "share": 0.13}
    monkeypatch.setattr(cli, "model_speed", lambda *a, **k: told)
    cli.main(["models", "speed", "--data", str(station.root)])
    assert "takes 200 ms" in (out := capsys.readouterr().out) and "keeps up comfortably" in out
    told.update(window_seconds=1.6, share=1.07)
    cli.main(["models", "speed", "--data", str(station.root)])
    assert "can't keep up" in (out := capsys.readouterr().out) and "every 3 s" in out
    told.update(window_seconds=4.0, share=2.7)
    cli.main(["models", "speed", "--data", str(station.root)])
    assert "Even a look every 3 s is too often" in capsys.readouterr().out
    # a station whose model's files aren't here yet says so, plainly
    settings.detection.model = "birdnet-3.0"
    station.save(settings)
    with pytest.raises(SystemExit, match="couldn't be started"):
        cli.main(["models", "speed", "--data", str(station.root)])


# -- the real model, for whoever has its files ---------------------------------------------------

V3_DIR = os.environ.get("WRENNIE_V3_MODEL_DIR")
WAV = os.environ.get("WRENNIE_GOLDEN_WAV")


@pytest.mark.golden
@pytest.mark.skipif(not (V3_DIR and WAV), reason="set WRENNIE_V3_MODEL_DIR and WRENNIE_GOLDEN_WAV")
@pytest.mark.parametrize("size", ["full", "light"])
def test_v3_hears_the_magpie(size):
    """BirdNET-Pi's reference recording: a magpie calls in three of its ten three-second windows.
    V3.0 hears it in the same three, and nothing else that would count; the location model has a
    magpie likely in Belgium in February, and an American Robin unlikely."""
    from wrennie.audio.files import read_mono

    model = birdnet3.BirdNetV3(Path(V3_DIR), size)
    audio = read_mono(WAV, 48000)
    windows = np.stack([audio[i : i + 144000] for i in range(0, len(audio) - 144000 + 1, 144000)])
    scores = model.scores(windows)
    magpie = model.labels.index("Pica pica")
    heard = [i for i in range(len(windows)) if scores[i].max() >= 0.7]
    assert heard == [1, 4, 7] and all(int(scores[i].argmax()) == magpie for i in heard)
    assert all(scores[i, magpie] > 0.85 for i in heard)
    geo = birdnet3.GeoModel(Path(V3_DIR), model.ids)
    here = geo.occurrence(50.0, 5.0, birdnet_week(dt.date(2024, 2, 24)))
    assert here[magpie] >= 0.5 and not here[model.labels.index("Turdus migratorius")] >= 0.1
    assert 50 < int((here >= 0.5).sum()) < 250 and 100 < int((here >= 0.1).sum()) < 600
