"""Building a running station from its settings: the store, the model, the engine and its sources.

The command line (``wrennie run``, ``wrennie up``, ``wrennie analyze``) and anything else that starts a
station share these, so each piece is put together the same way everywhere.
"""

from __future__ import annotations

import json
import logging
import threading
import time

from .settings import DataDir, Settings, Source

log = logging.getLogger("wrennie")

# Names for the fake model's species, so a station running it reads like a real one.
FAKE_NAMES = {
    "Cardinalis cardinalis": "Northern Cardinal",
    "Thryothorus ludovicianus": "Carolina Wren",
    "Cyanocitta cristata": "Blue Jay",
    "Zonotrichia albicollis": "White-throated Sparrow",
    "Baeolophus bicolor": "Tufted Titmouse",
    "Sitta canadensis": "Red-breasted Nuthatch",
}


def open_store(data: DataDir, *, starting: bool = False):
    """The station's database, migrated to the current schema, and a repository on it.

    ``starting`` is for Wrennie itself coming up (``wrennie up``, ``serve``, ``run``): a restore asked
    for from the app happens then, before anything has the database open, and only if no other
    Wrennie is using the station. Everything else that opens the store (the Insights job's helper
    process, a command run beside a station that is up) leaves a waiting restore alone: putting a
    database in the place of one that is in use would break it.
    """
    from . import backup, startover
    from .store import Repository, connect, migrate
    from .store.repo import note_highest

    alone = starting and not backup.running(data)
    if alone and (restored := backup.apply_staged(data)):
        log.info("restored the station from %s", restored)
    con = connect(data.db_path)
    before, after = migrate(con, backup_dir=data.backups)
    if after != before:
        backup.prune(data)  # keeps the two newest copies made before migrations
    if alone:
        startover.settle(con, data)
        note_highest(con)  # (alerts may have got further than the detections there are now)
    repo = Repository(con)
    _settle_afresh(repo)
    return con, repo


def _settle_afresh(repo) -> None:
    """Detections an earlier version of Wrennie settled by rules that have changed since are to be
    settled by today's, once. That is asked for here and done by the ``likely`` job while the
    station listens: on a long history it takes longer than a new version may take to start."""
    from .jobs.runner import poke
    from .store.repo import STANDING_RULES, STANDING_RULES_NOW
    from .timeutil import now_utc_ms

    try:
        if repo.get_meta(STANDING_RULES) != STANDING_RULES_NOW:
            poke(repo.con, "likely", now_utc_ms())
    except Exception as exc:  # (the store is busy: the job looks by itself every few minutes)
        log.warning("could not ask for the detections to be settled afresh: %s", exc)


def load_detection(settings: Settings, data: DataDir):
    """Return (classifier, common names, location model or None) for the configured model."""
    if settings.detection.model == "fake":
        from .models.fake import FakeClassifier

        return FakeClassifier(), dict(FAKE_NAMES), None
    model_dir = data.model_dir(settings)
    det = settings.detection
    from .models import install
    from .models.birdnet3 import BirdNetV3, common_names

    classifier = BirdNetV3(
        model_dir,
        det.model_size,
        slope=det.slope,
        num_threads=det.threads,
        # (checked when it was fetched: a file this size needn't be read through at every start)
        sha256=install.recorded_sha256(model_dir, install.V3_AUDIO[det.model_size]),
    )
    return classifier, common_names(model_dir, det.language), location_model(settings, data, classifier)


def location_model(settings: Settings, data: DataDir, classifier):
    """How likely each of the classifier's birds is here through the year, once the station says
    where it is. None without it: every bird counts as if it were likely."""
    from .models.birdnet3 import GeoModel, places_of

    if not settings.location.is_set or settings.detection.model == "fake":
        return None
    classes = getattr(classifier, "ids", None) or map(places_of, classifier.labels)
    try:
        return GeoModel(data.model_dir(settings), classes, settings.detection.threads)
    except FileNotFoundError as exc:
        log.warning("not told which birds are likely here: %s", exc)
        return None


def detector_config(settings: Settings, **overrides):
    """The detector's settings from the station's, with any overrides that aren't None."""
    from .detect import DetectorConfig

    d = settings.detection
    base = {
        "min_conf": d.min_conf,
        "hop_seconds": d.hop_seconds,
        "gap_seconds": d.gap_seconds,
        "min_hits": d.min_hits,
        "single_hit_conf": d.single_hit_conf,
        "privacy_threshold": d.privacy_threshold,
        "clip_seconds": settings.storage.clip_seconds,
        "other_sounds": d.other_sounds,
        "count_together": d.count_together,
    }
    base.update({k: v for k, v in overrides.items() if v is not None})
    return DetectorConfig(**base)


