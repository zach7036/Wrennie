"""Which microphone a station listens to when nobody has chosen one."""

from __future__ import annotations

import subprocess
import sys

import pytest

from wrennie import soundcards
from wrennie.audio.probe import listen_briefly
from wrennie.audio.sources import ProcessSource

HDMI_AND_USB = """**** List of CAPTURE Hardware Devices ****
card 2: Camera [HD Webcam], device 0: USB Audio [USB Audio]
card 3: Device [USB PnP Sound Device], device 0: USB Audio [USB Audio]
"""
BOARD_FIRST = """**** List of CAPTURE Hardware Devices ****
card 0: sndrpihifiberry [snd_rpi_hifiberry], device 0: HiFi [HiFi]
card 1: Device [USB PnP Sound Device], device 0: USB Audio [USB Audio]
"""


def lists(text: str, asked: list | None = None):
    def run(command, **how):
        assert command == ["arecord", "-l"]
        if asked is not None:
            asked.append(how["env"]["LC_ALL"])
        return subprocess.CompletedProcess(command, 0, text, "")

    return run


@pytest.fixture
def etc(tmp_path, monkeypatch):
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    (tmp_path / "etc").mkdir()
    return tmp_path / "etc"


def test_a_usb_microphone_is_found_where_the_first_card_cant_record(etc):
    def found(text: str) -> str:
        return soundcards.behind_default(lists(text), etc=etc, home=etc)

    assert found(HDMI_AND_USB) == "plughw:CARD=Device,DEV=0"  # (named USB, before the camera)
    assert found(HDMI_AND_USB.replace("USB PnP Sound Device", "Yeti")) == "plughw:CARD=Camera,DEV=0"
    assert found(BOARD_FIRST) == "default"  # it works: nothing changes for a station that has it
    assert found("") == "default"  # no microphone at all: what is wrong is said as ever
    (etc / "asound.conf").write_text("pcm.!default { type hw card 2 }", encoding="utf-8")
    assert found(HDMI_AND_USB) == "default"  # its owner has said what the default is


def test_a_desktop_that_takes_the_default_for_itself_is_gone_round(etc, monkeypatch):
    conf = etc / "alsa" / "conf.d"
    conf.mkdir(parents=True)
    (conf / "99-pipewire-default.conf").write_text("pcm.!default { type pipewire }", encoding="utf-8")

    def found() -> str:
        return soundcards.behind_default(lists(BOARD_FIRST), etc=etc, home=etc)

    assert found() == "plughw:CARD=sndrpihifiberry,DEV=0"
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/1000")  # someone signed in runs Wrennie themselves
    assert found() == "default"


def test_the_cards_are_asked_for_in_english():
    asked = []
    assert [c["id"] for c in soundcards.cards(lists(BOARD_FIRST, asked))] == ["Device", "sndrpihifiberry"]
    assert asked == ["C"]


def test_it_is_looked_for_each_time_the_microphone_starts(monkeypatch):
    here = ["plughw:CARD=Device,DEV=0"]
    monkeypatch.setattr(soundcards, "automatic", lambda usb_first: here[0])
    monkeypatch.setattr("wrennie.audio.sources.find_tool", lambda _name: sys.executable)
    source = ProcessSource.alsa("Microphone")
    for device in ("plughw:CARD=Device,DEV=0", "plughw:CARD=Other,DEV=0"):  # (unplugged, another plugged in)
        here[0] = device
        listen_briefly(source, 0.1, 0.5)
        assert source.command[source.command.index("-D") + 1] == device
    chosen = ProcessSource.alsa("Microphone", "plughw:CARD=Mine")
    listen_briefly(chosen, 0.1, 0.5)
    assert "plughw:CARD=Mine" in chosen.command  # what someone chose is never changed


# -- which one a station listens to by itself, by when it was set up --------------------------------

