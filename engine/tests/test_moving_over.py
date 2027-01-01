"""Coming from BirdNET-Pi: its settings file is read (never run) the way BirdNET-Pi itself read it,
each thing it had becomes a proposal someone looks through, and only what they take changes
anything. What its installer chose rather than its owner, and what both would send while it still
runs beside, start unticked. Passwords stay behind."""

from __future__ import annotations

import json
from pathlib import Path

from tests.conftest import signed_in, with_labels
from tests.test_notify import NOW, Station
from wrennie.api import create_app
from wrennie.importers import settings as moving
from wrennie.importers.settings import Station as Here
from wrennie.settings import Settings, Source

# birdnet.conf as BirdNET-Pi Enhanced's installer writes it (install_config.sh, its shell's values
# filled in: a Pi called birdnetpi, its user pi), and as it stays until someone changes a setting.
INSTALLED = (Path(__file__).parent / "fixtures" / "birdnet.conf").read_text(encoding="utf-8")
INSTALLED_BODY = "A $comname ($sciname)  was just detected with a confidence of $confidence ($reason)\n"

# A BirdNET-Pi station's birdnet.conf, with its owner's own choices (the values are this test's own).
CONF = """\
# Configuration settings for BirdNET-Pi
SITE_NAME="Oak Hill"
LATITUDE=38.6271
LONGITUDE=-90.1994
WEATHER_ENABLED=1
MODEL=BirdNET_GLOBAL_6K_V2.4_Model_FP16
SF_THRESH=0.05
DATA_MODEL_VERSION=1
BIRDWEATHER_ID=abcd1234efgh5678
CADDY_PWD='s3cret web'
ICE_PWD=birdnetpi
BIRDNETPI_URL=https://birds.example.org
RTSP_STREAM="rtsp://feeder:hunter2@192.168.1.20:554/stream1,rtsp://192.168.1.21/audio"
RTSP_STREAM_TO_LIVESTREAM="0"
APPRISE_NOTIFICATION_TITLE="New bird: $comname"
APPRISE_NOTIFY_EACH_DETECTION=0
APPRISE_NOTIFY_NEW_SPECIES=1
APPRISE_WEEKLY_REPORT=1
APPRISE_NOTIFY_NEW_SPECIES_EACH_DAY=1
APPRISE_MINIMUM_SECONDS_BETWEEN_NOTIFICATIONS_PER_SPECIES=900
APPRISE_ONLY_NOTIFY_SPECIES_NAMES="Blue Jay,Some Bird Nobody Knows"
APPRISE_ONLY_NOTIFY_SPECIES_NAMES_2=""
APPRISE_QUIET_HOURS_START="22:00"
APPRISE_QUIET_HOURS_END="7"
VISIT_GAP_MINUTES=10
HA_URL="http://homeassistant.local:8123/"
HA_TOKEN="eyJ0eXAi.a-long-lived.token"
HA_TEMP_ENTITY="sensor.garden_temperature"
HA_WEATHER_ENTITY="weather.home"
TEMPERATURE_UNIT=celsius
WIND_SPEED_UNIT=kmh
TIME_FORMAT=24
NUMBER_FORMAT=comma
INFO_SITE="EBIRD"
COLOR_SCHEME="dark"
FULL_DISK=purge
PURGE_THRESHOLD=90
MAX_FILES_SPECIES=500
REC_CARD=plughw:1,0
OVERLAP=2.0
CONFIDENCE=0.7
SENSITIVITY=1.25
PRIVACY_THRESHOLD=0
EXTRACTION_LENGTH=9
AUDIOFMT=mp3
DATABASE_LANG=de
HEARTBEAT_URL=https://hc.example.org/ping/abc-123-secret
AUTOMATIC_UPDATE=1
CUSTOM_IMAGE=/home/pi/feeder.jpg
RARE_SPECIES_THRESHOLD=30
RECS_DIR=$HOME/BirdSongs   # where recordings go
IMAGE_PROVIDER=WIKIPEDIA
"""
FILES = {
    "birdnet.conf": CONF,
    "apprise.txt": "# my phone\ntgram://123456:ABC-very-secret/987654\nntfy://oakhill-birds\n",
    "body.txt": "A $comname ($sciname) was heard at $time, $confidencepct% sure. $listenurl",
    "exclude_species_list.txt": "Corvus brachyrhynchos_American Crow\nNot a_Real Bird\n",
    "whitelist_species_list.txt": "Strix varia_Barred Owl\n",
    "include_species_list.txt": "",
    "custom_info.html": '<p>Welcome to <b>Oak Hill</b>.</p><ul><li><a href="https://example.org/list">Our list</a></li>'
    '<li><a href="javascript:alert(1)">Not this</a></li></ul><script>alert("x")</script>',
}
NAMES = {
    "Cyanocitta cristata": "Blue Jay",
    "Corvus brachyrhynchos": "American Crow",
    "Strix varia": "Barred Owl",
    "Cardinalis cardinalis": "Northern Cardinal",
    "Turdus merula": "Eurasian Blackbird",
    "Parus major": "Great Tit",
}
SECRETS = ("hunter2", "s3cret", "eyJ0eXAi", "ABC-very-secret", "abc-123-secret", "abcd1234efgh5678")


def here(**how) -> Here:
    return Here(**{"settings": Settings(), "names": NAMES, "languages": ("en", "de"), "disk_gb": 64.0, **how})


def proposals(files: dict[str, str], **how) -> dict[str, moving.Proposal]:
    return {p.key: p for p in moving.plan(files, here(**how))}


def with_names(data, names: dict[str, str], language: str = "en") -> None:
    """BirdNET's bird names, as fetching its files leaves them on the station."""
    with_labels(data.model_dir(data.load()), names)


def test_the_settings_file_is_read_and_never_run():
    """As BirdNET-Pi's own pages and programs read it: one pair of quotes comes off and the rest
    stays as written, a value runs to the end of its line, spaces around "=" don't matter."""
    conf = moving.read_conf(
        "\ufeff# a comment\r\n"
        'SITE_NAME="Oak Hill"\r\n'
        "CADDY_PWD='s3cret web'\n"
        "LATITUDE=38.6271\n"
        "RECS_DIR=$HOME/BirdSongs   # where recordings go\n"
        'TITLE="say \\"hi\\" $(rm -rf /) `id`"\n'
        'APPRISE_NOTIFICATION_TITLE="Bird alert: "$comname""\n'
        'APPRISE_NOTIFICATION_BODY="{"text": "$comname"}"\n'
        "CUSTOM_IMAGE=/home/pi/my pictures/feeder.jpg\n"
        "HEARTBEAT_URL = https://hc.example.org/ping#frag\n"
        "export LANG_X=de\n"
        "  SPACED = yes\n"
        "; COMMENTED=no\n"
        'UNCLOSED="half\n'
        "EMPTY=\n"
        "OLD=1\rNEW=2\n"
        "not a setting at all\n"
        "TWICE=1\nTWICE=2\n"
    )
    assert conf == {
        "SITE_NAME": "Oak Hill",
        "CADDY_PWD": "s3cret web",
        "LATITUDE": "38.6271",
        "RECS_DIR": "$HOME/BirdSongs",  # nothing is expanded
        "TITLE": 'say \\"hi\\" $(rm -rf /) `id`',  # ...and nothing is run: it is only text
        "APPRISE_NOTIFICATION_TITLE": 'Bird alert: "$comname"',  # (BirdNET-Pi never escaped what was typed)
        "APPRISE_NOTIFICATION_BODY": '{"text": "$comname"}',
        "CUSTOM_IMAGE": "/home/pi/my pictures/feeder.jpg",
        "HEARTBEAT_URL": "https://hc.example.org/ping#frag",
        "LANG_X": "de",
        "SPACED": "yes",
        "UNCLOSED": "half",
        "EMPTY": "",
        "OLD": "1",
        "NEW": "2",
        "TWICE": "2",
    }
    # What BirdNET-Pi's settings pages saved HTML-escaped is read as it was typed, once over.
    assert moving.unescaped("Sam&#039;s &amp; Ann&#39;s &lt;yard&gt; &quot;birds&#34; &amp;amp; &amp") == (
        "Sam's & Ann's <yard> \"birds\" &amp; &amp"
    )


