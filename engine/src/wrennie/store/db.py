"""Opening the database and applying migrations."""

from __future__ import annotations

import re
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from importlib import resources
from pathlib import Path
from typing import TypeVar

from ..timeutil import now_utc_ms

_MIGRATION_NAME = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")
T = TypeVar("T")
AGAIN_S = 1.0  # between two tries of ``patiently``


def connect(path: str | Path, *, readonly: bool = False) -> sqlite3.Connection:
    """Open the database with the settings Wrennie relies on.

    WAL lets the web side read while the engine writes; ``synchronous=NORMAL`` is safe in
    WAL mode and far kinder to SD cards. Transactions are explicit (autocommit otherwise).
    """
    path = Path(path)
    if readonly:
        con = sqlite3.connect(
            f"{path.resolve().as_uri()}?mode=ro",
            uri=True,
            timeout=10,
            isolation_level=None,
            check_same_thread=False,
        )
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(str(path), timeout=10, isolation_level=None, check_same_thread=False)
        try:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("PRAGMA synchronous=NORMAL")
        except sqlite3.Error:  # (it is damaged, say: nothing is left holding it)
            con.close()
            raise
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA busy_timeout=10000")
    con.execute("PRAGMA temp_store=MEMORY")
    con.execute("PRAGMA cache_size=-16000")
    return con


def busy(exc: BaseException) -> bool:
    """Whether it is only that someone else was writing for longer than SQLite waits."""
    code = getattr(exc, "sqlite_errorcode", None)
    return (
        isinstance(exc, sqlite3.OperationalError) and code is not None and code & 0xFF == sqlite3.SQLITE_BUSY
    )


def patiently(work: Callable[[], T], for_s: float, stopped: Callable[[], bool] = lambda: False) -> T:
    """Do some writing that can wait, however long the database is taken meanwhile: up to
    ``for_s``, or until ``stopped``. (A write waits ten seconds by itself, which is right for a
    person at a page. A memory card with hundreds of megabytes to put away can hold one up for
    longer, and work that takes hours shouldn't end over it.) ``work`` is whole or not at all."""
    until = time.monotonic() + for_s
    while True:
        try:
            return work()
        except sqlite3.OperationalError as exc:
            if not busy(exc) or stopped() or time.monotonic() >= until:
                raise
        time.sleep(AGAIN_S)


class ConnectionPool:
    """A few open connections, lent to one request at a time.

    Opening SQLite for every request repeats the PRAGMAs and starts with a cold page cache; on a Pi
    that is a noticeable part of a quick request. A connection is handed back out of any
    transaction, and at most ``size`` idle ones are kept.
    """

    def __init__(self, path: str | Path, size: int = 4) -> None:
        self.path = Path(path)
        self.size = size
        self._idle: list[sqlite3.Connection] = []
        self._lock = threading.Lock()
        self._closed = False

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            con = self._idle.pop() if self._idle else None
        if con is None:
            con = connect(self.path)
        try:
            yield con
        finally:
            if con.in_transaction:
                con.execute("ROLLBACK")
            with self._lock:
                keep = not self._closed and len(self._idle) < self.size
                if keep:
                    self._idle.append(con)
            if not keep:
                con.close()

    def close(self) -> None:
        with self._lock:
            self._closed = True
            idle, self._idle = self._idle, []
        for con in idle:
            con.close()


def schema_version(con: sqlite3.Connection) -> int:
    return int(con.execute("PRAGMA user_version").fetchone()[0])


def available_migrations() -> list[tuple[int, str, str]]:
    found = []
    for entry in resources.files("wrennie.store.migrations").iterdir():
        match = _MIGRATION_NAME.match(entry.name)
        if match:
            found.append((int(match.group(1)), entry.name, entry.read_text(encoding="utf-8")))
    found.sort()
    for expected, (version, name, _) in enumerate(found, start=1):
        if version != expected:
            raise RuntimeError(f"migration {name} is out of sequence (expected {expected:04d})")
    return found


def latest_schema() -> int:
    """The schema version this code brings a database to."""
    found = available_migrations()
    return found[-1][0] if found else 0


def migrate(con: sqlite3.Connection, *, backup_dir: Path | None = None) -> tuple[int, int]:
    """Bring the schema up to date. Returns (version before, version after).

    An existing database is copied to ``backup_dir`` before any change. Each migration runs
    in its own transaction together with its version bump, so a failure leaves the database
    at the last good version.
    """
    before = schema_version(con)
    pending = [m for m in available_migrations() if m[0] > before]
    if not pending:
        return before, before
    if before > 0 and backup_dir is not None:
        backup_dir.mkdir(parents=True, exist_ok=True)
        target = backup_dir / f"wrennie-v{before}-{now_utc_ms()}.db"
        con.execute("VACUUM INTO ?", (str(target),))
    for version, name, sql in pending:
        try:
            con.executescript(f"BEGIN IMMEDIATE;\n{sql}\nPRAGMA user_version = {version};\nCOMMIT;")
        except sqlite3.Error as exc:
            if con.in_transaction:
                con.execute("ROLLBACK")
            raise RuntimeError(f"migration {name} failed: {exc}") from exc
    return before, pending[-1][0]