BOARD_AND_YETI = """**** List of CAPTURE Hardware Devices ****
card 0: sndrpihifiberry [snd_rpi_hifiberry], device 0: HiFi [HiFi]
card 2: Microphones [Yeti Stereo Microphone], device 0: USB Audio [USB Audio]
"""


def computer(text: str, sound: bytes | None = b""):
    """A computer with these cards, whose default microphone gives ``sound`` (None: it won't open)."""
    asked = []

    def run(command, **how):
        if command == ["arecord", "-l"]:
            return subprocess.CompletedProcess(command, 0, text, "")
        asked.append(command[command.index("-D") + 1])
        return subprocess.CompletedProcess(command, 1 if sound is None else 0, sound or b"", b"busy")

    run.asked = asked
    return run


def test_a_new_station_listens_to_its_usb_microphone_first(etc):
    def found(text: str, usb_first: bool) -> str:
        return soundcards.automatic(usb_first, computer(text), etc=etc, home=etc)

    for cards, usb in ((BOARD_FIRST, "Device"), (BOARD_AND_YETI, "Microphones"), (HDMI_AND_USB, "Device")):
        assert found(cards, True) == f"plughw:CARD={usb},DEV=0"
    # One set up before listens to what it always did, a sound board included.
    assert found(BOARD_FIRST, False) == found(BOARD_AND_YETI, False) == "default"
    assert found(HDMI_AND_USB, False) == "plughw:CARD=Device,DEV=0"
    # Without a USB microphone there is nothing to put first.
    board = BOARD_FIRST.rsplit("card 1", 1)[0]
    assert found(board, True) == found("", True) == "default"


def test_a_sound_setup_of_the_owners_own_is_kept_while_it_works(etc):
    hiss = bytes(range(256)) * 100
    conf = etc / "asound.conf"

    def found(sound: bytes | None) -> tuple[str, list]:
        run = computer(BOARD_FIRST, sound)
        return soundcards.automatic(True, run, etc=etc, home=etc), run.asked

    usb = "plughw:CARD=Device,DEV=0"
    for own in (
        "pcm.!default { type asym capture.pcm mic }",
        "pcm.default { type hw card 0 }",
        "defaults.pcm.card 0",
        "defaults.pcm.!card 0\ndefaults.ctl.card 0",
        "pcm { !default { type hw card 0 } }",
        "defaults { pcm { card 0 } }",
    ):
        conf.write_text(own, encoding="utf-8")
        assert found(hiss) == ("default", ["default"]), own
        assert found(bytes(20000))[0] == usb  # silent
        assert found(None)[0] == usb  # it can't be opened
    # What isn't about the microphone is no setup of their own, and nothing is tried.
    for other in (
        "defaults.pcm.rate_converter speexrate",
        "# pcm.!default { type hw card 1 }",
        "pcm.mine { type hw }",
    ):
        conf.write_text(other, encoding="utf-8")
        assert found(hiss) == (usb, []), other


def test_which_microphone_is_the_one_in_use(etc):
    """By whatever name it is asked for: "Test it" hears that one through Wrennie."""
    two = (
        "card 1: Lavalier [USB Lavalier Microphone], device 0: USB Audio [USB Audio]\n"
        "card 2: Other [USB PnP Sound Device], device 0: USB Audio [USB Audio]\n"
    )
    usb, other = "plughw:CARD=Lavalier,DEV=0", "plughw:CARD=Other,DEV=0"

    def same(asked, set_to, opened, text=two, usb_first=True):
        return soundcards.same(asked, set_to, opened, usb_first, lists(text), etc=etc, home=etc)

    for asked in (usb, "hw:1", "hw:1,0", "plughw:Lavalier", "hw:CARD=Lavalier", "dsnoop:CARD=Lavalier,DEV=0"):
        assert same(asked, usb, usb), asked
    for asked in (other, "hw:2,0", "hw:1,1", "hw:Lavalier2", "mine", "hw:9"):
        assert not same(asked, usb, usb), asked
    # None was chosen: it is the one that was found, and asked for by its name as well.
    assert same("default", "default", usb) and same(usb, "default", usb) and same("default", usb, usb)
    assert not same(other, "default", usb) and not same("default", other, other)
    # Another one goes first by now (it was plugged in since): that one isn't in use.
    assert not same("default", "default", other)
    # The computer's own default is its first card.
    first = "card 0: Board [Sound Board], device 0: Board [Board]\n" + two
    assert same("plughw:CARD=Board,DEV=0", "default", "default", first, False)
    assert same("default", "default", "default", first, False) and not same(
        usb, "default", "default", first, False
    )
    # A sound setup of the owner's own: known only by the name it is set by.
    (etc / "asound.conf").write_text("pcm.!default { type plug }", encoding="utf-8")
    assert same("default", "default", "default") and not same(usb, "default", "default")
    assert same("yard", "yard", "yard") and not same("yard", usb, usb)


