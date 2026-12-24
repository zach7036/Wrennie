"""The station's picture on its front page: a photo someone uploaded, or a still the station
fetches from a camera on its own network.

The station does the fetching, so the camera needn't be reachable from wherever the app is opened
(and its password never leaves the station). A still is kept for a minute, so a page open on ten
phones asks the camera once; when the camera doesn't answer, the last still is shown for a few
minutes more rather than a hole.

Whatever arrives is judged by what its bytes are, never by what it calls itself: only a JPEG, PNG,
WebP or GIF of a sensible size is ever stored or passed on.
"""

from __future__ import annotations

import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

from . import PRODUCT
from .settings import DataDir
from .weather import _StayPut

MAX_BYTES = 8 * 1024 * 1024
FRESH_S = 60  # how long a still from the camera is used before asking again
STALE_S = 10 * 60  # how long the last still stands in when the camera doesn't answer
TIMEOUT_S = 8  # how long the camera may take to answer, and between the parts of its answer
DEADLINE_S = 20  # ...and to send the whole picture
NAME = "station-picture"
VIDEO = (
    "The camera answered with something that isn’t a picture. It needs the address of a "
    "still picture (a snapshot), not of its video."
)

Fetch = Callable[[str, str | None, str | None], bytes]


class PictureError(ValueError):
    """Why there is no picture, in plain words."""


def kind_of(data: bytes) -> tuple[str, str] | None:
    """(extension, media type) for the picture formats browsers show; None for anything else."""
    if data[:3] == b"\xff\xd8\xff":
        return "jpg", "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png", "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp", "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif", "image/gif"
    return None


def _checked(data: bytes) -> tuple[str, str]:
    if len(data) > MAX_BYTES:
        raise PictureError("That picture is larger than 8 MB. A smaller one will do.")
    kind = kind_of(data)
    if kind is None:
        raise PictureError("That isn’t a picture the app can show: use a JPEG, PNG or WebP.")
    return kind


# -- a photo someone uploaded -------------------------------------------------------------------------


def uploaded(data: DataDir) -> Path | None:
    """The uploaded photo, if there is one."""
    folder = data.root / "media"
    found = sorted(folder.glob(f"{NAME}.*")) if folder.is_dir() else []
    return found[0] if found else None


def save_upload(data: DataDir, body: bytes) -> dict:
    """Keep ``body`` as the station's photo (replacing the one before)."""
    extension, media = _checked(body)
    folder = data.root / "media"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{NAME}.{extension}"
    part = folder / f"{NAME}.part"
    part.write_bytes(body)
    for old in folder.glob(f"{NAME}.*"):
        if old not in (target, part):
            old.unlink(missing_ok=True)
    part.replace(target)
    return {"bytes": len(body), "type": media}


def remove_upload(data: DataDir) -> bool:
    found = uploaded(data)
    if found is None:
        return False
    found.unlink(missing_ok=True)
    return True


# -- a still from a camera -------------------------------------------------------------------------------


def fetch(url: str, username: str | None = None, password: str | None = None) -> bytes:
    """One still from the camera's snapshot address. It signs in the way the camera asks (Basic or
    Digest), is never sent on to another address, and is given seconds to answer, not for ever
    (whoever is looking at the Today page is waiting for it)."""
    handlers: list = [_StayPut]
    if username:
        passwords = urllib.request.HTTPPasswordMgrWithDefaultRealm()
        passwords.add_password(None, url, username, password or "")
        handlers += [
            urllib.request.HTTPBasicAuthHandler(passwords),
            urllib.request.HTTPDigestAuthHandler(passwords),
        ]
    request = urllib.request.Request(url, headers={"User-Agent": PRODUCT, "Accept": "image/*"})
    started = time.monotonic()
    with urllib.request.build_opener(*handlers).open(request, timeout=TIMEOUT_S) as response:
        if response.headers.get_content_maintype() in ("multipart", "video"):
            raise PictureError(VIDEO)  # a video never ends: don't wait for it to
        parts: list[bytes] = []
        size = 0
        while size <= MAX_BYTES:
            part = response.read(64 * 1024)
            if not part:
                break
            parts.append(part)
            size += len(part)
            if time.monotonic() - started > DEADLINE_S:
                raise TimeoutError("timed out")
        return b"".join(parts)


def _plain(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code in (401, 403):
            return "The camera asked for a user name and password, or didn’t accept the ones given."
        if exc.code == 404:
            return "The camera has nothing at that address (404). Its manual says where its still picture is."
        if 300 <= exc.code < 400:
            return "The camera sent the station on to another address; give that address instead."
        return f"The camera answered with an error ({exc.code})."
    text = str(exc).lower()
    if "timed out" in text or "timeout" in text:
        return "The camera didn’t answer in time."
    if any(s in text for s in ("getaddrinfo", "name or service", "nodename", "name resolution")):
        return "The station couldn’t find a camera by that name on its network."
    if "refused" in text:
        return "Nothing answered at that address."
    return "The station couldn’t reach the camera."


def still(url: str, username: str | None, password: str | None, fetcher: Fetch = fetch) -> tuple[bytes, str]:
    """A still from the camera, checked to be a picture: (bytes, media type). Raises PictureError."""
    try:
        data = fetcher(url, username, password)
    except PictureError:
        raise
    except Exception as exc:
        raise PictureError(_plain(exc)) from exc
    try:
        return data, _checked(data)[1]
    except PictureError as exc:
        if kind_of(data) is None:
            raise PictureError(VIDEO) from exc
        raise


class Camera:
    """The latest still, asked for at most once a minute however many people are looking."""

    def __init__(self, fetcher: Fetch = fetch, clock: Callable[[], float] = time.monotonic) -> None:
        self.fetcher, self.clock = fetcher, clock
        self._lock = threading.Lock()
        self.forget()

    def forget(self) -> None:
        """Start afresh (the camera's address or password changed)."""
        self._key: tuple | None = None
        self._kept: tuple[bytes, str] | None = None
        self._error: str | None = None
        self._kept_at = self._asked_at = float("-inf")

    def latest(self, url: str, username: str | None, password: str | None) -> tuple[bytes, str]:
        key = (url, username, password)
        with self._lock:  # one viewer asks the camera; the others wait for that answer
            now = self.clock()
            if key != self._key:
                self.forget()
                self._key = key
            if now - self._asked_at >= FRESH_S:
                self._asked_at = now
                try:
                    self._kept = still(url, username, password, self.fetcher)
                    self._kept_at, self._error = now, None
                except PictureError as exc:
                    self._error = str(exc)
            if self._kept is not None and now - self._kept_at < STALE_S:
                return self._kept
            self._kept = None
            raise PictureError(self._error or "The camera hasn’t given a picture yet.")
