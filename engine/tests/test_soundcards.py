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
    monkeypatch.setattr(soundcards, "behind_default", lambda: here[0])
    monkeypatch.setattr("wrennie.audio.sources.find_tool", lambda _name: sys.executable)
    source = ProcessSource.alsa("Microphone")
    for device in ("plughw:CARD=Device,DEV=0", "plughw:CARD=Other,DEV=0"):  # (unplugged, another plugged in)
        here[0] = device
        listen_briefly(source, 0.1, 0.5)
        assert source.command[source.command.index("-D") + 1] == device
    chosen = ProcessSource.alsa("Microphone", "plughw:CARD=Mine")
    listen_briefly(chosen, 0.1, 0.5)
    assert "plughw:CARD=Mine" in chosen.command  # what someone chose is never changed
