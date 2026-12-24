"""Bringing a BirdNET-Pi station's history in from the app.

A ``birds.db`` (someone's uploaded copy, the one in an uploaded backup, or that of a BirdNET-Pi on
the same computer) is read by ``wrennie import-birdnetpi --json`` in a child process at lower
priority, so listening and the app stay quick while it works, and its progress lines become the
progress the app shows. What was uploaded is deleted afterwards; nothing of BirdNET-Pi's own ever is.
Keeping copies of the recordings that play from a BirdNET-Pi's folder runs the same way.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

from ..settings import DataDir

log = logging.getLogger("wrennie.import")

SQLITE_HEADER = b"SQLite format 3\x00"


class NotBirdNetPi(ValueError):
    """The file isn't a BirdNET-Pi database, in words for the person who chose it."""


def check_upload(path: Path, *, live: bool = False) -> int:
    """How many detections the uploaded file holds; raises NotBirdNetPi when it isn't birds.db.
    For a database a BirdNET-Pi is still writing (``live``), about how many: its last row's number,
    read at once, where counting them would hold BirdNET-Pi up while it read them all."""
    with open(path, "rb") as fh:
        if fh.read(len(SQLITE_HEADER)) != SQLITE_HEADER:
            raise NotBirdNetPi("That file isn't a BirdNET-Pi database. Choose the birds.db file.")
    try:
        con = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            if "detections" not in tables:
                raise NotBirdNetPi(
                    "That database has no detections in it. Choose BirdNET-Pi's birds.db file."
                )
            if live:
                return con.execute("SELECT coalesce(max(rowid), 0) FROM detections").fetchone()[0]
            return con.execute("SELECT count(*) FROM detections").fetchone()[0]
        finally:
            con.close()
    except sqlite3.DatabaseError as exc:
        raise NotBirdNetPi(f"That database couldn't be read ({exc}). Try copying birds.db again.") from exc


def _lower_priority() -> None:  # pragma: no cover - runs in the child process on POSIX
    os.nice(10)


class ImportJob:
    """One import at a time, in a child process, with progress the app can show."""

    def __init__(self, data: DataDir, *, on_done=None) -> None:
        self.data = data
        self._on_done = on_done  # called after a successful import (to work Insights out again)
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._state: dict = {"running": False}

    def state(self) -> dict:
        with self._lock:
            return dict(self._state)

    @property
    def running(self) -> bool:
        return bool(self.state().get("running"))

    def start(
        self,
        database: Path,
        timezone: str,
        detections: int,
        *,
        clips: Path | None = None,
        adopt: bool = False,
        snapshot: bool = False,
        conf: Path | None = None,
        computer_zone: bool = False,
        remove: tuple[Path, ...] = (),
    ) -> bool:
        """Import the BirdNET-Pi ``database``; False when something is already being brought in.

        ``clips`` is where its recordings are (the folder holding ``By_Date``): each one with a
        detection is linked where it lies, or with ``adopt`` moved in as the station's own.
        ``snapshot`` reads a copy made first (for a database a BirdNET-Pi is still writing; an
        uploaded one is read where it is). ``conf`` is its birdnet.conf, where there is one.
        ``computer_zone`` reads its times in this computer's own zone (a BirdNET-Pi beside the
        station kept them so), ``timezone`` when that can't be told. ``remove`` is what to delete
        afterwards: what was uploaded, never anything of BirdNET-Pi's."""
        command = [
            sys.executable,
            "-m",
            "wrennie",
            "import-birdnetpi",
            "--db",
            str(database),
            "--tz",
            timezone,
            "--data",
            str(self.data.root),
            "--json",
            *([] if snapshot else ["--no-snapshot"]),
            *(["--computer-zone"] if computer_zone else []),
            *(["--conf", str(conf)] if conf is not None else []),
            *(["--clips", str(clips)] if clips is not None else []),
            *(["--adopt"] if adopt and clips is not None else []),
        ]
        return self._begin("history", command, detections, remove)

    def keep(self, recordings: int) -> bool:
        """Keep copies of the recordings that play from a BirdNET-Pi's own folder; False when
        something is already being brought in."""
        command = [
            sys.executable,
            "-m",
            "wrennie",
            "keep-recordings",
            "--data",
            str(self.data.root),
            "--json",
        ]
        return self._begin("recordings", command, recordings, ())

    def _begin(self, what: str, command: list[str], total: int, remove: tuple[Path, ...]) -> bool:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            self._state = {
                "running": True,
                "what": what,
                "phase": "starting",
                "done": 0,
                "total": total,
                "message": None,
                "report": None,
                "error": None,
                "started_utc_ms": round(time.time() * 1000),
                "finished_utc_ms": None,
            }
            self._thread = threading.Thread(
                target=self._run, args=(what, command, remove), name="import", daemon=True
            )
            self._thread.start()
            return True

    def wait(self, timeout: float | None = None) -> None:
        thread = self._thread
        if thread is not None:
            thread.join(timeout)

    def _run(self, what: str, command: list[str], remove: tuple[Path, ...]) -> None:
        error = None
        report = None
        tail: list[str] = []
        try:
            kwargs: dict = {}
            if os.name == "posix":
                kwargs["preexec_fn"] = _lower_priority
            elif hasattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS"):
                kwargs["creationflags"] = subprocess.BELOW_NORMAL_PRIORITY_CLASS
            proc = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                **kwargs,
            )
            errors = threading.Thread(target=lambda: tail.extend(proc.stderr.readlines()), daemon=True)
            errors.start()
            for line in proc.stdout:
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                with self._lock:
                    if "phase" in msg:
                        self._state.update(
                            phase=msg["phase"], done=msg["done"], total=msg["total"] or self._state["total"]
                        )
                    elif "message" in msg:
                        self._state["message"] = msg["message"]
                    elif "report" in msg:
                        report = msg["report"]
            code = proc.wait()
            errors.join(5)
            if code != 0:
                last = [t.strip() for t in tail if t.strip()]
                error = last[-1] if last else f"It stopped (exit status {code})."
        except Exception as exc:
            error = f"It couldn't run: {exc}"
        finally:
            for path in remove:  # the uploaded copy, and the recordings it had no detection for
                if path.is_dir():
                    shutil.rmtree(path, ignore_errors=True)
                else:
                    path.unlink(missing_ok=True)
        if error:
            log.warning("bringing %s in failed: %s", what, error)
        elif self._on_done is not None and what == "history":
            try:
                self._on_done(report)
            except Exception as exc:
                log.warning("after the import: %s", exc)
        with self._lock:
            self._state.update(
                running=False,
                phase="done" if not error else "failed",
                report=report,
                error=error,
                finished_utc_ms=round(time.time() * 1000),
            )
