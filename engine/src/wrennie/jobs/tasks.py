"""The station's background jobs."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from collections.abc import Callable
from zoneinfo import ZoneInfo

from ..settings import DataDir
from ..store import connect
from .runner import Job

log = logging.getLogger("wrennie")

SNAPSHOT_EVERY_S = 15 * 60
SNAPSHOT_TIMEOUT_S = 600
REVIEW_DELAY_MS = 30_000  # after a review, the snapshot runs this much later (a burst runs it once)


def _lower_priority() -> None:  # pragma: no cover - runs in the child process on POSIX
    os.nice(10)


def snapshot(data: DataDir, *, in_process: bool = False) -> Callable[[], str]:
    """Work out the Insights snapshot in a child process at lower priority, so listening and the app
    stay quick while it runs (``in_process`` runs it here instead, for tests)."""

    def run() -> str:
        if in_process:
            from ..insights import snapshots

            done = snapshots.run(data)
        else:
            cmd = [sys.executable, "-m", "wrennie", "snapshot", "--data", str(data.root), "--json"]
            kwargs: dict = {}
            if os.name == "posix":
                kwargs["preexec_fn"] = _lower_priority
            elif hasattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS"):
                kwargs["creationflags"] = subprocess.BELOW_NORMAL_PRIORITY_CLASS
            proc = subprocess.run(
                cmd, capture_output=True, text=True, timeout=SNAPSHOT_TIMEOUT_S, check=False, **kwargs
            )
            if proc.returncode != 0:
                lines = (proc.stderr or proc.stdout).strip().splitlines()
                raise RuntimeError(lines[-1] if lines else f"exit status {proc.returncode}")
            import json

            done = json.loads(proc.stdout.strip().splitlines()[-1])
        return f"Insights worked out in {done['seconds']} s (generation {done['generation']})"

    return run


def upkeep(data: DataDir) -> Callable[[], str]:
    """Let SQLite refresh its query statistics and fold the write-ahead log back into the database."""

    def run() -> str:
        con = connect(data.db_path)
        try:
            con.execute("PRAGMA optimize")
            busy, log_pages, moved = con.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
        finally:
            con.close()
        return (
            f"database tidied ({moved} of {log_pages} log pages folded in)" if not busy else "database busy"
        )

    return run


PHOTOS_EVERY_S = 10 * 60


def photos(data: DataDir) -> Callable[[], str]:
    """Fetch or refresh a few birds' photos, and a few words about each from its Wikipedia article
    (only while the station's photos setting is on)."""

    def run() -> str:
        from .. import about
        from .. import photos as fetch_photos

        said = fetch_photos.run(data)
        words = about.run(data)
        return f"{said}; {words}" if words else said

    return run


def backup(data: DataDir) -> Callable[[], str]:
    """The nightly backup (on Sundays, the weekly one)."""

    def run() -> str:
        import datetime as dt

        from .. import backup as backups

        settings = data.load()
        today = dt.datetime.now(ZoneInfo(settings.location.timezone)).date()  # the station's day
        reason = "weekly" if today.weekday() == 6 else "daily"
        try:
            path = backups.make(data, reason, secrets=settings.storage.backup_secrets)
        except backups.BackupError as exc:
            raise RuntimeError(str(exc)) from exc  # the Station page shows the job's failure
        return f"backed up to {path.name} ({path.stat().st_size / 1e6:,.1f} MB)"

    return run


def tidy(data: DataDir) -> Callable[[], str]:
    """Thin old recordings, when the station's owner has turned tidying on."""

    def run() -> str:
        import time

        from .. import retention

        return retention.tidy(data, now_ms=round(time.time() * 1000))

    return run


SPACE_EVERY_S = 5 * 60


def space(data: DataDir) -> Callable[[], str]:
    """Look at the free space; make room when the disk is short and the station is set to."""

    def run() -> str:
        import time

        from .. import retention

        return retention.watch(data, now_ms=round(time.time() * 1000))

    return run


def trash(data: DataDir) -> Callable[[], str]:
    """Remove for good what was deleted more than thirty days ago, and old converted recordings."""

    def run() -> str:
        import time

        from .. import recordings

        return recordings.empty_trash(data, now_ms=round(time.time() * 1000))

    return run


def weather(data: DataDir) -> Callable[[], str]:
    """Fetch the last hours' weather at the station (only while weather is on)."""

    def run() -> str:
        from .. import weather as station_weather

        return station_weather.run(data)

    return run


def spot_checks(data: DataDir) -> Callable[[], str]:
    """Pick yesterday's spot checks, when the station is asked to (wrennie/store/reviewing.py)."""

    def run() -> str:
        import datetime as dt
        import time

        from ..store import reviewing
        from ..timeutil import from_utc_ms

        settings = data.load()
        per_day = settings.review.spot_checks
        if not per_day:
            return "spot checks are off"
        now = round(time.time() * 1000)
        today = from_utc_ms(now, ZoneInfo(settings.location.timezone)).date()
        yesterday = (today - dt.timedelta(days=1)).isoformat()
        con = connect(data.db_path)
        try:
            picked = reviewing.pick_spot_checks(con, yesterday, per_day, now_ms=now)
        finally:
            con.close()
        return f"{picked} picked from {yesterday}" if picked else f"nothing new to pick from {yesterday}"

    return run


LIKELY_EVERY_S = 10 * 60


def likely(data: DataDir) -> Callable[[], str]:
    """Go through what was heard again by how likely each bird was then, when the station has moved,
    or its lines have (wrennie/likely.py)."""

    def run() -> str:
        from .. import likely as how_likely

        return how_likely.run(data)

    return run


def sound_alikes(data: DataDir) -> Callable[[], str]:
    """Look for birds BirdNET may be naming in place of another (wrennie/alike.py)."""

    def run() -> str:
        from .. import alike

        return alike.run(data)

    return run


def updates(data: DataDir) -> Callable[[], str]:
    """Look for a newer version of Wrennie, and install it when the station is asked to
    (wrennie/releases.py)."""

    def run() -> str:
        from .. import releases

        return releases.run(data)

    return run


SENSORS_EVERY_S = 10 * 60


def sensors(data: DataDir) -> Callable[[], str]:
    """Read the station's own sensors from Home Assistant, when it has any (wrennie/weather.py)."""

    def run() -> str:
        from .. import weather as station_weather

        return station_weather.run_sensors(data)

    return run


NOTIFY_EVERY_S = 10


def notify(data: DataDir) -> Callable[[], str]:
    """Queue alerts for new detections and send what's due (wrennie/notify)."""

    def run() -> str:
        import time

        from ..notify import delivery

        return delivery.run(data, now_ms=lambda: round(time.time() * 1000))

    return run


SUMMARY_AT = (20, 30)  # when the day's summary is written, by the station's clock


def summaries(data: DataDir) -> Callable[[], str]:
    """Queue the day's summary (and on Sundays the week's report) for the targets that want them."""

    def run() -> str:
        import time

        from ..notify import delivery

        return delivery.queue_summaries(data, now_ms=round(time.time() * 1000), at=SUMMARY_AT)

    return run


BIRDNET_PI_EVERY_S = 60


def _beside() -> bool:
    from ..runtime import beside_birdnet_pi

    return beside_birdnet_pi()


CHERISHED_EACH_TIME = 20  # recordings copied in, at most, each time the job runs (every minute)


def keep_cherished(data: DataDir, tried: set[int] | None = None) -> str:
    """Beside a BirdNET-Pi, the recordings someone pinned or wrote a note on are copied in, to be the
    station's own: BirdNET-Pi tidies its folder by its own rules (its disk full, too many of one
    bird), which know nothing of Wrennie's pins, and one it deletes would be gone here too. A few at
    a time; one that can't be copied (gone already, or no room) isn't tried again this run of the
    station (``tried``)."""
    from ..importers.birdnetpi import keep_linked
    from ..store import connect

    tried = tried if tried is not None else set()
    if not data.db_path.exists():  # (a station not set up yet has nothing to keep)
        return ""
    settings = data.load()
    con = connect(data.db_path)
    try:
        ids = [
            r[0]
            for r in con.execute(
                "SELECT c.id FROM clips c WHERE c.external = 1 AND (c.pinned = 1 OR EXISTS "
                "(SELECT 1 FROM notes n WHERE n.event_id = c.event_id)) ORDER BY c.id"
            )
            if r[0] not in tried
        ][:CHERISHED_EACH_TIME]
        if not ids:
            return ""
        tried.update(ids)
        spare = max(512 * 1024**2, round(settings.storage.min_free_gb * 1024**3))
        kept = keep_linked(con, data.clips, only=ids, spare=spare)
    finally:
        con.close()
    return f"kept copies of {kept['kept']} recordings pinned or noted" if kept["kept"] else ""


def birdnet_pi(data: DataDir, stat: Callable[[str], os.stat_result] = os.stat) -> Callable[[], str]:
    """Beside a BirdNET-Pi: when a folder of its that the service is shown is replaced (BirdNET-Pi
    restoring a backup puts a new By_Date where the old one was), the service goes on seeing the
    old one, deleted, until it starts again. Ask root's helper to restart Wrennie then: once, and
    only for a folder seen whole before, so one restart never leads to another. And the recordings
    someone pinned or noted are copied in (``keep_cherished``)."""
    seen: set[str] = set()
    asked: set[str] = set()
    tried: set[int] = set()

    def run() -> str:
        folders = _folders()
        kept = keep_cherished(data, tried)
        return f"{folders}; {kept}" if kept else folders

    def _folders() -> str:
        from .. import power, units
        from ..importers.beside import Beside

        there = Beside.here()
        try:
            folders = units.shown(str(there.home or ""), str(there.recordings or ""))
        except ValueError:  # not a folder a unit could have shown
            folders = []
        now = units.replaced(folders, stat)
        seen.update(folder for folder, gone in now.items() if not gone)
        gone = sorted(folder for folder, replaced in now.items() if replaced and folder not in asked)
        if not now:
            return "none of BirdNET-Pi's folders is shown"
        if not gone:
            return "BirdNET-Pi's folders are seen as they are"
        asked.update(gone)
        which = " and ".join(gone)
        if not power.available() or not seen.issuperset(gone):
            log.warning("%s was replaced while Wrennie ran: restart Wrennie to see the new one", which)
            return f"{which} was replaced: restart Wrennie to see the new one"
        log.warning(
            "%s was replaced while Wrennie ran (BirdNET-Pi restored from a backup, say): restarting Wrennie "
            "to see the new one",
            which,
        )
        power.ask(data.root, "restart")
        return f"{which} was replaced: Wrennie is restarting to see the new one"

    return run


SOUND_CHECK_EVERY_S = 3600


def sound_check(data: DataDir) -> Callable[[], str]:
    """Listen again to the recordings that haven't been checked, for sounds that aren't birds, and
    work the labels out again after an answer (only while the station's sound check is on)."""

    def run() -> str:
        from .. import soundcheck

        return soundcheck.tick(data)

    return run


def default_jobs(data: DataDir, *, in_process: bool = False) -> list[Job]:
    return [
        Job("snapshot", snapshot(data, in_process=in_process), every_s=SNAPSHOT_EVERY_S, daily_at=(0, 2)),
        Job("backup", backup(data), daily_at=(3, 15)),
        Job("upkeep", upkeep(data), daily_at=(3, 30)),
        Job("tidy", tidy(data), daily_at=(4, 0)),
        Job("trash", trash(data), daily_at=(4, 10)),
        Job("spot_checks", spot_checks(data), daily_at=(0, 20)),
        Job("sound_alikes", sound_alikes(data), daily_at=(0, 40)),
        Job("likely", likely(data), every_s=LIKELY_EVERY_S),
        Job("space", space(data), every_s=SPACE_EVERY_S),
        Job("birdnet_pi", birdnet_pi(data), every_s=BIRDNET_PI_EVERY_S, enabled=_beside),
        Job("summaries", summaries(data), daily_at=SUMMARY_AT),
        # The first time through a station's recordings can take hours: on a thread of its own, so
        # nothing else waits for it.
        Job("sound_check", sound_check(data), every_s=SOUND_CHECK_EVERY_S, thread="sound"),
        # network work: never waits behind the Insights snapshot
        Job("notify", notify(data), every_s=NOTIFY_EVERY_S, thread="outbox"),
        Job("photos", photos(data), every_s=PHOTOS_EVERY_S, thread="outbox"),
        Job("weather", weather(data), every_s=3600, thread="outbox"),
        Job("sensors", sensors(data), every_s=SENSORS_EVERY_S, thread="outbox"),
        # In the small hours, after the night's backup: a newer version, if one is out.
        Job("updates", updates(data), daily_at=(3, 40), thread="outbox"),
    ]