def test_the_front_page_box_becomes_a_note_of_text_and_links():
    note = moving.note_from_html(FILES["custom_info.html"])
    assert note == "Welcome to **Oak Hill**.\n\n- [Our list](https://example.org/list)\n- Not this"
    assert "<" not in note and "alert" not in note
    assert moving.note_from_html("plain words &amp; more") == "plain words & more"
    assert len(moving.note_from_html("<p>" + "word " * 500 + "</p>")) <= 1000
    assert moving.note_from_html("") == ""
    # The review says when one is cut short, or loses its pictures.
    long = proposals({"custom_info.html": '<img src="feeder.jpg"><p>' + "word " * 500 + "</p>"})["note"]
    assert "without its pictures" in long.note and "shortened to 1,000 characters" in long.note


def test_each_thing_birdnet_pi_had_becomes_a_proposal():
    plan = proposals(FILES)
    assert [p.group for p in plan.values()] == sorted(
        (p.group for p in plan.values()), key=moving.GROUPS.index
    )

    def said(key: str) -> tuple[str, str, str]:
        return plan[key].kind, plan[key].old, plan[key].new

    assert said("station_name") == ("change", "Oak Hill", "Oak Hill") and plan["station_name"].ticked
    assert said("location")[2] == "38.6271, -90.1994" and "time zone" in plan["location"].note
    assert plan["weather"].kind == "same"  # (on as a station comes, as BirdNET-Pi Enhanced kept it)
    assert (
        "sensor.garden_temperature" in plan["home_assistant"].new
        and "token wasn’t brought over" in plan["home_assistant"].note
    )
    assert plan["note"].new.startswith("Welcome to **Oak Hill**")
    assert [plan[f"appearance.{k}"].new for k in ("theme", "temperature", "wind", "clock", "numbers")] == [
        "Dark",
        "Celsius",
        "km/h",
        "24-hour",
        "1.234,5",
    ]
    assert plan["language"].kind == "change"
    # Its score line is not brought over: the model here is a newer one, which scores the same call
    # higher, so the old number would count far more than it did. The station keeps its own, and says so.
    kind, old, why = said("min_conf")
    assert (kind, old) == ("left", "Confidence 0.7 at sensitivity 1.25") and plan["min_conf"].settings is None
    assert why.startswith("Not brought over.") and "V3.0" in why and "counts from 0.70" in why
    assert said("hop_seconds") == ("change", "Overlap 2 s", "Every second")
    # ...and what the station has now, so leaving a thing as it is here means something.
    assert [plan[k].public()["here"] for k in ("station_name", "hop_seconds", "appearance.clock")] == [
        "My Station",
        "Every 1.5 seconds",
        "Automatic",
    ]
    assert plan["alerts"].public()["here"] == "" and plan["password"].public()["here"] == ""
    # (Its location filter was an older model's, on another scale: the station keeps its own lines.)
    assert plan["range"].kind == "left" and "newest location model" in plan["range"].new
    assert plan["visit_gap"].new == "10"
    assert "back_after" not in plan  # (BirdNET-Pi never read RARE_SPECIES_THRESHOLD, and it is as installed)
    # Streams, without their passwords and with a word about typing them again; with streams,
    # BirdNET-Pi never listened to its sound card, so no microphone is added.
    assert "microphone" not in plan
    assert said("stream.1")[1:] == (
        "rtsp://192.168.1.20:554/… (with a password)",
        "rtsp://192.168.1.20:554/stream1",
    )
    assert "password wasn’t brought over" in plan["stream.1"].note and plan["stream.2"].note == ""
    # Which birds: by BirdNET's own names; what it doesn't know is left out, by name.
    assert plan["rules.never"].new == "Never listen for: American Crow"
    assert "doesn’t recognize this name, so it was left out: Not a" in plan["rules.never"].note
    assert plan["rules.always"].new == "Always allow, even if unlikely here: Barred Owl"
    assert "rules.only" not in plan  # an empty list asks for nothing
    # Recordings.
    assert plan["clip_seconds"].new == "9 seconds" and plan["max_per_bird"].new.startswith("500")
    assert plan["when_full"].new == "Remove old recordings when less than 6.4 GB is free"
    assert plan["photos"].kind == "same"  # (photos are on as a station comes)
    # Alerts: one place, with its level, its quiet hours and its own words.
    alerts = plan["alerts"]
    assert alerts.old == "2 Apprise addresses (ntfy, tgram)" and alerts.ticked
    assert (
        "each bird’s first visit of the day" in alerts.new
        and "weekly report" in alerts.new
        and "22:00 to 07:00" in alerts.new
    )
    kind, name, how = alerts.action[1:]
    assert (kind, name, how["level"], how["weekly_report"]) == ("apprise", "From BirdNET-Pi", "firsts", True)
    assert how["config"] == {
        "title": "New bird: {bird}",
        "body": "A {bird} ({scientific}) was heard at {time}, {confidence_percent}% sure. {link}",
        "one_per_bird": True,  # (BirdNET-Pi sent a message for each bird; automations may count on it)
        "gap_minutes": 15,
    }
    assert how["secret"]["urls"].splitlines() == [
        "tgram://123456:ABC-very-secret/987654",
        "ntfy://oakhill-birds",
    ]
    assert (
        "your own wording" in alerts.note
        and "Alerts during quiet hours are sent when quiet hours end" in alerts.note
    )
    # Its links need Wrennie's address, which isn't known here (the review is said to be from nowhere).
    assert "enter Wrennie’s web address" in alerts.note and plan["web_address"].kind == "left"
    assert plan["monitor"].old == "https://hc.example.org/…"  # where it is, not the key in its address
    assert (
        plan["monitor"].action[3]["config"] == {"every_minutes": 1} and "grace period" in plan["monitor"].note
    )
    assert plan["alerts.never"].action == ("prefs", "alerts", "never", ["Cyanocitta cristata"])
    assert (
        "doesn’t recognize this name, so it was left out: Some Bird Nobody Knows" in plan["alerts.never"].note
    )
    assert plan["updates"].kind == "same"  # (on there, and on as a station comes)
    # What stays behind, and why.
    for key, why in (
        ("password", "Not brought over"),
        ("custom_image", "This was a photo file on the old station"),
        ("info_site", "no links to eBird’s pages yet"),
        ("clip_codec", "Opus"),
    ):
        assert plan[key].kind == "left" and why in plan[key].new, key
    # Nothing that is secret is ever shown to whoever is looking through the list.
    shown = json.dumps([p.public() for p in plan.values()])
    for secret in SECRETS:
        assert secret not in shown, secret

    # A station that already has all this is told so, and offered nothing to change.
    again = moving.plan({"birdnet.conf": 'SITE_NAME="My Station"\nTIME_FORMAT=24\nAUDIOFMT=opus\n'}, here())
    assert [(p.key, p.kind) for p in again] == [("station_name", "same"), ("appearance.clock", "change")]
    assert moving.plan({}, here()) == []


