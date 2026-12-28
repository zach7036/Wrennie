"""The microphone as an MP3 stream, for players that aren't the app: VLC, a network speaker, Home
Assistant.

It is encoded here, by the sound library the station already uses for recordings, block by block
as the sound arrives and only while someone is listening: nothing runs, and nothing is kept, when
nobody is.
"""

from __future__ import annotations

import threading

import numpy as np
import soundfile as sf

# A constant rate of about 128 kbit/s, which every player takes: how the sound library is asked for it.
_LEVEL = 0.65


def available() -> bool:
    """Whether the station's sound library can write MP3 (libsndfile 1.1 and later can)."""
    return "MP3" in sf.available_formats()


class _Sink:
    """Where the encoder writes. What it has written is handed on at once. When the encoder goes
    back to finish its first frame as it closes, that frame was sent long ago: nothing is done."""

    def __init__(self) -> None:
        self._at = self._end = 0
        self._fresh: list[bytes] = []

    def write(self, data) -> int:
        data = bytes(data)
        if self._at == self._end:
            self._fresh.append(data)
            self._end += len(data)
        self._at += len(data)
        return len(data)

    def seek(self, offset: int, whence: int = 0) -> int:
        self._at = offset if whence == 0 else (self._at + offset if whence == 1 else self._end + offset)
        return self._at

    def tell(self) -> int:
        return self._at

    def flush(self) -> None:
        pass

    def take(self) -> bytes:
        out, self._fresh = b"".join(self._fresh), []
        return out


class Mp3Stream:
    """An MP3 encoder fed a block at a time: ``encode`` gives back whatever frames are finished.

    It is closed only once no block is being encoded. A listener can hang up while one still is, on a
    thread of its own, and an encoder taken away in the middle of its work takes the program with it."""

    def __init__(self, sample_rate: int) -> None:
        self._lock = threading.Lock()
        self._sink = _Sink()
        self._file = sf.SoundFile(
            self._sink,
            mode="w",
            samplerate=sample_rate,
            channels=1,
            format="MP3",
            subtype="MPEG_LAYER_III",
            compression_level=_LEVEL,
            bitrate_mode="CONSTANT",
        )

    def encode(self, samples: np.ndarray) -> bytes:
        with self._lock:
            self._file.write(np.clip(np.asarray(samples, dtype=np.float32).reshape(-1), -1.0, 1.0))
            return self._sink.take()

    def close(self) -> None:
        with self._lock:
            try:
                self._file.close()
            except Exception:  # a stream nobody is listening to any more: there is nobody to tell
                pass
