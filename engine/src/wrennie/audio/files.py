"""Reading recordings and writing clips."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf

from .resample import resample

OPUS_RATES = {8000, 12000, 16000, 24000, 48000}


def read_mono(path: str | Path, target_rate: int) -> np.ndarray:
    """Read an audio file as mono float32 in [-1, 1) at ``target_rate``."""
    data, rate = sf.read(str(path), dtype="float32", always_2d=True)
    mono = data.mean(axis=1) if data.shape[1] > 1 else data[:, 0]
    return resample(mono, rate, target_rate) if rate != target_rate else np.ascontiguousarray(mono)


def opus_supported() -> bool:
    try:
        return "OPUS" in sf.available_subtypes("OGG")
    except Exception:
        return False


def pick_codec(preferred: str, sample_rate: int) -> str:
    """Return the codec a clip will actually use: Opus when possible, otherwise FLAC."""
    if preferred == "opus" and opus_supported() and sample_rate in OPUS_RATES:
        return "opus"
    if preferred == "wav":
        return "wav"
    return "flac"


CODEC_SUFFIX = {"opus": ".opus", "flac": ".flac", "wav": ".wav", "vorbis": ".ogg"}
CODEC_MEDIA_TYPE = {
    "opus": "audio/ogg",
    "vorbis": "audio/ogg",  # (recordings a BirdNET-Pi kept as .ogg)
    "flac": "audio/flac",
    "wav": "audio/wav",
    "mp3": "audio/mpeg",
}
# A recording's own file says best what it is: a BirdNET-Pi's .ogg recordings are Ogg Vorbis, say,
# whatever they were labelled when they were brought in.
SUFFIX_MEDIA_TYPE = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".flac": "audio/flac",
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".opus": "audio/ogg",
}


def media_type(path: Path, codec: str) -> str:
    """What a recording is, for whoever is sent it: by its file's ending, then by its codec."""
    by_ending = SUFFIX_MEDIA_TYPE.get(path.suffix.lower())
    return by_ending or CODEC_MEDIA_TYPE.get(codec, "application/octet-stream")


def write_clip(path: Path, samples: np.ndarray, sample_rate: int, codec: str) -> int:
    """Write a mono clip and return its size in bytes. The file appears atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    clipped = np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0)
    if codec == "opus":
        sf.write(str(tmp), clipped, sample_rate, format="OGG", subtype="OPUS")
    elif codec == "flac":
        sf.write(str(tmp), clipped, sample_rate, format="FLAC", subtype="PCM_16")
    elif codec == "wav":
        sf.write(str(tmp), clipped, sample_rate, format="WAV", subtype="PCM_16")
    else:
        raise ValueError(f"unknown codec {codec!r}")
    tmp.replace(path)
    return path.stat().st_size


def duration_seconds(path: str | Path) -> float:
    info = sf.info(str(path))
    return info.frames / info.samplerate if info.samplerate else 0.0
