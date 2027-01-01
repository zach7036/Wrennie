"""Bringing a BirdNET-Pi station's set-up over: its ``birdnet.conf``, its bird lists, where its
alerts go and in whose words, the recordings it protected and its front-page note.

Nothing of BirdNET-Pi's is ever run. ``birdnet.conf`` is a shell file there; here it is only read,
a line at a time, as names and values, the way BirdNET-Pi's own pages and programs read it. What
comes out is a list of proposals: what BirdNET-Pi had, what Wrennie would set, and why. Nothing
changes until someone has looked through them and said which to take.

Most proposals start ticked. Two kinds don't: a value BirdNET-Pi's installer chose (its owner never
did), which would only put BirdNET-Pi's default in place of Wrennie's own; and, beside a BirdNET-Pi
that is still running, what both would then send (alerts, BirdWeather uploads, an uptime monitor's
pings), until it is turned off there. Each says why.

Passwords are not brought over: the one for BirdNET-Pi's web page, a stream's or a camera's, Home
Assistant's token. The list says where to type each again. (Where alerts go is brought over: an
Apprise address is how the station reaches a phone, and it is kept with the station's other
secrets.) And nothing that guards privacy is ever switched off by moving over: BirdNET-Pi always
left out recordings with voices in them, and Wrennie goes on doing so; a station that looked up no
photos is offered the same here.

``MOVING`` says what becomes of every setting BirdNET-Pi had; the guide is written from it.
"""

from __future__ import annotations

import html
import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from html.parser import HTMLParser

from pydantic import ValidationError

from ..config import split_credentials
from ..models.base import NON_BIRD_CLASSES
from ..notify import compose
from ..notify.channels import apprise_addresses, apprise_unknown, is_apprise_yaml
from ..oldapp import PLAIN
from ..oldapp import named as called
from ..settings import GUIDES, Detection, FrontPage, HomeAssistant, Settings, Source

# The files a BirdNET-Pi station's set-up is in (those this reads; names as BirdNET-Pi has them).
FILES = (
    "birdnet.conf",
    "apprise.txt",
    "body.txt",
    "include_species_list.txt",
    "exclude_species_list.txt",
    "whitelist_species_list.txt",
    "confirmed_species_list.txt",
    "disk_check_exclude.txt",
    "custom_info.html",
)
MAX_FILE = 512 * 1024  # far larger than any of them is...
MAX_LOCKS = 8 * 1024 * 1024  # ...but the protection file, whose own part grows with every bird heard
GROUPS = (
    "Station",
    "Appearance & units",
    "Listening",
    "Detection",
    "Which birds",
    "Recordings & photos",
    "Notifications",
    "People & sharing",
    "Advanced",
)
S = "/station/settings"
TARGET_NAME = "From BirdNET-Pi"
# What is set as its owner wrote it: never reworded, whatever it says.
VERBATIM = frozenset({"station_name", "note"})

# What moving over does with each thing a BirdNET-Pi station's set-up holds. The names are its own:
# keys of birdnet.conf, its other files, and (the last three) columns of its database, which come
# with its history. "" is "brought over": proposed in the review, or brought with the history.
# Anything else says what happens instead. The guide (docs/BIRDNET_PI_PARITY.md) is written from
# this, and a test holds it to what the code reads.
MOVING: dict[str, str] = {
    "SITE_NAME": "",
    "LATITUDE": "",
    "LONGITUDE": "",
    "WEATHER_ENABLED": "Weather is on in Wrennie even if it was off there. You can turn it off in Settings → Station.",
    "HA_URL": "",
    "HA_TEMP_ENTITY": "",
    "HA_WEATHER_ENTITY": "",
    "HA_TOKEN": "Not brought over because it’s a password. Paste it again in Settings → Station.",
    "custom_info.html": "Brought over as text and links, without HTML.",
    "CUSTOM_IMAGE": "A camera’s address is brought over for the picture on Today, but its password isn’t. Type it again in Settings → Station. A photo file isn’t brought over, so choose it again there.",
    "CUSTOM_IMAGE_TITLE": "Brought over as the caption for the camera’s picture.",
    "BIRDNETPI_URL": "Not brought over because it’s BirdNET-Pi’s own address. Enter Wrennie’s in Settings → Station.",
    "SIDEBAR_SITE_NAME": "Nothing to bring over. The station’s name is always shown.",
    "COLOR_SCHEME": "",
    "TEMPERATURE_UNIT": "",
    "WIND_SPEED_UNIT": "",
    "TIME_FORMAT": "",
    "NUMBER_FORMAT": "",
    "DATABASE_LANG": "",
    "INFO_SITE": "Not brought over. Every bird’s page links to All About Birds, Wikipedia and xeno-canto. There are no links to eBird’s pages yet.",
    "REC_CARD": "",
    "RTSP_STREAM": "Brought over without its password. Type it again in Settings → Listening.",
    "CHANNELS": "Nothing to bring over. Wrennie mixes both sides of a stereo microphone into one channel (a “hw:” card comes over as “plughw:”). You can choose one side in Settings → Listening.",
    "RTSP_STREAM_TO_LIVESTREAM": "Nothing to bring over. Everyone can choose which microphone they hear on the Live page.",
    "RECORDING_LENGTH": "Nothing to bring over. Wrennie listens continuously.",
    "ICE_PWD": "Never brought over because it’s a password. Wrennie doesn’t use Icecast. To get an address for other apps, go to Live → Play in other apps.",
    "MODEL": "Not brought over. Wrennie also uses BirdNET, in a newer version (BirdNET+ V3.0). If it uses a different name for a bird, that bird’s history comes over under the new name.",
    "CONFIDENCE": "Not brought over. The newer BirdNET model (V3.0) gives higher scores than the older one, so the old number would count far too many birds. Wrennie starts at 0.70, and you can change it in Settings → Detection.",
    "SENSITIVITY": "Not brought over, because it only applies to the older model’s scores. Wrennie uses its own sensitivity.",
    "OVERLAP": "",
    "PRIVACY_THRESHOLD": "Like BirdNET-Pi, Wrennie leaves out recordings with voices. If you made this stricter, it will be stricter here too.",
    "DATA_MODEL_VERSION": "",
    "SF_THRESH": "",
    "VISIT_GAP_MINUTES": "",
    "RARE_SPECIES_THRESHOLD": "Offered only if you changed it, and not selected for you, because BirdNET-Pi saved it but never used it.",
    "include_species_list.txt": "",
    "exclude_species_list.txt": "",
    "whitelist_species_list.txt": "",
    "confirmed_species_list.txt": "",
    "AUDIOFMT": "FLAC and WAV are brought over. Anything else becomes Opus. You can still download any recording as MP3.",
    "EXTRACTION_LENGTH": "",
    "FULL_DISK": "Brought over, unless BirdNET-Pi is still running on the same computer. In that case, Wrennie leaves BirdNET-Pi’s free space alone, so BirdNET-Pi doesn’t have to delete its own recordings.",
    "PURGE_THRESHOLD": "Brought over with “Disk Management” above, as the amount of space Wrennie always keeps free.",
    "MAX_FILES_SPECIES": "",
    "PROTECTED_RECORDINGS_PER_SPECIES": "Nothing to bring over. Wrennie always keeps the best few recordings of each bird for each month (Settings → Recordings & photos).",
    "disk_check_exclude.txt": "",
    "IMAGE_PROVIDER": "Photos are on in Wrennie even if this was set to “None”. You can turn them off in Settings → "
    "Recordings & photos.",
    "FLICKR_API_KEY": "Not brought over. Wrennie’s photos come from Wikipedia and Wikimedia Commons, so it doesn’t need a key.",
    "FLICKR_FILTER_EMAIL": "Not brought over. Wrennie’s photos come from Wikipedia and Wikimedia Commons, so it doesn’t need a key.",
    "blacklisted_images.txt": "Not brought over because it only lists Flickr photos. If Wrennie shows a wrong photo, you can change it on the bird’s page.",
    "RAW_SPECTROGRAM": "Nothing to bring over. Spectrograms are drawn in your browser.",
    "apprise.txt": "",
    "body.txt": "",
    "APPRISE_NOTIFICATION_TITLE": "",
    "APPRISE_NOTIFICATION_BODY": "",
    "APPRISE_NOTIFY_EACH_DETECTION": "",
    "APPRISE_NOTIFY_NEW_SPECIES": "",
    "APPRISE_NOTIFY_NEW_SPECIES_EACH_DAY": "",
    "APPRISE_NOTIFY_RARE": "",
    "APPRISE_WEEKLY_REPORT": "",
    "APPRISE_QUIET_HOURS_START": "",
    "APPRISE_QUIET_HOURS_END": "",
    "APPRISE_MINIMUM_SECONDS_BETWEEN_NOTIFICATIONS_PER_SPECIES": "",
    "APPRISE_ONLY_NOTIFY_SPECIES_NAMES": "",
    "APPRISE_ONLY_NOTIFY_SPECIES_NAMES_2": "",
    "APPRISE_VISIT_GROUPING": "Nothing to bring over. Wrennie always sends one alert per visit instead of one for every detection.",
    "BIRDWEATHER_ID": "",
    "HEARTBEAT_URL": "",
    "CADDY_PWD": "Never brought over because it’s a password. In Wrennie, each person has their own account.",
    "AUTOMATIC_UPDATE": "",
    "SILENCE_UPDATE_INDICATOR": "Nothing to bring over. Wrennie only mentions updates on the Station page.",
    "LogLevel_BirdnetRecordingService": "",
    "LogLevel_LiveAudioStreamService": "",
    "LogLevel_SpectrogramViewerService": "",
    "FREQSHIFT_TOOL": "Nothing to bring over. In Wrennie, each person can choose to lower the pitch in Your account → Listening aids.",
    "FREQSHIFT_HI": "Nothing to bring over. In Wrennie, each person can choose to lower the pitch in Your account → Listening aids.",
    "FREQSHIFT_LO": "Nothing to bring over. In Wrennie, each person can choose to lower the pitch in Your account → Listening aids.",
    "FREQSHIFT_PITCH": "Nothing to bring over. In Wrennie, each person can choose to lower the pitch in Your account → Listening aids.",
    "FREQSHIFT_RECONNECT_DELAY": "Nothing to bring over. In Wrennie, each person can choose to lower the pitch in Your account → Listening aids.",
    "ACTIVATE_FREQSHIFT_IN_LIVESTREAM": "Nothing to bring over. In Wrennie, each person can choose to lower the pitch in Your account → Listening aids.",
    "BIRDNET_USER": "Nothing to bring over. This is only where BirdNET-Pi kept its own files.",
    "RECS_DIR": "Nothing to bring over. This is only where BirdNET-Pi kept its own files.",
    "PROCESSED": "Nothing to bring over. This is only where BirdNET-Pi kept its own files.",
    "EXTRACTED": "Nothing to bring over. This is only where BirdNET-Pi kept its own files.",
    "IDFILE": "Nothing to bring over. This is only where BirdNET-Pi kept its own files.",
    "LAST_RUN": "Nothing to bring over. This is only where BirdNET-Pi kept its own files.",
    "THIS_RUN": "Nothing to bring over. This is only where BirdNET-Pi kept its own files.",
    "PRIVACY_MODE": "Nothing to bring over. BirdNET-Pi no longer uses this setting, though older stations may still have it.",
    "NOTIFY_RUN_CHANNEL_ID": "Nothing to bring over. BirdNET-Pi no longer uses this setting, though older stations may still have it.",
    "PUSHED_APP_KEY": "Nothing to bring over. BirdNET-Pi no longer uses this setting, though older stations may still have it.",
    "PUSHED_APP_SECRET": "Nothing to bring over. BirdNET-Pi no longer uses this setting, though older stations may still have it.",
    "BIRDNETLOG_URL": "Nothing to bring over. BirdNET-Pi no longer uses this setting, though older stations may still have it.",
    "WEBTERMINAL_URL": "Nothing to bring over. BirdNET-Pi no longer uses this setting, though older stations may still have it.",
    "DO_EXTRACTIONS": "Nothing to bring over. BirdNET-Pi no longer uses this setting, though older stations may still have it.",
    "DO_RECORDING": "Nothing to bring over. BirdNET-Pi no longer uses this setting, though older stations may still have it.",
    "VENV": "Nothing to bring over. BirdNET-Pi no longer uses this setting, though older stations may still have it.",
    "DB_PWD": "Nothing to bring over. BirdNET-Pi no longer uses this setting, though older stations may still have it.",
    "DB_ROOT_PWD": "Nothing to bring over. BirdNET-Pi no longer uses this setting, though older stations may still have it.",
    "EXTRACTIONS_URL": "Nothing to bring over. BirdNET-Pi no longer uses this setting, though older stations may still have it.",
    "EXTRACTIONLOG_URL": "Nothing to bring over. BirdNET-Pi no longer uses this setting, though older stations may still have it.",
    "SYSTEMD_MOUNT": "Nothing to bring over. BirdNET-Pi no longer uses this setting, though older stations may still have it.",
    "TIMESTAMP_FORMAT": "Nothing to bring over. BirdNET-Pi no longer uses this setting, though older stations may still have it.",
    "ANALYZED": "Nothing to bring over. BirdNET-Pi no longer uses this setting, though older stations may still have it.",
    "custom_threshold": "Not set for you, because BirdNET-Pi saved each bird’s score but never used it. They’re listed when its history comes over, so you can set them yourself.",
    "notify_mode": "",
    "crowned_clip": "",
}
LOG_LEVELS = (
    "LogLevel_BirdnetRecordingService",
    "LogLevel_LiveAudioStreamService",
    "LogLevel_SpectrogramViewerService",
)
# What BirdNET-Pi's installer writes (install_config.sh, and the updates that add a setting), where a
# proposal asks. A value still as it wrote it was BirdNET-Pi's choice rather than its owner's: it is
# shown, not ticked. (Voices and a visit's gap tell their own the same way.)
INSTALLED = {
    "SF_THRESH": "0.03",
    "DATA_MODEL_VERSION": "1",
    "TEMPERATURE_UNIT": "fahrenheit",
    "WIND_SPEED_UNIT": "mph",
    "TIME_FORMAT": "12",
    "NUMBER_FORMAT": "point",
    "IMAGE_PROVIDER": "WIKIPEDIA",
    "COLOR_SCHEME": "light",
    "FULL_DISK": "purge",
    "PURGE_THRESHOLD": "95",
    "REC_CARD": "default",
    "CONFIDENCE": "0.7",
    "SENSITIVITY": "1.25",
    "DATABASE_LANG": "en",
    "RARE_SPECIES_THRESHOLD": "30",
}
# ...and the alerts' wording it writes (the body before and after it learned to say why).
INSTALLED_TITLE = "New BirdNET-Pi Detection"
INSTALLED_BODIES = (
    "A $comname ($sciname)  was just detected with a confidence of $confidence ($reason)",
    "A $comname ($sciname)  was just detected with a confidence of $confidence",
)
# Bird names BirdNET-Pi has under codes Wrennie's lists give otherwise.
LANGUAGE_CODES = {"zh": "zh_CN"}
# Where alerts would come twice while the BirdNET-Pi on this computer still runs.
BOTH_SEND = {
    "alerts": "BirdNET-Pi still sends its own alerts. To avoid getting everything twice, clear its Apprise addresses first, or wait until you switch over.",
    "birdweather": "BirdNET-Pi still uploads to BirdWeather. To avoid sending every bird twice, clear its BirdWeather ID first, or wait until you switch over.",
    "monitor": "BirdNET-Pi still uses this monitor, so the monitor couldn’t tell if Wrennie stopped. Clear HEARTBEAT_URL in its birdnet.conf first, or wait until you switch over.",
}
NO_NAMES = (
    "BirdNET hasn’t been downloaded yet, so Wrennie can’t match these names to birds. Download BirdNET "
    "in Settings → Advanced, then look again."
)
# A web address's query can hold a password (a camera's ...&user=admin&password=...).
_SECRET_PARAM = re.compile(r"(?i)^(pass(word|wd)?|pwd|pw|token|access_token|api_?key|key|secret|auth)$")

