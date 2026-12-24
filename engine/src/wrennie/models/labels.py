"""The common names of birds, in each language: the model's own, and a BirdNET-Pi's."""

from __future__ import annotations

import json
from pathlib import Path


def common_names(model: str, model_dir: Path, language: str = "en") -> dict[str, str]:
    """Scientific name to common name for every class of ``model``, in ``language`` where the
    model's files have it and in English where they don't."""
    if model == "fake":
        return {}
    from .birdnet3 import common_names as from_labels

    return from_labels(model_dir, language)


def names_changed(model_dir: Path) -> tuple:
    """When the file ``common_names`` reads last changed (None when it isn't there): names read from
    it are worth reading again once this differs."""
    from .birdnet3 import LABELS_FILE

    try:
        return ((model_dir / LABELS_FILE).stat().st_mtime_ns,)
    except OSError:
        return (None,)


def load_common_names(model_dir: Path, language: str = "en") -> dict[str, str]:
    """The names a BirdNET-Pi gives its birds, from its own model folder: scientific name to common
    name, from ``l18n/labels_<language>.json`` if there is one, else in English."""
    for candidate in (model_dir / "l18n" / f"labels_{language}.json", model_dir / "l18n" / "labels_en.json"):
        if candidate.exists():
            return json.loads(candidate.read_text(encoding="utf-8"))
    return {}
