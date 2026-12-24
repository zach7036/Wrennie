"""Lowering a recording's pitch without changing its speed.

Many birds sing between 4 and 8 kHz, where hearing fades first with age. Played an octave lower at
the same speed, a warbler's song lands where it can be heard again, with its rhythm intact.

Two steps: the sound is resampled so it would play lower and slower, then shortened back to its
length by a phase vocoder (short overlapping windows are re-spaced, with each frequency's phase
carried forward so tones stay steady). All in numpy: no other program is needed, and a clip of a
few seconds takes a fraction of a second.

``lower_pitch`` does a whole recording; ``LivePitch`` does the same to sound as it arrives, block by
block, for listening live.
"""

from __future__ import annotations

import numpy as np

from .resample import resample

_FFT = 2048
_HOP_OUT = _FFT // 8  # windows overlap by seven eighths on the way out
LOWEST = -24  # semitones: two octaves


def lower_pitch(samples: np.ndarray, sample_rate: int, semitones: float) -> np.ndarray:
    """``samples`` at the same length and speed, every sound ``semitones`` lower (a negative number
    down to ``LOWEST``; 0 gives the sound back unchanged)."""
    x = np.asarray(samples, dtype=np.float32).reshape(-1)
    semitones = max(LOWEST, min(0.0, float(semitones)))
    if semitones == 0 or len(x) < _FFT:
        return x.copy()
    ratio = 2.0 ** (semitones / 12.0)  # 0.5 for an octave down
    # Longer and lower: as if the recording were played slowly.
    slow = resample(x, sample_rate, round(sample_rate / ratio))
    out = _time_scale(slow, len(x) / len(slow))
    if len(out) < len(x):
        out = np.concatenate([out, np.zeros(len(x) - len(out), np.float32)])
    return out[: len(x)].astype(np.float32)


