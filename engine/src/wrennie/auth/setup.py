"""The first account, and slowing down password guessing.

A new station has no accounts. The first person to set it up needs the setup code, which Wrennie
prints when it starts and keeps in ``<data>/setup-code`` (readable only by the station's user), so
someone who can merely reach the page can't claim the station. Being on the station itself
(localhost) earns no trust either.
"""

from __future__ import annotations

import hmac
import os
import secrets
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

CODE_FILE = "setup-code"
_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I/L to misread


def _new_code() -> str:
    raw = "".join(secrets.choice(_ALPHABET) for _ in range(8))
    return f"{raw[:4]}-{raw[4:]}"


def ensure_code(root: Path) -> str:
    """The setup code, made (and saved) if there isn't one yet."""
    path = Path(root) / CODE_FILE
    if path.exists():
        code = path.read_text(encoding="utf-8").strip()
        if code:
            return code
    code = _new_code()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(code + "\n")
    return code


def check_code(root: Path, given: str) -> bool:
    path = Path(root) / CODE_FILE
    if not path.exists():
        return False
    expected = path.read_text(encoding="utf-8").strip().upper()
    offered = given.strip().upper().replace(" ", "")
    if "-" not in offered and len(offered) == 8:
        offered = f"{offered[:4]}-{offered[4:]}"
    return bool(expected) and hmac.compare_digest(expected.encode(), offered.encode())


def clear_code(root: Path) -> None:
    try:
        (Path(root) / CODE_FILE).unlink()
    except FileNotFoundError:
        pass


class Throttle:
    """Slows repeated wrong passwords: after five in a row for a name or an address, each further
    try waits twice as long as the last (up to five minutes). Kept in memory; a restart forgets.

    A try is counted as it is let in (``attempt``), before its password is looked at, and forgiven
    when it was right (``succeeded``): counted only afterwards, any number sent at the same moment
    all got in. And only so many are looked at or wait their turn at a time (``place``): the rest
    are turned away at once, and don't hold up the rest of the app."""

    FREE = 5
    MAX_WAIT_S = 300.0
    PLACES = 8

    def __init__(self, clock=time.monotonic) -> None:
        self.clock = clock
        self._failures: dict[str, tuple[int, float]] = {}
        self._lock = threading.Lock()
        self._busy = 0

    def attempt(self, *keys: str) -> float:
        """Let a try in, counted as a wrong one until ``succeeded`` says otherwise; or the seconds to
        wait before another is allowed."""
        with self._lock:
            if (wait := self.wait(*keys)) > 0:
                return wait
            self.failed(*keys)
            return 0.0

    @contextmanager
    def place(self) -> Iterator[bool]:
        """A place among the few whose password is looked at; False when all are taken."""
        with self._lock:
            free = self._busy < self.PLACES
            self._busy += free
        try:
            yield free
        finally:
            if free:
                with self._lock:
                    self._busy -= 1

    def wait(self, *keys: str) -> float:
        """Seconds to wait before another try is allowed (0 when it's allowed now)."""
        now = self.clock()
        return max([0.0, *(self._failures.get(k, (0, 0.0))[1] - now for k in keys)])

    def failed(self, *keys: str) -> None:
        now = self.clock()
        for key in keys:
            count = self._failures.get(key, (0, 0.0))[0] + 1
            delay = 0.0 if count <= self.FREE else min(self.MAX_WAIT_S, 2.0 ** (count - self.FREE))
            self._failures[key] = (count, now + delay)
        if len(self._failures) > 10_000:  # never grow without bound
            self._failures.clear()

    def succeeded(self, *keys: str) -> None:
        for key in keys:
            self._failures.pop(key, None)