def test_birdnet_pi_as_its_installer_left_it():
    """A station no one changed: what its installer chose is shown, but only its place starts ticked
    (the rest would only put BirdNET-Pi's defaults in place of Wrennie's own), and nothing is
    offered for what it never used."""
    files = {"birdnet.conf": INSTALLED, "body.txt": INSTALLED_BODY, "apprise.txt": "ntfy://oakhill-birds\n"}
    plan = proposals(files, hostname="birdnetpi")
    changes = [p for p in plan.values() if p.kind == "change"]
    # (The weather record is on already, as a station comes: nothing to change there.)
    assert [p.key for p in changes if p.ticked] == ["location", "alerts"]
    assert plan["weather"].kind == "same"
    assert all("BirdNET-Pi’s default" in p.note for p in changes if not p.ticked)
    assert {p.key for p in changes if not p.ticked} == {
        "station_name",
        "appearance.theme",
        "appearance.temperature",
        "appearance.wind",
        "appearance.clock",
        "appearance.numbers",
        "when_full",
    }
    assert plan["min_conf"].kind == "left"  # (a score of the old model: never carried to the new one)
    assert plan["appearance.clock"].note == "BirdNET-Pi’s default; Wrennie’s own is “Automatic”."
    assert plan["weather"].note == ""
    assert plan["range"].kind == "left"
    # What the station has already is so, without a word; what BirdNET-Pi never read isn't offered.
    for key in ("microphone", "language", "hop_seconds", "voices", "visit_gap", "photos"):
        assert (plan[key].kind, plan[key].note) == ("same", ""), key
    assert "back_after" not in plan and "password" not in plan and "monitor" not in plan
    # Its alerts were only the weekly report, in the installer's words: Wrennie's own words, then.
    alerts = plan["alerts"]
    assert alerts.new == "A place called “From BirdNET-Pi” with the weekly report"
    how = alerts.action[3]
    assert (how["level"], how["weekly_report"], how["config"]) == ("reports", True, {"gap_minutes": 0})
    assert "own words" not in alerts.note and "Sunday" in alerts.note