_ASSIGN = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")
_LINES = re.compile(r"\r\n|\r|\n")


def read_conf(text: str) -> dict[str, str]:
    """``birdnet.conf`` as names and values, as BirdNET-Pi's own pages and programs read it (bash
    sources it only for a few). Nothing in it is run or expanded: ``$HOME`` stays ``$HOME``. Spaces
    around the "=" don't matter. A value in quotes loses that one pair, and whatever is inside stays
    as written: BirdNET-Pi never escaped anything, so ``"Bird alert: "$comname""`` is the title its
    owner typed. One without quotes runs to the end of the line, short of a comment after a space."""
    out: dict[str, str] = {}
    for line in _LINES.split(text.removeprefix("\ufeff")):
        line = line.strip()
        if not line or line[0] in "#;":
            continue
        match = _ASSIGN.match(line)
        if match:
            out[match[1]] = _value(match[2].strip())
    return out


def _value(rest: str) -> str:
    quote = rest[:1]
    if quote in ('"', "'"):
        end = rest.rfind(quote)
        if end > 0 and re.fullmatch(r"(\s+#.*)?", rest[end + 1 :]):
            return rest[1:end]
        return rest.strip(quote)  # (no closing quote: what BirdNET-Pi's reader made of it)
    return re.split(r"\s+#", rest, maxsplit=1)[0].strip()


def _lines(text: str | None) -> list[str]:
    return [line.strip() for line in _LINES.split((text or "").removeprefix("\ufeff")) if line.strip()]


# BirdNET-Pi's settings pages saved what was typed into them HTML-escaped (a title, an Apprise address
# with "&" in it): exactly those escapes are undone, once. (A wider unescape would also read "&amp"
# or "&lt" with no semicolon, which BirdNET-Pi never wrote.)
_ESCAPES = {"&amp;": "&", "&quot;": '"', "&#039;": "'", "&#39;": "'", "&#34;": '"', "&lt;": "<", "&gt;": ">"}
_ESCAPE = re.compile("|".join(re.escape(e) for e in _ESCAPES))
_QUOTE_ESCAPE = re.compile("&#39;|&#34;")  # all body.txt held, from before it was saved as typed


def unescaped(text: str) -> str:
    """Text from one of BirdNET-Pi's settings pages, as it was typed."""
    return _ESCAPE.sub(lambda m: _ESCAPES[m[0]], text)


def largest(name: str) -> int:
    """How large one of BirdNET-Pi's files may be, to be read."""
    return MAX_LOCKS if name == "disk_check_exclude.txt" else MAX_FILE


def _on(value: str | None) -> bool:
    return (value or "").strip().lower() in ("1", "true", "yes", "on")


def _number(value: str | None) -> float | None:
    try:
        number = float((value or "").strip())
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _installed(conf: dict[str, str], *keys: str) -> bool:
    """Whether each of these settings is as BirdNET-Pi's installer left it (left out or empty, it
    meant the same)."""
    for key in keys:
        value, default = conf.get(key, "").strip() or INSTALLED[key], INSTALLED[key]
        a, b = _number(value), _number(default)
        if (a != b) if a is not None and b is not None else value.lower() != default.lower():
            return False
    return True


