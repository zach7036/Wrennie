"""Reading a request from, and leaving word in, the station's folder as root.

The folder belongs to the station's own user, and the two helpers that work in it as root
(``wrennie/power.py`` and ``wrennie/update.py``) must not trust what they find there. A file put in
place of a request or of a status could be a link to something only root may touch, a pipe that
never ends, or a device. So a request is read only when it is a small ordinary file, and a status
is written as a new file and put in place whole: whatever was there is replaced, never followed.
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

MAX_REQUEST = 4096  # bytes: a request is a line or two
RESTORE_PENDING = "restore-pending"  # there while a restore waits for Wrennie to start again (backup.py)


def read_request(path: Path) -> dict | None:
    """The request at ``path``, or None when there isn't one that can be trusted to be one."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        raw = os.read(fd, MAX_REQUEST + 1)
    except OSError:
        return None
    finally:
        os.close(fd)
    if len(raw) > MAX_REQUEST:
        return None
    try:
        request = json.loads(raw.decode("utf-8"))
    except ValueError:
        return None
    return request if isinstance(request, dict) else None


def leave_word(path: Path, status: dict) -> bool:
    """Write ``status`` at ``path`` for the app to read. True when it was written."""
    temp = path.with_name(f".{path.name}.{os.getpid()}.new")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    try:
        try:
            os.unlink(temp)
        except FileNotFoundError:
            pass
        fd = os.open(temp, flags, 0o644)  # made here, or not at all: never something already there
        try:
            os.write(fd, json.dumps(status).encode("utf-8"))
            if hasattr(os, "fchmod"):
                os.fchmod(fd, 0o644)  # readable by the app, whatever root's umask is
        finally:
            os.close(fd)
        os.replace(temp, path)  # over whatever is there, link or not, without following it
        return True
    except OSError:
        try:
            os.unlink(temp)
        except OSError:
            pass
        return False
