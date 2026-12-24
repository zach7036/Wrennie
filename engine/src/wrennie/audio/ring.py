"""A fixed-size ring buffer of mono audio addressed by absolute sample index.

The writer (a capture thread) appends; readers ask for any range that is still held.
Absolute indices make timestamps exact: sample ``n`` of a source always maps to the
same moment, no matter how the buffer wraps.
"""

from __future__ import annotations

import threading

import numpy as np


class AudioGone(LookupError):
    """The requested samples have already been overwritten."""


class RingBuffer:
    def __init__(self, capacity: int, dtype: type = np.float32) -> None:
        if capacity <= 0:
            raise ValueError("capacity must be positive")
        self._buf = np.zeros(capacity, dtype=dtype)
        self._cap = capacity
        self._end = 0  # absolute index one past the newest sample
        self._cond = threading.Condition()

    @property
    def capacity(self) -> int:
        return self._cap

    @property
    def end(self) -> int:
        """Absolute index one past the newest sample written."""
        with self._cond:
            return self._end

    @property
    def start(self) -> int:
        """Absolute index of the oldest sample still held."""
        with self._cond:
            return max(0, self._end - self._cap)

    def write(self, samples: np.ndarray) -> None:
        samples = np.asarray(samples, dtype=self._buf.dtype).reshape(-1)
        total = len(samples)
        if total == 0:
            return
        with self._cond:
            if total >= self._cap:
                keep = samples[-self._cap :]
                pos = (self._end + total - self._cap) % self._cap
                first = self._cap - pos
                self._buf[pos:] = keep[:first]
                self._buf[:pos] = keep[first:]
            else:
                pos = self._end % self._cap
                first = min(total, self._cap - pos)
                self._buf[pos : pos + first] = samples[:first]
                if first < total:
                    self._buf[: total - first] = samples[first:]
            self._end += total
            self._cond.notify_all()

    def read(self, start: int, stop: int) -> np.ndarray:
        """Copy samples [start, stop). Raises AudioGone if part of the range was overwritten."""
        if stop < start:
            raise ValueError("stop before start")
        with self._cond:
            oldest = max(0, self._end - self._cap)
            if start < oldest:
                raise AudioGone(f"samples from {start} are gone (oldest held is {oldest})")
            if stop > self._end:
                raise ValueError(f"samples up to {stop} have not arrived (newest is {self._end})")
            n = stop - start
            out = np.empty(n, dtype=self._buf.dtype)
            pos = start % self._cap
            first = min(n, self._cap - pos)
            out[:first] = self._buf[pos : pos + first]
            if first < n:
                out[first:] = self._buf[: n - first]
            return out

    def wait_for(self, index: int, timeout: float | None = None) -> bool:
        """Block until sample ``index`` has been written (``end > index``) or the timeout passes."""
        with self._cond:
            return self._cond.wait_for(lambda: self._end > index, timeout=timeout)