def test_values_birdnet_pi_read_its_own_way():
    """Each setting as BirdNET-Pi itself read it: escaped text, old codes, empty values with a
    meaning, and values Wrennie holds otherwise. What can't come is said, never dropped quietly."""

    def plan(conf: str, files: dict | None = None, **how) -> dict[str, moving.Proposal]:
        return proposals({"birdnet.conf": conf, **(files or {})}, **how)

    named = plan(
        'SITE_NAME="Sam&#039;s Yard &amp; Pond"\nAPPRISE_NOTIFICATION_TITLE="It&#039;s a $comname"\n',
        {"apprise.txt": "ntfy://ntfy.sh/oak?priority=high&amp;tags=bird,owl\n"},
    )
    assert named["station_name"].new == "Sam's Yard & Pond"
    how = named["alerts"].action[3]
    assert how["config"]["title"] == "It's a {bird}"
    assert how["secret"]["urls"] == "ntfy://ntfy.sh/oak?priority=high&tags=bird,owl"
    # Languages: BirdNET-Pi's old "zh" is Wrennie's zh_CN; a code it has no names in is said.
    assert plan("DATABASE_LANG=zh\n", languages=("en", "zh_CN"))["language"].new.startswith("In zh_CN")
    assert plan("DATABASE_LANG=xx\n")["language"].kind == "left"
    # A visit's gap: whole minutes from 1 to 60 here; anything BirdNET-Pi couldn't read was 5.
    gaps = {g: plan(f"VISIT_GAP_MINUTES={g}\n")["visit_gap"] for g in ("7.5", "90", "0", "soon")}
    assert [(g, p.kind, p.new, p.public()["ticked"]) for g, p in gaps.items()] == [
        ("7.5", "change", "8", True),
        ("90", "change", "60", True),
        ("0", "same", "5", False),
        ("soon", "same", "5", False),
    ]
    assert "whole minutes" in gaps["7.5"].note
    # Left empty, BirdNET-Pi kept 1,000 recordings of each bird; 0 was no limit, as here.
    empty = plan('MAX_FILES_SPECIES=""\n')["max_per_bird"]
    assert (empty.old, empty.new, empty.ticked) == ("Left empty", "1,000 (the best ones are kept)", True)
    assert "max_per_bird" not in plan('MAX_FILES_SPECIES="0"\n')
    # The disk: any share BirdNET-Pi was set to; empty was 95%.
    kept = plan("FULL_DISK=keep\nPURGE_THRESHOLD=40\n")["when_full"]
    assert (kept.new, kept.ticked) == ("Stop keeping new recordings when less than 38.4 GB is free", True)
    assert plan("FULL_DISK=purge\nPURGE_THRESHOLD=\n")["when_full"].new.endswith("3.2 GB is free")
    # While BirdNET-Pi runs on the same computer its disk setting isn't taken: Wrennie keeping more,
    # or thinning, on a disk BirdNET-Pi keeps nearly full would have BirdNET-Pi delete its own.
    shared = proposals({"birdnet.conf": "FULL_DISK=purge\nPURGE_THRESHOLD=95\n"}, beside=True)["when_full"]
    assert shared.kind == "left" and shared.settings is None and "share the disk" in shared.new
    # Weather: Wrennie keeps the record as it comes, and bringing settings over never turns it off.
    # A BirdNET-Pi told to keep none ("0": left out of a whole birdnet.conf, it was on) is told so,
    # and where to turn it off.
    assert here().settings.weather is True
    off = plan("WEATHER_ENABLED=0\n")["weather"]
    assert (off.kind, off.old, off.settings) == ("left", "Off", None)
    assert "Wrennie gets the weather every hour" in off.new and "to within about a kilometer" in off.new
    assert "turn off “Keep a record of the weather here” in Settings → Station" in off.new
    assert off.href.endswith("/station#weather-title")
    missing = plan("LATITUDE=38.6\nLONGITUDE=-90.2\n")["weather"]
    assert (missing.old, missing.kind) == ("On", "same")
    turned_off = here().settings.model_copy(update={"weather": False})
    back_on = plan("LATITUDE=38.6\nLONGITUDE=-90.2\n", settings=turned_off)["weather"]
    assert (back_on.kind, back_on.ticked) == ("change", True)
    both_off = plan("WEATHER_ENABLED=0\n", settings=turned_off)["weather"]  # (turned off here already)
    assert (both_off.kind, both_off.new, both_off.settings) == ("same", "Off", None)
    assert "weather" not in plan("TIME_FORMAT=24\n")  # (a few lines of one say nothing of it)
    # Updates: Wrennie installs its own as it comes, and bringing settings over never turns that off.
    # A BirdNET-Pi that left them to its owner (as it came) is told so, and where to turn it off.
    assert here().settings.updates.automatic is True
    by_hand = plan("AUTOMATIC_UPDATE=0\n")["updates"]
    assert (by_hand.kind, by_hand.old, by_hand.settings) == ("left", "Off", None)
    assert "installs new versions overnight, after a backup" in by_hand.new
    assert "turn off “Install updates automatically” in Settings → Advanced" in by_hand.new
    assert by_hand.href.endswith("/advanced#updates")
    # (Left out of a whole birdnet.conf, it was off there too.)
    assert plan("LATITUDE=38.6\nLONGITUDE=-90.2\n")["updates"].kind == "left"
    assert plan("AUTOMATIC_UPDATE=1\n")["updates"].kind == "same"
    hand = here().settings.updates.model_copy(update={"automatic": False})
    turned_off = here().settings.model_copy(update={"updates": hand})
    back_on = plan("AUTOMATIC_UPDATE=1\n", settings=turned_off)["updates"]
    assert (back_on.kind, back_on.ticked) == ("change", True)
    assert "updates" not in plan("AUTOMATIC_UPDATE=0\n", settings=turned_off)  # (off there, off here)
    assert "updates" not in plan("TIME_FORMAT=24\n")
    # Photos: Wrennie shows them as it comes, and bringing settings over never turns them off. A
    # BirdNET-Pi that showed none is told so, and where to turn them off.
    no_photos = here().settings.model_copy(update={"photos": False})
    for provider in ("", "NONE"):
        photos = plan(f"IMAGE_PROVIDER={provider}\n")["photos"]
        assert (photos.kind, photos.old, photos.settings) == ("left", "None", None)
        assert "Wrennie shows a photo of each bird" in photos.new
        assert "turn off “Show a photo of each bird”" in photos.new
        assert photos.href.endswith("/recordings#photos-title")
        off = plan(f"IMAGE_PROVIDER={provider}\n", settings=no_photos)["photos"]  # (turned off here already)
        assert (off.kind, off.new, off.settings) == ("same", "Off", None)
    back_on = plan("IMAGE_PROVIDER=WIKIPEDIA\n", settings=no_photos)["photos"]
    assert back_on.kind == "change" and back_on.new.startswith("On (")
    assert "instead of Flickr" in plan("IMAGE_PROVIDER=FLICKR\n")["photos"].note
    # A recording's length, within what Wrennie keeps.
    assert plan("EXTRACTION_LENGTH=30\n")["clip_seconds"].new == "15 seconds"
    # Voices: BirdNET-Pi always left them out, 0 included (it looked through its ten likeliest
    # guesses for one); a higher setting looked further, and is a stricter threshold here.
    assert (plan("PRIVACY_THRESHOLD=0\n")["voices"].kind, plan("PRIVACY_THRESHOLD=0\n")["voices"].new) == (
        "same",
        "On",
    )
    stricter = plan("PRIVACY_THRESHOLD=1\n")["voices"]
    assert (stricter.kind, stricter.ticked) == ("change", True) and "0.02" in stricter.new
    changes = Settings().model_dump(mode="json")
    plan("PRIVACY_THRESHOLD=3\n")["voices"].settings(changes)
    assert changes["detection"]["privacy_threshold"] == 0.01
    quiet = Settings()
    quiet.detection.privacy_threshold = 0.0  # a station that had switched its own filter off
    back_on = plan("PRIVACY_THRESHOLD=0\n", settings=quiet)["voices"]
    assert (back_on.kind, back_on.ticked, back_on.public()["here"]) == ("change", False, "Off")
    # On the model a station runs (V3.0), whatever BirdNET-Pi had is left, with the station's own named.
    newer = plan("CONFIDENCE=0.4\nSENSITIVITY=1.25\n")["min_conf"]
    assert newer.kind == "left" and "0.4 would count far too many birds here" in newer.new
    # RARE_SPECIES_THRESHOLD was never read: one someone changed is offered, unticked, and says so.
    back = plan("RARE_SPECIES_THRESHOLD=45\n")["back_after"]
    assert (back.new, back.ticked) == ("45", False) and "never used it" in back.note
    # What can't come is said: a token or address that isn't one, a sound card name Wrennie can't use.
    assert plan("BIRDWEATHER_ID=short\n")["birdweather"].kind == "left"
    assert plan("HEARTBEAT_URL=ping-me\n")["monitor"].kind == "left"
    assert plan('REC_CARD="my card!"\n')["microphone"].kind == "left"
    # An empty REC_CARD was the default sound card; a "hw:" one comes as "plughw:", so it can give one channel.
    with_stream = here().settings.model_copy(
        update={"sources": [Source(name="Yard", kind="stream", url="rtsp://cam/a")]}
    )
    assert (
        plan("LATITUDE=1\nREC_CARD=\n", settings=with_stream)["microphone"].new == "A microphone on “default”"
    )
    card = plan("REC_CARD=hw:1,0\n")["microphone"]
    assert (card.new, card.ticked) == ("A microphone on “plughw:1,0”", True) and "one channel" in card.note
    # The microphone Wrennie listens to already, by another of its names, isn't one more.
    usb = "plughw:CARD=Device,DEV=0"
    moved = here().settings.model_copy(update={"sources": [Source(name="Yard", kind="alsa", device=usb)]})
    names = {"plughw:1,0", "dsnoop:CARD=Device,DEV=0", usb}
    for card in ("hw:1,0", "plughw:1,0", "dsnoop:CARD=Device,DEV=0"):
        knows = plan(
            f"REC_CARD={card}\n",
            settings=moved,
            same_microphone=lambda asked, set_to: {asked, set_to} <= names,
        )["microphone"]
        assert (knows.kind, knows.new) == ("same", f"A microphone on “{usb}”"), card
        another = plan(f"REC_CARD={card}\n", settings=moved, same_microphone=lambda *_: False)["microphone"]
        assert another.kind == "change", card
    # Home Assistant: the address it is read at, and entities by the names it gives them.
    ha = plan(
        'HA_URL="http://ha.local:8123"\nHA_TEMP_ENTITY="sensor.Garden_Temp"\nHA_WEATHER_ENTITY="weather.home-1"\n'
    )
    assert ha["home_assistant"].new == "http://ha.local:8123: sensor.garden_temp"
    assert "weather.home-1 isn’t a valid Home Assistant name and was left out" in ha["home_assistant"].note
    path = plan('HA_URL="https://example.org/homeassistant"\nHA_TEMP_ENTITY="sensor.t"\n')["home_assistant"]
    assert path.kind == "left" and "with nothing after it" in path.new


def test_passwords_in_addresses_stay_behind():
    """A password in any part of an address (after the last "@", or in its query) is never shown,
    nor kept: the camera and the stream come without it, and say so."""
    conf = (
        "CUSTOM_IMAGE=http://admin:camPass1@192.168.1.40/cgi-bin/snap?channel=0&password=camPass2\n"
        'CUSTOM_IMAGE_TITLE="The feeder"\n'
        'RTSP_STREAM="rtsp://admin:p@ssw0rd@192.168.1.30/s,http://192.168.1.31/flv?app=bcs&user=admin&password=Sup3r"\n'
    )
    plan = proposals({"birdnet.conf": conf})
    camera = plan["custom_image"]
    assert camera.kind == "change" and camera.old == "http://192.168.1.40/… (with a password) (“The feeder”)"
    assert camera.new == "From the camera at http://192.168.1.40/cgi-bin/snap?channel=0 (“The feeder”)"
    assert "password wasn’t brought over" in camera.note
    changes = Settings().model_dump(mode="json")
    camera.settings(changes)
    assert changes["front_page"]["picture"] == "camera"
    assert changes["front_page"]["camera_url"] == "http://192.168.1.40/cgi-bin/snap?channel=0"
    assert [plan[k].new for k in ("stream.1", "stream.2")] == [
        "rtsp://192.168.1.30/s",
        "http://192.168.1.31/flv?app=bcs&user=admin",
    ]
    assert all("password wasn’t brought over" in plan[k].note for k in ("stream.1", "stream.2"))
    shown = json.dumps([p.public() for p in plan.values()])
    for secret in ("camPass", "ssw0rd", "Sup3r"):
        assert secret not in shown, secret


