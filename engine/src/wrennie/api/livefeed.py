"""One reader for every open live stream (``/api/v2/stream``).

New detections are read from the database once, by one task, and handed to each open stream,
instead of every open page asking the database every second. A page that reconnects says the last
detection it saw (``Last-Event-ID``) and catches up from there. Under ``wrennie up`` the engine rings
the feed when it stores a detection, so the reader looks at once rather than on its next round.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import TypeVar

from ..store import connect
from ..store import queries as q

POLL_S = 1.0
KEEPALIVE_S = 15.0
QUEUE_SIZE = 256
BATCH = 200
T = TypeVar("T")


def read_after(con: sqlite3.Connection, after_id: int, limit: int = BATCH) -> list[tuple[int, str]]:
    """(id, server-sent-event message) for detections newer than ``after_id``, oldest first."""
    rows = con.execute(
        q._EVENT_SELECT + " WHERE e.id > ? ORDER BY e.id LIMIT ?", (after_id, limit)
    ).fetchall()
    return [
        (row["id"], f"id: {row['id']}\nevent: detection\ndata: {json.dumps(q.event_dict(row))}\n\n")
        for row in rows
    ]


def sse_messages(con: sqlite3.Connection, after_id: int, limit: int = 50) -> tuple[list[str], int]:
    """Messages for detections newer than ``after_id``, and the new high-water mark."""
    rows = read_after(con, after_id, limit)
    return [message for _, message in rows], rows[-1][0] if rows else after_id


def _newest(con: sqlite3.Connection) -> int:
    return con.execute("SELECT coalesce(max(id), 0) FROM events").fetchone()[0]


class _Reader:
    """The database as one stream reads it: opened at its first read, and each read on a thread, so
    nothing else waits. It is closed only once no read is under way. A page can be left at any moment,
    which cancels its stream but not a read that has begun, and a connection closed while it is being
    read takes the whole program down with it, listening included."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._con: sqlite3.Connection | None = None
        self._closed = False
        self._lock = threading.Lock()

    async def read(self, work: Callable[..., T], *args) -> T:
        """What ``work(con, *args)`` finds."""
        return await asyncio.to_thread(self._read, work, *args)

    async def close(self) -> None:
        await asyncio.to_thread(self._close)

    def _read(self, work: Callable[..., T], *args) -> T:
        with self._lock:
            if self._closed:
                raise sqlite3.ProgrammingError("this stream has ended")
            if self._con is None:
                self._con = connect(self._db_path)
            return work(self._con, *args)

    def _close(self) -> None:
        with self._lock:
            self._closed = True
            con, self._con = self._con, None
            if con is not None:
                con.close()


class LiveFeed:
    def __init__(
        self, db_path: str | Path, *, poll_s: float = POLL_S, keepalive_s: float = KEEPALIVE_S
    ) -> None:
        self.db_path = Path(db_path)
        self.poll_s = poll_s
        self.keepalive_s = keepalive_s
        self._subscribers: set[asyncio.Queue] = set()
        self._task: asyncio.Task | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._wake: asyncio.Event | None = None
        self.high_water: int | None = None  # the newest detection the reader has seen

    def ring(self) -> None:
        """A detection was just stored: look now. Safe to call from any thread (the engine's)."""
        loop, wake = self._loop, self._wake
        if loop is not None and wake is not None and not loop.is_closed():
            loop.call_soon_threadsafe(wake.set)

    def _ensure_running(self) -> None:
        loop = asyncio.get_running_loop()
        if self._task is None or self._task.done() or self._loop is not loop:
            self._loop, self._wake = loop, asyncio.Event()
            self._task = loop.create_task(self._run(), name="live-feed")

    async def close(self) -> None:
        task, self._task = self._task, None
        if task is not None and self._loop is asyncio.get_running_loop():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass

    async def _run(self) -> None:
        db = _Reader(self.db_path)
        try:
            self.high_water = await db.read(_newest)
            while True:
                if self._subscribers:
                    rows = await db.read(read_after, self.high_water)
                    for msg_id, message in rows:
                        for queue in list(self._subscribers):
                            self._offer(queue, (msg_id, message))
                        self.high_water = msg_id
                    if len(rows) == BATCH:
                        continue  # more waiting
                else:  # nobody listening: keep up cheaply, so a newcomer isn't sent the backlog
                    self.high_water = await db.read(_newest)
                assert self._wake is not None
                try:
                    await asyncio.wait_for(self._wake.wait(), self.poll_s)
                except TimeoutError:
                    pass
                self._wake.clear()
        finally:
            await db.close()

    @staticmethod
    def _offer(queue: asyncio.Queue, item: tuple[int | None, str]) -> None:
        try:
            queue.put_nowait(item)
        except asyncio.QueueFull:
            # This page has fallen far behind: end its stream; the browser reconnects and catches up.
            while not queue.empty():
                queue.get_nowait()
            queue.put_nowait((None, ""))

    async def stream(
        self, disconnected: Callable[[], Awaitable[bool]], last_event_id: str | None
    ) -> AsyncIterator[str]:
        """The messages for one page, until it goes away."""
        queue: asyncio.Queue = asyncio.Queue(QUEUE_SIZE)
        self._subscribers.add(queue)  # before deciding where to start, so nothing newer is missed
        self._ensure_running()
        db = _Reader(self.db_path)
        try:
            yield "retry: 3000\n\n"
            if last_event_id and last_event_id.isdigit():  # a reconnect: catch up from where it was
                sent = int(last_event_id)
                while rows := await db.read(read_after, sent):
                    for msg_id, message in rows:
                        yield message
                        sent = msg_id
            else:
                sent = await db.read(_newest)
            first = True
            quiet = 0.0
            while not await disconnected():
                try:
                    msg_id, message = await asyncio.wait_for(queue.get(), timeout=1.0)
                except TimeoutError:
                    quiet += 1.0
                    if quiet >= self.keepalive_s:
                        yield ": still listening\n\n"
                        quiet = 0.0
                    continue
                if msg_id is None:
                    return
                if first and msg_id > sent:
                    # The reader may have moved on while this page was joining: fill any gap once.
                    for gap_id, gap in await db.read(read_after, sent):
                        if gap_id >= msg_id:
                            break
                        yield gap
                        sent = gap_id
                if first:
                    first = False
                    await db.close()  # only needed until the first live message
                if msg_id > sent:
                    yield message
                    sent, quiet = msg_id, 0.0
        finally:
            self._subscribers.discard(queue)
            await db.close()