class LivePitch:
    """Lowers the pitch of sound as it arrives, one block after another.

    The same two steps as ``lower_pitch``, kept going across blocks: each block is stretched (a
    line drawn between its samples), and the stretched sound is shortened again window by window,
    each frequency's phase carried from one window to the next, and from one block to the next, so
    a steady note stays steady. What comes out is as long as what went in, a few hundredths of a
    second late; and however the sound is cut into blocks, the same comes out.
    """

    def __init__(self, sample_rate: int, semitones: float) -> None:
        self.rate = sample_rate
        self.ratio = 2.0 ** (max(LOWEST, min(0.0, float(semitones))) / 12.0)  # 0.5 for an octave down
        self._window = np.hanning(_FFT + 1)[:-1].astype(np.float32)
        self._hop_in = _HOP_OUT / self.ratio
        self._per_sample = 2 * np.pi * np.arange(_FFT // 2 + 1) / _FFT
        # Stretched, the sound has nothing real above this: what is there is the stretching's echo.
        self._top = int(np.ceil(self.ratio * (_FFT // 2))) + 1
        self._gain = 1.0 / float(np.sum(self._window[::_HOP_OUT] ** 2))
        self._taken = 0  # samples taken in so far
        self._last = 0.0  # the last of them, to draw the next line from
        self._made = 0  # stretched samples made so far
        # Stretched sound no window has finished with (it begins with half a window of quiet), and
        # where its first sample is in the stretched sound.
        self._slow = np.zeros(_FFT // 2, np.float32)
        self._slow_at = -(_FFT // 2)
        self._windows = 0  # windows taken so far
        self._start = 0  # where the last one began
        self._phase: np.ndarray | None = None  # its phases as measured, and as sent out
        self._carried: np.ndarray | None = None
        self._tail = np.zeros(_FFT, np.float32)  # windows laid over each other, not yet complete

    def process(self, samples: np.ndarray) -> np.ndarray:
        """The next block, lowered. (What comes back may be a little shorter or longer than the
        block: whole windows are sent as they are finished.)"""
        x = np.asarray(samples, dtype=np.float32).reshape(-1)
        if not len(x):
            return np.zeros(0, np.float32)
        self._stretch(x)
        starts = []
        while True:
            start = int(round(self._windows * self._hop_in)) - _FFT // 2
            if start + _FFT > self._slow_at + len(self._slow):
                break
            starts.append(start)
            self._windows += 1
        if not starts:
            return np.zeros(0, np.float32)
        begin = np.asarray(starts, dtype=np.int64)
        frames = self._slow[(begin - self._slow_at)[:, None] + np.arange(_FFT)[None, :]] * self._window
        spectrum = np.fft.rfft(frames, axis=1)
        magnitude = np.abs(spectrum)
        magnitude[:, self._top :] = 0.0
        phase = np.angle(spectrum)

        # How fast each frequency's phase really turns between windows, carried forward at the
        # spacing the windows are sent out with.
        first = self._phase is None
        earlier = np.vstack([phase[:1] if first else self._phase[None, :], phase[:-1]])
        before = np.concatenate([[begin[0] if first else self._start], begin[:-1]])
        steps = np.maximum(1, begin - before)[:, None]
        drift = phase - earlier - self._per_sample[None, :] * steps
        drift -= 2 * np.pi * np.round(drift / (2 * np.pi))
        turning = (self._per_sample[None, :] + drift / steps) * _HOP_OUT
        if first:
            turning[0] = 0.0  # the first window goes out as it came in
        carried = (phase[0] if first else self._carried)[None, :] + np.cumsum(turning, axis=0)
        self._phase, self._carried, self._start = phase[-1], np.mod(carried[-1], 2 * np.pi), int(begin[-1])

        pieces = (
            np.fft.irfft(magnitude * np.exp(1j * carried), n=_FFT, axis=1).astype(np.float32) * self._window
        )
        out = np.empty(len(starts) * _HOP_OUT, np.float32)
        tail = self._tail
        for i in range(len(starts)):
            tail += pieces[i]
            out[i * _HOP_OUT : (i + 1) * _HOP_OUT] = tail[:_HOP_OUT]
            tail = np.concatenate([tail[_HOP_OUT:], np.zeros(_HOP_OUT, np.float32)])
        self._tail = tail

        # Let go of the stretched sound no window will ask for again.
        needed = int(round(self._windows * self._hop_in)) - _FFT // 2
        done = max(0, min(len(self._slow), needed - self._slow_at))
        if done:
            self._slow = self._slow[done:]
            self._slow_at += done
        return out * self._gain

    def _stretch(self, x: np.ndarray) -> None:
        """Add ``x`` to the stretched sound: its sample j is the sound at j * ratio, on a line
        between the two samples either side."""
        known = np.concatenate([np.array([self._last], np.float32), x])  # from the sample before x
        end = self._taken + len(x) - 1  # the last sample there is
        last = int(np.ceil(end / self.ratio)) - 1  # the last j with j * ratio < end
        if last >= self._made:
            at = np.arange(self._made, last + 1, dtype=np.float64) * self.ratio - (self._taken - 1)
            whole = np.floor(at).astype(np.int64)
            part = (at - whole).astype(np.float32)
            self._slow = np.concatenate([self._slow, known[whole] * (1 - part) + known[whole + 1] * part])
            self._made = last + 1
        self._taken += len(x)
        self._last = float(x[-1])


def _time_scale(x: np.ndarray, factor: float) -> np.ndarray:
    """``x`` made ``factor`` times as long (shorter when below 1) at the same pitch."""
    window = np.hanning(_FFT + 1)[:-1].astype(np.float32)
    hop_in = _HOP_OUT / factor
    pad = np.concatenate([np.zeros(_FFT // 2, np.float32), x, np.zeros(_FFT, np.float32)])
    count = max(2, int((len(pad) - _FFT) / hop_in) + 1)
    starts = np.minimum(np.round(np.arange(count) * hop_in).astype(np.int64), len(pad) - _FFT)
    frames = pad[starts[:, None] + np.arange(_FFT)[None, :]] * window
    spectrum = np.fft.rfft(frames, axis=1)
    magnitude = np.abs(spectrum)
    phase = np.angle(spectrum)

    # How fast each frequency's phase really turns between windows, then carried forward at the
    # new spacing.
    bins = np.arange(spectrum.shape[1])
    per_sample = 2 * np.pi * bins / _FFT
    steps = np.maximum(1, np.diff(starts))[:, None]
    drift = phase[1:] - phase[:-1] - per_sample[None, :] * steps
    drift -= 2 * np.pi * np.round(drift / (2 * np.pi))
    turning = per_sample[None, :] + drift / steps
    carried = np.empty_like(phase)
    carried[0] = phase[0]
    carried[1:] = phase[0][None, :] + np.cumsum(turning * _HOP_OUT, axis=0)

    pieces = np.fft.irfft(magnitude * np.exp(1j * carried), n=_FFT, axis=1).astype(np.float32) * window
    length = (count - 1) * _HOP_OUT + _FFT
    out = np.zeros(length, np.float32)
    weight = np.zeros(length, np.float32)
    squared = window * window
    for i in range(count):
        at = i * _HOP_OUT
        out[at : at + _FFT] += pieces[i]
        weight[at : at + _FFT] += squared
    out /= np.maximum(weight, 1e-3)
    lead = round(_FFT // 2 * factor)  # the padding at the front, at its new length
    return out[lead : lead + round(len(x) * factor)]