def test_alerts_as_birdnet_pi_sent_them():
    """Where its alerts went, how often and in whose words, as Apprise and BirdNET-Pi read them."""

    def alerts(
        conf: str = "", apprise: str = "ntfy://oak\n", body: str | None = None, **how
    ) -> moving.Proposal:
        files = {
            "birdnet.conf": conf,
            "apprise.txt": apprise,
            **({"body.txt": body} if body is not None else {}),
        }
        return proposals(files, **how)["alerts"]

    # Its level: the loudest of its four flags; none of them was the weekly report alone.
    for flags, level in (
        ("", "reports"),
        ("APPRISE_NOTIFY_RARE=1", "unusual"),
        ("APPRISE_NOTIFY_NEW_SPECIES=1", "unusual"),
        ("APPRISE_NOTIFY_NEW_SPECIES=1\nAPPRISE_NOTIFY_NEW_SPECIES_EACH_DAY=1", "firsts"),
        ("APPRISE_NOTIFY_RARE=1\nAPPRISE_NOTIFY_EACH_DETECTION=1", "everything"),
    ):
        assert alerts(flags).action[3]["level"] == level, flags
    assert (
        alerts().new
        == "A place called “From BirdNET-Pi” with no alerts yet, because they were all turned off"
    )
    # No limit between two about the same bird is once a visit here; a limit, in whole minutes.
    every = alerts(
        "APPRISE_NOTIFY_EACH_DETECTION=1\nAPPRISE_MINIMUM_SECONDS_BETWEEN_NOTIFICATIONS_PER_SPECIES=0"
    )
    assert every.action[3]["config"]["gap_minutes"] == 0 and every.new.endswith("with alerts for every visit")
    limited = alerts(
        "APPRISE_NOTIFY_EACH_DETECTION=1\nAPPRISE_MINIMUM_SECONDS_BETWEEN_NOTIFICATIONS_PER_SPECIES=61"
    )
    assert (
        limited.action[3]["config"]["gap_minutes"] == 2
        and "at least 2 minutes between alerts for the same bird" in limited.new
    )
    # Quiet hours that start when they end were none.
    none = alerts('APPRISE_QUIET_HOURS_START="0"\nAPPRISE_QUIET_HOURS_END="0"')
    assert (none.action[3]["quiet_from"], none.action[3]["quiet_to"]) == (
        None,
        None,
    ) and "quiet" not in none.new
    # $image sent the bird's photo along, and put its address in only a message with a "{".
    photo = alerts(body="A $comname is here! $image\r\nIt&#39;s back.\r\n")
    assert photo.action[3]["config"] == {
        "body": "A {bird} is here!\nIt's back.",
        "one_per_bird": True,
        "photo": True,
        "gap_minutes": 0,
    }
    assert "with its photo" in photo.note
    json_body = alerts(body='{"bird": "$comname", "picture": "$image"}')
    assert json_body.action[3]["config"]["body"] == '{"bird": "{bird}", "picture": "{photo}"}'
    # The installer's own words are no one's: Wrennie words those.
    stock = alerts('APPRISE_NOTIFICATION_TITLE="New BirdNET-Pi Detection"', body=INSTALLED_BODY)
    assert stock.action[3]["config"] == {"gap_minutes": 0} and "own words" not in stock.note
    # Its links lead to a recording: Wrennie's address is offered as the one the review came from.
    links = proposals(
        {"birdnet.conf": "", "apprise.txt": "ntfy://oak\n", "body.txt": "Listen: $listenurl"},
        address="http://birdnetpi.local:8390",
    )
    assert (links["web_address"].kind, links["web_address"].new) == ("change", "http://birdnetpi.local:8390")
    assert "enter Wrennie’s web address" not in links["alerts"].note
    # apprise.txt as Apprise reads it: comments, tags, several on a line, YAML; what it can't use is said.
    read = alerts(
        apprise="# phones\n; also a comment\nfamily, kids=ntfy://oak\r\n"
        "mailto://u:p@x.com?to=a@x.com,b@y.com tgram://123:abc/456\ninclude https://example.org/more.cfg\n"
    )
    assert read.old == "3 Apprise addresses (mailto, ntfy, tgram)"
    assert read.action[3]["secret"]["urls"].splitlines() == [
        "ntfy://oak",
        "mailto://u:p@x.com?to=a@x.com,b@y.com",
        "tgram://123:abc/456",
    ]
    assert "1 line wasn’t an address Apprise can use and was left out: “include…”." in read.note
    yaml = alerts(apprise="version: 1\nurls:\n  - ntfy://oak\n")
    assert yaml.old == "Apprise’s own settings (YAML)" and yaml.action[3]["secret"]["urls"].startswith(
        "version: 1"
    )
    nowhere = proposals({"apprise.txt": "include https://example.org/more.cfg\n"})["alerts"]
    assert nowhere.kind == "left" and "Apprise can’t send to any of these addresses" in nowhere.new
    assert "alerts" not in proposals({"apprise.txt": "# only comments\n\n"})


def test_kinds_apprise_doesnt_know_are_said(monkeypatch):
    """BirdNET-Pi's own Apprise plugins don't come over: what would go to one is said, and a place
    with nowhere left to send to isn't proposed."""
    monkeypatch.setattr(
        moving, "apprise_unknown", lambda text: ["myplugin://…"] if "myplugin://" in text else []
    )
    some = proposals({"apprise.txt": "ntfy://oak\nmyplugin://secret-token\n"})["alerts"]
    assert some.kind == "change" and "Apprise doesn’t recognize myplugin://…" in some.note
    only = proposals({"apprise.txt": "myplugin://secret-token\n"})["alerts"]
    assert only.kind == "left" and "alerts wouldn’t be sent" in only.new and "secret" not in only.new


def test_alert_lists_are_matched_as_birdnet_pi_matched_them():
    """Bird names in its alert lists, matched as BirdNET-Pi matched them: in its own language (and
    English), ignoring case and spaces."""
    german = {"Turdus merula": "Amsel", "Parus major": "Kohlmeise"}
    conf = (
        "DATABASE_LANG=de\n"
        'APPRISE_ONLY_NOTIFY_SPECIES_NAMES="BlueJay, american  crow,Amsel"\n'
        'APPRISE_ONLY_NOTIFY_SPECIES_NAMES_2="kohl meise,Nobody"\n'
    )
    plan = proposals({"birdnet.conf": conf}, names_in=lambda lang: german if lang == "de" else {})
    assert plan["alerts.never"].action == (
        "prefs",
        "alerts",
        "never",
        ["Cyanocitta cristata", "Corvus brachyrhynchos", "Turdus merula"],
    )
    assert plan["alerts.listed"].action == ("prefs", "alert_listed", True, ["Parus major"])
    assert "doesn’t recognize this name, so it was left out: Nobody" in plan["alerts.listed"].note
    # Without its names in German on the station, the German ones can't be placed yet: it says so.
    plain = proposals({"birdnet.conf": conf}, names_in=lambda lang: {})
    assert plain["alerts.never"].action[3] == ["Cyanocitta cristata", "Corvus brachyrhynchos"]
    assert "names in “de” aren’t on the station yet" in plain["alerts.never"].note
    # Before BirdNET's files are fetched, no name can be told from another: fetch them first.
    unfetched = proposals({"birdnet.conf": conf}, names={})
    assert unfetched["alerts.never"].kind == "left" and "Download BirdNET" in unfetched["alerts.never"].new


