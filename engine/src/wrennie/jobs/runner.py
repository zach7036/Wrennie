"""The job runner: background work on a schedule, done by one process at a time.

Jobs run on three threads: ``jobs`` for work that uses the CPU or the disk (Insights snapshots,
database upkeep, and later photos, backups and retention), ``outbox`` for work that waits on the
network (notifications and uploads, later) and ``sound`` for the sound check, which can go on for
hours. None is ever the engine's analysis thread.

Only the process holding the lease in ``meta`` runs jobs; it renews the lease every 20 seconds, and
another process can take over a minute after it stops. Schedules live in ``job_state``, so a restart
keeps to them, and a job missed while the station was off runs once when it's back. Other parts of
the station ask for a job sooner by leaving a poke in ``meta`` (``poke``), which works across
processes.

A Raspberry Pi has no clock of its own and often starts with the wrong time until the network sets
it. Nothing runs while the clock is plainly unset, and when the wall clock jumps, every job's next
run is worked out afresh from the new time.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

from ..store import connect
from ..timeutil import now_utc_ms

log = logging.getLogger("wrennie.jobs")

LEASE_KEY = "jobs.leader"
POKE_PREFIX = "jobs.poke."
FAILING_PREFIX = "jobs.failing."  # of a job that failed the last time: since when, and how often in a row
LEASE_MS = 60_000
RENEW_S = 20.0
JUMP_MS = 120_000  # the wall clock moved this much more (or less) than time passed: it was reset
SANE_FROM_MS = 1_735_689_600_000  # 2025-01-01: a clock before this hasn't been set yet
TICK_S = 5.0
FIRST_RUN_DELAY_MS = 15_000  # a job that has never run waits this long, so starting up stays quick


@dataclass
class Job:
    """A piece of background work: ``run`` does it and returns a short note for the Station page."""

    name: str
    run: Callable[[], str | None]
    every_s: float | None = None  # runs this often...
    daily_at: tuple[int, int] | None = None  # ...and/or each day at this local (hour, minute)
    thread: str = "jobs"  # "jobs" (CPU and disk), "outbox" (network) or "sound" (the sound check)
    enabled: Callable[[], bool] = field(default=lambda: True)


def poke(con: sqlite3.Connection, name: str, due_utc_ms: int) -> None:
    """Ask for job ``name`` to run at ``due_utc_ms``. A poke already waiting is left as it is, so a
    burst of requests runs the job once, soon after the first."""
    con.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT (key) DO NOTHING",
        (POKE_PREFIX + name, str(due_utc_ms)),
    )


def failing(con: sqlite3.Connection) -> dict[str, dict]:
    """The jobs that failed the last time they ran: ``{name: {"since_utc_ms", "times"}}``, where
    ``times`` is how often in a row. Most are over by the next try (the database was busy for a
    moment, the internet away)."""
    found = {}
    for key, value in con.execute(
        "SELECT key, value FROM meta WHERE key LIKE ?", (FAILING_PREFIX + "%",)
    ).fetchall():
        try:
            said = json.loads(value)
            found[key[len(FAILING_PREFIX) :]] = {
                "since_utc_ms": int(said["since_utc_ms"]),
                "times": int(said["times"]),
            }
        except (ValueError, KeyError, TypeError):
            continue
    return found


def active(con: sqlite3.Connection, now_ms: int) -> bool:
    """Whether some process's runner holds the lease: background work is being taken care of."""
    row = con.execute("SELECT value FROM meta WHERE key = ?", (LEASE_KEY,)).fetchone()
    if row is None:
        return False
    try:
        return _lease_valid(json.loads(row[0]), now_ms)
    except (ValueError, KeyError, TypeError):
        return False


def _lease_valid(lease: dict, now_ms: int) -> bool:
    # A lease expiring implausibly far ahead was written before the clock was set back: ignore it.
    return now_ms < lease["expires_utc_ms"] <= now_ms + 2 * LEASE_MS


def _next_daily(now_ms: int, hour: int, minute: int, tz: ZoneInfo) -> int:
    local = dt.datetime.fromtimestamp(now_ms / 1000, tz)
    target = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= local:
        target = (local + dt.timedelta(days=1)).replace(hour=hour, minute=minute, second=0, microsecond=0)
    # Across a daylight-saving change, re-attach the zone so the wall time is right on that day.
    target = dt.datetime(target.year, target.month, target.day, hour, minute, tzinfo=tz)
    return round(target.timestamp() * 1000)


