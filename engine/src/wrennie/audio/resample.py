"""Band-limited sample-rate conversion for whole signals (polyphase windowed sinc).

Live capture asks the capture tool (arecord or ffmpeg) for the model's rate directly,
so this is used for recordings made at other rates, such as 44.1 kHz files.
"""

from __future__ import annotations

from math import gcd

import numpy as np

_TAPS_PER_PHASE = 24
_KAISER_BETA = 8.0  # about 80 dB of stop-band rejection
_BLOCK = 1 << 15


def resample(signal: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
    """Resample a mono float signal from ``src_rate`` to ``dst_rate``."""
    x = np.asarray(signal, dtype=np.float32).reshape(-1)
    if src_rate == dst_rate or len(x) == 0:
        return x.copy()
    g = gcd(src_rate, dst_rate)
    up, down = dst_rate // g, src_rate // g

    # Prototype low-pass filter at the upsampled rate, cut off at the narrower Nyquist.
    half = _TAPS_PER_PHASE // 2 * max(up, down) // up * up  # a multiple of `up`
    half = max(half, up)
    n = np.arange(-half, half + 1, dtype=np.float64)
    cutoff = 1.0 / max(up, down)
    taps = cutoff * np.sinc(cutoff * n) * np.kaiser(len(n), _KAISER_BETA)
    taps *= up / taps.sum()

    # Split into `up` phases so each output sample needs only len(taps)/up multiplies.
    n_taps = len(taps)
    per_phase = -(-n_taps // up)
    padded = np.zeros(per_phase * up, dtype=np.float64)
    padded[:n_taps] = taps
    phases = padded.reshape(per_phase, up).T[:, ::-1].astype(np.float32)  # phases[p, m]

    n_out = int(np.ceil(len(x) * up / down))
    xp = np.concatenate([np.zeros(per_phase, np.float32), x, np.zeros(2 * per_phase + down, np.float32)])
    out = np.empty(n_out, dtype=np.float32)
    # Output k sits at k * down + half in the upsampled stream; its phase is that position's
    # remainder by `up`, and the newest input sample it uses is the quotient. So the outputs
    # k = r, r + up, r + 2 up, ... share one phase and step `down` input samples each: one matrix
    # product per r, over a view of the input (no copy but numpy's own, a block at a time).
    spans = np.lib.stride_tricks.sliding_window_view(xp, per_phase)
    for r in range(min(up, n_out)):
        pos = r * down + half
        taps_r = phases[pos % up]
        first = pos // up + 1  # where output r's span starts in xp
        count = len(range(r, n_out, up))
        for begin in range(0, count, _BLOCK):
            n = min(_BLOCK, count - begin)
            at = first + begin * down
            rows = spans[at : at + (n - 1) * down + 1 : down]
            out[r + begin * up : r + (begin + n) * up : up] = rows @ taps_r
    return out