def test_beside_a_birdnet_pi_that_still_runs():
    """While BirdNET-Pi still runs on the same computer it records the microphone (Wrennie hears it
    through BirdNET-Pi's own stream), and whatever both would send would come twice: those start
    unticked, saying what to turn off first. From a backup, they are ticked as usual."""
    beside = here().settings.model_copy(
        update={"sources": [Source(name="BirdNET-Pi", kind="stream", url="http://127.0.0.1:8000/stream")]}
    )
    files = {**FILES, "birdnet.conf": CONF.replace('RTSP_STREAM="', 'X_RTSP_STREAM="')}
    plan = proposals(files, beside=True, settings=beside)
    assert (
        plan["microphone"].kind == "left"
        and "Wrennie listens through its live stream" in plan["microphone"].new
    )
    for key, what in (("alerts", "Apprise"), ("birdweather", "BirdWeather ID"), ("monitor", "HEARTBEAT_URL")):
        assert (plan[key].kind, plan[key].public()["ticked"]) == ("change", False), key
        assert plan[key].note.startswith("BirdNET-Pi still") and f"{what} " in plan[key].note, key
    streams = proposals(FILES, beside=True, settings=beside)
    assert [streams[k].kind for k in ("stream.1", "stream.2")] == [
        "left",
        "left",
    ] and "microphone" not in streams
    away = proposals(FILES)
    assert all(away[k].ticked for k in ("alerts", "birdweather", "monitor"))


def test_bird_lists_as_birdnet_pi_read_them():
    """Its lists of birds: a scientific name before any "_", whatever else the line holds. A bird it
    left out wins over its other lists, as it did there; what isn't a bird, or isn't one BirdNET
    knows by that name, is left out by name."""
    files = {
        "exclude_species_list.txt": "\ufeffCorvus brachyrhynchos_American Crow\r\nDog_Dog\r\nSiren_Siren\r\n"
        "Corvus brachyrhynchos_American Crow\r\nStrix varia_Barred Owl\r\n",
        "whitelist_species_list.txt": "Strix varia_Barred Owl\nCardinalis cardinalis\nParus major_Great Tit\n",
        "include_species_list.txt": "Parus major_Great Tit\nTurdus merula_Amsel\nAmazilia amabilis_Blue-chested\nrdus merula_Amsel\n",
    }
    plan = proposals(files, renamed={"Regulus calendula": "Corthylio calendula"})
    never, always, only = (plan[f"rules.{r}"] for r in ("never", "always", "only"))
    assert never.action == ("rules", "never", ["Corvus brachyrhynchos", "Strix varia"])
    assert "Dog and Siren aren’t birds, so Wrennie never counts them." in never.note
    # On two lists, the one it never counted wins; one it listened for alone is let past the filter too.
    assert always.action == ("rules", "always", ["Cardinalis cardinalis"])
    assert "so they’re left out, as they were in BirdNET-Pi: Barred Owl." in always.note
    assert only.action == ("rules", "only", ["Parus major", "Turdus merula"])
    assert (
        "doesn’t recognize these names, so they were left out: Amazilia amabilis, rdus merula." in only.note
    )
    assert "Unlike BirdNET-Pi, Wrennie counts these birds even if they’re unlikely here." in only.note
    # An older model's name for a bird is BirdNET 2.4's when it renamed it.
    renamed = proposals(
        {"exclude_species_list.txt": "Regulus calendula_Ruby-crowned Kinglet\n"},
        names={**NAMES, "Corthylio calendula": "Ruby-crowned Kinglet"},
        renamed={"Regulus calendula": "Corthylio calendula"},
    )
    assert renamed["rules.never"].action[2] == ["Corthylio calendula"]
    # A list none of whose names is known listens for every bird still, and says so.
    nobody = proposals({"include_species_list.txt": "Nobody here_Nobody\n"})["rules.only"]
    assert nobody.kind == "left" and "will keep listening for every bird" in nobody.new
    # A whitelist an older station kept where its listening never looked wasn't in force there.
    unread = proposals(
        {"whitelist_species_list.txt": "Strix varia\n"}, unread=frozenset({"whitelist_species_list.txt"})
    )
    assert "never had any effect there" in unread["rules.always"].note
    # Before BirdNET's files are on the station, no list can be read: fetch them first.
    for key in ("rules.never", "rules.always", "rules.only"):
        unfetched = proposals(files, names={})[key]
        assert unfetched.kind == "left" and "Download BirdNET" in unfetched.new
        assert unfetched.href == "/station/settings/advanced#files-title"


def test_the_recordings_someone_locked():
    """BirdNET-Pi's protection file: only the lines outside its own part (each bird's best, between
    ##start and ##end) are someone's locks; a recording's picture isn't a second lock."""
    jay = "2026-03-05/Blue_Jay/Blue_Jay-91-2026-03-05-birdnet-09:15:32.mp3"
    wren = "By_Date/2026-03-06/Carolina_Wren/Carolina_Wren-88-2026-03-06-birdnet-07:01:02.mp3"
    best = "2026-03-01/Blue_Jay/Blue_Jay-99-2026-03-01-birdnet-06:00:00.mp3"
    text = (
        f"{jay}\r\n{jay}.png\r\n##start\r\n{best}\r\n{best}.png\r\n##end\r\n{wren}\r\n{wren}.png\r\n{jay}\r\n"
    )
    assert moving.own_locks(text) == [jay.rsplit("/", 1)[1], wren.rsplit("/", 1)[1]]
    assert moving.own_locks(f"{best}\n{best}.png\n") == [best.rsplit("/", 1)[1]]  # (no marks: all someone's)
    assert moving.own_locks(f"##end\n{best}\n##start\n") == [
        best.rsplit("/", 1)[1]
    ]  # (out of order: no part)
    assert moving.own_locks(f"##start\n{best}\n{best}.png\n##end\n") == []

    files = {"disk_check_exclude.txt": text}
    found = {jay.rsplit("/", 1)[1]: (7, False)}
    pins = proposals(files, locked_here=lambda names: {n: v for n, v in found.items() if n in names})["pins"]
    assert (pins.kind, pins.old, pins.action) == ("change", "2 locked", ("pins", [7], []))
    assert pins.note.startswith("1 of them doesn’t have a recording here yet")
    # The very recording, where the history knows it: that one, not every recording of its detection.
    found[wren.rsplit("/", 1)[1]] = (8, False, 31)
    assert proposals(files, locked_here=lambda names: found)["pins"].action == ("pins", [7], [31])
    found[wren.rsplit("/", 1)[1]] = (8, True, 31)
    found[jay.rsplit("/", 1)[1]] = (7, True)
    assert proposals(files, locked_here=lambda names: found)["pins"].kind == "same"
    assert "pins" not in proposals({"disk_check_exclude.txt": f"##start\n{best}\n##end\n"})


def test_bird_lists_come_under_the_names_of_the_stations_model(tmp_path):
    """BirdNET+ V3.0 names some birds otherwise than BirdNET-Pi's models did: BirdNET-Pi's lists are
    read by the names the station's model uses, a sound that isn't a bird is called what
    BirdNET-Pi called it, and the review says what becomes of BirdNET-Pi's model."""
    s = Station(tmp_path)
    with_names(s.data, {**NAMES, "Astur cooperii": "Cooper’s Hawk"})
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    admin = signed_in(app, s.data)
    files = {
        "birdnet.conf": "MODEL=BirdNET_GLOBAL_6K_V2.4_Model_FP16\n",
        "exclude_species_list.txt": "Accipiter cooperii_Cooper's Hawk\nDog_Dog\n",
    }
    review = admin.post("/api/v2/import/birdnetpi/settings", json={"files": files}).json()
    proposals = {p["key"]: p for p in review["proposals"]}
    assert proposals["rules.never"]["new"] == "Never listen for: Cooper’s Hawk"
    assert "Dog isn’t a bird, so Wrennie never counts it." in proposals["rules.never"]["note"]
    assert proposals["model"]["kind"] == "left" and "BirdNET+ V3.0" in proposals["model"]["new"]
    taken = admin.post(
        "/api/v2/import/birdnetpi/settings/apply", json={"files": files, "accept": ["rules.never"]}
    )
    assert taken.status_code == 200, taken.text
    rules = s.con.execute(
        "SELECT s.sci_name, p.rule FROM species_prefs p JOIN species s ON s.id = p.species_id"
    )
    assert [tuple(r) for r in rules] == [("Astur cooperii", "never")]