class _ToNote(HTMLParser):
    """BirdNET-Pi's front-page box is HTML; a note here is text. What can be said in text is kept
    (paragraphs, lists, bold, italic, links to web pages); the rest of the markup is dropped."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self._skip = 0
        self._href: list[str | None] = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        elif tag in ("br", "p", "div", "tr", "h1", "h2", "h3", "h4", "ul", "ol"):
            self.out.append("\n\n" if tag != "br" else "\n")
        elif tag == "li":
            self.out.append("\n- ")
        elif tag in ("b", "strong"):
            self.out.append("**")
        elif tag in ("i", "em"):
            self.out.append("*")
        elif tag == "a":
            href = (dict(attrs).get("href") or "").strip()
            ok = re.fullmatch(r"(https?://|mailto:)[^\s<>\"')]+", href, re.I) is not None
            self._href.append(href if ok else None)
            if ok:
                self.out.append("[")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
        elif tag in ("p", "div", "tr", "h1", "h2", "h3", "h4", "ul", "ol"):
            self.out.append("\n\n")
        elif tag in ("b", "strong"):
            self.out.append("**")
        elif tag in ("i", "em"):
            self.out.append("*")
        elif tag == "a" and self._href:
            href = self._href.pop()
            if href:
                self.out.append(f"]({href})")

    def handle_data(self, data):
        if not self._skip:
            self.out.append(re.sub(r"\s+", " ", data))


def _note_text(markup: str) -> str:
    """BirdNET-Pi's ``custom_info.html`` as text and links, however long."""
    reader = _ToNote()
    try:
        reader.feed(markup)
        reader.close()
    except Exception:
        return re.sub(r"\s+", " ", re.sub(r"<[^>]*>", " ", html.unescape(markup))).strip()
    text = "".join(reader.out)
    text = text.replace("****", "")  # emphasis around nothing
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n[ \t]+(?!-)", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def note_from_html(markup: str) -> str:
    """BirdNET-Pi's ``custom_info.html`` as a note for the Today page (at most 1,000 characters)."""
    return _note_text(markup)[:1000].rstrip()


def own_locks(text: str | None) -> list[str]:
    """The recordings someone locked in BirdNET-Pi (its ``scripts/disk_check_exclude.txt``), by file
    name. BirdNET-Pi keeps a part of that file for itself, between ``##start`` and ``##end``: each
    bird's best few recordings, written afresh before every cleanup. Only the lines outside it are
    someone's (in a file without both marks in order, every line is), and a recording's picture,
    locked with it, isn't counted again."""
    lines = [line.strip() for line in _LINES.split((text or "").removeprefix("\ufeff"))]
    if "##start" in lines and "##end" in lines and lines.index("##end") > lines.index("##start"):
        lines = lines[: lines.index("##start")] + lines[lines.index("##end") + 1 :]
    names = (line.rsplit("/", 1)[-1] for line in lines if line and not line.startswith("#"))
    return list(dict.fromkeys(name for name in names if name and not name.lower().endswith(".png")))


@dataclass
class Proposal:
    """One thing BirdNET-Pi had, and what Wrennie would do about it."""

    key: str
    group: str
    title: str  # what it is, in Wrennie's words
    old: str  # what BirdNET-Pi had
    new: str  # what Wrennie would set (or has, or why it sets nothing)
    kind: str = "change"  # "change": would change something; "same": already so; "left": not brought over
    note: str = ""
    href: str = ""
    here: str = ""  # what the station has now, for the ones that would change it
    ticked: bool = True  # whether a change starts ticked (the note says why one doesn't)
    # How it is done, for the ones that change something: to the settings (as the app sends them)...
    settings: Callable[[dict], None] | None = field(default=None, repr=False)
    # ...or to something else the station keeps (rules, alert targets, pins): done by the caller.
    action: tuple | None = field(default=None, repr=False)

    def public(self) -> dict:
        return {
            "key": self.key,
            "group": self.group,
            "title": self.title,
            "old": self.old,
            "new": self.new,
            "kind": self.kind,
            "note": self.note,
            "href": self.href,
            "here": self.here if self.kind == "change" else "",
            "ticked": self.ticked and self.kind == "change",
        }


@dataclass
class Station:
    """What the importer needs to know of the station it is bringing things to."""

    settings: Settings
    names: dict[str, str]  # every bird BirdNET knows: scientific name to common name ({} before it's fetched)
    languages: tuple[str, ...] = ("en",)  # the languages bird names come in
    disk_gb: float | None = None  # how large the station's disk is
    targets: list[tuple[str, str]] = field(default_factory=list)  # (kind, name) of where alerts go now
    rules: dict[str, str] = field(default_factory=dict)  # scientific name to its rule now
    told: dict[str, str] = field(default_factory=dict)  # ...to when anyone is told about it
    listed: set[str] = field(default_factory=set)  # the birds on the list of those to hear about
    here: set[str] = field(default_factory=set)  # the birds someone has said are here
    # Old recordings' file names to (the event each is part of, whether its recording here is
    # pinned, and that very recording's number where it is known), for those with a recording here.
    locked_here: Callable[[list[str]], dict[str, tuple]] | None = None
    # A BirdNET-Pi on this computer, which records and sends as long as it runs.
    beside: bool = False
    # ...and Wrennie has taken over from it: it is stopped, and sends and records nothing.
    taken: bool = False
    # Whether a name for a microphone means the one a source here is set to (one on this computer has
    # several names). Not known for the settings of another computer's BirdNET-Pi.
    same_microphone: Callable[[str, str], bool] | None = None
    # What the old app is called, where that is known (the one on this computer): see ``oldapp``.
    name: str = PLAIN
    # Every bird BirdNET knows, by its name in another language ({} when the station hasn't those).
    names_in: Callable[[str], dict[str, str]] | None = None
    # The names BirdNET-Pi's models knew birds by to those of the station's model, for the birds
    # it names otherwise (``birdnet3.renamed``).
    renamed: dict[str, str] = field(default_factory=dict)
    hostname: str = ""  # this computer's name (BirdNET-Pi's installer called a station by its computer's)
    address: str | None = None  # where the person looking opened Wrennie, when links can point there
    unread: frozenset[str] = frozenset()  # files BirdNET-Pi itself never read, where they were found


def plan(files: dict[str, str], station: Station) -> list[Proposal]:
    """Every proposal for bringing ``files`` (BirdNET-Pi's, by name) to ``station``, in the order
    the review shows them."""
    out = _plan(files, station)
    if station.name != PLAIN:
        # Said with the name its owner knows it by. (What it had is left as it was written.)
        for p in out:
            p.title, p.note = called(p.title, station.name), called(p.note, station.name)
            if p.key not in VERBATIM:
                p.new = called(p.new, station.name)
    return out