def build_engine(settings: Settings, data: DataDir, repo, *, config=None, clips: bool = True, bus=None):
    """An engine for the configured model, saving clips in the station's folder unless ``clips`` is off."""
    from .clips import ClipStore
    from .engine import Engine

    classifier, names, range_model = load_detection(settings, data)
    return Engine(
        repo,
        classifier,
        config or detector_config(settings),
        timezone=settings.location.timezone,
        clips=ClipStore(data.clips, settings.storage.clip_codec) if clips else None,
        names=names,
        location=settings.location,
        range_model=range_model,
        bus=bus,
        data=data,
        settings=settings,
    )


def make_source(src: Source, rate: int, secrets=None, *, usb_first: bool = False):
    """The capture process for one configured microphone or stream, with its stored credentials.
    ``usb_first`` is as the station's settings have it."""
    from .audio.sources import ProcessSource
    from .config import with_credentials

    stored = secrets.source(src.name) if secrets is not None and src.kind == "stream" else {}
    if src.kind == "alsa":
        source = ProcessSource.alsa(src.name, src.device, rate, src.channel)
        source.usb_first = usb_first
    else:
        url = with_credentials(src.url, stored.get("username"), stored.get("password"))
        source = ProcessSource.stream(src.name, url, rate, src.channel)
    source.delay_ms = round(src.delay_s * 1000) if src.kind == "stream" else 0
    # What it was built from: the engine restarts it only when this changes.
    source.settings_key = (
        src.kind,
        src.device,
        src.url,
        stored.get("username"),
        stored.get("password"),
        rate,
        source.delay_ms,
        src.channel,
    )
    return source


def paused(settings: Settings, now_ms: int | None = None) -> bool:
    """Whether listening is on hold from the app (Station → Pause) at this moment."""
    from .timeutil import now_utc_ms

    return settings.pause is not None and settings.pause.active(
        now_ms if now_ms is not None else now_utc_ms()
    )


def beside_birdnet_pi() -> bool:
    """Whether Wrennie was installed beside a BirdNET-Pi (its service is told where BirdNET-Pi's
    folder is). The microphone is BirdNET-Pi's then: Wrennie never opens it unless asked to."""
    from .importers.beside import Beside

    return Beside.here().home is not None


def not_listening(settings: Settings, now_ms: int | None = None, *, beside: bool | None = None) -> str | None:
    """Why nothing is captured, when nothing is: "pause" (on hold from the app), "sources" (every
    microphone and stream is turned off) or "none" (beside a BirdNET-Pi, none is set up, and its
    microphone isn't taken in their place). None while the station listens. ``beside`` None is as
    the service was told (``beside_birdnet_pi``)."""
    if paused(settings, now_ms):
        return "pause"
    if settings.sources:
        return None if any(s.enabled for s in settings.sources) else "sources"
    return "none" if (beside_birdnet_pi() if beside is None else beside) else None


def live_sources(
    settings: Settings, rate: int, secrets=None, now_ms: int | None = None, *, beside: bool | None = None
):
    """The microphones and streams to capture: the ones turned on, or the default microphone on a
    station of its own where none was ever set up (never beside a BirdNET-Pi: that microphone is
    BirdNET-Pi's). None at all while listening is paused, or when every one of them is turned off:
    that is how a station is told not to listen."""
    if not_listening(settings, now_ms, beside=beside):
        return []
    configured = [s for s in settings.sources if s.enabled] or [Source(name="Microphone", kind="alsa")]
    return [make_source(s, rate, secrets, usb_first=settings.usb_first) for s in configured]


# BirdNET-Pi's live stream, as the installer finds it on the same computer: Icecast on port 8000
# (or through BirdNET-Pi's own web server, Caddy).
_HERE = ("127.0.0.1", "localhost", "::1")


def birdnet_pi_stream(src: Source) -> bool:
    """Whether a source is the live stream of a BirdNET-Pi on this computer."""
    from urllib.parse import urlsplit

    if src.kind != "stream":
        return False
    try:
        address = urlsplit(src.url)
        port = address.port or (443 if address.scheme == "https" else 80)
    except ValueError:
        return False
    return (
        address.scheme in ("http", "https")
        and address.hostname in _HERE
        and port in (8000, 80, 443)
        and address.path.rstrip("/") == "/stream"
    )


def with_microphone(settings: Settings) -> list[dict]:
    """The sources once Wrennie listens to the microphone in place of a BirdNET-Pi's live stream: the
    stream turned off (kept, to turn on again), and a microphone turned on (the first one set up,
    or the default one)."""
    sources = [
        {**s.model_dump(mode="json"), "enabled": s.enabled and not birdnet_pi_stream(s)}
        for s in settings.sources
    ]
    mic = next((s for s in sources if s["kind"] == "alsa"), None)
    if mic is not None:
        mic["enabled"] = True
        return sources
    name = "Microphone" if "microphone" not in {s["name"].lower() for s in sources} else "This microphone"
    return [*sources, Source(name=name, kind="alsa").model_dump(mode="json")]


