"""Audio sources: where sound comes from.

Every source delivers mono float32 samples at a fixed rate. Live sources run a
battle-tested capture tool as a child process (``arecord`` for local microphones,
``ffmpeg`` for RTSP cameras and network microphones) and read raw PCM from it, so
format conversion and resampling happen in fast native code.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import threading
from abc import ABC, abstractmethod
from pathlib import Path

import numpy as np

from .. import soundcards
from .files import read_mono

log = logging.getLogger(__name__)

# When a capture tool is missing, what to do about it.
MISSING_TOOL = {
    "ffmpeg": "Streams need ffmpeg, a free audio tool that isn't installed yet."
    " On a Raspberry Pi, run: sudo apt install ffmpeg",
    "arecord": "Microphones need arecord, which isn't installed yet."
    " On a Raspberry Pi, run: sudo apt install alsa-utils",
}


class SourceError(RuntimeError):
    pass


def find_tool(name: str) -> str | None:
    """Where a capture tool is: ``$WRENNIE_FFMPEG`` for ffmpeg, then the PATH, then (for ffmpeg)
    the copy that comes with the imageio-ffmpeg package on computers without one."""
    if name == "ffmpeg" and (env := os.environ.get("WRENNIE_FFMPEG")):
        return env
    if found := shutil.which(name):
        return found
    if name == "ffmpeg":
        try:
            import imageio_ffmpeg

            return imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:  # not installed, or its binary is missing
            return None
    return None


class AudioSource(ABC):
    """A stream of mono float32 audio at ``sample_rate``."""

    kind: str = "abstract"
    live: bool = False
    delay_ms: int = 0  # how far behind real time the audio arrives (a stream's buffering)
    device: str | None = None  # a microphone's, as it is set

    def __init__(self, name: str, sample_rate: int) -> None:
        self.name = name
        self.sample_rate = sample_rate

    @property
    def opened(self) -> str | None:
        """The microphone that is recorded from: another name than it is set by, where none was
        chosen. None for what isn't one."""
        return self.device

    def open(self) -> None:  # noqa: B027 - optional hook
        """Start producing audio."""

    @abstractmethod
    def read(self, frames: int) -> np.ndarray | None:
        """Return up to ``frames`` samples, blocking if live; None at the end of the stream."""

    def close(self) -> None:  # noqa: B027 - optional hook
        """Stop producing audio and release resources."""

    def describe(self) -> dict:
        return {"name": self.name, "kind": self.kind, "sample_rate": self.sample_rate, "live": self.live}


class ArraySource(AudioSource):
    """Serve samples from memory. Used for recordings and tests."""

    kind = "array"

    def __init__(self, name: str, samples: np.ndarray, sample_rate: int) -> None:
        super().__init__(name, sample_rate)
        self._samples = np.asarray(samples, dtype=np.float32).reshape(-1)
        self._pos = 0

    def read(self, frames: int) -> np.ndarray | None:
        if self._pos >= len(self._samples):
            return None
        block = self._samples[self._pos : self._pos + frames]
        self._pos += len(block)
        return block


class FileSource(ArraySource):
    """Analyse a recording (WAV, FLAC, OGG and anything else libsndfile reads)."""

    kind = "file"

    def __init__(self, name: str, path: str | Path, sample_rate: int) -> None:
        self.path = Path(path)
        super().__init__(name, read_mono(self.path, sample_rate), sample_rate)

    def describe(self) -> dict:
        return {**super().describe(), "path": str(self.path)}


