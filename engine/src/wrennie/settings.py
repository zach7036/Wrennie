"""Typed, validated station settings, saved atomically as JSON.

Settings are never sourced by a shell, so no value can ever run as a command.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, field_validator, model_validator

SETTINGS_FILE = "wrennie.json"


class Location(BaseModel):
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    timezone: str = "UTC"

    @field_validator("timezone")
    @classmethod
    def _known_zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown time zone {value!r}") from exc
        return value

    @model_validator(mode="after")
    def _nowhere_is_not_set(self) -> Location:
        """0, 0 is what BirdNET-Pi writes when it couldn't find out where it is (a spot in the ocean off
        West Africa): no place at all, so the station asks for its own."""
        if self.latitude == 0 and self.longitude == 0:
            self.latitude = self.longitude = None
        return self

    @property
    def is_set(self) -> bool:
        return self.latitude is not None and self.longitude is not None


class Detection(BaseModel):
    # The model that names the birds: BirdNET+ V3.0 ("fake": the made-up tones of the demo and tests).
    model: Literal["birdnet-3.0", "fake"] = "birdnet-3.0"
    # V3.0 comes whole ("full") and cut down to one of its three heads ("light": under half the
    # size and a little quicker, for a computer that cannot keep up, at some cost in sureness).
    model_size: Literal["full", "light"] = "full"
    min_conf: float = Field(default=0.7, ge=0.05, le=0.99)
    hop_seconds: float = Field(default=1.5, ge=0.25, le=3.0)
    gap_seconds: float = Field(default=10.0, ge=1, le=120)
    min_hits: int = Field(default=2, ge=1, le=10)
    single_hit_conf: float = Field(default=0.85, ge=0.05, le=1.0)
    privacy_threshold: float = Field(default=0.1, ge=0.0, le=1.0)
    # Which birds count, by the number BirdNET's location model gives a bird here in the week it was
    # heard (0 to 1: the app shows it as 0 to 100; see ``wrennie.likely``). From ``counts_from`` a
    # bird counts at once, new or not; under ``aside_under`` it is set aside: not counted, not asked
    # about, however sure the sound was. Between the two it counts if it is on the station's list
    # already, and a new one waits for a person's yes. 1 is "a new bird always waits", 0 "never
    # set any aside".
    counts_from: float = Field(default=0.5, ge=0.0, le=1.0)
    aside_under: float = Field(default=0.1, ge=0.0, le=1.0)
    # A bird the location model gives nothing here in any week of the year isn't listened for at
    # all: no detection, no recording (``wrennie.likely.absent``:
    # hundreds of far-off birds would be set aside in a week otherwise). One its owner has said
    # yes to, or put on "Always allow", still is. Only a station that sets unlikely birds aside
    # leaves any out (``leaves_out``).
    leave_out_absent: bool = True
    slope: float = Field(default=1.0, ge=0.5, le=1.5)
    language: str = "en"
    threads: int | None = Field(default=None, ge=1, le=16)
    # Note sounds that aren't birds (a dog, an engine, a siren) in a log of their own. They are never
    # counted as birds (a few recordings are kept for a month, to tell what was heard); voices are
    # always discarded, with or without this.
    # On as a station comes (everything on the list of switches a station is set
    # up with starts on).
    other_sounds: bool = True
    # A bird that two or more of the station's microphones and streams hear at the same time is one
    # detection, with the clearest recording (``detect.Joiner``). Off for microphones so far apart that
    # each hears birds of its own.
    count_together: bool = True

    @model_validator(mode="before")
    @classmethod
    def _as_it_was(cls, values: object) -> object:
        """A station's settings from before the two lines: "only birds expected here" turned off
        was "set none aside". (How strict it was is on an older model's scale, and says nothing on
        this one's.) And a station set to BirdNET 2.4, which could be chosen once: it listens with
        V3.0 now, from V3.0's own score (a number of the older model's means less here)."""
        if isinstance(values, dict) and values.get("model") == "birdnet-2.4":
            values = {
                k: v for k, v in values.items() if k not in ("model", "min_conf", "single_hit_conf", "slope")
            }
        if isinstance(values, dict) and "range_filter" in values:
            values = dict(values)
            if values.pop("range_filter") is False:
                values.setdefault("aside_under", 0.0)
        return values

    @model_validator(mode="after")
    def _in_order(self) -> Detection:
        if self.aside_under > self.counts_from:
            raise ValueError(
                "The number for setting birds aside can’t be higher than the number where new birds count automatically."
            )
        return self

    @property
    def lines(self) -> tuple[float, float]:
        """(counts from, set aside under), as ``wrennie.likely`` and the engine take them."""
        return (self.counts_from, self.aside_under)

    @property
    def leaves_out(self) -> bool:
        """Whether birds never expected here are left out: a station told to set no bird aside for
        where it lives ("any bird BirdNET knows can be counted") leaves none out either."""
        return self.leave_out_absent and self.aside_under > 0

    @property
    def evidence(self) -> dict[str, float | int]:
        """What a detection needs to count, as ``Repository.resettle`` takes it."""
        return {"min_conf": self.min_conf, "min_hits": self.min_hits, "single_hit_conf": self.single_hit_conf}


class Counting(BaseModel):
    """What the app means by a visit, a return and a rarity: one meaning each, everywhere they appear
    (Today, the Journal, alerts, Insights)."""

    # Detections of a bird with no gap longer than this are one visit.
    visit_gap_minutes: int = Field(default=5, ge=1, le=60)
    # A bird heard again after this many days away is "back".
    back_after_days: int = Field(default=14, ge=2, le=180)
    # A bird heard here on this many days or fewer is "rare here".
    rare_days: int = Field(default=3, ge=1, le=30)

    @property
    def visit_gap_ms(self) -> int:
        return self.visit_gap_minutes * 60_000


class Review(BaseModel):
    """Review asks about birds that are new here, by itself and seldom (``store.reviewing``). What
    can be turned on beside that is spot checks: detections the station counted, picked at random
    each night from the day before, whose answers say how often the station is right."""

    spot_checks: int = Field(default=0, ge=0, le=5)  # how many to pick each day (0: none)

    @model_validator(mode="before")
    @classmethod
    def _as_it_was(cls, values: object) -> object:
        """Spot checks used to be asked only of a station that asked about everything."""
        if isinstance(values, dict) and "asks" in values:
            values = dict(values)
            if values.pop("asks") != "all":
                values["spot_checks"] = 0
        return values


# Network addresses ffmpeg may open for a stream; never local files or its other pseudo-protocols.
STREAM_SCHEMES = ("rtsp", "rtsps", "http", "https", "rtmp", "rtmps", "srt", "udp", "tcp", "rtp")


class Source(BaseModel):
    name: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9 ._-]+$")
    kind: Literal["alsa", "stream"]
    device: str = Field(default="default", max_length=100, pattern=r"^[A-Za-z0-9][A-Za-z0-9:=,._-]*$")
    url: str = Field(default="", max_length=500)
    enabled: bool = True
    # A stereo microphone or stream: both sides mixed into one, or only its left or its right
    # (two microphones on one sound card, say, pointing different ways).
    channel: Literal["mix", "left", "right"] = "mix"
    # How far a stream runs behind real time (its server's buffering), so detections are dated
    # when the bird sang rather than when the sound arrived.
    delay_s: float = Field(default=0.0, ge=0.0, le=60.0)

    @model_validator(mode="after")
    def _where_it_listens(self) -> Source:
        if self.kind == "stream":
            scheme = self.url.split("://", 1)[0].lower() if "://" in self.url else ""
            if not self.url:
                raise ValueError(f"{self.name} needs the stream's address, like rtsp://camera.local/audio")
            if scheme not in STREAM_SCHEMES:
                raise ValueError(f"{self.name}'s address should start with rtsp://, http:// or https://")
        return self


class Pause(BaseModel):
    """Listening put on hold from the app: no microphone or stream is captured until then
    (``until_utc_ms`` None: until someone resumes it). The app and its history carry on."""

    until_utc_ms: int | None = Field(default=None, ge=0)

    def active(self, now_ms: int) -> bool:
        return self.until_utc_ms is None or now_ms < self.until_utc_ms


class Updates(BaseModel):
    """Keeping the station's software current (stations set up by Wrennie's installer)."""

    # Look once a day whether a newer version is out. It asks GitHub for the latest release's
    # number and sends nothing about the station.
    check: bool = True
    # Install a newer version in the small hours, by the same careful steps as an update asked
    # for by hand: a backup first, and back to the old version if the new one doesn't start well
    # or gets no sound from a microphone that worked.
    # On as a station comes, like the others.
    automatic: bool = True


class Storage(BaseModel):
    clip_codec: Literal["opus", "flac", "wav"] = "opus"
    # Daily backups include secrets.json (stream passwords, alert tokens) only when this is on.
    backup_secrets: bool = False
    # Tidying old recordings (wrennie/retention.py): off until someone has seen what it would do.
    tidy: bool = False
    keep_all_days: int = Field(default=90, ge=14, le=3650)  # every recording this recent stays
    keep_best: int = Field(default=3, ge=1, le=50)  # then the best few of each bird each month
    min_free_gb: float = Field(default=2.0, ge=0.5, le=500.0)  # thin harder when the disk gets this full
    # How long each kept recording is: the clearest three seconds with as much again either side as
    # this allows. Whatever its length, no part of it comes from a moment a voice was heard.
    clip_seconds: float = Field(default=6.0, ge=3.0, le=15.0)
    # With less free space than min_free_gb: stop keeping new recordings (nothing is removed), or
    # thin old ones the way tidying does. Listening and detections carry on either way.
    when_full: Literal["stop", "thin"] = "stop"
    # At most this many recordings of any one bird (its best are kept); None for no limit.
    max_per_bird: int | None = Field(default=None, ge=1, le=100_000)


class Alerts(BaseModel):
    """Which birds anyone is told about at all, before each place alerts go makes its own choices."""

    # Every bird (but the ones set to Never on their own page), or only the birds on the list
    # (``species_prefs.alert_listed``).
    birds: Literal["all", "listed"] = "all"


class HomeAssistant(BaseModel):
    """The station's own sensors, read from a Home Assistant on the same network: what they
    measure takes the place of Open-Meteo's estimate for that hour. The token it needs lives in
    secrets.json; the app only learns whether one is set."""

    url: str = Field(default="", max_length=200)  # http://homeassistant.local:8123
    temperature: str = Field(default="", max_length=120)  # an entity, like sensor.garden_temperature
    weather: str = Field(default="", max_length=120)  # an entity, like weather.home: sky and wind

    @field_validator("url")
    @classmethod
    def _an_address(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if value and not re.fullmatch(r"https?://[^\s/]+", value):
            raise ValueError("Home Assistant's address should look like http://homeassistant.local:8123")
        return value

    @field_validator("temperature", "weather")
    @classmethod
    def _an_entity(cls, value: str) -> str:
        value = value.strip()
        if value and not re.fullmatch(r"[a-z_]+\.[a-z0-9_]+", value):
            raise ValueError("An entity looks like sensor.garden_temperature or weather.home")
        return value

    @property
    def is_set(self) -> bool:
        return bool(self.url and (self.temperature or self.weather))


class FrontPage(BaseModel):
    """What the station adds to its own front page (Settings, Station): a few words for whoever
    opens the app, and a picture of the place."""

    # Plain text with a little Markdown (links, bold, italic, lists). It is never treated as HTML.
    note: str = Field(default="", max_length=1000)
    # A photo someone uploaded, or a still the station fetches from a camera on its own network
    # (so the camera needn't be reachable from wherever the app is opened).
    picture: Literal["none", "upload", "camera"] = "none"
    # The camera's snapshot address. A user name and password live in secrets.json, never here.
    camera_url: str = Field(default="", max_length=300)
    caption: str = Field(default="", max_length=120)

    @field_validator("note", "caption")
    @classmethod
    def _tidy(cls, value: str) -> str:
        return value.strip()

    @field_validator("camera_url")
    @classmethod
    def _an_address(cls, value: str) -> str:
        value = value.strip()
        if value and not re.fullmatch(r"https?://[^\s]+", value):
            raise ValueError("The camera's address should start with http:// or https://")
        return value

    @model_validator(mode="after")
    def _a_camera_needs_its_address(self) -> FrontPage:
        if self.picture == "camera" and not self.camera_url:
            raise ValueError("Enter the camera's snapshot address, or choose another type of picture.")
        return self


# Field guides elsewhere that a bird's page can link to, in the order they are shown.
GUIDES = ("allaboutbirds", "wikipedia", "xenocanto")


class Appearance(BaseModel):
    """How the app looks and reads for everyone here, unless they choose otherwise for themselves
    (Your account). ``None`` leaves a choice automatic: the app follows each person's device, and
    what the station writes itself (alerts) follows the customs of its place (``wrennie.fmt``)."""

    theme: Literal["light", "dark"] | None = None
    temperature: Literal["c", "f"] | None = None
    wind: Literal["mph", "kmh", "ms"] | None = None
    clock: Literal["12", "24"] | None = None
    numbers: Literal["point", "comma", "space"] | None = None  # 1,234.5 · 1.234,5 · 1 234,5
    # Which field guides each bird's page links to (wrennie.guides).
    guides: list[Literal["allaboutbirds", "wikipedia", "xenocanto"]] = Field(
        default_factory=lambda: list(GUIDES)
    )

    @field_validator("guides")
    @classmethod
    def _each_once(cls, value: list[str]) -> list[str]:
        return [g for g in GUIDES if g in value]


class Listening(BaseModel):
    """How recordings are played for one person: aids for hearing them. They change only what that
    person hears, never what the station detects or keeps."""

    pitch: int = Field(default=0, ge=-24, le=0)  # semitones lower, at the same speed (-12: an octave)
    boost_db: Literal[0, 6, 12, 18, 24] = 0  # louder
    low_cut_hz: Literal[0, 250, 500, 1000, 1500] = 0  # leave out rumble below this
    high_cut_hz: Literal[0, 2000, 4000, 8000] = 0  # ...and hiss above this


class Preferences(BaseModel):
    """One person's own choices (kept with their account). ``None`` follows the station's
    (``Appearance``); a theme of "auto" follows their device whatever the station says."""

    theme: Literal["auto", "light", "dark"] | None = None
    temperature: Literal["c", "f"] | None = None
    wind: Literal["mph", "kmh", "ms"] | None = None
    clock: Literal["12", "24"] | None = None
    numbers: Literal["point", "comma", "space"] | None = None
    # Insights with the numbers behind them ("detailed") or in plain sentences ("simple").
    detail: Literal["simple", "detailed"] | None = None
    listening: Listening | None = None

    def chosen(self) -> dict:
        """Only what this person has chosen for themselves."""
        return self.model_dump(mode="json", exclude_none=True)


class Settings(BaseModel):
    # Counts saves from the app, so two people editing at once can't overwrite each other.
    revision: int = Field(default=0, ge=0)
    # What a station is called until someone names it (setup asks, with this already filled in).
    station_name: str = Field(default="My Station", min_length=1, max_length=60)
    location: Location = Location()
    detection: Detection = Detection()
    sources: list[Source] = []
    # Where no microphone is chosen, one plugged in over USB goes before the computer's first sound
    # card (``soundcards.automatic``). Set when a station is made (``wrennie init``). One made before
    # there was this hasn't got it, and listens to the microphone it always did.
    usb_first: bool = False
    storage: Storage = Storage()
    counting: Counting = Counting()
    review: Review = Review()
    alerts: Alerts = Alerts()
    appearance: Appearance = Appearance()
    model_dir: str | None = None
    # Lets the web app's Live page play the microphone to anyone signed in (and to share links
    # that allow listening). Turn it off to keep the microphone to the station itself.
    live_audio: bool = True
    # A photo of each bird, fetched once from Wikipedia and Wikimedia Commons with its credit, and
    # with it a sentence or two about the bird from Wikipedia (about.py).
    # On as a station comes (Settings → Recordings & photos turns it off; it reaches the internet).
    photos: bool = True
    # Hourly weather at the station's place (rounded to about a kilometre) from Open-Meteo, for
    # Insights. On as a station comes, so its record starts with its first birds: nothing is asked
    # until the station has a place, and Settings → Station turns it off (it reaches the internet).
    weather: bool = True
    # Listen again to each bird's recording for sounds that aren't birds (``wrennie.soundcheck``).
    # Off until its owner turns it on. It labels, and changes nothing that counts.
    sound_check: bool = False
    home_assistant: HomeAssistant = HomeAssistant()
    front_page: FrontPage = FrontPage()
    # Listening on hold (Station → Pause), or None while it isn't.
    pause: Pause | None = None
    updates: Updates = Updates()
    # Write down more of what the station does (Station → Logs), for chasing a problem.
    detailed_logs: bool = False
    # Where people open the station (http://wrennie.local:8390, or its address on a VPN), for the
    # links in alerts. Without one, alerts carry no link (a phone couldn't follow it anyway).
    web_address: str | None = Field(default=None, max_length=200)
    # Where the old BirdNET-Pi app is, when Wrennie runs beside it (the installer sets it): the
    # Station page links back to it.
    classic_url: str | None = Field(default=None, max_length=200, pattern=r"^https?://\S+$")
    # The Maple Lane demo station (wrennie demo): its sign-in page says how to get in.
    demo: bool = False

    @field_validator("web_address")
    @classmethod
    def _a_web_address(cls, value: str | None) -> str | None:
        value = (value or "").strip().rstrip("/")
        if not value:
            return None
        if not re.fullmatch(r"https?://[^\s/]+(/[^\s]*)?", value):
            raise ValueError("The station's web address should start with http:// or https://")
        return value

    @model_validator(mode="after")
    def _one_name_per_source(self) -> Settings:
        names = [s.name.lower() for s in self.sources]
        if len(names) != len(set(names)):
            raise ValueError("Each microphone and stream needs a different name.")
        return self


def default_data_dir() -> Path:
    if env := os.environ.get("WRENNIE_DATA"):
        return Path(env)
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Wrennie"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "wrennie"


class DataDir:
    """Where a station keeps everything: settings, database, clips, models and backups."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    @property
    def settings_path(self) -> Path:
        return self.root / SETTINGS_FILE

    @property
    def db_path(self) -> Path:
        return self.root / "wrennie.db"

    @property
    def clips(self) -> Path:
        return self.root / "clips"

    @property
    def models(self) -> Path:
        return self.root / "models"

    @property
    def backups(self) -> Path:
        return self.root / "backups"

    @property
    def photos(self) -> Path:
        return self.root / "media" / "photos"

    @property
    def trash(self) -> Path:
        """Recordings of deleted detections, for the thirty days they can be put back."""
        return self.root / "trash"

    @property
    def cache(self) -> Path:
        """Things that can be made again (converted recordings)."""
        return self.root / "cache"

    @property
    def logs(self) -> Path:
        """What the station wrote down as it worked (wrennie/logs.py)."""
        return self.root / "logs"

    def model_dir(self, settings: Settings) -> Path:
        if env := os.environ.get("WRENNIE_MODEL_DIR"):
            return Path(env)
        return Path(settings.model_dir) if settings.model_dir else self.models

    def load(self) -> Settings:
        if not self.settings_path.exists():
            return Settings()
        return Settings.model_validate_json(self.settings_path.read_text(encoding="utf-8"))

    def save(self, settings: Settings) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.settings_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(settings.model_dump(mode="json"), indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.settings_path)
