"""Coming from BirdNET-Pi: the list of what it called things and where they are in Wrennie
(web/src/lib/data/birdnetpi.json, read by the app's search and written out as
docs/BIRDNET_PI_PARITY.md). Every old setting has an answer, every answer points at a real place in
the app, and the guide is current."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
WEB = REPO / "web" / "src"
SOURCE = WEB / "lib" / "data" / "birdnetpi.json"
SEARCH = WEB / "lib" / "search.ts"

pytestmark = pytest.mark.skipif(not SOURCE.exists(), reason="the web app's sources aren't here")


# Every key in BirdNET-Pi Enhanced 2.8.4's birdnet.conf (those with a field in its settings pages,
# those set on other pages and those with no screen at all), and the other files its settings write.
# Each must be answered: in Wrennie, on the way, or left out with a reason.
def _words(text: str) -> list[str]:
    return text.split()


OLD_SETTINGS = _words(
    """
MODEL DATA_MODEL_VERSION SF_THRESH SITE_NAME LATITUDE LONGITUDE WEATHER_ENABLED HA_URL HA_TOKEN
HA_TEMP_ENTITY HA_WEATHER_ENTITY TEMPERATURE_UNIT WIND_SPEED_UNIT TIME_FORMAT NUMBER_FORMAT
SIDEBAR_SITE_NAME BIRDWEATHER_ID APPRISE_NOTIFICATION_TITLE APPRISE_NOTIFICATION_BODY
APPRISE_NOTIFY_NEW_SPECIES APPRISE_NOTIFY_NEW_SPECIES_EACH_DAY APPRISE_NOTIFY_EACH_DETECTION
APPRISE_WEEKLY_REPORT APPRISE_NOTIFY_RARE APPRISE_VISIT_GROUPING APPRISE_QUIET_HOURS_START
APPRISE_QUIET_HOURS_END APPRISE_MINIMUM_SECONDS_BETWEEN_NOTIFICATIONS_PER_SPECIES
APPRISE_ONLY_NOTIFY_SPECIES_NAMES APPRISE_ONLY_NOTIFY_SPECIES_NAMES_2 PROTECTED_RECORDINGS_PER_SPECIES
IMAGE_PROVIDER FLICKR_API_KEY FLICKR_FILTER_EMAIL DATABASE_LANG INFO_SITE COLOR_SCHEME
PRIVACY_THRESHOLD FULL_DISK PURGE_THRESHOLD MAX_FILES_SPECIES REC_CARD CHANNELS RECORDING_LENGTH
EXTRACTION_LENGTH AUDIOFMT RTSP_STREAM CADDY_PWD BIRDNETPI_URL SILENCE_UPDATE_INDICATOR
AUTOMATIC_UPDATE RAW_SPECTROGRAM RARE_SPECIES_THRESHOLD CUSTOM_IMAGE CUSTOM_IMAGE_TITLE OVERLAP
CONFIDENCE SENSITIVITY FREQSHIFT_TOOL FREQSHIFT_HI FREQSHIFT_LO FREQSHIFT_RECONNECT_DELAY
FREQSHIFT_PITCH LogLevel_BirdnetRecordingService LogLevel_LiveAudioStreamService
LogLevel_SpectrogramViewerService RTSP_STREAM_TO_LIVESTREAM ACTIVATE_FREQSHIFT_IN_LIVESTREAM
VISIT_GAP_MINUTES HEARTBEAT_URL ICE_PWD BIRDNET_USER RECS_DIR PROCESSED EXTRACTED IDFILE LAST_RUN
THIS_RUN
apprise.txt body.txt custom_info.html include_species_list.txt exclude_species_list.txt
whitelist_species_list.txt confirmed_species_list.txt blacklisted_images.txt disk_check_exclude.txt
custom_threshold notify_mode crowned_clip
"""
    # Left in older stations' birdnet.conf, and no longer used by BirdNET-Pi itself.
) + _words("""
PRIVACY_MODE NOTIFY_RUN_CHANNEL_ID PUSHED_APP_KEY PUSHED_APP_SECRET BIRDNETLOG_URL WEBTERMINAL_URL DO_EXTRACTIONS DO_RECORDING VENV DB_PWD DB_ROOT_PWD EXTRACTIONS_URL EXTRACTIONLOG_URL SYSTEMD_MOUNT TIMESTAMP_FORMAT ANALYZED
""")


@pytest.fixture(scope="module")
def entries() -> list[dict]:
    return json.loads(SOURCE.read_text(encoding="utf-8"))


def test_every_entry_is_complete(entries):
    assert len(entries) >= 100
    for e in entries:
        assert e["old"] and all(isinstance(name, str) and name.strip() for name in e["old"]), e
        assert e["kind"] in ("setting", "page", "feature", "tool"), e
        assert e["status"] in ("here", "planned", "dropped"), e
        assert e["title"].strip() and e["now"].strip(), e
        if e["status"] == "here":
            assert e.get("href"), f"{e['old'][0]} is in Wrennie: say where"
        if e["status"] == "planned":
            assert e.get("phase") in range(2, 9), f"{e['old'][0]} is on the way: say in which phase"
        if e["status"] == "dropped":
            assert len(e["now"]) > 30, f"{e['old'][0]} was left out: say why, and what to use instead"
        assert e.get("level", "admin") in ("guest", "viewer", "member", "admin"), e


def test_every_old_setting_is_answered(entries):
    known = {name.lower() for e in entries for name in e["old"]}
    missing = [name for name in OLD_SETTINGS if name.lower() not in known]
    assert missing == [], "BirdNET-Pi settings with no answer in birdnetpi.json"


def test_no_old_name_is_answered_twice(entries):
    seen: dict[str, str] = {}
    twice = []
    for e in entries:
        for name in e["old"]:
            key = name.lower()
            if key in seen:
                twice.append(name)
            seen[key] = e["title"]
    assert twice == []


def _route(path: str) -> Path | None:
    """The page that serves ``path`` in the web app (web/src/routes), if there is one."""

    def walk(folder: Path, rest: list[str]) -> Path | None:
        if not rest:
            if (folder / "+page.svelte").exists():
                return folder / "+page.svelte"
            for child in folder.iterdir():  # an optional part, like the Journal's date
                if child.is_dir() and child.name.startswith("[[") and (child / "+page.svelte").exists():
                    return child / "+page.svelte"
            return None
        head, tail = rest[0], rest[1:]
        if (folder / head).is_dir() and (found := walk(folder / head, tail)):
            return found
        for child in folder.iterdir():
            if child.is_dir() and child.name.startswith("[") and (found := walk(child, tail)):
                return found
        return None

    return walk(WEB / "routes", [part for part in path.strip("/").split("/") if part])


def _places() -> list[str]:
    """Every place the search and the BirdNET-Pi list point to."""
    text = SEARCH.read_text(encoding="utf-8")
    found = re.findall(r"href: '([^']+)'", text)
    found += [f"/station/settings{rest}" for rest in re.findall(r"href: `\$\{S\}([^`]*)`", text)]
    found += [e["href"] for e in json.loads(SOURCE.read_text(encoding="utf-8")) if e.get("href")]
    assert len(found) > 60
    return sorted(set(found))


def _named(anchor: str) -> tuple[str, ...]:
    """The ways a page gives one of its parts a name: on the element itself, through a settings
    group's heading (``titleId``), or in a list the page draws its parts from."""
    return (f'id="{anchor}"', f'titleId="{anchor}"', f"id: '{anchor}'")


def test_every_place_pointed_to_exists():
    sources = {p: p.read_text(encoding="utf-8") for p in WEB.rglob("*.svelte")}
    problems = []
    for href in _places():
        if href.startswith("/api/"):
            continue
        path, _, anchor = href.partition("#")
        path = path.partition("?")[0]
        page = _route(path)
        if page is None:
            problems.append(f"{href}: no such page")
        elif anchor and not any(form in text for text in sources.values() for form in _named(anchor)):
            problems.append(f"{href}: nothing on the page is called #{anchor}")
    assert problems == []


def test_the_guide_is_current(entries):
    spec = importlib.util.spec_from_file_location("parity_doc", REPO / "engine" / "scripts" / "parity_doc.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    guide = REPO / "docs" / "BIRDNET_PI_PARITY.md"
    assert guide.exists() and guide.read_text(encoding="utf-8").replace("\r\n", "\n") == module.render(
        entries
    ), "docs/BIRDNET_PI_PARITY.md is out of date: run python engine/scripts/parity_doc.py"
