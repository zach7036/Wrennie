"""Where clips live on disk. A file is named after its event's number, so renaming a bird never
touches files, and has a few letters of its own, so that it never takes the place of another."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from .audio.files import CODEC_SUFFIX, pick_codec, write_clip
from .store.repo import recording_name

SOUNDS = "sounds"  # under the clips folder: recordings of sounds that aren't birds


class ClipStore:
    def __init__(self, root: Path, codec: str = "opus") -> None:
        self.root = Path(root)
        self.preferred = codec

    def save(
        self, event_id: int, local_date: str, samples: np.ndarray, sample_rate: int
    ) -> tuple[str, str, int, int]:
        """Encode and write a clip. Returns (relative path, codec, size in bytes, duration in ms)."""
        codec = pick_codec(self.preferred, sample_rate)
        rel = recording_name(local_date.replace("-", "/"), event_id, CODEC_SUFFIX[codec])
        size = write_clip(self.root / rel, samples, sample_rate, codec)
        return rel, codec, size, round(len(samples) * 1000 / sample_rate)

    def save_sound(
        self, sound_id: int, local_date: str, samples: np.ndarray, sample_rate: int
    ) -> tuple[str, str, int, int]:
        """The same for a sound that isn't a bird: its recordings live apart, under ``sounds/``."""
        codec = pick_codec(self.preferred, sample_rate)
        rel = recording_name(f"{SOUNDS}/{local_date.replace('-', '/')}", sound_id, CODEC_SUFFIX[codec])
        size = write_clip(self.root / rel, samples, sample_rate, codec)
        return rel, codec, size, round(len(samples) * 1000 / sample_rate)

    def remove(self, path: str) -> int:
        """Delete one of the station's own recordings by its path; returns the room freed."""
        try:
            file = self.resolve(path, False)
            size = file.stat().st_size
            file.unlink()
            return size
        except (OSError, ValueError):
            return 0

    def there(self, path: str) -> bool:
        """Whether one of the station's own recordings is still on the disk."""
        try:
            return self.resolve(path, False).is_file()
        except (OSError, ValueError):
            return False

    def resolve(self, path: str, external: bool) -> Path:
        candidate = Path(path) if external else (self.root / path)
        resolved = candidate.resolve()
        if not external and self.root.resolve() not in resolved.parents:
            raise ValueError("clip path escapes the clip folder")
        if external and not any(folder in resolved.parents for folder in _recordings(candidate)):
            raise ValueError("a linked recording leads out of BirdNET-Pi's recordings")
        return resolved


def _recordings(linked: Path) -> list[Path]:
    """Where a recording linked from a BirdNET-Pi may really be: inside its recordings folder (the
    one holding By_Date), or inside By_Date wherever that really is (another disk, say). A day or
    a bird's folder that is a link is followed while it stays there, never out of them."""
    by_date = next((p for p in linked.parents if p.name == "By_Date"), None)
    if by_date is None:  # (not laid out as BirdNET-Pi lays its recordings: only its own folder)
        return [linked.parent.resolve()]
    return [by_date.parent.resolve(), by_date.resolve()]