def test_only_what_is_taken_changes_anything(tmp_path):
    s = Station(tmp_path)
    crow = s.repo.ensure_species("Corvus brachyrhynchos", "American Crow")
    s.repo.ensure_species("Cyanocitta cristata", "Blue Jay")
    with_names(s.data, NAMES)
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    admin, member = signed_in(app, s.data), signed_in(app, s.data, "member")

    assert member.post("/api/v2/import/birdnetpi/settings", json={"files": FILES}).status_code == 403
    assert admin.post("/api/v2/import/birdnetpi/settings", json={"files": {"passwd": "x"}}).status_code == 422
    big = {"body.txt": "x" * (moving.MAX_FILE + 1)}
    assert admin.post("/api/v2/import/birdnetpi/settings", json={"files": big}).status_code == 413
    review = admin.post("/api/v2/import/birdnetpi/settings", json={"files": FILES}).json()
    proposals = {p["key"]: p for p in review["proposals"]}
    assert proposals["station_name"]["kind"] == "same"  # this station is already called Oak Hill
    # (Its score line is a number of the model it ran: not carried over to the newer one here.)
    assert proposals["min_conf"]["kind"] == "left" and review["read"] == sorted(FILES)
    assert proposals["min_conf"]["ticked"] is False
    assert proposals["appearance.clock"]["ticked"] is True
    assert "whitelist_species_list.txt" in review["read"] and "disk_check_exclude.txt" in review["missing"]
    # Its alerts link to a recording: the address the review was opened at is offered for them.
    assert proposals["web_address"]["new"] == "http://testserver"
    before = admin.get("/api/v2/settings").json()

    # Looking changes nothing; taking some changes those and nothing else.
    assert admin.get("/api/v2/settings").json()["revision"] == before["revision"]
    taken = [
        "min_conf",
        "stream.1",
        "rules.never",
        "alerts",
        "alerts.never",
        "appearance.clock",
        "password",
        "nonsense",
    ]
    done = admin.post(
        "/api/v2/import/birdnetpi/settings/apply", json={"files": FILES, "accept": taken}
    ).json()
    assert sorted(done["applied"]) == [  # (not "min_conf": what was left can't be taken, however it is asked)
        "alerts",
        "alerts.never",
        "appearance.clock",
        "rules.never",
        "stream.1",
    ]
    assert done["failed"] == []
    after = admin.get("/api/v2/settings").json()
    assert (
        after["detection"]["min_conf"] == before["detection"]["min_conf"]
        and after["appearance"]["clock"] == "24"
    )
    assert (
        after["appearance"]["theme"] is None
        and after["detection"]["hop_seconds"] == before["detection"]["hop_seconds"]
    )
    # The stream came without its password, which is nowhere on the station.
    stream = next(x for x in after["sources"] if x["kind"] == "stream")
    assert stream["url"] == "rtsp://192.168.1.20:554/stream1" and not stream["password_set"]
    kept = (s.data.root / "secrets.json").read_text(encoding="utf-8")
    assert "hunter2" not in kept and "s3cret" not in kept and "eyJ0eXAi" not in kept
    # The alerts' addresses are kept with the station's secrets, and never shown.
    targets = admin.get("/api/v2/notify/targets").json()["items"]
    assert [(t["kind"], t["name"], t["level"], t["weekly_report"]) for t in targets] == [
        ("apprise", "From BirdNET-Pi", "firsts", True)
    ]
    assert targets[0]["quiet_from"] == "22:00" and targets[0]["config"]["title"] == "New bird: {bird}"
    assert targets[0]["config"]["one_per_bird"] is True and targets[0]["config"]["gap_minutes"] == 15
    assert "ABC-very-secret" in kept and "ABC-very-secret" not in json.dumps(targets)
    # Rules and alert choices are the birds' own.
    assert admin.get(f"/api/v2/species/{crow}").json()["prefs"]["rule"] == "never"
    rules = admin.get("/api/v2/rules").json()
    assert [b["sci_name"] for b in rules["never"]] == ["Corvus brachyrhynchos"]
    assert "settings_imported" in [e["action"] for e in admin.get("/api/v2/audit").json()["items"]]

    # Done again, what was taken is already so; the rest is still on offer.
    again = {
        p["key"]: p["kind"]
        for p in admin.post("/api/v2/import/birdnetpi/settings", json={"files": FILES}).json()["proposals"]
    }
    assert [again[k] for k in ("stream.1", "rules.never", "alerts", "appearance.clock")] == ["same"] * 4
    assert again["clip_seconds"] == "change" and again["password"] == "left" and again["min_conf"] == "left"


def test_one_that_cant_be_taken_leaves_the_rest(tmp_path, monkeypatch):
    """Taking several at once: one that can't be taken (a value Wrennie refuses, a place alerts go
    that won't have it, something that fails part way) is answered with why, and is left whole as
    it was; the others are taken all the same."""
    s = Station(tmp_path)
    with_names(s.data, NAMES)
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    admin = signed_in(app, s.data)
    files = {**FILES, "birdnet.conf": CONF + 'APPRISE_ONLY_NOTIFY_SPECIES_NAMES_2="Blue Jay"\n'}
    planned = moving.plan

    def spoiled(files, station):
        out = planned(files, station)
        for p in out:
            if p.key == "station_name":  # a value the station refuses
                p.kind, p.settings = "change", moving._put("station_name", "")
            elif p.key == "birdweather":  # a target that won't be added
                p.action = ("target", "birdweather", "BirdWeather", {"secret": {"token": "no"}})
            elif p.key == "alerts.listed":  # something that fails part way: its setting must stay as it was
                p.action = ("prefs", "no_such_choice", True, ["Cyanocitta cristata"])
        return out

    monkeypatch.setattr(moving, "plan", spoiled)
    taken = ["station_name", "birdweather", "alerts.listed", "appearance.clock", "rules.never"]
    done = admin.post("/api/v2/import/birdnetpi/settings/apply", json={"files": files, "accept": taken})
    assert done.status_code == 200, done.text
    out = done.json()
    assert sorted(out["applied"]) == ["appearance.clock", "rules.never"]
    assert [f["key"] for f in out["failed"]] == ["station_name", "birdweather", "alerts.listed"]
    assert "BirdWeather needs the station token" in out["failed"][1]["why"]
    after = admin.get("/api/v2/settings").json()
    assert after["appearance"]["clock"] == "24" and after["station_name"] == "Oak Hill"
    assert after["alerts"]["birds"] == "all"  # (its list never came, so neither did listening to it alone)
    assert admin.get("/api/v2/notify/targets").json()["items"] == []
    assert [b["sci_name"] for b in admin.get("/api/v2/rules").json()["never"]] == ["Corvus brachyrhynchos"]
    audit = next(e for e in admin.get("/api/v2/audit").json()["items"] if e["action"] == "settings_imported")
    assert "alerts.listed" in json.dumps(audit)