class Runner:
    def __init__(
        self,
        db_path: str | Path,
        jobs: list[Job],
        *,
        tz: Callable[[], ZoneInfo],
        clock: Callable[[], int] = now_utc_ms,
        monotonic: Callable[[], float] = time.monotonic,
        tick_s: float = TICK_S,
    ) -> None:
        self.db_path = Path(db_path)
        self.jobs = {job.name: job for job in jobs}
        self.tz = tz
        self.clock = clock
        self.monotonic = monotonic
        self.tick_s = tick_s
        self.owner = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
        self.leader = False
        self._next: dict[str, int] = {}
        self._failing: dict[str, dict] = {}  # (as ``failing`` says, kept here to write only what changes)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._last_seen: tuple[int, float] | None = None  # (wall ms, monotonic s), for jump detection

    # -- lifecycle ---------------------------------------------------------------------

    def start(self) -> None:
        self._threads = [threading.Thread(target=self._lease_loop, name="jobs-lease", daemon=True)]
        for kind in sorted({job.thread for job in self.jobs.values()}):
            self._threads.append(
                threading.Thread(target=self._work_loop, args=(kind,), name=kind, daemon=True)
            )
        for t in self._threads:
            t.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        for t in self._threads:
            t.join(timeout)
        self._threads = []

    def status(self, con: sqlite3.Connection) -> list[dict]:
        """Each job's last run and next run, for the Station page."""
        rows = {r["name"]: dict(r) for r in con.execute("SELECT * FROM job_state")}
        return [
            {"name": name, **{k: v for k, v in rows.get(name, {}).items() if k != "name"}}
            for name in self.jobs
        ]

    # -- the lease ---------------------------------------------------------------------

    def _lease_loop(self) -> None:
        con = connect(self.db_path)
        try:
            while not self._stop.is_set():
                try:
                    leader = self.acquire(con)
                except sqlite3.Error as exc:
                    log.warning("could not renew the job lease: %s", exc)
                    leader = False
                if leader != self.leader:
                    log.info("running background jobs" if leader else "another process runs background jobs")
                self.leader = leader
                self._stop.wait(RENEW_S)
            if self.leader:
                self.release(con)
                self.leader = False
        finally:
            con.close()

    def acquire(self, con: sqlite3.Connection) -> bool:
        """Take or renew the lease; False while another live process holds it."""
        now = self.clock()
        con.execute("BEGIN IMMEDIATE")
        try:
            row = con.execute("SELECT value FROM meta WHERE key = ?", (LEASE_KEY,)).fetchone()
            try:
                lease = json.loads(row[0]) if row else None
                held = lease is not None and lease["owner"] != self.owner and _lease_valid(lease, now)
            except (ValueError, KeyError, TypeError):
                held = False
            if not held:
                con.execute(
                    "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                    (
                        LEASE_KEY,
                        json.dumps(
                            {"owner": self.owner, "pid": os.getpid(), "expires_utc_ms": now + LEASE_MS}
                        ),
                    ),
                )
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
        return not held

    def release(self, con: sqlite3.Connection) -> None:
        try:
            con.execute(
                "DELETE FROM meta WHERE key = ? AND json_extract(value, '$.owner') = ?",
                (LEASE_KEY, self.owner),
            )
        except sqlite3.Error as exc:
            log.warning("could not release the job lease: %s", exc)

    # -- scheduling --------------------------------------------------------------------

    def next_after(self, job: Job, now_ms: int) -> int:
        """When ``job`` runs next, having just run (or never run) at ``now_ms``."""
        options = []
        if job.every_s:
            options.append(now_ms + round(job.every_s * 1000))
        if job.daily_at:
            options.append(_next_daily(now_ms, *job.daily_at, self.tz()))
        return min(options) if options else now_ms + 86_400_000

    def load(self, con: sqlite3.Connection, now_ms: int) -> None:
        """The schedule as stored; a job that has never run starts shortly."""
        stored = {r[0]: r[1] for r in con.execute("SELECT name, next_run_utc_ms FROM job_state")}
        before = failing(con)
        with self._lock:
            self._failing = {name: before[name] for name in self.jobs if name in before}
            for name, job in self.jobs.items():
                due = stored.get(name)
                if due is None:
                    due = now_ms + FIRST_RUN_DELAY_MS if job.every_s else self.next_after(job, now_ms)
                self._next[name] = due

    def replan(self, now_ms: int) -> None:
        """The wall clock jumped: every job's next run is worked out again from the new time."""
        with self._lock:
            for name, job in self.jobs.items():
                self._next[name] = (
                    now_ms + FIRST_RUN_DELAY_MS if job.every_s else self.next_after(job, now_ms)
                )

    def check_clock(self, now_ms: int) -> bool:
        """Notice a wall-clock jump (by comparing with monotonic time) and replan; True if it jumped."""
        mono = self.monotonic()
        with self._lock:
            last, self._last_seen = self._last_seen, (now_ms, mono)
        if last is None:
            return False
        drift = (now_ms - last[0]) - (mono - last[1]) * 1000
        if abs(drift) < JUMP_MS:
            return False
        log.warning("the clock moved by %.0f s: working out the job schedule again", drift / 1000)
        self.replan(now_ms)
        return True

    def take_pokes(self, con: sqlite3.Connection) -> None:
        rows = con.execute("SELECT key, value FROM meta WHERE key LIKE ?", (POKE_PREFIX + "%",)).fetchall()
        for key, value in rows:
            name = key[len(POKE_PREFIX) :]
            if name in self.jobs:
                with self._lock:
                    self._next[name] = min(self._next.get(name, int(value)), int(value))
            con.execute("DELETE FROM meta WHERE key = ? AND value = ?", (key, value))

    def due(self, kind: str, now_ms: int) -> list[Job]:
        with self._lock:
            names = sorted((due, name) for name, due in self._next.items() if due <= now_ms)
        return [self.jobs[n] for _, n in names if self.jobs[n].thread == kind and self.jobs[n].enabled()]

    def run_job(self, con: sqlite3.Connection, job: Job) -> str:
        """Run one job now, record how it went, and schedule its next run. Returns its status."""
        started = self.clock()
        t0 = self.monotonic()
        try:
            note, status = job.run(), "ok"
        except Exception as exc:  # a failing job is logged and tried again on its schedule
            note, status = str(exc)[:300] or type(exc).__name__, "failed"
            log.warning("job %s failed: %s", job.name, note)
        took = round((self.monotonic() - t0) * 1000)
        nxt = self.next_after(job, self.clock())  # a poke left while it ran brings this forward
        with self._lock:
            self._next[job.name] = nxt
        con.execute(
            "INSERT INTO job_state (name, next_run_utc_ms, last_run_utc_ms, last_duration_ms, last_status, last_message, "
            "runs, failures) VALUES (?, ?, ?, ?, ?, ?, 1, ?) ON CONFLICT (name) DO UPDATE SET "
            "next_run_utc_ms = excluded.next_run_utc_ms, last_run_utc_ms = excluded.last_run_utc_ms, "
            "last_duration_ms = excluded.last_duration_ms, last_status = excluded.last_status, "
            "last_message = excluded.last_message, runs = runs + 1, failures = failures + excluded.failures",
            (job.name, nxt, started, took, status, note, int(status == "failed")),
        )
        self._note_failing(con, job.name, status == "failed", started)
        return status

    def _note_failing(self, con: sqlite3.Connection, name: str, failed: bool, now_ms: int) -> None:
        """Keep since when a job has failed, and how often in a row, until it works again."""
        with self._lock:
            before = self._failing.pop(name, None)
            if failed:
                before = before or {"since_utc_ms": now_ms, "times": 0}
                self._failing[name] = {**before, "times": before["times"] + 1}
            said = self._failing.get(name)
        if said is not None:
            con.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                (FAILING_PREFIX + name, json.dumps(said)),
            )
        elif before is not None:
            con.execute("DELETE FROM meta WHERE key = ?", (FAILING_PREFIX + name,))

    def _work_loop(self, kind: str) -> None:
        con = connect(self.db_path)
        loaded = False
        try:
            while not self._stop.is_set():
                now = self.clock()
                if now < SANE_FROM_MS or not self.leader:
                    self._stop.wait(self.tick_s)
                    continue
                try:
                    if not loaded:
                        self.load(con, now)
                        loaded = True
                    self.check_clock(now)
                    self.take_pokes(con)
                    for job in self.due(kind, now):
                        if self._stop.is_set() or not self.leader:
                            break
                        self.run_job(con, job)
                except sqlite3.Error as exc:
                    log.warning("job runner: %s", exc)
                self._stop.wait(self.tick_s)
        finally:
            con.close()
