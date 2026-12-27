"""Whether a newer version of Wrennie is out, and (for a station that asked for it) installing it.

Once a day the station asks GitHub for the project's releases, and takes the newest that is
Wrennie's own (``update.newest_release``: the repository may hold another app's too). The request
carries nothing about the station, and can be turned off (Settings → Advanced). What it learned is
kept in ``meta`` for the app to show: "an update is available", quietly, to the people who run the
station.

With "Install updates automatically" on, a newer release is installed that night by the same
steps as an update asked for by hand (``wrennie/update.py``): signature checked, a backup first,
and back to the old version if the new one doesn't start well, or gets no sound from a microphone
that worked. A version that already failed here isn't tried again on its own.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
import urllib.error
import urllib.request
from collections.abc import Callable

from . import USER_AGENT, __version__
from .settings import DataDir
from .update import RELEASES, newest_release, parts

KEY = "update.latest"
URL = RELEASES
Opener = Callable[..., object]


class NoRelease(Exception):
    """None of the project's releases is Wrennie's and out for everyone."""


def newer(candidate: str | None, than: str = __version__) -> bool:
    return bool(candidate) and parts(candidate) > parts(than)


def _plain(exc: Exception) -> str:
    if isinstance(exc, NoRelease):
        return "No release has been published yet."
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code == 404:
            return "No release has been published yet."
        if exc.code in (403, 429):
            return "GitHub asked the station to wait before asking again."
        return f"GitHub answered with an error ({exc.code})."
    if isinstance(exc, (ValueError, KeyError, TypeError)):
        return "GitHub’s answer wasn’t what the station expected."
    text = str(exc).lower()
    if any(s in text for s in ("getaddrinfo", "name resolution", "nodename", "name or service")):
        return "The station couldn’t reach the internet."
    if "timed out" in text or "timeout" in text:
        return "GitHub didn’t answer in time."
    return "The station couldn’t reach GitHub."


def fetch_latest(opener: Opener | None = None) -> dict:
    """Wrennie's newest release: its version, when it came out, and where its notes are."""
    request = urllib.request.Request(
        URL,
        headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
    )
    with (opener or urllib.request.urlopen)(request, timeout=20) as response:
        found = newest_release(json.loads(response.read()))
    if found is None:
        raise NoRelease()
    return found


# A look that keeps failing is worth its owner's attention only once it has for this long: a night
# without the internet is not.
FAILING_FOR_MS = 7 * 24 * 3600 * 1000


def state(con: sqlite3.Connection) -> dict:
    """What the last look found: ``{"version", "published", "url", "checked_utc_ms", "error",
    "none_out", "failing_since_utc_ms"}`` (empty before the first look), with ``available`` worked
    out against the running version.

    ``error`` is why the look didn't work (the station couldn't ask, or couldn't read the answer),
    and ``failing_since_utc_ms`` when the looks began to fail. That GitHub answered and no release
    of Wrennie is out is not a failure: it is ``none_out``, and nothing newer to have."""
    row = con.execute("SELECT value FROM meta WHERE key = ?", (KEY,)).fetchone()
    try:
        found = json.loads(row[0]) if row else {}
    except ValueError:
        found = {}
    found["available"] = newer(found.get("version"))
    return found


def check(con: sqlite3.Connection, *, now_ms: int, opener: Opener | None = None) -> dict:
    """Look now, and keep what was found (a failed look keeps the last version it knew of)."""
    before = state(con)
    try:
        found = {**fetch_latest(opener), "error": None}
    except Exception as exc:  # no internet, no release yet, an answer that isn't what was expected
        found = {k: before.get(k) for k in ("version", "published", "url")}
        # GitHub answered, and no release of Wrennie is out (or none this station may see): the
        # look worked. (It used to be kept as a failure, which a station whose releases weren't
        # public yet then showed as something wrong, every day.)
        none_out = isinstance(exc, NoRelease) or (isinstance(exc, urllib.error.HTTPError) and exc.code == 404)
        found["error"] = None if none_out else _plain(exc)
        found["none_out"] = none_out
    found["checked_utc_ms"] = now_ms
    found["failing_since_utc_ms"] = (before.get("failing_since_utc_ms") or now_ms) if found["error"] else None
    con.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (KEY, json.dumps(found)),
    )
    return state(con)


def failed_here(data: DataDir, version: str) -> bool:
    """Whether this version was tried on this station and didn't take. (One that got no sound, when
    the version before it didn't either, wasn't at fault: it is tried again.)"""
    try:
        status = json.loads((data.root / "update-status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return (
        status.get("version") == version
        and status.get("state") in ("failed", "rolled back")
        and not status.get("old_too")
    )


def run(data: DataDir, *, now_ms: int | None = None, opener: Opener | None = None) -> str:
    """The nightly job: look for a newer version when the station is asked to, and install it
    when it is asked to do that too."""
    from .store import connect

    settings = data.load()
    if not settings.updates.check:
        return "not looking for updates"
    con = connect(data.db_path)
    try:
        found = check(con, now_ms=now_ms if now_ms is not None else round(time.time() * 1000), opener=opener)
    finally:
        con.close()
    if found.get("error"):
        raise RuntimeError(found["error"])  # the Station page shows why the look failed
    if found.get("none_out") and not found["available"]:
        return "no release of Wrennie is out yet"
    if not found["available"]:
        return f"Wrennie {__version__} is the newest"
    version = found["version"]
    if not settings.updates.automatic:
        return f"Wrennie {version} is out"
    if not os.environ.get("WRENNIE_INSTALL_ROOT"):
        return f"Wrennie {version} is out (this station wasn't set up with the installer, so it can't update itself)"
    if failed_here(data, version):
        return f"Wrennie {version} is out, but it didn't work here before, so it won't be installed automatically"
    request = data.root / "update-request"
    if not request.exists():
        request.write_text(json.dumps({"version": version}), encoding="utf-8")
    return f"asked for the update to Wrennie {version}"