def _plan(files: dict[str, str], station: Station) -> list[Proposal]:
    conf = {key: unescaped(value) for key, value in read_conf(files.get("birdnet.conf", "")).items()}
    whole = "LATITUDE" in conf  # a station's whole birdnet.conf (each has its place), not a few lines of one
    # Where its alerts go is a place named after it (one brought over before it was known by its
    # full name keeps the name it was given).
    target_name = called(TARGET_NAME, station.name)
    target_here = any(
        kind == "apprise" and name in (TARGET_NAME, target_name) for kind, name in station.targets
    )
    now = station.settings
    has = _now(now)
    own = _now(Settings())  # Wrennie's own, as a station comes
    out: list[Proposal] = []
    # The BirdNET-Pi on this computer still runs: it has the microphone, and sends its own alerts.
    running = station.beside and not station.taken

    def offer(
        key,
        group,
        title,
        old,
        new,
        *,
        same=False,
        note="",
        href="",
        settings=None,
        action=None,
        ticked=True,
        installed=False,
    ):
        """One more proposal. ``installed``: BirdNET-Pi had it only because its installer did, so a
        change isn't ticked, and says what Wrennie's own is."""
        if installed and not same:
            ticked = False
            note = _join(
                note,
                f"BirdNET-Pi’s default; Wrennie’s own is “{own[key]}”."
                if key in own and has.get(key) == own[key]
                else "BirdNET-Pi’s default.",
            )
        out.append(
            Proposal(
                key,
                group,
                title,
                old,
                new,
                "same" if same else "change",
                note,
                href,
                has.get(key, ""),
                ticked,
                None if same else settings,
                None if same else action,
            )
        )

    def left(key, group, title, old, why, href=""):
        out.append(Proposal(key, group, title, old, why, "left", "", href, ""))

    # -- Station -----------------------------------------------------------------------------------
    name = conf.get("SITE_NAME", "").strip()[:60]
    if name:
        offer(
            "station_name",
            "Station",
            "Station name",
            name,
            name,
            same=now.station_name == name,
            href=f"{S}/station#name-title",
            settings=_put("station_name", name),
            # (The installer named a station after its computer.)
            installed=name.lower() in {"birdnetpi", station.hostname.lower()},
        )
    lat, lon = _number(conf.get("LATITUDE")), _number(conf.get("LONGITUDE"))
    if lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180 and (lat or lon):
        place = f"{lat:.4f}, {lon:.4f}"

        offer(
            "location",
            "Station",
            "Where the station is",
            place,
            place,
            same=now.location.latitude is not None
            and abs((now.location.latitude or 0) - lat) < 1e-4
            and abs((now.location.longitude or 0) - lon) < 1e-4,
            note="BirdNET-Pi’s settings don’t include a time zone, so check that the one next to the location is right.",
            href=f"{S}/station#where-title",
            settings=_merge("location", latitude=round(lat, 5), longitude=round(lon, 5)),
        )
    weather = conf.get("WEATHER_ENABLED", "").strip()
    if weather == "0" and now.weather:
        # BirdNET-Pi was told to keep no record of the weather. Wrennie keeps one, as it comes, and
        # bringing settings over never turns that off: only its owner does, here.
        left(
            "weather",
            "Station",
            "Keep a record of the weather",
            "Off",
            "Wrennie gets the weather every hour from Open-Meteo, so Insights can show how it affects "
            "your birds. Only your location is sent, to within about a kilometer. To stop this, turn off "
            "“Keep a record of the weather here” in Settings → Station.",
            f"{S}/station#weather-title",
        )
    elif weather == "0":  # (and someone has turned it off here already)
        offer(
            "weather",
            "Station",
            "Keep a record of the weather",
            "Off",
            "Off",
            same=True,
            href=f"{S}/station#weather-title",
        )
    elif weather or whole:  # (left out or empty, BirdNET-Pi kept the record: only "0" stopped it)
        offer(
            "weather",
            "Station",
            "Keep a record of the weather",
            "On",
            "On (from Open-Meteo, for the station’s location)",
            same=now.weather,
            href=f"{S}/station#weather-title",
            settings=_put("weather", True),
        )
    ha_url = conf.get("HA_URL", "").strip().rstrip("/")
    if ha_url:
        named = {"temperature": conf.get("HA_TEMP_ENTITY", ""), "weather": conf.get("HA_WEATHER_ENTITY", "")}
        entities, odd = {}, []
        for what, entity in named.items():
            entity = entity.strip().lower()  # (Home Assistant writes its own in lower case)
            try:
                entities[what] = HomeAssistant(**{what: entity}).model_dump()[what]
            except ValidationError:
                entities[what] = ""
                odd.append(entity)
        described = ", ".join(v.strip() for v in named.values() if v.strip()) or "no sensors named"
        try:
            sensors = HomeAssistant(url=ha_url, **entities).model_dump()
        except ValidationError:
            left(
                "home_assistant",
                "Station",
                "Your own sensors (Home Assistant)",
                f"{ha_url}: {described}",
                "Wrennie needs Home Assistant’s main address, like http://homeassistant.local:8123, with "
                "nothing after it. Enter it in Settings → Station.",
                f"{S}/station#sensors",
            )
        else:
            offer(
                "home_assistant",
                "Station",
                "Your own sensors (Home Assistant)",
                f"{ha_url}: {described}",
                f"{sensors['url']}: "
                + (
                    ", ".join(v for v in (sensors["temperature"], sensors["weather"]) if v)
                    or "no sensors named"
                ),
                same=now.home_assistant.model_dump() == sensors,
                note=_join(
                    f"{_and(odd)} "
                    f"{'isn’t a valid Home Assistant name and was' if len(odd) == 1 else 'aren’t valid Home Assistant names and were'} "
                    "left out."
                    if odd
                    else "",
                    "Its access token wasn’t brought over. Paste it again in Settings → Station so Wrennie can read the sensors."
                    if conf.get("HA_TOKEN")
                    else "",
                ),
                href=f"{S}/station#sensors",
                settings=_put("home_assistant", {**sensors, "token": None}),
            )
    markup = files.get("custom_info.html", "")
    text = _note_text(markup)
    note = text[:1000].rstrip()
    if note:
        offer(
            "note",
            "Station",
            "A note on the Today page",
            "The box on BirdNET-Pi’s front page",
            note if len(note) <= 140 else note[:137].rstrip() + "…",
            same=now.front_page.note == note,
            note="Brought over as text and links, without HTML"
            + (", without its pictures" if re.search(r"<img\b", markup, re.I) else "")
            + (", and shortened to 1,000 characters" if len(text) > 1000 else "")
            + ".",
            href=f"{S}/station#note",
            settings=_merge("front_page", note=note),
        )
    image = conf.get("CUSTOM_IMAGE", "").strip()
    if image:
        caption = conf.get("CUSTOM_IMAGE_TITLE", "").strip()
        said = (_hide(image) if "://" in image else image) + (f" (“{caption}”)" if caption else "")
        camera = None
        if re.match(r"(?i)^https?://", image):  # a camera's still, which BirdNET-Pi fetched every few seconds
            clean, user, password = split_credentials(image)
            clean, secret = _without_secrets(clean)
            try:
                camera = FrontPage(picture="camera", camera_url=clean, caption=caption[:120])
            except ValidationError:
                camera = None
        if camera is None:
            left(
                "custom_image",
                "Station",
                "A picture on the Today page",
                said,
                "This was a photo file on the old station. Choose a photo or enter a camera’s address in Settings → Station.",
                f"{S}/station#picture",
            )
        else:
            offer(
                "custom_image",
                "Station",
                "A picture on the Today page",
                said,
                f"From the camera at {camera.camera_url}"
                + (f" (“{camera.caption}”)" if camera.caption else ""),
                same=now.front_page.picture == "camera" and now.front_page.camera_url == camera.camera_url,
                note="Its password wasn’t brought over. Type it again in Settings → Station so Wrennie can get the picture."
                if user or password or secret
                else "",
                href=f"{S}/station#picture",
                # (Another camera's user name and password, if the station had one, don't fit this one.)
                settings=_merge(
                    "front_page",
                    picture="camera",
                    camera_url=camera.camera_url,
                    caption=camera.caption,
                    camera_username="",
                    camera_password="",
                ),
            )

    # -- Appearance & units -----------------------------------------------------------------------
    def appearance(key, conf_key, title, old, value, said):
        offer(
            f"appearance.{key}",
            "Appearance & units",
            title,
            old,
            said,
            same=getattr(now.appearance, key) == value,
            href=f"{S}/appearance#look-title",
            settings=_merge("appearance", **{key: value}),
            installed=_installed(conf, conf_key),
        )

    scheme = conf.get("COLOR_SCHEME", "").strip().lower()
    if scheme in ("light", "dark"):
        appearance("theme", "COLOR_SCHEME", "Theme", scheme, scheme, scheme.capitalize())
    unit = conf.get("TEMPERATURE_UNIT", "").strip().lower()
    if unit[:1] in ("f", "c"):
        appearance(
            "temperature",
            "TEMPERATURE_UNIT",
            "Temperature",
            unit,
            unit[0],
            "Fahrenheit" if unit[0] == "f" else "Celsius",
        )
    wind = {"mph": "mph", "kmh": "kmh", "km/h": "kmh", "kph": "kmh", "ms": "ms", "m/s": "ms"}.get(
        conf.get("WIND_SPEED_UNIT", "").strip().lower()
    )
    if wind:
        appearance(
            "wind",
            "WIND_SPEED_UNIT",
            "Wind",
            conf["WIND_SPEED_UNIT"],
            wind,
            {"mph": "mph", "kmh": "km/h", "ms": "m/s"}[wind],
        )
    clock = conf.get("TIME_FORMAT", "").strip()
    if clock in ("12", "24"):
        appearance("clock", "TIME_FORMAT", "Clock", f"{clock}-hour", clock, f"{clock}-hour")
    numbers = conf.get("NUMBER_FORMAT", "").strip().lower()
    if numbers in ("point", "comma", "space"):
        appearance(
            "numbers",
            "NUMBER_FORMAT",
            "Numbers",
            numbers,
            numbers,
            {"point": "1,234.5", "comma": "1.234,5", "space": "1 234,5"}[numbers],
        )
    written = conf.get("DATABASE_LANG", "").strip()
    language = LANGUAGE_CODES.get(written, written)
    if language in station.languages:
        offer(
            "language",
            "Detection",
            "Bird names",
            written,
            f"In {language} (also used for earlier detections)",
            same=now.detection.language == language,
            href=f"{S}/detection#names-title",
            settings=_merge("detection", language=language),
            installed=_installed(conf, "DATABASE_LANG"),
        )
    elif language:
        left(
            "language",
            "Detection",
            "Bird names",
            written,
            "Wrennie doesn’t have bird names for that language code. Choose the language in Settings → Detection.",
            f"{S}/detection#names-title",
        )
    if conf.get("INFO_SITE", "").strip().upper() == "EBIRD":
        left(
            "info_site",
            "Appearance & units",
            "Field guides",
            "eBird",
            "Each bird’s page links to All About Birds, Wikipedia and xeno-canto. There are no links to eBird’s pages yet.",
            f"{S}/appearance#guides-title",
        )
    elif conf.get("INFO_SITE", "").strip() and list(now.appearance.guides) != list(GUIDES):
        pass  # the station has made its own choice of guides since: leave it

    # -- Listening ---------------------------------------------------------------------------------
    have = {(s.kind, s.device if s.kind == "alsa" else s.url) for s in now.sources}
    names_taken = {s.name.lower() for s in now.sources}

    def free_name(base: str) -> str:
        candidate, n = base, 1
        while candidate.lower() in names_taken:
            n += 1
            candidate = f"{base} {n}"
        names_taken.add(candidate.lower())
        return candidate

    # BirdNET-Pi listened to its streams when it had any, and to its sound card only when it had
    # none (an empty REC_CARD was the computer's default one).
    streams = [u for u in re.split(r"[,\s]+", conf.get("RTSP_STREAM", "")) if u]
    card = conf.get("REC_CARD", "").strip() or "default"
    if not streams and ("REC_CARD" in conf or whole):
        device = "plughw:" + card[3:] if card.startswith("hw:") else card  # (one channel from any card)
        if device != "default" and station.same_microphone is not None:
            # One Wrennie listens to already, by another of its names, isn't added a second time.
            ours = (s.device for s in now.sources if s.kind == "alsa")
            device = next((d for d in ours if station.same_microphone(device, d)), device)
        mic = ("alsa", device) in have or (
            device == "default" and (not now.sources or any(s.kind == "alsa" for s in now.sources))
        )  # (with none, Wrennie listens to the default one)
        if running and not mic:
            left(
                "microphone",
                "Listening",
                "Microphone",
                card,
                "While BirdNET-Pi is using the microphone, Wrennie listens through its live stream. If "
                "you stop BirdNET-Pi, add the microphone in Settings → Listening so Wrennie can keep "
                "listening.",
                f"{S}/listening#sources-title",
            )
        elif re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9:=,._-]*", device) and len(device) <= 100:
            offer(
                "microphone",
                "Listening",
                "Microphone",
                card,
                f"A microphone on “{device}”",
                same=mic,
                note=f"Saved as “{device}” so Wrennie gets the sound in one channel."
                if device not in (card, "default")
                else "",
                href=f"{S}/listening#sources-title",
                settings=_add_source(Source(name=free_name("Microphone"), kind="alsa", device=device)),
                installed=_installed(conf, "REC_CARD"),
            )
        else:
            left(
                "microphone",
                "Listening",
                "Microphone",
                card,
                "Wrennie can’t use that sound card name. Choose the microphone in Settings → Listening.",
                f"{S}/listening#sources-title",
            )
    for n, raw in enumerate(streams, start=1):
        clean, user, password = split_credentials(raw)
        clean, secret = _without_secrets(clean)
        if running and ("stream", clean) not in have:
            left(
                f"stream.{n}",
                "Listening",
                "A stream",
                _hide(raw),
                "While BirdNET-Pi is running, Wrennie listens through its live stream. If you stop "
                "BirdNET-Pi, add this stream in Settings → Listening.",
                f"{S}/listening#sources-title",
            )
            continue
        try:
            stream = Source(
                name=free_name("Stream" if len(streams) == 1 else f"Stream {n}"), kind="stream", url=clean
            )
        except ValueError:
            left(
                f"stream.{n}",
                "Listening",
                "A stream",
                _hide(raw),
                "Wrennie can’t listen to that address.",
            )
            continue
        offer(
            f"stream.{n}",
            "Listening",
            "A stream",
            _hide(raw),
            clean,
            same=("stream", clean) in have,
            note="Its password wasn’t brought over. Type it again in Settings → Listening so Wrennie can open the stream."
            if password or user or secret
            else "",
            href=f"{S}/listening#sources-title",
            settings=_add_source(stream),
        )

    # -- Detection ---------------------------------------------------------------------------------
    confidence, sensitivity = _number(conf.get("CONFIDENCE")), _number(conf.get("SENSITIVITY"))
    theirs = (
        f"Confidence {confidence:g}" + (f" at sensitivity {sensitivity:g}" if sensitivity is not None else "")
        if confidence is not None
        else ""
    )
    if confidence is not None and 0.01 <= confidence <= 0.99:
        # A score is a number of the model that gave it. BirdNET-Pi ran BirdNET V2.4; a station here
        # runs V3.0, which is far surer of what it hears: the same call scores higher, and a number
        # that was strict there lets a great deal through here. So the old number is not carried
        # across, whatever arithmetic is done to it. (It used to be, with only BirdNET-Pi's
        # sensitivity undone: 0.40 there became 0.37 here, "so the same sounds count", which they
        # did not: a station counted far more on its first day.)
        left(
            "min_conf",
            "Detection",
            "Minimum score to count a bird",
            theirs,
            "Not brought over. Wrennie uses the newer BirdNET model (V3.0), which gives higher scores "
            f"than the older one, so {confidence:g} would count far too many birds here. Wrennie counts "
            f"from {now.detection.min_conf:.2f}. After a day or two, you can change it in Settings → "
            "Detection.",
            href=f"{S}/detection#sure-title",
        )
    overlap = _number(conf.get("OVERLAP"))
    if overlap is not None and 0 <= overlap < 3:
        hop = round(max(0.25, min(3.0, 3.0 - overlap)), 2)
        if hop < now.detection.hop_seconds - 0.005:
            offer(
                "hop_seconds",
                "Detection",
                "How often it checks for birds",
                f"Overlap {overlap:g} s",
                _every(hop),
                href=f"{S}/advanced#filters-title",
                settings=_merge("detection", hop_seconds=hop),
            )
        else:
            offer(
                "hop_seconds",
                "Detection",
                "How often it checks for birds",
                f"Overlap {overlap:g} s (every {hop:g} seconds)",
                f"{_every(now.detection.hop_seconds)}, which is at least as often",
                same=True,
            )
    version = conf.get("DATA_MODEL_VERSION", "").strip()
    threshold = _number(conf.get("SF_THRESH"))
    said = ", ".join(
        [f"model {version}"] * (version in ("1", "2"))
        + ([f"strictness {threshold:g}"] if threshold is not None else [])
    )
    if said:
        left(
            "range",
            "Detection",
            "The location filter",
            said,
            "Wrennie uses BirdNET’s newest location model, which has a different scale. You can choose "
            "when birds count or are set aside in Settings → Detection.",
        )
    theirs = conf.get("MODEL", "").strip()
    if theirs:
        left(
            "model",
            "Detection",
            "BirdNET’s model",
            theirs,
            "Wrennie also uses BirdNET, in a newer version that knows more birds (BirdNET+ V3.0). If it "
            "uses a different name for a bird, that bird’s history comes over under the new name.",
        )
    # BirdNET-Pi always left out what had a voice in it: it looked for one among BirdNET's likeliest
    # guesses for each moment, ten of them, or more of them the higher this was (a share of its
    # 6,000 names). Wrennie leaves out a moment whose voice scores its threshold or more: looking
    # further down the guesses is a lower threshold, as many times lower as it looked further.
    privacy = _number(conf.get("PRIVACY_THRESHOLD"))
    if privacy is not None and privacy >= 0:
        looked = max(10, int(6000 * privacy / 100))
        level = round(max(0.01, Detection().privacy_threshold * 10 / looked), 2)
        offer(
            "voices",
            "Detection",
            "Leave out recordings with voices",
            "On" if looked == 10 else f"On, and stricter (checked its top {looked} guesses for a voice)",
            "On"
            if looked == 10
            else f"On, and stricter (leaves out sound when a voice scores {level:.2f} or more)",
            same=0 < now.detection.privacy_threshold <= level,
            href=f"{S}/detection#filters-title",
            settings=_merge("detection", privacy_threshold=level),
            installed=looked == 10,
        )
    if "VISIT_GAP_MINUTES" in conf:
        gap = _number(conf["VISIT_GAP_MINUTES"])
        gap = gap if gap is not None and gap > 0 else 5.0  # (as BirdNET-Pi read anything else)
        minutes = int(min(60, max(1, round(gap))))
        offer(
            "visit_gap",
            "Detection",
            "A visit ends after this many quiet minutes",
            f"{gap:g}",
            f"{minutes}",
            same=now.counting.visit_gap_minutes == minutes,
            note="Wrennie uses whole minutes, from 1 to 60." if minutes != gap else "",
            href=f"{S}/detection#counting",
            settings=_merge("counting", visit_gap_minutes=minutes),
            installed=minutes == gap == 5,
        )
    away = _number(conf.get("RARE_SPECIES_THRESHOLD"))
    if away is not None and away >= 1 and not _installed(conf, "RARE_SPECIES_THRESHOLD"):
        days = int(min(180, max(2, away)))
        offer(
            "back_after",
            "Detection",
            "A bird is “back” after this many days away",
            f"{away:g}",
            f"{days}",
            same=now.counting.back_after_days == days,
            note="BirdNET-Pi saved this but never used it, so it isn’t selected.",
            href=f"{S}/detection#counting",
            settings=_merge("counting", back_after_days=days),
            ticked=False,
        )

    # -- Which birds -------------------------------------------------------------------------------
    # BirdNET-Pi left out a bird on its excluded list whatever else listed it; here that is "never",
    # and it wins the same way. A bird it listened for only, and also allowed however unlikely,
    # is "only" here, which does both.
    lists = {
        rule: _birds(_lines(files.get(file)), station)
        for file, rule in (
            ("exclude_species_list.txt", "never"),
            ("include_species_list.txt", "only"),
            ("whitelist_species_list.txt", "always"),
        )
    }
    for file, rule, title, said in (
        ("exclude_species_list.txt", "never", "Birds never listened for", "Never listen for"),
        (
            "whitelist_species_list.txt",
            "always",
            "Birds always allowed",
            "Always allow, even if unlikely here",
        ),
        ("include_species_list.txt", "only", "Listen only for these birds", "Listen only for these"),
    ):
        listed = _lines(files.get(file))
        if not listed:
            continue
        if not station.names:
            left(
                f"rules.{rule}",
                "Which birds",
                title,
                f"{len(listed)} listed",
                NO_NAMES,
                f"{S}/advanced#files-title",
            )
            continue
        known, others, unknown = lists[rule]
        beaten = [sci for sci in known if rule != "never" and sci in lists["never"][0]]
        covered = [sci for sci in known if rule == "always" and sci in lists["only"][0] and sci not in beaten]
        birds = [sci for sci in known if sci not in beaten and sci not in covered]
        notes = (
            f"These are also on the list of birds never listened for, so they’re left out, as they were in BirdNET-Pi: {_some(beaten, station.names)}."
            if beaten
            else "",
            _not_birds(others),
            _unknown(unknown, "BirdNET"),
        )
        if not birds:
            if beaten:
                why = ""  # (its note says)
            elif covered:
                why = "These birds are all on the “Listen only for these birds” list too, which already counts them even if they’re unlikely here."
            else:
                why = "BirdNET doesn’t recognize any of these names" + (
                    ", so Wrennie will keep listening for every bird." if rule == "only" else "."
                )
            left(f"rules.{rule}", "Which birds", title, f"{len(listed)} listed", _join(why, *notes))
            continue
        offer(
            f"rules.{rule}",
            "Which birds",
            title,
            f"{len(listed)} listed",
            f"{said}: {_some(birds, station.names)}",
            same=all(station.rules.get(sci) == rule for sci in birds),
            note=_join(
                *notes,
                "Unlike BirdNET-Pi, Wrennie counts these birds even if they’re unlikely here."
                if rule == "only"
                else "",
                "BirdNET-Pi saved this list in the wrong place, so it never had any effect there."
                if file in station.unread
                else "",
            ),
            href=f"{S}/detection#which-birds",
            action=("rules", rule, birds),
        )

    confirmed = _lines(files.get("confirmed_species_list.txt"))
    if confirmed and not station.names:
        left(
            "here",
            "Which birds",
            "Birds you confirmed are here",
            f"{len(confirmed)} confirmed",
            NO_NAMES,
            f"{S}/advanced#files-title",
        )
    elif confirmed:
        known, others, unknown = _birds(confirmed, station)
        notes = (_not_birds(others), _unknown(unknown, "BirdNET"))
        if known:
            offer(
                "here",
                "Which birds",
                "Birds you confirmed are here",
                f"{len(confirmed)} confirmed",
                f"Here: {_some(known, station.names)}. Each one needs only one clear detection to count",
                same=all(sci in station.here for sci in known),
                note=_join(*notes),
                href="/review",
                action=("verdict", "here", known),
            )
        else:
            left(
                "here",
                "Which birds",
                "Birds you confirmed are here",
                f"{len(confirmed)} confirmed",
                _join("BirdNET doesn’t recognize any of these names.", *notes),
            )

    # -- Recordings & photos -----------------------------------------------------------------------
    fmt = conf.get("AUDIOFMT", "").strip().lower()
    if fmt in ("flac", "wav"):
        offer(
            "clip_codec",
            "Recordings & photos",
            "How recordings are kept",
            fmt,
            fmt.upper(),
            same=now.storage.clip_codec == fmt,
            href=f"{S}/recordings#format-title",
            settings=_merge("storage", clip_codec=fmt),
        )
    elif fmt and fmt != "opus":
        left(
            "clip_codec",
            "Recordings & photos",
            "How recordings are kept",
            fmt,
            "Wrennie saves recordings as Opus (smaller files with the same quality), FLAC or WAV. You can download any recording as MP3.",
            f"{S}/recordings#format-title",
        )
    length = _number(conf.get("EXTRACTION_LENGTH"))
    if length is not None and length > 0:
        seconds = float(min(15, max(3, round(length))))
        offer(
            "clip_seconds",
            "Recordings & photos",
            "Length of each kept recording",
            f"{length:g} s",
            f"{seconds:g} seconds",
            same=now.storage.clip_seconds == seconds,
            note="Recordings in Wrennie can be 3 to 15 seconds long." if not 3 <= length <= 15 else "",
            href=f"{S}/recordings#format-title",
            settings=_merge("storage", clip_seconds=seconds),
        )
    full = conf.get("FULL_DISK", "").strip().lower()
    if full in ("purge", "keep"):
        when = "thin" if full == "purge" else "stop"
        percent = _number(conf.get("PURGE_THRESHOLD", "").strip() or INSTALLED["PURGE_THRESHOLD"])
        room = None
        if percent is not None and 0 < percent < 100 and station.disk_gb:
            room = round(min(500.0, max(0.5, station.disk_gb * (100 - percent) / 100)), 1)
        changes = {"when_full": when, **({"min_free_gb": room} if room is not None else {})}
        had = f"{full}" + (f" at {percent:g}% full" if percent is not None else "")
        if station.taken:
            # Wrennie has taken over, and BirdNET-Pi's own tidying of its recordings carries on (it
            # is what makes room on a disk BirdNET-Pi has filled): how full that keeps the disk is
            # still BirdNET-Pi's setting, and Wrennie was set to fit inside it when it took over.
            # So it is as it was, and nothing for its owner to do: said with what that means.
            out.append(
                Proposal(
                    "when_full",
                    "Recordings & photos",
                    "When the disk is nearly full",
                    had,
                    "The same as before. No recordings are deleted"
                    if full == "keep"
                    else "The same as before. The oldest recordings are removed to make space",
                    "same",
                    "BirdNET-Pi still manages the disk with this setting"
                    + (
                        ". No recordings are deleted, and Wrennie stops saving new ones when the disk is nearly full."
                        if full == "keep"
                        else ". As the disk fills up, its oldest recordings are deleted to make space for "
                        "Wrennie’s new ones. Only the sound is removed. Every detection stays, and "
                        "recordings you protected are never deleted."
                    ),
                    f"{S}/recordings#when-full",
                )
            )
        elif station.beside:
            # While BirdNET-Pi runs here the two share a disk, and it keeps that disk as full as it
            # is set to: whatever Wrennie keeps below the room BirdNET-Pi leaves free, BirdNET-Pi
            # makes up for by deleting its own oldest recordings. The installer set Wrennie to stay
            # out of that room; BirdNET-Pi's setting would put it back in.
            left(
                "when_full",
                "Recordings & photos",
                "When the disk is nearly full",
                had,
                "Not changed while BirdNET-Pi is running on this computer. They share the disk, and "
                "Wrennie leaves BirdNET-Pi’s free space alone, so BirdNET-Pi doesn’t have to delete its "
                "own recordings.",
                f"{S}/recordings#when-full",
            )
        else:
            offer(
                "when_full",
                "Recordings & photos",
                "When the disk is nearly full",
                had,
                ("Remove old recordings" if when == "thin" else "Stop keeping new recordings")
                + (f" when less than {room:g} GB is free" if room is not None else ""),
                same=all(getattr(now.storage, k) == v for k, v in changes.items()),
                href=f"{S}/recordings#when-full",
                settings=_merge("storage", **changes),
                installed=_installed(conf, "FULL_DISK", "PURGE_THRESHOLD"),
            )
    if "MAX_FILES_SPECIES" in conf:
        empty = not conf["MAX_FILES_SPECIES"].strip()
        most = 1000.0 if empty else _number(conf["MAX_FILES_SPECIES"])  # (left empty, BirdNET-Pi kept 1,000)
        if most is not None and most >= 1:
            limit = int(min(100_000, most))
            offer(
                "max_per_bird",
                "Recordings & photos",
                "At most this many recordings of any one bird",
                "Left empty" if empty else f"{most:g}",
                f"{limit:,} (the best ones are kept)",
                same=now.storage.max_per_bird == limit,
                note="When this was left empty, BirdNET-Pi kept up to 1,000 of each bird." if empty else "",
                href=f"{S}/recordings#tidy-title",
                settings=_merge("storage", max_per_bird=limit),
            )
    if "IMAGE_PROVIDER" in conf:
        provider = conf["IMAGE_PROVIDER"].strip().upper()
        if provider in ("", "NONE") and now.photos:
            # BirdNET-Pi asked no other site for photos. Wrennie shows a photo of each bird, as it
            # comes, and bringing settings over never turns that off: only its owner does, here.
            left(
                "photos",
                "Recordings & photos",
                "Photos of your birds",
                "None",
                "Wrennie shows a photo of each bird from Wikipedia and Wikimedia Commons, with credit. "
                "If you don’t want photos, turn off “Show a photo of each bird” in Settings → Recordings "
                "& photos.",
                f"{S}/recordings#photos-title",
            )
        elif provider in ("", "NONE"):  # (and someone has turned them off here already)
            offer(
                "photos",
                "Recordings & photos",
                "Photos of your birds",
                "None",
                "Off",
                same=True,
                href=f"{S}/recordings#photos-title",
            )
        else:
            offer(
                "photos",
                "Recordings & photos",
                "Photos of your birds",
                provider.capitalize(),
                "On (from Wikipedia and Wikimedia Commons, with credit)",
                same=now.photos,
                note="Wrennie uses Wikimedia instead of Flickr, because its photos are freely licensed and don’t need a key."
                if provider == "FLICKR"
                else "",
                href=f"{S}/recordings#photos-title",
                settings=_put("photos", True),
                installed=_installed(conf, "IMAGE_PROVIDER"),
            )
    locked = own_locks(files.get("disk_check_exclude.txt"))
    if locked:
        found = station.locked_here(locked) if station.locked_here else {}
        if found:
            missing = len(locked) - len(found)
            offer(
                "pins",
                "Recordings & photos",
                "Recordings you protected",
                f"{len(locked)} locked",
                "Pinned, so they’re never removed automatically",
                same=all(pinned for _, pinned, *_ in found.values()),
                note=f"{missing} of them {'doesn’t' if missing == 1 else 'don’t'} have a recording here yet. "
                "Bring over BirdNET-Pi’s history and recordings first, then look again."
                if missing
                else "",
                href="/recordings",
                # The very recordings someone locked, where the history knows them; otherwise
                # their detections' recordings.
                action=(
                    "pins",
                    sorted({event for event, _, *clip in found.values() if not (clip and clip[0])}),
                    sorted({clip[0] for _, _, *clip in found.values() if clip and clip[0]}),
                ),
            )
        else:
            left(
                "pins",
                "Recordings & photos",
                "Recordings you protected",
                f"{len(locked)} locked",
                "None of them are here yet. Bring over BirdNET-Pi’s history and recordings first, then look again.",
                "/recordings",
            )

    # -- Notifications -----------------------------------------------------------------------------
    links = False  # whether its alerts link to a recording, which needs Wrennie's own address
    urls = unescaped(files.get("apprise.txt") or "")
    yaml = is_apprise_yaml(urls)
    addresses, strays = ([], []) if yaml else apprise_addresses(urls)
    if yaml or addresses or strays:
        unknown = apprise_unknown(urls) or []  # (None: Apprise isn't here to ask)
        said = (
            "Apprise’s own settings (YAML)"
            if yaml
            else f"{len(addresses)} Apprise {'address' if len(addresses) == 1 else 'addresses'}"
            + (
                f" ({', '.join(sorted({a.split(':', 1)[0].lower() for a in addresses}))})"
                if addresses
                else ""
            )
        )
        if not (yaml or addresses) or len(unknown) >= max(1, len(addresses)):
            left(
                "alerts",
                "Notifications",
                "Where alerts go",
                said,
                "Apprise couldn’t read these settings, so alerts wouldn’t be sent. Choose where alerts "
                "go in Settings → Notifications."
                if yaml
                else f"Apprise doesn’t recognize {_and(unknown)} (custom Apprise plugins don’t come over), so "
                "alerts wouldn’t be sent. Choose where alerts go in Settings → Notifications."
                if addresses
                else "Apprise can’t send to any of these addresses. Choose where alerts go in Settings → "
                "Notifications.",
                f"{S}/notifications#where-title",
            )
        else:
            flags = [
                _on(conf.get(key))
                for key in (
                    "APPRISE_NOTIFY_EACH_DETECTION",
                    "APPRISE_NOTIFY_NEW_SPECIES_EACH_DAY",
                    "APPRISE_NOTIFY_NEW_SPECIES",
                    "APPRISE_NOTIFY_RARE",
                )
            ]
            # The loudest it had; with none of them, BirdNET-Pi told of no single bird (only reports).
            level = (
                "everything" if flags[0] else "firsts" if flags[1] else "unusual" if any(flags) else "reports"
            )
            config, links, wording = _wording(conf, files.get("body.txt"))
            apart = _number(conf.get("APPRISE_MINIMUM_SECONDS_BETWEEN_NOTIFICATIONS_PER_SPECIES"))
            # No limit (0 or empty) is once a visit here.
            config["gap_minutes"] = (
                int(min(1440, max(1, math.ceil(apart / 60)))) if apart and apart > 0 else 0
            )
            quiet = (
                _clock(conf.get("APPRISE_QUIET_HOURS_START")),
                _clock(conf.get("APPRISE_QUIET_HOURS_END")),
            )
            quiet = quiet if all(quiet) and quiet[0] != quiet[1] else (None, None)  # (the same hour was none)
            weekly = _on(conf.get("APPRISE_WEEKLY_REPORT"))
            offer(
                "alerts",
                "Notifications",
                "Where alerts go",
                said,
                f"A place called “{target_name}” {_tells(level, weekly, config['gap_minutes'])}"
                + (f", quiet from {quiet[0]} to {quiet[1]}" if quiet[0] else ""),
                same=target_here,
                note=_join(
                    BOTH_SEND["alerts"] if running else "",
                    f"Apprise doesn’t recognize {_and(unknown)} (custom Apprise plugins don’t come over), "
                    "so alerts won’t be sent there."
                    if unknown
                    else "",
                    f"{len(strays)} "
                    f"{'line wasn’t an address' if len(strays) == 1 else 'lines weren’t addresses'} "
                    f"Apprise can use and {'was' if len(strays) == 1 else 'were'} left out: "
                    + ", ".join(f"“{_peek(line)}”" for line in strays[:3])
                    + "."
                    if strays
                    else "",
                    wording,
                    "The weekly report is sent on Sunday evenings." if weekly else "",
                    "Alerts during quiet hours are sent when quiet hours end. BirdNET-Pi didn’t send them at all."
                    if quiet[0]
                    else "",
                    "For its links to recordings to work, enter Wrennie’s web address in Settings → Station."
                    if links and not now.web_address and not station.address
                    else "",
                ),
                href=f"{S}/notifications#where-title",
                action=(
                    "target",
                    "apprise",
                    target_name,
                    {
                        "level": level,
                        "weekly_report": weekly,
                        "quiet_from": quiet[0],
                        "quiet_to": quiet[1],
                        "config": config,
                        "secret": {"urls": urls.strip() if yaml else "\n".join(addresses)},
                    },
                ),
                ticked=not running,
            )
    beat = conf.get("HEARTBEAT_URL", "").strip()
    if re.match(r"^https?://[^\s/]+", beat):
        offer(
            "monitor",
            "Notifications",
            "Uptime monitor",
            _hide(beat),
            "Checks in every minute while the station is listening",
            same=any(kind == "monitor" for kind, _ in station.targets),
            note=_join(
                BOTH_SEND["monitor"] if running else "",
                "Set the monitor’s grace period to more than a minute, or you may get false alarms.",
            ),
            href=f"{S}/notifications#where-title",
            action=(
                "target",
                "monitor",
                "Uptime monitor",
                {"config": {"every_minutes": 1}, "secret": {"url": beat}},
            ),
            ticked=not running,
        )
    elif beat:
        left(
            "monitor",
            "Notifications",
            "Uptime monitor",
            _hide(beat),
            "That isn’t a valid web address for a monitor. Add the monitor in Settings → Notifications.",
            f"{S}/notifications#where-title",
        )
    weather_id = conf.get("BIRDWEATHER_ID", "").strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{8,100}", weather_id):
        offer(
            "birdweather",
            "Notifications",
            "BirdWeather",
            "A station token",
            "Detections are sent to BirdWeather, as before",
            same=any(kind == "birdweather" for kind, _ in station.targets),
            note=BOTH_SEND["birdweather"] if running else "",
            href=f"{S}/notifications#where-title",
            action=("target", "birdweather", "BirdWeather", {"secret": {"token": weather_id}}),
            ticked=not running,
        )
    elif weather_id:
        left(
            "birdweather",
            "Notifications",
            "BirdWeather",
            "A station token",
            "That isn’t a valid BirdWeather station token. Add BirdWeather in Settings → Notifications "
            "with the token from your BirdWeather account.",
            f"{S}/notifications#where-title",
        )
    # BirdNET-Pi matched these names to its detections' own, in its own language, ignoring case and
    # spaces; English names are known too (the language may have changed since).
    old_language = language or "en"
    theirs = station.names_in(old_language) if station.names_in and old_language != "en" else {}
    english = station.names_in("en") if station.names_in else {}
    by_name: dict[str, str] = {}
    for names in (theirs, english, station.names):
        for sci, common in names.items():
            by_name.setdefault(_squashed(common), sci)
    for conf_key, key, title, said, what in (
        (
            "APPRISE_ONLY_NOTIFY_SPECIES_NAMES",
            "alerts.never",
            "Birds you never get alerts for",
            "Never alert for",
            ("alerts", "never"),
        ),
        (
            "APPRISE_ONLY_NOTIFY_SPECIES_NAMES_2",
            "alerts.listed",
            "Birds you get alerts for",
            "Only alert for",
            ("alert_listed", True),
        ),
    ):
        wanted = [n.strip() for n in conf.get(conf_key, "").split(",") if n.strip()]
        if not wanted:
            continue
        if not station.names:
            left(key, "Notifications", title, ", ".join(wanted[:4]), NO_NAMES, f"{S}/advanced#files-title")
            continue
        found = list(dict.fromkeys(by_name[_squashed(n)] for n in wanted if _squashed(n) in by_name))
        unknown = list(dict.fromkeys(n for n in wanted if _squashed(n) not in by_name))
        untold = (
            f"BirdNET’s names in “{old_language}” aren’t on the station yet. Choose that language for "
            "bird names, download BirdNET in Settings → Advanced, then look again."
            if unknown and old_language != "en" and station.names_in and not theirs
            else ""
        )
        if not found:
            left(
                key,
                "Notifications",
                title,
                ", ".join(wanted[:4]),
                _join("BirdNET doesn’t recognize any of these names.", untold),
            )
            continue
        offer(
            key,
            "Notifications",
            title,
            f"{len(wanted)} named",
            f"{said}: {_some(found, station.names)}",
            note=_join(_unknown(unknown, "BirdNET"), untold),
            same=(
                all(station.told.get(sci) == "never" for sci in found)
                if what[0] == "alerts"
                else now.alerts.birds == "listed" and all(sci in station.listed for sci in found)
            ),
            href=f"{S}/notifications#birds-title",
            settings=_merge("alerts", birds="listed") if what[0] == "alert_listed" else None,
            action=("prefs", what[0], what[1], found),
        )
    address = conf.get("BIRDNETPI_URL", "").strip()
    if links and not now.web_address and station.address:
        offer(
            "web_address",
            "Station",
            "Its web address",
            address or "Its name on the network",
            station.address,
            note="Used for links to recordings in alerts. This is the address you’re using for Wrennie now.",
            href=f"{S}/station#address-title",
            settings=_put("web_address", station.address),
        )
    elif address and not now.web_address:
        left(
            "web_address",
            "Station",
            "Its web address",
            address,
            "That’s BirdNET-Pi’s own address. If Wrennie has a different one, enter it in Settings → "
            "Station so alerts can link straight to recordings.",
            f"{S}/station#address-title",
        )

    # -- People & sharing, Advanced --------------------------------------------------------------------
    if conf.get("CADDY_PWD", "").strip():
        left(
            "password",
            "People & sharing",
            "The password for the web page",
            "Set",
            "Not brought over. In Wrennie, each person has their own account. Add people in Settings → People & sharing.",
            f"{S}/people#people-title",
        )
    if any(conf.get(key, "").strip().lower() == "debug" for key in LOG_LEVELS):
        offer(
            "detailed_logs",
            "Advanced",
            "Detailed logs",
            "Debug",
            "On",
            same=now.detailed_logs,
            href="/station/logs#detailed",
            settings=_put("detailed_logs", True),
        )
    by_itself = conf.get("AUTOMATIC_UPDATE", "").strip()
    if not _on(by_itself) and (by_itself or whole) and now.updates.check and now.updates.automatic:
        # BirdNET-Pi left its updates to its owner (as it came, and when the line is left out of a
        # whole birdnet.conf). Wrennie installs its own, as it comes, and bringing settings over
        # never turns that off: only its owner does, here.
        left(
            "updates",
            "Advanced",
            "Install updates automatically",
            "Off",
            "Wrennie installs new versions overnight, after a backup. If one doesn’t start properly, it "
            "goes back to the old version. To install them yourself instead, turn off “Install updates "
            "automatically” in Settings → Advanced.",
            f"{S}/advanced#updates",
        )
    if _on(by_itself):
        offer(
            "updates",
            "Advanced",
            "Install updates automatically",
            "On",
            "On (installed overnight, after a backup)",
            same=now.updates.automatic,
            href=f"{S}/advanced#updates",
            settings=_merge("updates", automatic=True),
        )
    out.sort(key=lambda p: GROUPS.index(p.group))
    return out


