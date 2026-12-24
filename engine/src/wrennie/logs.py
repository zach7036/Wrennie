"""What the station writes down as it works, kept where the app can show it.

Every line goes three ways: to the console (and so to the system's journal under systemd), to a
ring in memory that the Logs page reads, and to a small file in the station's folder
(``logs/wrennie.log``, a megabyte at a time, three kept) so the lines from before a restart are
still there to download. A password in a stream's address never reaches any of them.

Normally the station writes what it does and what goes wrong; with "Detailed logs" on (Settings →
Advanced) it also writes how, which is what someone chasing a problem needs.
"""

from __future__ import annotations

import logging
import logging.handlers
import threading
from collections import deque
from pathlib import Path

from .config import redact

FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
RING_LINES = 3000
FILE_BYTES = 1_000_000
FILE_COPIES = 2
LEVELS = {"debug": logging.DEBUG, "info": logging.INFO, "warning": logging.WARNING, "error": logging.ERROR}
# Libraries that say a great deal at their debug level, little of it about birds.
QUIET = ("uvicorn.access", "asyncio", "urllib3", "multipart", "PIL", "apprise")


class _NoSecrets(logging.Filter):
    """Take any user name and password out of an address before the line is written anywhere."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            text = record.getMessage()
        except Exception:
            return True
        clean = redact(text)
        if clean != text:
            record.msg, record.args = clean, None
        return True


class _Clean(logging.Formatter):
    """The same for what comes after the line: the error it was written about, and where it happened."""

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


class Ring(logging.Handler):
    """The latest lines, in memory."""

    def __init__(self, lines: int = RING_LINES) -> None:
        super().__init__(level=logging.DEBUG)
        self._lines: deque[dict] = deque(maxlen=lines)
        self._guard = threading.Lock()
        self._count = 0

    def emit(self, record: logging.LogRecord) -> None:
        try:
            text = record.getMessage()
            if record.exc_info and record.exc_info[1] is not None:
                text = redact(f"{text}: {record.exc_info[1]}")
        except Exception:
            return
        with self._guard:
            self._count += 1
            self._lines.append(
                {
                    "id": self._count,
                    "utc_ms": round(record.created * 1000),
                    "level": record.levelname.lower(),
                    "name": record.name,
                    "text": text,
                }
            )

    def tail(self, *, level: str = "info", contains: str = "", limit: int = 300) -> list[dict]:
        """The latest ``limit`` lines at ``level`` or worse that have ``contains`` in them, oldest first."""
        floor = LEVELS.get(level, logging.INFO)
        wanted = contains.strip().lower()
        with self._guard:
            lines = list(self._lines)
        out = [
            line
            for line in lines
            if LEVELS.get(line["level"], logging.CRITICAL) >= floor
            and (not wanted or wanted in line["text"].lower() or wanted in line["name"].lower())
        ]
        return out[-limit:]


RING = Ring()
_file: logging.Handler | None = None


def setup(*, verbose: bool = False) -> None:
    """Start writing to the console and to the ring (once; the command line calls it first)."""
    root = logging.getLogger()
    if not any(isinstance(h, Ring) for h in root.handlers):
        console = logging.StreamHandler()
        console.setFormatter(_Clean(FORMAT, datefmt="%H:%M:%S"))
        for handler in (console, RING):
            handler.addFilter(_NoSecrets())
            root.addHandler(handler)
    for name in QUIET:
        logging.getLogger(name).setLevel(logging.WARNING)
    set_detailed(verbose)


def keep_in(folder: Path) -> None:
    """Also write to a file in the station's folder (for a station that runs: ``up``, ``run``, ``serve``)."""
    global _file
    root = logging.getLogger()
    if _file is not None:
        root.removeHandler(_file)
        _file.close()
        _file = None
    try:
        folder.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            folder / "wrennie.log", maxBytes=FILE_BYTES, backupCount=FILE_COPIES, encoding="utf-8"
        )
    except OSError as exc:  # a folder that can't be written is no reason not to listen
        logging.getLogger("wrennie").warning("logs aren't being kept in a file: %s", exc)
        return
    handler.setFormatter(_Clean(FORMAT))  # with the date: these outlive the day
    handler.addFilter(_NoSecrets())
    root.addHandler(handler)
    _file = handler


def set_detailed(on: bool) -> None:
    """Write down how the station does things as well as what it does."""
    logging.getLogger().setLevel(logging.DEBUG if on else logging.INFO)


def detailed() -> bool:
    return logging.getLogger().level <= logging.DEBUG


def files(folder: Path) -> list[Path]:
    """The log files there are, oldest first."""
    found = sorted(folder.glob("wrennie.log*"), key=lambda p: p.name, reverse=True) if folder.is_dir() else []
    return [p for p in found if p.is_file()]


def text(folder: Path) -> str:
    """Everything kept, oldest first: the files, or the ring when no file is being written."""
    kept = files(folder)
    if kept:
        return "".join(p.read_text(encoding="utf-8", errors="replace") for p in kept)
    return "".join(
        f"{line['utc_ms']} {line['level'].upper():<7} {line['name']}: {line['text']}\n"
        for line in RING.tail(level="debug", limit=RING_LINES)
    )