class ProcessSource(AudioSource):
    """Read signed 16-bit little-endian PCM from a child process's stdout: mono, or stereo of
    which one side is kept (``pick``: 0 for the left, 1 for the right)."""

    kind = "process"
    live = True

    def __init__(self, name: str, command: list[str], sample_rate: int) -> None:
        super().__init__(name, sample_rate)
        self.command = command
        self.channels = 1
        self.pick = 0
        self.address: str | None = None  # a stream's, never said: a camera's may hold its password
        self.usb_first = False  # which one it is where none is chosen (``soundcards.automatic``)
        self._proc: subprocess.Popen[bytes] | None = None
        self._stderr_tail: list[str] = []
        self._lock = threading.Lock()

    @classmethod
    def alsa(
        cls, name: str, device: str = "default", sample_rate: int = 48000, channel: str = "mix"
    ) -> ProcessSource:
        """A local microphone through ALSA. Use a ``plughw:`` device to let ALSA convert formats.
        ``channel`` "left" or "right" records both sides and keeps that one; "mix" lets ALSA make
        one channel of them."""
        one_side = channel in ("left", "right")
        source = cls(
            name,
            [
                "arecord",
                "-q",
                "-D",
                device,
                "-t",
                "raw",
                "-f",
                "S16_LE",
                "-c",
                "2" if one_side else "1",
                "-r",
                str(sample_rate),
            ],
            sample_rate,
        )
        source.kind, source.device = "alsa", device
        if one_side:
            source.channels, source.pick = 2, int(channel == "right")
        return source

    @classmethod
    def stream(cls, name: str, url: str, sample_rate: int = 48000, channel: str = "mix") -> ProcessSource:
        """An RTSP camera, an Icecast/HTTP stream or a network microphone, decoded by ffmpeg.
        A stream that stalls for 15 seconds ends, so the engine starts it again; HTTP streams also
        reconnect by themselves after a dropped connection. ``channel`` "left" or "right" keeps
        that side of a stereo stream."""
        side = {"left": ["-af", "pan=mono|c0=c0"], "right": ["-af", "pan=mono|c0=c1"]}.get(channel, [])
        scheme = url.split("://", 1)[0].lower()
        if scheme.startswith("rtsp"):
            transport = ["-rtsp_transport", "tcp", "-timeout", "15000000"]
        elif scheme in ("http", "https"):
            transport = [
                "-reconnect",
                "1",
                "-reconnect_streamed",
                "1",
                "-reconnect_on_network_error",
                "1",
                "-reconnect_delay_max",
                "10",
                "-rw_timeout",
                "15000000",
            ]
        else:
            transport = ["-rw_timeout", "15000000"]
        source = cls(
            name,
            [
                "ffmpeg",
                "-nostdin",
                "-hide_banner",
                "-loglevel",
                "error",
                *transport,
                "-i",
                url,
                "-vn",
                *side,
                "-ac",
                "1",
                "-ar",
                str(sample_rate),
                "-f",
                "s16le",
                "-",
            ],
            sample_rate,
        )
        source.kind, source.address = "stream", url
        return source

    @property
    def opened(self) -> str | None:
        return None if self.device is None else self.command[self.command.index("-D") + 1]

    def open(self) -> None:
        tool = find_tool(self.command[0])
        if tool is None:
            raise SourceError(MISSING_TOOL.get(self.command[0], f"{self.command[0]} is not installed"))
        if self.device == soundcards.DEFAULT:
            # (Looked up each time it starts: a microphone may be plugged in while the station runs.)
            at = self.command.index("-D") + 1
            before, self.command[at] = self.command[at], soundcards.automatic(self.usb_first)
            if self.command[at] != before:
                log.info("%s: no microphone was chosen, so it listens to %s", self.name, self.command[at])
        with self._lock:
            self._proc = subprocess.Popen(
                [tool, *self.command[1:]],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
                env=soundcards.in_english(),  # (why it stopped is said in plain words: ``audio.probe``)
            )
        threading.Thread(target=self._drain_stderr, name=f"{self.name}-stderr", daemon=True).start()

    def _drain_stderr(self) -> None:
        proc = self._proc
        if proc is None or proc.stderr is None:
            return
        for raw in proc.stderr:
            line = raw.decode("utf-8", "replace").strip()
            if self.address:
                given = self.command[self.command.index("-i") + 1]  # (a test may have put another one in)
                for address in {self.address, given}:
                    line = line.replace(address, address.split("://", 1)[0] + "://…")
            if line:
                self._stderr_tail = (self._stderr_tail + [line])[-5:]

    def read(self, frames: int) -> np.ndarray | None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            raise SourceError("source is not open")
        frame = 2 * self.channels  # bytes in one moment of sound
        want = frames * frame
        chunks: list[bytes] = []
        got = 0
        while got < want:
            chunk = proc.stdout.read(want - got)
            if not chunk:
                break
            chunks.append(chunk)
            got += len(chunk)
        if got < frame:
            code = proc.poll()
            detail = "; ".join(self._stderr_tail) or "no output"
            raise SourceError(f"{self.command[0]} stopped (exit {code}): {detail}")
        data = b"".join(chunks)
        usable = len(data) - len(data) % frame
        samples = np.frombuffer(data[:usable], dtype="<i2")
        if self.channels > 1:
            samples = samples.reshape(-1, self.channels)[:, self.pick]
        return samples.astype(np.float32) / 32768.0

    def close(self) -> None:
        with self._lock:
            proc, self._proc = self._proc, None
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()

    def describe(self) -> dict:
        return {**super().describe(), "command": self.command[0]}