def _birds(lines: list[str], station: Station) -> tuple[list[str], list[str], list[str]]:
    """One of BirdNET-Pi's lists of birds (a scientific name before any "_" on each line): the birds
    the station's model knows, once each and by its own names for them; the sounds on it that
    aren't birds (a dog, a siren), as BirdNET-Pi named them; and the names it doesn't know."""
    known: dict[str, None] = {}
    others: dict[str, None] = {}
    unknown: dict[str, None] = {}
    for line in lines:
        sci = line.split("_", 1)[0].strip()
        if sci in NON_BIRD_CLASSES:  # (by BirdNET-Pi's own name for it, whatever the model calls one)
            others[sci] = None
            continue
        sci = station.renamed.get(sci, sci)
        if sci in station.names:
            known[sci] = None
        else:
            unknown[sci] = None
    return list(known), list(others), list(unknown)


def _wording(conf: dict[str, str], body: str | None) -> tuple[dict, bool, str]:
    """BirdNET-Pi's alerts as their owner worded them (its title, and ``body.txt`` or, on older
    stations, the body in birdnet.conf), for a place alerts go here: what it takes of them (its
    ``config``), whether they link to a recording (which needs Wrennie's own address), and the word
    on them. The installer's own words are no one's, and bring nothing."""
    title = conf.get("APPRISE_NOTIFICATION_TITLE", "").strip()
    # (body.txt was saved from a form, line ends and all; once, with its quotes escaped.)
    body = _QUOTE_ESCAPE.sub(lambda m: _ESCAPES[m[0]], "\n".join(_LINES.split(body or ""))).strip()
    body = body or conf.get("APPRISE_NOTIFICATION_BODY", "").strip()
    title = "" if title == INSTALLED_TITLE else title
    body = "" if " ".join(body.split()) in {" ".join(b.split()) for b in INSTALLED_BODIES} else body
    links = any(token in title + body for token in ("$listenurl", "$friendlyurl"))
    # $image sent the bird's photo along; its address was written into the message only where the
    # message had a "{" (JSON for an automation, say).
    photo = any(token in title + body for token in ("$image", "$flickrimage"))
    if photo and "{" not in body:
        title, body = (
            re.sub(r"[ \t]+$", "", t.replace("$flickrimage", "").replace("$image", ""), flags=re.M).strip()
            for t in (title, body)
        )
    config: dict = {}
    title, body = compose.from_birdnet_pi(title), compose.from_birdnet_pi(body)
    if title and len(title) <= compose.TEMPLATE_MAX["title"] and not compose.unknown(title):
        config["title"] = title
    if body and len(body) <= compose.TEMPLATE_MAX["body"] and not compose.unknown(body):
        config["body"] = body
    if title or body:
        config["one_per_bird"] = True  # (BirdNET-Pi sent a message for each bird, always)
    if photo:
        config["photo"] = True
    return (
        config,
        links,
        _join(
            "Uses your own wording and sends a message for each bird, as before"
            + (", with its photo." if photo else ".")
            if "title" in config or "body" in config
            else "Includes each bird’s photo, as before."
            if photo
            else "",
            "Your own wording couldn’t be brought over. Wrennie’s wording is used until you change it."
            if (title and "title" not in config) or (body and "body" not in config)
            else "",
        ),
    )


