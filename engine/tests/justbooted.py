"""A pytest plugin: the clock as on a computer that has only just started.

``time.monotonic`` counts from when the computer started, and on a machine that has just started
(CI's are; so is a Pi after a power cut) it is a small number. Code that takes "never run" for 0 on
that clock, or waits for it to pass some interval, works on a long-running desk computer and fails
there. Run the tests this way as well as the usual way:

    python -m pytest -q -p tests.justbooted
"""

from __future__ import annotations

import time

_monotonic, _monotonic_ns = time.monotonic, time.monotonic_ns
_began, _began_ns = _monotonic(), _monotonic_ns()


def _since_start() -> float:
    return _monotonic() - _began + 1.0  # a second after starting


def _since_start_ns() -> int:
    return _monotonic_ns() - _began_ns + 1_000_000_000


time.monotonic = _since_start
time.monotonic_ns = _since_start_ns
