"""What every route shares: the station's folder and settings, the clock, the database, and the
Insights snapshots and caches. One ``AppContext`` lives on ``app.state.wrennie``."""

from __future__ import annotations

import datetime as dt
import sqlite3
import threading
import time
import urllib.request
from collections import defaultdict
from collections.abc import Callable, Iterator
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends, Request

from .. import fullbackup, jobs, picture, switch, weather
from ..auth import ANONYMOUS, Identity, Throttle
from ..config import SettingsStore
from ..engine import LiveSource
from ..importers.beside import Beside
from ..importers.job import ImportJob
from ..insights import Ctx, InsightsCache
from ..insights import snapshots as snaps
from ..insights.front import TOPICS
from ..models.install import Installer
from ..notify.phones import Codes
from ..settings import DataDir, Settings
from ..store.db import ConnectionPool
from ..store.queries import Evidence
from ..timeutil import from_utc_ms, zone
from .livefeed import LiveFeed

STARTING_S = 180.0  # how long after a start what isn't running yet is said to be starting


class AppContext:
    def __init__(
        self,
        data: DataDir,
        settings: Settings,
        *,
        clock: Callable[[], int],
        live: Callable[[], list[LiveSource]] | None = None,
    ) -> None:
        self.data = data
        self.settings = settings  # what the app is using; replaced when an admin saves new settings
        self.settings_store = SettingsStore(data)
        self.clock = clock
        self.live = live
        self.pool = ConnectionPool(data.db_path)
        self.feed = LiveFeed(data.db_path)
        self.insights_cache = InsightsCache()
        self.runner: jobs.Runner | None = None
        self.born = time.monotonic()
        self.stopping = False  # the server was asked to stop (serving.py): what goes on and on ends now
        self.throttle = Throttle()  # slows repeated wrong passwords
        self.sessions: dict[str, tuple[float, Identity | None]] = {}  # the auth middleware's memory
        self.setup_code: str | None = None  # while the station has no accounts
        self.models = Installer()  # fetching BirdNET's files, when an admin asks
        self.importer = ImportJob(data, on_done=self.imported)  # a BirdNET-Pi station's history
        self.beside = Beside.here()  # a BirdNET-Pi on the same computer, where the installer found one
        self.photo_opener = urllib.request.urlopen  # how "Wrong photo?" reaches Wikimedia (tests swap it)
        self.sensor_opener = weather.open_sensors  # how the Test button reaches Home Assistant
        self.release_opener = urllib.request.urlopen  # how "Check now" asks for the latest release
        self.camera = picture.Camera()  # the station's picture, when it comes from a camera
        self.mp3_listeners = 0  # other apps playing the microphone as MP3 right now
        self.notify_channels: dict = {}  # stand-ins for the Test button's channels, in tests
        self.phone_codes = Codes()  # phones being set up for alerts right now
        self._locks: dict[str, threading.Lock] = defaultdict(threading.Lock)
        self._counts: tuple[float, dict] | None = None
        self._in_full: tuple[float, dict] | None = None
        self._names: tuple[tuple, dict[str, str]] | None = None
        self._english: tuple[tuple, dict[str, str]] | None = None

    def forget_sessions(self) -> None:
        """A session ended or an account changed: look everyone up afresh."""
        self.sessions.clear()

    def just_started(self) -> bool:
        """Whether Wrennie started a moment ago, so what isn't running yet is still on its way
        (BirdNET's model alone takes a slow memory card a good part of a minute to read)."""
        return time.monotonic() - self.born < STARTING_S

    def listens_soon(self) -> bool:
        """Whether the listening that runs beside the app (``wrennie up``) may still be starting."""
        return self.live is not None and self.just_started()

    def theirs(self) -> bool:
        """Whether the BirdNET-Pi on this computer runs the station: it is there, and Wrennie hasn't
        taken its place (or has given it back)."""
        last = switch.last(self.data.root)
        return self.beside.found and not (last and last.get("switched"))

    # -- time and place ----------------------------------------------------------------

    def tz(self) -> ZoneInfo:
        return zone(self.settings.location.timezone)

    def where(self) -> dict:
        loc = self.settings.location
        return {"latitude": loc.latitude, "longitude": loc.longitude}

    @property
    def evidence(self) -> Evidence:
        """What the station calls a detection clear by itself."""
        return Evidence.of(self.settings)

    def today(self) -> dt.date:
        return from_utc_ms(self.clock(), self.tz()).date()

    def insight_ctx(self, con: sqlite3.Connection) -> Ctx:
        loc = self.settings.location
        return Ctx(
            con,
            self.tz(),
            self.clock(),
            loc.latitude,
            loc.longitude,
            self.settings.counting,
            self.evidence,
        )

    # -- Insights ------------------------------------------------------------------------

    def jobs_running(self, con: sqlite3.Connection) -> bool:
        """Whether a job runner (in this process or another) is keeping the snapshots fresh."""
        return jobs.active(con, self.clock())

    def snapshot(self, con: sqlite3.Connection, key: str, compute: Callable[[], dict]) -> dict:
        """The stored page for ``key``, or one worked out now (and kept) when there's none for today,
        it was stored by another version of Wrennie, or its data has changed and no runner is going
        to refresh it."""
        today = self.today().isoformat()

        def usable(snap: snaps.Snapshot | None, version: str) -> bool:
            if snap is None or snap.local_date != today:
                return False
            if snap.data_version == version:
                return True
            return snaps.same_layout(snap.data_version) and self.jobs_running(con)

        version = snaps.data_version(con)
        snap = snaps.read(con, key)
        if not usable(snap, version):
            with self._locks[key]:  # one request works it out; the others wait and share it
                snap = snaps.read(con, key)
                version = snaps.data_version(con)
                if not usable(snap, version):
                    body = compute()
                    snaps.write_one(con, key, body, body.get("computed_utc_ms", self.clock()), today, version)
                    return {**body, "stale": False}
        assert snap is not None
        return {**snap.body, "stale": self.clock() - snap.computed_utc_ms > snaps.STALE_MS}

    def topic(self, con: sqlite3.Connection, name: str) -> dict:
        def compute() -> dict:
            body = snaps.topic(self.insight_ctx(con), name)
            # (As when the job stores it: a bird to listen for next has a page before it is heard.)
            snaps.known_before_heard(con, {f"topic:{name}": body}, self.clock())
            return body

        return self.snapshot(con, f"topic:{name}", compute)

    def front(self, con: sqlite3.Connection) -> dict:
        def compute() -> dict:
            results = {name: self.topic(con, name) for name in TOPICS}
            return snaps.front_page(self.insight_ctx(con), results)

        return self.snapshot(con, "front", compute)

    def first_songs(self, con: sqlite3.Connection) -> dict:
        from ..insights.rhythm import first_songs

        return self.snapshot(
            con,
            "first_songs",
            lambda: {str(k): v for k, v in first_songs(self.insight_ctx(con)).items()},
        )

    def effort(self, con: sqlite3.Connection) -> dict:
        return self.snapshot(con, "effort", lambda: snaps.effort(self.insight_ctx(con)))

    def night_species(self, con: sqlite3.Connection) -> set[int]:
        return set(self.snapshot(con, "night_species", lambda: snaps.night(self.insight_ctx(con)))["ids"])

    def cache_version(self, con: sqlite3.Connection) -> tuple:
        """For pages worked out on request (a bird's details, Explore): new with each snapshot while a
        runner keeps them, or with each change to the data when none does."""
        today = self.today().isoformat()
        if self.jobs_running(con):
            return (snaps.generation(con), today)
        return (snaps.data_version(con), today)

    # -- Review ----------------------------------------------------------------------------

    def reviewed(self, con: sqlite3.Connection) -> None:
        """A review changes what Insights say: ask for a fresh snapshot shortly. And the sound check
        learns from it."""
        jobs.poke(con, "snapshot", self.clock() + jobs.REVIEW_DELAY_MS)
        if self.settings.sound_check:
            jobs.poke(con, "sound_check", self.clock() + jobs.REVIEW_DELAY_MS)

    def changed(self, con: sqlite3.Connection) -> None:
        """Detections were deleted or put back: count again, and work Insights out again shortly."""
        self._counts = self._in_full = None
        jobs.poke(con, "snapshot", self.clock() + jobs.REVIEW_DELAY_MS)

    def _names_files(self) -> tuple:
        """When the file of bird names last changed (None when it isn't there): the names read from it
        are read again once BirdNET's files arrive or are fetched afresh."""
        from ..models.labels import names_changed

        return names_changed(self.data.model_dir(self.settings))

    def bird_names(self) -> dict[str, str]:
        """Every bird the model can name (scientific name to common name, in the station's
        language), for choosing a bird that hasn't been heard here yet."""
        det = self.settings.detection
        key = (
            det.model,
            str(self.data.model_dir(self.settings)),
            det.language,
            self._names_files(),
        )
        if self._names is None or self._names[0] != key:
            if det.model == "fake":
                from ..runtime import FAKE_NAMES

                names = dict(FAKE_NAMES)
            else:
                from ..models.labels import common_names

                try:
                    names = common_names(det.model, self.data.model_dir(self.settings), det.language)
                except (OSError, ValueError):
                    names = {}
            self._names = (key, names)
        return self._names[1]

    def english_names(self) -> dict[str, str]:
        """The same birds under their English names (a field guide written in English is found by
        them), or nothing when the station has no BirdNET files to read them from."""
        det = self.settings.detection
        if det.language == "en":
            return self.bird_names()
        key = (det.model, str(self.data.model_dir(self.settings)), self._names_files())
        if self._english is None or self._english[0] != key:
            from ..models.labels import common_names

            try:
                names = common_names(det.model, self.data.model_dir(self.settings), "en")
            except (OSError, ValueError):
                names = {}
            self._english = (key, names)
        return self._english[1]

    def imported(self, _report: dict | None = None) -> None:
        """History came in: count again, and work Insights out again straight away."""
        self._counts = self._in_full = None
        with self.pool.connection() as con:
            jobs.poke(con, "snapshot", self.clock() + 5_000)

    # -- health ------------------------------------------------------------------------------

    def counts(self, con: sqlite3.Connection) -> dict:
        """Totals for the Station page, counted at most once a minute (a full count takes a while)."""
        now = time.monotonic()
        if self._counts is None or now - self._counts[0] > 60:
            events = con.execute("SELECT count(*) FROM events").fetchone()[0]
            clips = con.execute("SELECT count(*), coalesce(sum(bytes), 0) FROM clips").fetchone()
            self._counts = (now, {"events": events, "clips": clips[0], "clip_bytes": clips[1]})
        return self._counts[1]

    def in_full_backup(self, con: sqlite3.Connection) -> dict:
        """The recordings a full backup would hold, and those it wouldn't, for the Backups page: like
        ``counts``, at most once a minute."""
        now = time.monotonic()
        if self._in_full is None or now - self._in_full[0] > 60:
            self._in_full = (now, fullbackup.recordings(con))
        return self._in_full[1]


def app_context(request: Request) -> AppContext:
    return request.app.state.wrennie


def database(request: Request) -> Iterator[sqlite3.Connection]:
    with request.app.state.wrennie.pool.connection() as con:
        yield con


def identity(request: Request) -> Identity:
    """Who is asking, as the auth middleware found."""
    return request.scope.get("wrennie.identity", ANONYMOUS)


App = Annotated[AppContext, Depends(app_context)]
Db = Annotated[sqlite3.Connection, Depends(database)]
Me = Annotated[Identity, Depends(identity)]
