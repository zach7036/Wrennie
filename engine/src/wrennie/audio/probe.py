"""Listening to a microphone or stream for a moment, to check it works (Settings → Listening → Test)."""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass

import numpy as np

from ..config import redact
from .sources import AudioSource

SILENT_DB = -70.0  # quieter than this, the microphone is probably unplugged or muted
LOUD_DB = -6.0  # louder than this, it's likely clipping

# What ffmpeg and arecord say when something's wrong, in words anyone can act on.
REASONS: list[tuple[tuple[str, ...], str]] = [
    (
        ("401", "unauthorized"),
        "The stream needs a user name and password, or the ones you entered are wrong.",
    ),
    (("403", "forbidden"), "The stream didn't let the station in. Check the user name and password."),
    (
        ("404", "not found"),
        "Nothing is streaming at that address. Check the part after the name (like /stream).",
    ),
    (
        ("connection refused", "actively refused"),
        "Nothing answered at that address. Check the address and make sure the other device is turned on.",
    ),
    (
        ("timed out", "timeout", "no route to host", "network is unreachable"),
        "That address took too long to answer. Make sure the device is turned on and on the same network.",
    ),
    (
        (
            "name or service not known",
            "could not resolve",
            "failed to resolve",
            "getaddrinfo",
            "no such host",
            "name resolution",
        ),
        "That name couldn't be found on the network. Try its IP address instead (like 192.168.1.20).",
    ),
    (("invalid data found",), "That address answered, but it didn't send sound Wrennie can use."),
    (
        ("device or resource busy",),
        "Another program is using that microphone. Close that program, or share the microphone as a stream.",
    ),
    (
        ("no such device", "cannot find card", "audio open error"),
        "That microphone wasn't found. Make sure it's plugged in and the name is right.",
    ),
]


def plain_reason(reason: str) -> str:
    """``reason`` in plain words when it's a failure people meet often; otherwise as it is."""
    low = reason.lower()
    for needles, words in REASONS:
        if any(n in low for n in needles):
            return words
    return reason


@dataclass
class Probe:
    ok: bool
    seconds: float
    level_db: float | None
    peak_db: float | None
    message: str
    detail: str | None = None  # what the capture tool said, when the message puts it in other words

    def as_dict(self) -> dict:
        return {
            "ok": self.ok,
            "seconds": round(self.seconds, 1),
            "level_db": None if self.level_db is None else round(self.level_db, 1),
            "peak_db": None if self.peak_db is None else round(self.peak_db, 1),
            "message": self.message,
            "detail": self.detail,
        }


def _db(value: float) -> float:
    return 20 * math.log10(max(value, 1e-9))


def listen_briefly(source: AudioSource, seconds: float = 3.0, deadline_s: float = 10.0) -> Probe:
    """Open ``source``, read up to ``seconds`` of audio (giving up after ``deadline_s``), close it,
    and say how loud it was in plain words."""
    rate = source.sample_rate
    blocks: list[np.ndarray] = []
    failure: list[str] = []
    started = time.monotonic()

    def work() -> None:
        try:
            source.open()
            got = 0
            while got < seconds * rate and time.monotonic() - started < deadline_s:
                block = source.read(rate // 4)
                if block is None:
                    break
                blocks.append(block)
                got += len(block)
        except Exception as exc:  # reported to the person testing, credentials taken out
            failure.append(redact(str(exc)))

    worker = threading.Thread(target=work, name=f"probe-{source.name}", daemon=True)
    worker.start()
    worker.join(deadline_s)
    source.close()  # also stops a capture tool still waiting for audio
    worker.join(2.0)
    heard = np.concatenate(blocks) if blocks else np.zeros(0, dtype=np.float32)
    took = len(heard) / rate
    if not len(heard):
        if not failure:
            return Probe(False, 0.0, None, None, f"No audio arrived in {deadline_s:.0f} seconds.")
        words = plain_reason(failure[0])
        return Probe(False, 0.0, None, None, words, None if words == failure[0] else failure[0])
    level, peak = _db(float(np.sqrt(np.mean(np.square(heard))))), _db(float(np.max(np.abs(heard))))
    if level < SILENT_DB:
        message = (
            "It's connected, but there's no sound. Make sure the microphone is plugged in and not muted."
        )
    elif peak > LOUD_DB:
        message = f"Hearing it, but it's very loud (peaks at {peak:.0f} dB): turn the input down a little."
    else:
        message = f"Hearing it clearly: about {level:.0f} dB, peaks at {peak:.0f} dB."
    return Probe(level >= SILENT_DB, took, level, peak, message)
