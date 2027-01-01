"""The sound cards a microphone can be on, and which one to listen to when nobody chose."""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Callable
from pathlib import Path

Run = Callable[..., subprocess.CompletedProcess]

DEFAULT = "default"
MICROPHONE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9:=,._-]{0,99}$")  # as a Source's device may be
_CARD = re.compile(r"^card (\d+): (\S+) \[(.*?)\], device (\d+): ")


def in_english() -> dict[str, str]:
    """The environment to run a command in whose words are read here: on a computer set to German,
    ``arecord -l`` says "Karte 1" where it says "card 1" in English."""
    return {**os.environ, "LC_ALL": "C"}


def cards(run: Run = subprocess.run) -> list[dict]:
    """The sound cards here that can record, as ``arecord -l`` lists them (which opens none of them:
    whatever is recording carries on). Each as Wrennie would listen to it (``plughw:CARD=…,DEV=…``),
    with the name the card gives itself, and its number and name as ALSA has them; cards plugged in
    over USB first."""
    try:
        done = run(["arecord", "-l"], capture_output=True, text=True, timeout=10, env=in_english())
    except (OSError, subprocess.TimeoutExpired):
        return []
    found = []
    for line in (done.stdout or "").splitlines():
        if (m := _CARD.match(line)) is None:
            continue
        device = f"plughw:CARD={m.group(2)},DEV={m.group(4)}"
        if MICROPHONE.fullmatch(device) and all(f["device"] != device for f in found):
            found.append(
                {
                    "device": device,
                    "name": m.group(3).strip() or m.group(2),
                    "card": m.group(1),
                    "id": m.group(2),
                    "dev": m.group(4),
                    "usb": "usb" in line[m.end() :].lower() or "usb" in m.group(3).lower(),
                }
            )
    return sorted(found, key=lambda f: "usb" not in f["name"].lower())


# What makes a sound setup of the computer's owner's own: a "default" microphone described in it, or
# the card that is to be the default. (Other settings can stand in the same file.)
_OWN_DEFAULT = re.compile(r"(?<!\w)!?default(?!\w)|\bdefaults\s*(\.\s*pcm\s*\.\s*!?(card|device)\b|\{)")


def own_default(etc: Path = Path("/etc"), home: Path | None = None) -> bool:
    """Whether someone has said on this computer what its default microphone is."""
    for conf in (etc / "asound.conf", (home or Path.home()) / ".asoundrc"):
        try:
            text = conf.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if _OWN_DEFAULT.search(re.sub(r"#.*", "", text)):
            return True
    return False


def gives_sound(run: Run = subprocess.run) -> bool:
    """Whether the computer's default microphone records, and isn't silent: tried for a second."""
    from .switch import level

    tried = level(DEFAULT, 1, run)
    return bool(tried.get("ok") and tried.get("sound"))


def automatic(
    usb_first: bool, run: Run = subprocess.run, *, etc: Path = Path("/etc"), home: Path | None = None
) -> str:
    """The device to record from where nobody chose a microphone.

    ``usb_first`` (stations set up with Wrennie 1.0.2 or later): the microphone plugged in over USB,
    unless a sound setup of the owner's own works. Without a USB microphone, and on every station
    set up before that, ``behind_default``: an update never changes what a station listens to."""
    if usb_first:
        usb = next((f for f in cards(run) if f["usb"]), None)
        if usb is not None and not (own_default(etc, home) and gives_sound(run)):
            return usb["device"]
    return behind_default(run, etc=etc, home=home)


def named(
    usb_first: bool, run: Run = subprocess.run, *, etc: Path = Path("/etc"), home: Path | None = None
) -> dict | None:
    """The microphone ``automatic`` comes to, as ``cards`` has it, without trying any. None where
    that can't be told from here (a sound setup of the owner's own) or there is no microphone."""
    found = cards(run)
    if own_default(etc, home):
        return None
    usb = next((f for f in found if f["usb"]), None) if usb_first else None
    if usb is not None:
        return usb
    device = behind_default(run, etc=etc, home=home)
    if device == DEFAULT:  # (the first card, when it records)
        return next((f for f in found if (f["card"], f["dev"]) == ("0", "0")), None)
    return next((f for f in found if f["device"] == device), None)


_HARDWARE = re.compile(
    r"^(?:plughw|hw|dsnoop|sysdefault|default|front):(?:CARD=)?([^,=]+)(?:,(?:DEV=)?(\d+))?$"
)


def _card_of(device: str, found: list[dict]) -> dict | None:
    """The one of ``found`` that ``device`` means, by its card's number or its name."""
    if (m := _HARDWARE.match(device)) is None:
        return None
    return next((f for f in found if m[1] in (f["card"], f["id"]) and f["dev"] == (m[2] or "0")), None)


def same(
    asked: str,
    set_to: str,
    opened: str,
    usb_first: bool,
    run: Run = subprocess.run,
    *,
    etc: Path = Path("/etc"),
    home: Path | None = None,
) -> bool:
    """Whether ``asked`` is the microphone that is being recorded from: one that is set as ``set_to``,
    and was opened as ``opened``. No when that can't be told."""
    if asked != DEFAULT and asked in (set_to, opened):
        return True
    found = cards(run)
    if asked == DEFAULT:
        wanted = named(usb_first, run, etc=etc, home=home)
        if wanted is None:
            return set_to == DEFAULT
    else:
        wanted = _card_of(asked, found)
    now = named(False, run, etc=etc, home=home) if opened == DEFAULT else _card_of(opened, found)
    return wanted is not None and now is not None and wanted["device"] == now["device"]


def means(
    asked: str,
    set_to: str,
    usb_first: bool,
    run: Run = subprocess.run,
    *,
    etc: Path = Path("/etc"),
    home: Path | None = None,
) -> bool:
    """Whether ``asked`` is a name for the microphone that one set as ``set_to`` records from (one
    sound card has several: ``hw:1,0``, ``dsnoop:CARD=Device,DEV=0``). No when that can't be told."""
    found = named(usb_first, run, etc=etc, home=home) if set_to == DEFAULT else None
    return same(asked, set_to, found["device"] if found else set_to, usb_first, run, etc=etc, home=home)


def behind_default(run: Run = subprocess.run, *, etc: Path = Path("/etc"), home: Path | None = None) -> str:
    """The device to record from where the setting is "default" and no microphone goes before the
    others.

    ALSA's own default is the computer's first sound card. On a Raspberry Pi that is usually HDMI or
    the headphone socket, which can't record, so a USB microphone would never be heard. The default
    is kept wherever it can work: when the first card records, and when someone has said on this
    computer what its default is (``asound.conf``). Otherwise it is the first card that records, one
    plugged in over USB before any other; and still the default when there is none, so that what is
    wrong is said as ever.

    PipeWire, on a Raspberry Pi with a desktop, makes itself everyone's default, but only answers
    whoever is signed in at the screen: a service asks the card itself."""
    for conf in (etc / "asound.conf", (home or Path.home()) / ".asoundrc"):
        try:
            if DEFAULT in conf.read_text(encoding="utf-8", errors="replace"):
                return DEFAULT
        except OSError:
            continue
    found = cards(run)
    first = next((f for f in found if (f["card"], f["dev"]) == ("0", "0")), None)
    pipewire = (etc / "alsa" / "conf.d" / "99-pipewire-default.conf").exists()
    if first is not None and (not pipewire or os.environ.get("XDG_RUNTIME_DIR")):
        return DEFAULT
    chosen = first or (found[0] if found else None)
    return chosen["device"] if chosen else DEFAULT