def test_every_proposal_points_at_a_real_place():
    """Each proposal says where its setting lives in Wrennie: every such place exists in the app."""
    import pytest

    from tests.test_parity import SOURCE, WEB, _named, _route

    if not SOURCE.exists():
        pytest.skip("the web app's sources aren't here")
    everything = {
        **FILES,
        "disk_check_exclude.txt": "By_Date/2026-03-05/Blue_Jay/Blue_Jay-91-2026-03-05-birdnet-09:15:32.mp3\n",
        "confirmed_species_list.txt": "Strix varia\n",
    }
    extra = (
        'APPRISE_ONLY_NOTIFY_SPECIES_NAMES_2="Blue Jay"\nAUDIOFMT=flac\nINFO_SITE="EBIRD"\n'
        'HA_URL="https://example.org/ha"\nCUSTOM_IMAGE=http://cam.local/snap.jpg\nREC_CARD=hw:1,0\n'
        "RARE_SPECIES_THRESHOLD=45\nIMAGE_PROVIDER=\nPRIVACY_THRESHOLD=2\nBIRDWEATHER_ID=x\n"
    )
    everything["birdnet.conf"] = CONF + extra
    hrefs = set()
    for how in (
        {"locked_here": lambda names: {names[0]: (1, False)}, "address": "http://x.local"},
        {"names": {}},
    ):
        hrefs |= {p.href for p in moving.plan(everything, here(**how)) if p.href}
    assert len(hrefs) > 14
    sources = {p: p.read_text(encoding="utf-8") for p in WEB.rglob("*.svelte")}
    problems = []
    for href in sorted(hrefs):
        path, _, anchor = href.partition("#")
        if _route(path) is None:
            problems.append(f"{href}: no such page")
        elif anchor and not any(form in text for text in sources.values() for form in _named(anchor)):
            problems.append(f"{href}: nothing on the page is called #{anchor}")
    assert problems == []


def test_the_rest_of_its_set_up_is_answered_too():
    """Voices, the birds it confirmed, its own address, detailed logs, and alerts that were all off."""
    plan = proposals(FILES)
    # BirdNET-Pi left out recordings with voices in them even at PRIVACY_THRESHOLD=0 (it looked
    # through its ten likeliest guesses for one), as Wrennie does as it comes: already so.
    assert (plan["voices"].kind, plan["voices"].new) == ("same", "On")
    assert (plan["web_address"].kind, plan["web_address"].old) == ("left", "https://birds.example.org")

    more = {
        "birdnet.conf": 'PRIVACY_THRESHOLD=1\nLogLevel_BirdnetRecordingService="debug"\n'
        'LogLevel_LiveAudioStreamService="error"\nAPPRISE_NOTIFICATION_BODY="Heard: $comname"\n'
        'CUSTOM_IMAGE=/home/pi/feeder.jpg\nCUSTOM_IMAGE_TITLE="The feeder"\n',
        "apprise.txt": "ntfy://oakhill-birds\n",
        "confirmed_species_list.txt": "Strix varia_Barred Owl\nCyanocitta cristata_Blue Jay\nNot a_Real Bird\n",
    }
    plan = proposals(more)
    # A stricter filter there is a stricter one here; a station that had switched its own off is
    # offered it again (moving over never switches it off).
    assert (plan["voices"].kind, plan["voices"].ticked) == ("change", True)
    quiet = Settings()
    quiet.detection.privacy_threshold = 0.0
    voices = proposals(more, settings=quiet)["voices"]
    changes = quiet.model_dump(mode="json")
    voices.settings(changes)
    assert voices.kind == "change" and voices.public()["here"] == "Off"
    assert changes["detection"]["privacy_threshold"] == 0.02
    assert plan["detailed_logs"].kind == "change" and plan["detailed_logs"].public()["here"] == "Off"
    assert "The feeder" in plan["custom_image"].old
    # The birds confirmed on BirdNET-Pi are said to be here: each then counts on one clear detection.
    assert plan["here"].action == ("verdict", "here", ["Strix varia", "Cyanocitta cristata"])
    assert (
        "doesn’t recognize this name, so it was left out: Not a" in plan["here"].note
        and "Barred Owl" in plan["here"].new
    )
    told = moving.plan(more, here(here={"Strix varia", "Cyanocitta cristata"}))
    assert {p.key: p.kind for p in told}["here"] == "same"
    # Every kind of alert about a bird was off there: the place hears of none (only what it asks
    # for). Its wording, kept in birdnet.conf on older set-ups, comes too.
    kind, _, how = plan["alerts"].action[1:]
    assert (kind, how["level"]) == ("apprise", "reports") and "they were all turned off" in plan["alerts"].new
    assert how["config"]["body"] == "Heard: {bird}"


def test_what_becomes_of_every_old_setting_is_said_and_true():
    """``MOVING`` answers for every setting BirdNET-Pi had (the list the guide is held to), and
    what it calls brought over is something the code really reads."""
    import inspect

    from tests.test_parity import OLD_SETTINGS
    from wrennie.importers import birdnetpi as history

    assert sorted(set(OLD_SETTINGS) - set(moving.MOVING)) == [], (
        "settings with no word on what becomes of them"
    )
    assert sorted(set(moving.MOVING) - set(OLD_SETTINGS)) == [], "words about settings BirdNET-Pi never had"
    here_code, history_code = inspect.getsource(moving), inspect.getsource(history)
    for name, what in moving.MOVING.items():
        # (Once is the table itself.)
        read = here_code.count(f'"{name}"') > 1 or f'"{name}"' in history_code
        if what == "":
            assert read, f"{name} is said to be brought over, and nothing reads it"
        elif what.startswith("Nothing to bring"):
            assert not read, f"{name} is said to have nothing to bring, and something reads it"
        assert what == "" or (what[0].isupper() and what.endswith(".") and len(what) > 30), name
    assert set(moving.FILES) - {"birdnet.conf"} <= set(moving.MOVING)


def test_birds_confirmed_on_birdnet_pi_are_here(tmp_path):
    s = Station(tmp_path)
    owl = s.repo.ensure_species("Strix varia", "Barred Owl")
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    admin = signed_in(app, s.data)
    files = {"confirmed_species_list.txt": "Strix varia_Barred Owl\n"}

    # Before BirdNET's files are on the station, no name can be placed; once fetched, they can.
    first = admin.post("/api/v2/import/birdnetpi/settings", json={"files": files}).json()
    assert [(p["key"], p["kind"]) for p in first["proposals"]] == [("here", "left")]
    assert "Download BirdNET" in first["proposals"][0]["new"]
    with_names(s.data, NAMES)
    review = admin.post("/api/v2/import/birdnetpi/settings", json={"files": files}).json()
    assert [(p["key"], p["kind"]) for p in review["proposals"]] == [("here", "change")]
    assert (
        s.con.execute("SELECT count(*) FROM species_verdicts").fetchone()[0] == 0
    )  # looking changed nothing
    taken = admin.post("/api/v2/import/birdnetpi/settings/apply", json={"files": files, "accept": ["here"]})
    assert taken.json()["applied"] == ["here"]
    assert (
        s.con.execute("SELECT verdict FROM species_verdicts WHERE species_id = ?", (owl,)).fetchone()[0]
        == "here"
    )
    again = admin.post("/api/v2/import/birdnetpi/settings", json={"files": files}).json()
    assert [(p["key"], p["kind"]) for p in again["proposals"]] == [("here", "same")]