def _tells(level: str, weekly: bool, gap_minutes: int) -> str:
    """What a place alerts go hears about, in a few words."""
    if level == "reports":
        return "with the weekly report" if weekly else "with no alerts yet, because they were all turned off"
    tells = {
        "unusual": "new, rare and returning birds",
        "firsts": "each bird’s first visit of the day, and new, rare and returning birds",
        "everything": "every visit"
        + (f", with at least {gap_minutes} minutes between alerts for the same bird" if gap_minutes else ""),
    }[level]
    return f"with alerts for {tells}" + (", and the weekly report" if weekly else "")


def _not_birds(others: list[str]) -> str:
    """The word on sounds in a list of birds that aren't birds."""
    if not others:
        return ""
    one = len(others) == 1
    return (
        f"{_and(others)} "
        f"{'isn’t a bird, so Wrennie never counts it' if one else 'aren’t birds, so Wrennie never counts them'}."
    )


def _unknown(names: list[str], by: str) -> str:
    """The word on names in a list that are no bird's."""
    if not names:
        return ""
    return f"{by} doesn’t recognize {'this name, so it was' if len(names) == 1 else 'these names, so they were'} left out: {_few(names)}."


def _squashed(name: str) -> str:
    """A bird's name as BirdNET-Pi compared names in its alert lists: lower case, without spaces."""
    return name.lower().replace(" ", "")


