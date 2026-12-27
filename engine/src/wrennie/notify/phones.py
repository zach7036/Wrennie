"""Phones being set up for alerts right now.

A phone only lets a secure (https) page send it alerts, and a station at home has none. So the app
shows a code that opens a page of Wrennie's website on the phone (phone.html there), which asks the
phone. What the phone answers has to come back to the station: that page opens one of the station
itself, over the network at home, and gives it the answer (the app's /phone page). Nobody need be
signed in on the phone, so the code is what says the answer may be taken. It is long and random, and
good for one phone and for an hour, or for as long as the page that shows it is open. Until a phone has
used it, whoever asks for a code again gets the same one: the page then never waits for another code
than the one the phone was shown.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

PHONES = ("iPhone", "iPad", "Android phone", "Android tablet")  # what a phone may say it is
LETTERS = "abcdefghijkmnpqrstuvwxyz23456789"
KEPT_S = 3600.0
MOST = 50


@dataclass
class Setup:
    user_id: int | None  # who asked for the code
    until: float
    state: str = "waiting"  # then "trying", and "done" or "failed" (which may be tried again)
    message: str | None = None  # why it failed
    endpoint: str | None = None  # the phone that is done
    target_id: int | None = None


class Codes:
    """The codes that are out, in memory: a restart ends them, and the page that shows one says so."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._out: dict[str, Setup] = {}
        self._lock = threading.Lock()

    def new(self, user_id: int | None) -> str:
        """A code for a phone: the one this person already has, while no phone has used it."""
        with self._lock:
            now = self._clock()
            for code, setup in reversed(self._out.items()):
                if setup.user_id == user_id and setup.until >= now and setup.state in ("waiting", "failed"):
                    setup.until, setup.state, setup.message = now + KEPT_S, "waiting", None
                    return code
            code = "".join(secrets.choice(LETTERS) for _ in range(16))
            while len(self._out) >= MOST:
                del self._out[next(iter(self._out))]
            self._out[code] = Setup(user_id, now + KEPT_S)
            return code

    def get(self, code: str, *, watched: bool = False) -> Setup | None:
        """What a code stands for, or None when it isn't one (any more). ``watched``: it is on a
        screen right now, and stays good."""
        with self._lock:
            now = self._clock()
            setup = self._out.get(code)
            if setup is None or setup.until < now:
                return None
            if watched:
                setup.until = now + KEPT_S
            return setup