def test_one_microphone_has_several_names(etc):
    """What another app called a microphone means the one a source here is set to."""
    two = (
        "card 1: Lavalier [USB Lavalier Microphone], device 0: USB Audio [USB Audio]\n"
        "card 2: Other [USB PnP Sound Device], device 0: USB Audio [USB Audio]\n"
    )
    usb = "plughw:CARD=Lavalier,DEV=0"

    def means(asked, set_to, usb_first=False):
        return soundcards.means(asked, set_to, usb_first, lists(two), etc=etc, home=etc)

    for asked in (
        usb,
        "hw:1,0",
        "plughw:1,0",
        "dsnoop:CARD=Lavalier,DEV=0",
        "sysdefault:CARD=Lavalier",
        "default:CARD=Lavalier",
    ):
        assert means(asked, usb) and means(asked, "default"), asked  # (the default is the first that records)
        assert means(asked, "default", usb_first=True), asked
        assert not means(asked, "plughw:CARD=Other,DEV=0"), asked
    for asked in ("hw:2,0", "dsnoop:CARD=Other,DEV=0", "hw:7,0", "mine"):
        assert not means(asked, usb) and not means(asked, "default"), asked


def test_settings_say_by_name_what_is_listened_to_by_itself(etc):
    def named(text: str, usb_first: bool) -> str | None:
        found = soundcards.named(usb_first, computer(text), etc=etc, home=etc)
        return found and found["name"]

    assert named(BOARD_FIRST, True) == "USB PnP Sound Device"
    assert named(BOARD_FIRST, False) == "snd_rpi_hifiberry"
    assert named(HDMI_AND_USB, False) == "USB PnP Sound Device"
    assert named("", True) is None
    (etc / "asound.conf").write_text("pcm.!default { type hw card 0 }", encoding="utf-8")
    assert named(BOARD_FIRST, True) is None  # (only trying it would tell)


def test_only_a_station_made_now_puts_usb_first_and_nothing_changes_it(tmp_path):
    from wrennie.cli import main
    from wrennie.config import SettingsStore
    from wrennie.runtime import live_sources
    from wrennie.settings import DataDir

    old, new = DataDir(tmp_path / "old"), DataDir(tmp_path / "new")
    old.root.mkdir()
    old.settings_path.write_text('{"revision": 4, "station_name": "Old one"}', encoding="utf-8")
    for data, usb_first in ((old, False), (new, True)):
        for _ in range(2):  # (the installer asks again at every update)
            assert main(["init", "--data", str(data.root), "--found", "--tz", "America/Chicago"]) == 0
            assert data.load().usb_first is usb_first
        (mic,) = live_sources(data.load(), 48000, beside=False)
        assert mic.usb_first is usb_first
        # An app's page left open from before, or one that says otherwise, changes nothing of it.
        body = {**data.load().model_dump(mode="json"), "station_name": "Yard", "usb_first": not usb_first}
        for sent in (body, {k: v for k, v in body.items() if k != "usb_first"}):
            _, saved, _, _ = SettingsStore(data).update(sent, data.load().revision)
            assert saved.usb_first is usb_first