WAIT_S = 5.0  # while BirdNET can't run yet, how often to look again
# How soon the engine is started again when it has ended by itself: sooner the first time, and
# never longer than a minute apart however often it does.
AGAIN_S = (2.0, 10.0, 30.0, 60.0)
STEADY_S = 600.0  # one that listened this long before it ended starts from the soonest again


def model_problem(settings: Settings, data: DataDir) -> tuple[str, str] | None:
    """Why the configured model can't run yet, as (what's missing, in plain words); None when it can.
    Files already here are checked once (never fetched: that's for an admin to ask for)."""
    if settings.detection.model == "fake":
        return None
    from .models import install

    if not install.runtime_available():
        return (
            "runtime",
            "The software that runs BirdNET isn't installed on this computer "
            "(Wrennie's installer adds it on a Raspberry Pi).",
        )
    try:
        bad = install.verify(data.model_dir(settings), install.core(settings))
    except OSError as exc:
        return ("model", f"BirdNET's files couldn't be read: {exc}")
    if not bad:
        return None
    if all(install.file_state(data.model_dir(settings), f) == "missing" for f in bad):
        return (
            "model",
            "BirdNET hasn't been downloaded yet, so birds can't be identified. An admin can download it "
            "in Settings → Advanced.",
        )
    return (
        "model",
        "Some of BirdNET's files are damaged or out of date. An admin can download them again in Settings → Advanced.",
    )


class Listener:
    """Keeps a station listening, for ``wrennie up`` and ``wrennie run``: builds the engine from the
    settings, waits while BirdNET's files or runtime aren't there yet (saying why, so the app can
    tell people), and starts listening as soon as they are. An engine that ends by itself, whatever
    the reason, is started again: the app beside it would run on, and nothing would listen."""

    def __init__(self, data: DataDir, repo, bus=None) -> None:
        from .bus import Bus

        self.data = data
        self.repo = repo
        self.bus = bus or Bus()
        self.engine = None
        self._said: str | None = None
        self._said_at = 0.0
        self._waiting_since: int | None = None

    def live_sources(self):
        engine = self.engine
        return engine.live_sources() if engine is not None else []

    def run(self, stop: threading.Event) -> None:
        from .config import SecretStore

        ended = 0  # how many times in a row the engine has ended by itself
        while not stop.is_set():
            settings = self.data.load()
            problem = model_problem(settings, self.data)
            engine = None
            if problem is None:
                try:
                    engine = build_engine(settings, self.data, self.repo, bus=self.bus)
                except Exception as exc:  # a model that won't load: say why, and look again later
                    problem = ("model", f"BirdNET couldn't start: {exc}")
            if engine is None:
                self._waiting(settings, *problem)
                stop.wait(WAIT_S)
                continue
            self.engine = engine
            sources = live_sources(settings, engine.classifier.info.sample_rate, SecretStore(self.data.root))
            if sources:
                log.info("listening on %s", ", ".join(s.name for s in sources))
            elif paused(settings):
                log.info("listening on nothing (listening is paused)")
            elif settings.sources:
                log.info("listening on nothing (every microphone and stream is turned off)")
            else:
                log.warning(
                    "listening on nothing: no microphone or stream is set up, and Wrennie doesn't take the "
                    "microphone from the BirdNET-Pi beside it (add its live stream in Settings → Listening)"
                )
            began = time.monotonic()
            try:
                engine.run_live(sources, stop)
            except Exception:
                log.exception("listening ended by itself")
            if stop.is_set():
                return
            self.engine = engine = None  # (its model goes before another is loaded: a Pi hasn't room for two)
            ended = 0 if time.monotonic() - began >= STEADY_S else ended
            wait = AGAIN_S[min(ended, len(AGAIN_S) - 1)]
            ended += 1
            log.warning("starting to listen again in %.0f s", wait)
            stop.wait(wait)

    def _waiting(self, settings: Settings, kind: str, message: str) -> None:
        from .timeutil import now_utc_ms

        now = time.monotonic()
        if message != self._said:
            log.warning("not listening yet: %s", message)
        elif now - self._said_at < 10:
            return
        self._said, self._said_at = message, now
        stamp = now_utc_ms()
        self._waiting_since = self._waiting_since or stamp
        status = {
            "started_utc_ms": self._waiting_since,
            "updated_utc_ms": stamp,
            "running": False,
            "waiting": kind,
            "message": message,
            "model": None,
            "inference_ms": None,
            "sources": [],
            "settings_revision": settings.revision,
            "settings_error": None,
        }
        try:
            self.repo.set_meta("engine.status", json.dumps(status))
        except Exception as exc:
            log.error("could not write the station's status: %s", exc)