def _join(*sentences: str) -> str:
    return " ".join(s for s in sentences if s)


def _and(words: list[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def _few(words: list[str]) -> str:
    shown = words[:4]
    return ", ".join(shown) + (f" and {len(words) - len(shown)} more" if len(words) > len(shown) else "")


def _peek(line: str) -> str:
    """The start of a line, enough to know it by and too little to give away a password in it."""
    return re.split(r"[:/=?\s]", line, maxsplit=1)[0][:16] + "…"


def _every(seconds: float) -> str:
    return "Every second" if seconds == 1 else f"Every {seconds:g} seconds"


def _now(now: Settings) -> dict[str, str]:
    """What the station has now, in the words the proposals use, by proposal."""
    look, store, det = now.appearance, now.storage, now.detection

    def chosen(value: str | None, words: dict[str, str]) -> str:
        return words.get(value, "Automatic") if value else "Automatic"

    when = "Remove old recordings" if store.when_full == "thin" else "Stop keeping new recordings"
    return {
        "station_name": now.station_name,
        "location": f"{now.location.latitude:.4f}, {now.location.longitude:.4f}"
        if now.location.is_set
        else "Not set",
        "weather": "On" if now.weather else "Off",
        "home_assistant": now.home_assistant.url or "None",
        "note": (now.front_page.note[:80] + ("…" if len(now.front_page.note) > 80 else "")) or "No note",
        "custom_image": {"none": "None", "upload": "A photo", "camera": "From a camera"}[
            now.front_page.picture
        ],
        "web_address": now.web_address or "None",
        "appearance.theme": chosen(look.theme, {"light": "Light", "dark": "Dark"}),
        "appearance.temperature": chosen(look.temperature, {"f": "Fahrenheit", "c": "Celsius"}),
        "appearance.wind": chosen(look.wind, {"mph": "mph", "kmh": "km/h", "ms": "m/s"}),
        "appearance.clock": chosen(look.clock, {"12": "12-hour", "24": "24-hour"}),
        "appearance.numbers": chosen(
            look.numbers, {"point": "1,234.5", "comma": "1.234,5", "space": "1 234,5"}
        ),
        "voices": "Off"
        if det.privacy_threshold <= 0
        else "On"
        if det.privacy_threshold == Detection().privacy_threshold
        else f"On, when a voice scores {det.privacy_threshold:.2f}",
        "detailed_logs": "On" if now.detailed_logs else "Off",
        "language": det.language,
        "min_conf": f"{det.min_conf:.2f}",
        "hop_seconds": _every(det.hop_seconds),
        "visit_gap": str(now.counting.visit_gap_minutes),
        "back_after": str(now.counting.back_after_days),
        "clip_codec": store.clip_codec.upper() if store.clip_codec != "opus" else "Opus",
        "clip_seconds": f"{store.clip_seconds:g} seconds",
        "when_full": f"{when} when less than {store.min_free_gb:g} GB is free",
        "max_per_bird": f"{store.max_per_bird:,}" if store.max_per_bird else "No limit",
        "photos": "On" if now.photos else "Off",
        "updates": "On" if now.updates.automatic else "Off",
    }


def _put(key: str, value) -> Callable[[dict], None]:
    """A change to the settings: one of them given a value."""

    def do(settings: dict) -> None:
        settings[key] = value

    return do


def _merge(section: str, **fields) -> Callable[[dict], None]:
    """A change to the settings: some of one section's fields given values."""

    def do(settings: dict) -> None:
        settings[section] = {**settings[section], **fields}

    return do


def _add_source(source: Source) -> Callable[[dict], None]:
    """A change to the settings: one more microphone or stream."""

    def do(settings: dict) -> None:
        settings["sources"] = [*settings["sources"], source.model_dump(mode="json")]

    return do


def _clock(value: str | None) -> str | None:
    """A time of day as HH:MM, from "22:00", "22" or "7"; None for anything else."""
    match = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?", (value or "").strip())
    if not match:
        return None
    hour, minute = int(match[1]), int(match[2] or 0)
    return f"{hour:02d}:{minute:02d}" if hour <= 23 and minute <= 59 else None


def _without_secrets(address: str) -> tuple[str, bool]:
    """A web address without the passwords its query can hold (``...&user=admin&password=...``), and
    whether it held any."""
    base, mark, query = address.partition("?")
    query, hash_mark, fragment = query.partition("#")
    if not mark:
        return address, False
    kept = [part for part in query.split("&") if not _SECRET_PARAM.match(part.split("=", 1)[0])]
    if len(kept) == len(query.split("&")):
        return address, False
    return base + ("?" + "&".join(kept) if any(kept) else "") + hash_mark + fragment, True


def _hide(address: str) -> str:
    """An address without what is secret in it: the password, and anything after the host."""
    clean, user, _password = split_credentials(address)
    secret = _without_secrets(clean)[1]
    match = re.match(r"^([a-z][a-z0-9+.-]*://[^/\s?#]+)(.*)$", clean, re.I)
    if not match:
        return "(an address)"
    return (
        match[1]
        + ("/…" if match[2] not in ("", "/") else "")
        + (" (with a password)" if user or secret else "")
    )


def _some(scientific: list[str], names: dict[str, str]) -> str:
    """A few birds by name, and how many more."""
    shown = [names.get(sci, sci) for sci in scientific[:4]]
    more = len(scientific) - len(shown)
    return ", ".join(shown) + (f" and {more} more" if more > 0 else "")
