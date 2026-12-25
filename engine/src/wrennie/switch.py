"""Switching a station over from the BirdNET-Pi beside it, and going back: the one thing Wrennie ever
does to BirdNET-Pi, only when its owner asks, and undone exactly when they ask again.

Beside a BirdNET-Pi, Wrennie listens to its live stream and leaves everything of it alone. Switching
over, Wrennie takes its place:

1. how each of BirdNET-Pi's services stands (starts at boot or not, running or not, masked or not)
   is written down first, where only root can write: the station's own folder is the app's, and
   nothing found there may say which services root starts or what goes in root's crontab;
2. BirdNET-Pi stops listening (its recording and its live stream), finishes analysing what it had
   already recorded (for a few minutes at most), and stops analysing;
3. the microphone Wrennie is to use is tried for a few seconds, as Wrennie's own user: when it gives
   no sound, BirdNET-Pi is started again as it was, and nothing else changes;
4. Wrennie stops for a moment and is set to listen to that microphone (BirdNET-Pi's stream stays in
   its list, turned off, for going back);
5. the rest of BirdNET-Pi stops (its stream server, its pages and tools, its web server), and each
   of its services is masked, so neither a restart nor BirdNET-Pi's own updater brings it back.
   (BirdNET-Pi links its own services into /etc/systemd/system from its folder, and such a link
   is in the way of a mask: where each pointed is written down with the rest, and the mask put
   over it);
6. its scheduled jobs in /etc/crontab are paused: each command is put behind a ``#wrennie-paused``
   of its own, and BirdNET-Pi's ``#birdnet`` mark above it is left as it was (so its updater
   doesn't add them again). One job carries on, unless BirdNET-Pi is set never to delete
   recordings: the one that keeps its disk from filling (``disk_check.sh``), which deletes its
   oldest recordings once the disk is as full as its settings allow. Wrennie can't make that room
   itself (BirdNET-Pi's recordings are only its to read), and with nothing making it a disk
   BirdNET-Pi kept nearly full would leave no room for a single new recording. So that Wrennie's
   recordings can fill the disk that far, it keeps less of it free than it did beside BirdNET-Pi
   (``room_to_keep``), and what it kept before is written down for going back;
7. Wrennie starts again, answering on port 80 too, where BirdNET-Pi did (a drop-in for its unit
   lets it).

Cut short, it is undone: when it is stopped from outside (Ctrl+C, the window it runs in closed, the
computer told to shut down), before it ends; and after a power cut, by the next one, which puts
everything back from what this one wrote down before it writes down anything itself. (It used to
write the note afresh, with the services it had masked itself down as masked by their owner: going
back then left BirdNET-Pi masked, and neither app listened.) Nothing of it is begun while Wrennie
has no BirdNET to name birds with.

The installer does all of this itself, once Wrennie is installed (``over --pick``: Wrennie listens to
what it has of its own, or else to the microphone BirdNET-Pi recorded from). The app asks for it
only on a station that was put beside BirdNET-Pi to try, or that has gone back.

Going back undoes each in turn: Wrennie stops and is set to listen to BirdNET-Pi's stream again
(keeping as much of the disk free as it did), gives up port 80, the jobs are put back as they were
written, and each service is unmasked, linked
as it was, enabled and started as it stood before (one the owner had masked themselves stays so). No
step of it is let stop the rest: with a full disk, or a step that never ends, what couldn't be done
is said, and BirdNET-Pi is started all the same (it used to end there, with BirdNET-Pi still masked
and Wrennie stopped: neither app listened). The note of how things stood is kept until nothing of
BirdNET-Pi's is still held back, so it can be asked for again. It works
from a shell too, for a Wrennie that won't start:
``sudo /opt/wrennie/current/venv/bin/python -m wrennie.switch back``.

Root does all of it. The app asks as it asks for a restart (``wrennie/power.py``): it writes a small
request in the station's folder, ``wrennie-switch.path`` notices, and ``wrennie-switch.service`` runs
this module, which leaves word of how it went (``switch-status.json``) for the app to show.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import threading
import time
import traceback
from array import array
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from . import asroot, units
from .oldapp import name_of, named, named_all

ACTIONS = ("over", "back")
REQUEST = "switch-request"
STATUS = "switch-status.json"
UNIT = Path("/etc/systemd/system/wrennie-switch.path")

# BirdNET-Pi's services, in the order they stop: what listens (its live stream reads the microphone
# too), what analyses, then the rest. Going back starts them the other way round. PHP's service is
# named by its version, so it is looked for (``PHP``).
LISTENING = ("birdnet_recording.service", "custom_recording.service", "livestream.service")
ANALYSING = ("birdnet_analysis.service",)
THE_REST = (
    "icecast2.service",
    "spectrogram_viewer.service",
    "chart_viewer.service",
    "birdnet_stats.service",
    "birdnet_log.service",
    "web_terminal.service",
    "caddy.service",
)
PHP = re.compile(r"^php\d+(\.\d+)?-fpm\.service$")
PAUSED = "#wrennie-paused "  # before a paused job, in /etc/crontab
TIDYING = "disk_check.sh"  # BirdNET-Pi's job that keeps its disk from filling: left running (see above)
GB = 1024**3
DRAIN_S = 180  # how long BirdNET-Pi may take to analyse what it had already recorded
TRY_S = 3  # how long the microphone is tried
# How long the microphone is waited for when something still holds it. (BirdNET-Pi records through
# PulseAudio, which keeps the sound card open for some seconds after the last recording stops.)
BUSY_S = 40
MICROPHONE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9:=,._-]{0,99}$")  # as a Source's device may be
# BirdNET-Pi's live stream, as Wrennie listens to it beside BirdNET-Pi (Icecast on this computer).
BIRDNET_PI_STREAM = "http://127.0.0.1:8000/stream"
PORT_DROP_IN = """\
# Written by Wrennie when it took over from BirdNET-Pi (wrennie/switch.py), and removed when it goes
# back: Wrennie answers on port 80 too, where BirdNET-Pi did.
[Service]
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
Environment=WRENNIE_ALSO_PORT=80
"""

Run = Callable[..., subprocess.CompletedProcess]


class Refused(RuntimeError):
    """Why switching over (or back) didn't happen, in plain words."""


class Stopped(BaseException):
    """Told to stop from outside (a signal), as KeyboardInterrupt is Ctrl+C."""


# What stops a switch from outside: Ctrl+C, the window it runs in closed, the computer shutting down.
_SIGNALS = tuple(s for s in (getattr(signal, n, None) for n in ("SIGINT", "SIGHUP", "SIGTERM")) if s)


@contextmanager
def _signals(heed: bool) -> Iterator[None]:
    """Have those signals stop what is done here in an orderly way (``heed``), or wait until it is
    done. (Only a program's main thread can say; anywhere else nothing changes.)"""
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def stop(_number, _frame) -> None:
        raise Stopped("it was stopped")

    before = {s: signal.signal(s, stop if heed else signal.SIG_IGN) for s in _SIGNALS}
    try:
        yield
    finally:
        for s, was in before.items():
            signal.signal(s, was)


# -- the app's side ----------------------------------------------------------------------------------


def available() -> bool:
    """Whether this station can be asked: set up by Wrennie's installer, with the helper in place."""
    return bool(os.environ.get("WRENNIE_INSTALL_ROOT")) and UNIT.exists()


def ask(data_root: Path, action: str, *, microphone: str | None = None) -> None:
    """Leave a request for the helper (written whole, so it is never read half-made)."""
    if action not in ACTIONS:
        raise Refused("That isn't something the station can be asked to do.")
    if microphone is not None and not MICROPHONE.fullmatch(microphone):
        raise Refused("That isn't a microphone's name.")
    body = {"action": action, "asked_utc_ms": round(time.time() * 1000)}
    if microphone:
        body["microphone"] = microphone
    temp = data_root / (REQUEST + ".tmp")
    temp.write_text(json.dumps(body), encoding="utf-8")
    temp.replace(data_root / REQUEST)


def last(data_root: Path) -> dict | None:
    """What came of the last request: ``switched`` says where the station stands now."""
    try:
        return json.loads((data_root / STATUS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def is_birdnet_pi_stream(url: str) -> bool:
    """Whether a stream's address is BirdNET-Pi's own live stream on this computer (as the station's
    check-up and its "Use the microphone" tell it: ``runtime.birdnet_pi_stream``)."""
    from .runtime import birdnet_pi_stream
    from .settings import Source

    try:
        return birdnet_pi_stream(Source(name="Stream", kind="stream", url=url))
    except ValueError:
        return False


def listen_to(data, to: str, microphone: str | None = None, *, check: bool = False) -> str:
    """Set the station to listen to the microphone (BirdNET-Pi's stream turned off, kept for going
    back), to what else it has without BirdNET-Pi's stream ("own"), or to BirdNET-Pi's stream again
    (microphones turned off, so BirdNET-Pi can have its own). Run as the station's own user: its
    settings are its files. Returns what changed."""
    from .settings import Source

    settings = data.load()
    sources = list(settings.sources)
    if to == "own":
        sources = [
            s.model_copy(update={"enabled": False})
            if s.kind == "stream" and is_birdnet_pi_stream(s.url)
            else s
            for s in sources
        ]
        if not any(s.enabled for s in sources):
            raise Refused("Choose a microphone or a stream for Wrennie to listen to first.")
        said = "Wrennie listens to its own microphones and streams."
    elif to == "microphone":
        if not microphone or not MICROPHONE.fullmatch(microphone):
            raise Refused("Say which microphone to listen to.")
        sources = [
            s.model_copy(update={"enabled": False})
            if s.kind == "stream" and is_birdnet_pi_stream(s.url)
            else s
            for s in sources
        ]
        if any(s.kind == "alsa" and s.device == microphone for s in sources):
            sources = [
                s.model_copy(update={"enabled": True}) if s.kind == "alsa" and s.device == microphone else s
                for s in sources
            ]
        else:
            names = {s.name for s in sources}
            name = next(
                n for n in ("Microphone", *(f"Microphone {i}" for i in range(2, 99))) if n not in names
            )
            sources.append(Source(name=name, kind="alsa", device=microphone))
        said = f"Wrennie listens to the microphone ({microphone})."
    elif to == "stream":
        sources = [
            s.model_copy(update={"enabled": is_birdnet_pi_stream(s.url)})
            if s.kind == "stream" and is_birdnet_pi_stream(s.url)
            else s.model_copy(update={"enabled": False})
            if s.kind == "alsa"
            else s
            for s in sources
        ]
        if not any(s.kind == "stream" and is_birdnet_pi_stream(s.url) for s in sources):
            names = {s.name for s in sources}
            sources.append(
                Source(
                    name="BirdNET-Pi" if "BirdNET-Pi" not in names else "BirdNET-Pi stream",
                    kind="stream",
                    url=BIRDNET_PI_STREAM,
                )
            )
        said = "Wrennie listens to BirdNET-Pi's live stream again."
    else:
        raise Refused("Listen to the microphone or to BirdNET-Pi's stream.")
    if not check:
        settings.sources = sources
        data.save(settings)
    return said


def level(device: str, seconds: int = TRY_S, run: Run = subprocess.run) -> dict:
    """How much sound ``device`` gives over a few seconds (as the station's own user, who will
    listen to it): ``{"ok": True, "sound": bool, "rms": …}``, or ``{"ok": False, "message": …}``
    when it can't be opened. Silence is a flat line: a microphone that isn't there, or is muted."""
    if not MICROPHONE.fullmatch(device):
        return {"ok": False, "message": "That isn't a microphone's name."}
    said = ""
    for channels in (1, 2):  # (a card that only records in stereo refuses one channel)
        command = [
            "arecord",
            "-q",
            "-D",
            device,
            "-f",
            "S16_LE",
            "-r",
            "48000",
            "-c",
            str(channels),
            "-t",
            "raw",
        ]
        try:
            done = run([*command, "-d", str(seconds)], capture_output=True, timeout=seconds + 15)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"ok": False, "message": f"The microphone couldn't be tried: {exc}"}
        if done.returncode == 0 and done.stdout:
            break
        said = (done.stderr or b"").decode("utf-8", "replace").strip()[-200:]
    else:
        return {"ok": False, "message": f"The microphone couldn't be opened: {said or 'it gave nothing'}"}
    samples = array("h")
    samples.frombytes(done.stdout[: len(done.stdout) // 2 * 2])
    if not samples:
        return {"ok": True, "sound": False, "rms": 0.0}
    rms = math.sqrt(sum(s * s for s in samples) / len(samples)) / 32768
    return {"ok": True, "sound": max(samples) - min(samples) > 4, "rms": round(rms, 6)}


_CARD = re.compile(r"^card (\d+): (\S+) \[(.*?)\], device (\d+): ")


def _cards(run: Run = subprocess.run) -> list[dict]:
    """The sound cards here that can record, as ``arecord -l`` lists them (which opens none of them:
    BirdNET-Pi's recording carries on). Each as Wrennie would listen to it (``plughw:CARD=…,DEV=…``),
    with the name the card gives itself, and its number and name as ALSA has them; cards plugged in
    over USB first."""
    try:
        done = run(["arecord", "-l"], capture_output=True, text=True, timeout=10)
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
                }
            )
    return sorted(found, key=lambda f: "usb" not in f["name"].lower())


def microphones(run: Run = subprocess.run) -> list[dict]:
    """The sound cards here that can record (``_cards``), as the app offers them."""
    return [{"device": f["device"], "name": f["name"]} for f in _cards(run)]


_NAMED = re.compile(r"CARD=([^,]+)(?:,DEV=(\d+))?")
_NUMBERED = re.compile(r"^[a-z]+:(\d+)(?:,(\d+))?$")


def pick(conf: dict[str, str], found: list[dict]) -> str | None:
    """The microphone Wrennie takes over with when nobody chose one (the installer): the sound card
    BirdNET-Pi recorded from, when its settings name one that is here (REC_CARD, like ``hw:1,0`` or
    ``dsnoop:CARD=Device,DEV=0``); else the first there is (``found``, as ``_cards`` lists them: one
    plugged in over USB first). None with no sound card that records."""
    if not found:
        return None
    card = conf.get("REC_CARD", "").strip()
    if m := _NAMED.search(card):
        same = [f for f in found if f["id"] == m.group(1) and m.group(2) in (None, f["dev"])]
    elif m := _NUMBERED.match(card):
        same = [f for f in found if f["card"] == m.group(1) and m.group(2) in (None, f["dev"])]
    else:
        same = []
    return (same or found)[0]["device"]


# -- root's side -------------------------------------------------------------------------------------


@dataclass
class Host:
    """The computer, as switching sees it: where things are, and how commands run (tests give
    their own)."""

    data: Path  # the station's folder
    user: str = "wrennie"  # the station's own user
    service: str = "wrennie"
    python: str = sys.executable
    state: Path = Path("/var/lib/wrennie-switch/state.json")  # root's own note of what was done
    crontab: Path = Path("/etc/crontab")
    conf: Path = Path("/etc/birdnet/birdnet.conf")
    drop_in: Path = Path("/etc/systemd/system/wrennie.service.d/birdnet-pi.conf")
    system: Path = Path("/etc/systemd/system")  # where a service of BirdNET-Pi's own is linked
    readlink: Callable[[Path], str] = os.readlink
    symlink: Callable[[str, Path], None] = os.symlink
    run: Run = subprocess.run
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.time
    port_free: Callable[[int], bool] | None = None
    disk: Callable[[Path], tuple[int, int]] | None = None  # a folder's disk: which, and its bytes


def called(host: Host) -> str:
    """What the BirdNET-Pi on this computer is known as ("BirdNET-Pi Enhanced" where it is that one),
    told from its own folder: where the settings it reads really are. Everything said of a switch
    is written with "BirdNET-Pi", and goes out under this name."""
    return name_of(Path(os.path.realpath(host.conf)).parent)


def _systemctl(host: Host, *args: str) -> subprocess.CompletedProcess:
    return host.run(["systemctl", *args], capture_output=True, text=True)


def _out(done: subprocess.CompletedProcess) -> str:
    return (done.stdout or "").strip()


def standing(host: Host, unit: str) -> dict | None:
    """How a service stands: whether it starts at boot (as systemd says it: "enabled", "disabled",
    "masked", "static"…) and whether it runs. None when there's no such service here."""
    enabled = _out(_systemctl(host, "is-enabled", unit)).splitlines()
    if not enabled or enabled[0] in ("", "not-found"):
        return None
    return {"enabled": enabled[0], "active": _out(_systemctl(host, "is-active", unit)) == "active"}


def birdnet_pi_units(host: Host) -> list[str]:
    """BirdNET-Pi's services, in the order they stop (with PHP's, whatever its version)."""
    found = _out(
        _systemctl(host, "list-unit-files", "--type=service", "--no-legend", "--plain", "php*-fpm.service")
    )
    php = sorted(
        {line.split()[0] for line in found.splitlines() if line.split() and PHP.match(line.split()[0])}
    )
    return [*LISTENING, *ANALYSING, *THE_REST, *php]


# The order they start in: what serves (PHP, Caddy, Icecast), what listens, what analyses, its live
# stream once the recording has the microphone (as BirdNET-Pi's own restart has it), then the rest.
START = (
    "caddy.service",
    "icecast2.service",
    "birdnet_recording.service",
    "custom_recording.service",
    "birdnet_analysis.service",
    "livestream.service",
    "spectrogram_viewer.service",
    "chart_viewer.service",
    "birdnet_stats.service",
    "birdnet_log.service",
    "web_terminal.service",
)


def _start_order(units: list[str]) -> list[str]:
    php = sorted(u for u in units if PHP.match(u))
    return php + [u for u in START if u in units] + [u for u in units if u not in START and u not in php]


def pause_jobs(text: str, *, keep_tidying: bool = False) -> tuple[str, int]:
    """/etc/crontab with BirdNET-Pi's jobs paused: each command below one of its ``#birdnet`` marks
    put behind ``#wrennie-paused``. A job paused already stays as it is. With ``keep_tidying``, the
    job that keeps its disk from filling (``TIDYING``) is left running."""
    out, paused, marked = [], 0, False
    for line in text.splitlines(keepends=True):
        bare = line.strip()
        if marked and bare and not bare.startswith("#") and not (keep_tidying and TIDYING in bare):
            out.append(PAUSED + line)
            paused += 1
        else:
            out.append(line)
        if bare:
            marked = bare.startswith("#birdnet")
    return "".join(out), paused


def resume_jobs(text: str) -> tuple[str, int]:
    """/etc/crontab with the jobs Wrennie paused written as they were."""
    out, resumed = [], 0
    for line in text.splitlines(keepends=True):
        if line.startswith(PAUSED):
            line = line[len(PAUSED) :]
            resumed += 1
        out.append(line)
    return "".join(out), resumed


def _write_root_file(path: Path, text: str, mode: int) -> None:
    """Put a file of root's in place whole (a new file, moved over the old one)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.wrennie-{os.getpid()}")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), mode)
    try:
        try:
            left = memoryview(text.encode("utf-8", "surrogateescape"))
            while left:  # (a disk that fills up takes part of it and says so only at the next write)
                left = left[os.write(fd, left) :]
            if hasattr(os, "fchmod"):
                os.fchmod(fd, mode)  # (whatever root's umask is)
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(temp, path)
    except OSError:
        temp.unlink(missing_ok=True)  # (what is in place stays as it was)
        raise


def _read_crontab(host: Host) -> str:
    """The computer's crontab. (A note in it may be in another alphabet than UTF-8, by someone's old
    editor: those bytes are carried along, and written back as they were.)"""
    return host.crontab.read_text(encoding="utf-8", errors="surrogateescape")


def _crontab(host: Host, change: Callable[[str], tuple[str, int]]) -> int:
    try:
        text = _read_crontab(host)
    except FileNotFoundError:
        return 0
    changed, count = change(text)
    if count:  # (read by whoever could read it: some keep passwords in theirs, closed to others)
        _write_root_file(host.crontab, changed, stat.S_IMODE(host.crontab.stat().st_mode))
    return count


def _conf(path: Path) -> dict[str, str]:
    """BirdNET-Pi's settings, as simple KEY=value lines (quotes taken off)."""
    out = {}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return out
    for line in lines:
        key, sep, value = line.partition("=")
        if sep and re.fullmatch(r"[A-Z_][A-Z0-9_]*", key.strip()):
            out[key.strip()] = value.split("#", 1)[0].strip().strip("'\"")
    return out


def _recs_dir(conf: dict[str, str]) -> Path | None:
    """BirdNET-Pi's folder of recordings (RECS_DIR), as its settings say it; when they don't (an
    older birdnet.conf), where BirdNET-Pi keeps them: BirdSongs, in its user's home."""
    recs = conf.get("RECS_DIR", "")
    user = conf.get("BIRDNET_USER", "")
    home = os.path.expanduser(f"~{user}") if user else ""
    if not recs and home and not home.startswith("~"):
        recs = os.path.join(home, "BirdSongs")
    elif "$HOME" in recs or recs.startswith("~"):
        recs = recs.replace("$HOME", home) if "$HOME" in recs else os.path.expanduser(recs)
    return Path(recs) if recs else None


def recordings_waiting(host: Host) -> tuple[Path | None, int]:
    """Where BirdNET-Pi leaves what it records for analysing (StreamData), and how many wait there."""
    recs = _recs_dir(_conf(host.conf))
    if recs is None:
        return None, 0
    folder = recs / "StreamData"
    try:
        return folder, sum(1 for p in folder.glob("*.wav"))
    except OSError:
        return folder, 0


def tidying_carries_on(conf: dict[str, str]) -> bool:
    """Whether BirdNET-Pi's job that keeps its disk from filling is left running once Wrennie has
    taken over: yes, unless its owner set it never to delete recordings (Disk Management: Keep), in
    which case the job deletes nothing and would only stop BirdNET-Pi's services."""
    return conf.get("FULL_DISK", "").strip().lower() != "keep"


def _disk(path: Path) -> tuple[int, int]:
    return os.stat(path).st_dev, shutil.disk_usage(path).total


def room_to_keep(host: Host) -> float | None:
    """How much of the disk Wrennie keeps free once it has taken over, in GB, at most (None: as much
    as it does now). BirdNET-Pi's tidying, which carries on, deletes BirdNET-Pi's oldest recordings
    once the disk is PURGE_THRESHOLD % full. Beside BirdNET-Pi, Wrennie kept more than that free, so
    as never to push it there. Having taken over, Wrennie's own recordings are what fills the disk,
    and they must be let fill it that far, or nothing ever makes room for them: so Wrennie keeps
    free half of what BirdNET-Pi's tidying does (and never less than its setting takes)."""
    conf = _conf(host.conf)
    recs = _recs_dir(conf)
    if recs is None or not tidying_carries_on(conf):
        return None
    try:
        theirs, total = (host.disk or _disk)(recs)
        ours, _ = (host.disk or _disk)(host.data)
    except OSError:
        return None
    if theirs != ours:
        return None  # BirdNET-Pi's recordings are on another disk: nothing of its tidying is Wrennie's
    try:
        purge = int(conf.get("PURGE_THRESHOLD", "") or 95)
    except ValueError:
        purge = 95
    if not 1 <= purge <= 100:
        purge = 95  # (BirdNET-Pi's own default)
    return max(0.5, min(2.0, round(total * (100 - purge) / 100 / GB / 2, 1)))


def keep_free(data, gb: float, *, at_most: bool = False) -> dict:
    """Set how much of the disk the station keeps free (``storage.min_free_gb``); with ``at_most``,
    only when it keeps more than that now. Run as the station's own user: its settings are its
    files. Returns what it kept and what it keeps."""
    settings = data.load()
    was = settings.storage.min_free_gb
    now = min(500.0, max(0.5, round(gb, 1)))
    if at_most:
        now = min(was, now)
    if now != was:
        settings.storage.min_free_gb = now
        data.save(settings)
    return {"was": was, "now": now}


def choose(host: Host) -> str | None:
    """What Wrennie listens to when it takes over without anyone having chosen (the installer): what
    it has of its own, when it has any (None); else the microphone BirdNET-Pi recorded from
    (``pick``). Refused, before anything is changed, when there is neither."""
    own = _as_station(host, "sources", "--data", str(host.data), "--to", "own", "--check")
    if own.returncode == 0:
        return None
    conf = _conf(host.conf)
    cameras = [u for u in re.split(r"[,\s]+", conf.get("RTSP_STREAM", "")) if u]
    if cameras:
        raise Refused(
            f"BirdNET-Pi listens to {len(cameras)} camera stream{'s' if len(cameras) != 1 else ''}, not to a "
            "microphone, and Wrennie isn't listening to them yet (their addresses come over without their "
            "passwords). Add them in Wrennie (Settings → Listening), then switch over there: Settings → Advanced."
        )
    device = pick(conf, _cards(host.run))
    if device is None:
        raise Refused(
            "No microphone was found on this computer for Wrennie to listen to. Plug one in, then switch "
            "over in Wrennie: Settings → Advanced."
        )
    return device


def _linked(host: Host, unit: str) -> str | None:
    """Where a service is linked to from /etc/systemd/system, when it is (as BirdNET-Pi's own are,
    to its folder). None for one that isn't linked there, or is masked."""
    try:
        target = str(host.readlink(host.system / unit))
    except (OSError, ValueError):
        return None
    return target if target.startswith("/") and target != "/dev/null" else None


def _mask(host: Host, unit: str, state: dict) -> None:
    """Keep a service from being started, by a restart or by anyone: masked, with where it was
    linked written down when the link has to give way to the mask. (One with a file of its own in
    /etc/systemd/system can't be masked: it is turned off instead.)"""
    target = _linked(host, unit)  # (read first: the mask takes the link's place, however it is made)
    if _systemctl(host, "mask", unit).returncode == 0 or (
        target and _systemctl(host, "mask", "--force", unit).returncode == 0
    ):
        if target:
            state["links"][unit] = target
        state["masked"].append(unit)
    else:
        _systemctl(host, "disable", unit)
    _keep_state(host, state)  # (after each: a switch cut short still knows what it had masked)


def _unmask(host: Host, unit: str, target: object) -> None:
    """Take the mask off a service, and link it again where it was linked (``target``)."""
    _systemctl(host, "unmask", unit)
    if not isinstance(target, str) or not target.startswith("/") or not target.endswith(".service"):
        return
    try:
        host.readlink(host.system / unit)  # something is there again already: left as it is
    except FileNotFoundError:
        try:
            host.symlink(target, host.system / unit)
        except OSError:
            pass  # (enabling it, next, links it again as systemd itself would)
    except (OSError, ValueError):
        pass


def _state(host: Host) -> dict | None:
    try:
        state = json.loads(host.state.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return state if isinstance(state, dict) else None


def _keep_state(host: Host, state: dict) -> None:
    host.state.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(host.state.parent, 0o700)
    _write_root_file(host.state, json.dumps(state, indent=1), 0o600)


def _as_station(host: Host, *args: str, timeout: int = 120) -> subprocess.CompletedProcess:
    """Run this module as the station's own user, in its own group and the audio group as its
    service runs (its settings are its files, and the microphone is tried as the user who will
    listen to it)."""
    return host.run(
        [
            "runuser",
            "-u",
            host.user,
            "-g",
            host.user,
            "-G",
            "audio",
            "--",
            host.python,
            "-m",
            "wrennie.switch",
            *args,
        ],
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def _port_free(port: int) -> bool:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("0.0.0.0", port))
        except OSError:
            return False
    return True


def _must(host: Host, done: subprocess.CompletedProcess, what: str) -> None:
    if done.returncode != 0:
        raise Refused(f"{what} didn't work: {(done.stderr or done.stdout or '').strip()[-200:]}")


def _station_must(host: Host, what: str, *args: str) -> None:
    """Run this module as the station's user (``_as_station``); when it says no, say what it said
    (it says it in plain words)."""
    done = _as_station(host, *args)
    if done.returncode != 0:
        said = (done.stderr or "").strip().splitlines()
        raise Refused(said[-1] if said else f"{what} didn't work.")


def _running(state: dict) -> bool:
    """Whether the switch that left this note is still under way (its process is there)."""
    pid = state.get("pid")
    if not isinstance(pid, int) or pid <= 0 or pid == os.getpid():
        return False
    try:
        return b"wrennie.switch" in Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return False


def undo_unfinished(host: Host) -> bool:
    """Undo a switch that was cut short, from what it wrote down. Returns whether there was one."""
    state = _state(host)
    if state is None or state.get("switched") or not isinstance(state.get("units"), dict):
        return False
    if _running(state):
        raise Refused("Wrennie is taking over already: give it a few minutes.")
    _undo(host, state)
    return True


def _undo(host: Host, state: dict) -> None:
    """Put BirdNET-Pi back, and forget the note once nothing of what it says is still to be done
    (while the computer shuts down, say, little can be: the note is kept for next time)."""
    with _signals(heed=False):
        _, held = put_back(host, state)
        if not held:
            try:
                host.state.unlink()
            except OSError:
                pass


def over(host: Host, microphone: str | None) -> list[str]:
    """Switch over (see the module's notes). Returns what was done, in plain words; raises Refused
    with BirdNET-Pi put back as it was when it can't be done."""
    if (_state(host) or {}).get("switched"):
        raise Refused("Wrennie has already taken over from BirdNET-Pi.")
    if microphone is not None and not MICROPHONE.fullmatch(microphone):
        raise Refused("That isn't a microphone's name.")
    undo_unfinished(host)  # (before a service is looked at: how each stood is in that one's note)
    units = {u: s for u in birdnet_pi_units(host) if (s := standing(host, u)) is not None}
    if "birdnet_analysis.service" not in units:
        raise Refused("There's no BirdNET-Pi on this computer to take over from.")
    if not microphone:  # (before anything stops: Wrennie must have something of its own to listen to)
        _station_must(
            host,
            "Looking at what Wrennie listens to",
            "sources",
            "--data",
            str(host.data),
            "--to",
            "own",
            "--check",
        )
    _station_must(host, "Looking for BirdNET's files", "birdnet", "--data", str(host.data))
    original = None
    try:
        original = _read_crontab(host)
    except OSError:
        pass
    state = {"switched": False, "started_utc_ms": round(host.clock() * 1000), "units": units, "masked": []}
    state["pid"] = os.getpid()  # (so that another one started meanwhile leaves this one be)
    state["links"] = {}  # where a masked service was linked to in /etc/systemd/system, for going back
    state["crontab"] = original  # (only for someone mending things by hand: going back never writes it)
    _keep_state(host, state)
    try:
        with _signals(heed=True):
            done = _take_over(host, microphone, state, original)
            state["switched"] = True
            state["switched_utc_ms"] = round(host.clock() * 1000)
            _keep_state(host, state)
    except BaseException as exc:  # (whatever ends it, BirdNET-Pi is put back before anything else)
        _undo(host, state)
        if not isinstance(exc, (Refused, OSError, subprocess.SubprocessError, KeyboardInterrupt, Stopped)):
            raise
        said = "It was stopped" if isinstance(exc, KeyboardInterrupt) else str(exc).rstrip(".")
        raise Refused(f"{said[:1].upper()}{said[1:]}. BirdNET-Pi was put back as it was.") from exc
    return done


def _take_over(host: Host, microphone: str | None, state: dict, original: str | None) -> list[str]:
    """The steps themselves, each written down in ``state`` as it is done."""
    units = state["units"]
    done: list[str] = []
    for unit in LISTENING:
        if unit in units:
            _systemctl(host, "stop", unit)
    done.append("BirdNET-Pi stopped recording.")
    folder, waiting = recordings_waiting(host)
    deadline = host.clock() + DRAIN_S
    while waiting and host.clock() < deadline and standing(host, "birdnet_analysis.service")["active"]:
        host.sleep(2)
        folder, waiting = recordings_waiting(host)
    _systemctl(host, "stop", "birdnet_analysis.service")
    done.append(
        f"BirdNET-Pi was stopped with {waiting} recording{'s' if waiting != 1 else ''} still to analyze, "
        f"left in {folder}."
        if waiting
        else "BirdNET-Pi finished analyzing what it had recorded."
    )
    if microphone:
        # (Whatever held the microphone for BirdNET-Pi may take some seconds to let it go.)
        deadline = host.clock() + BUSY_S
        while True:
            tried = _as_station(host, "level", "--device", microphone, timeout=TRY_S + 60)
            try:
                heard = json.loads(tried.stdout or "{}")
            except ValueError:
                heard = {}
            if heard.get("ok") or "busy" not in str(heard.get("message", "")).lower():
                break
            if host.clock() >= deadline:
                break
            host.sleep(3)
        if not heard.get("ok"):
            raise Refused(heard.get("message") or "The microphone couldn't be tried.")
        if not heard.get("sound"):
            raise Refused(
                "The microphone gave no sound at all: check that it is plugged in and not muted, "
                "then try again."
            )
        done.append("The microphone was tried, and it hears.")
    _must(host, _systemctl(host, "stop", f"{host.service}.service"), "Stopping Wrennie")
    if microphone:
        _station_must(
            host,
            "Setting Wrennie to listen to the microphone",
            *("sources", "--data", str(host.data), "--to", "microphone", "--device", microphone),
        )
        done.append(f"Wrennie listens to the microphone now ({microphone}).")
    else:  # (its own streams, a camera's say: BirdNET-Pi's stream is turned off)
        _station_must(
            host,
            "Setting Wrennie to listen to its own streams",
            "sources",
            "--data",
            str(host.data),
            "--to",
            "own",
        )
        done.append("Wrennie listens to its own microphones and streams now.")
    keep = room_to_keep(host)
    if keep is not None:
        said = _as_station(host, "room", "--data", str(host.data), "--keep-free-gb", str(keep), "--at-most")
        try:
            kept = json.loads(said.stdout or "{}") if said.returncode == 0 else {}
        except ValueError:
            kept = {}
        if isinstance(kept, dict) and kept.get("was") != kept.get("now"):
            state["keep_free_gb"] = kept.get("was")  # for going back
            _keep_state(host, state)
            done.append(
                f"Wrennie keeps {kept.get('now')} GB of the disk free now (beside BirdNET-Pi it kept "
                f"{kept.get('was')} GB free)."
            )
    for unit in [*THE_REST, *(u for u in units if PHP.match(u))]:
        if unit in units:
            _systemctl(host, "stop", unit)
    for unit, stood in units.items():
        if stood["enabled"] == "masked":
            continue  # masked by its owner already: left so, and so it stays on going back
        _mask(host, unit, state)
    done.append("BirdNET-Pi's services are stopped, and kept from starting again.")
    tidying = tidying_carries_on(_conf(host.conf))
    paused = _crontab(host, lambda text: pause_jobs(text, keep_tidying=tidying))
    if paused:
        done.append(f"BirdNET-Pi's {paused} scheduled job{'s are' if paused != 1 else ' is'} paused.")
    if tidying and TIDYING in (original or ""):
        done.append(
            "BirdNET-Pi's tidying of its recordings carries on, so the disk doesn't fill: once it is as "
            "full as BirdNET-Pi's settings allow, its oldest recordings are deleted, as they always were "
            "(only the sound: every detection stays)."
        )
    port_free = host.port_free or _port_free
    if port_free(80):
        _write_root_file(host.drop_in, PORT_DROP_IN, 0o644)
        done.append("Wrennie answers on port 80 too, where BirdNET-Pi did.")
    else:
        done.append("Something else answers on port 80, so Wrennie stays on its own port only.")
    _systemctl(host, "daemon-reload")
    _must(host, _systemctl(host, "start", f"{host.service}.service"), "Starting Wrennie again")
    return done


# What a step can fail with that isn't a fault of this module's: a full disk, a program that isn't
# there or can't be run, one that never ends.
_FAILS = (OSError, subprocess.SubprocessError)


def put_back(host: Host, state: dict | None) -> tuple[list[str], list[str]]:
    """Go back to BirdNET-Pi as ``state`` says it stood (or, with no word of it, as BirdNET-Pi
    stands when it is installed: listening, analysing, serving its pages). A step that fails is
    said and left, and the rest is done all the same. Returns what was done, and what of
    BirdNET-Pi's is still held back."""
    done: list[str] = []
    held: list[str] = []

    def control(*args: str) -> bool:
        try:
            return _systemctl(host, *args).returncode == 0
        except _FAILS:
            return False

    def stands(unit: str) -> dict | None:
        try:
            return standing(host, unit)
        except _FAILS:
            return None

    control("stop", f"{host.service}.service")  # the microphone and port 80 are let go first
    try:
        switched = _as_station(host, "sources", "--data", str(host.data), "--to", "stream").returncode == 0
    except _FAILS:
        switched = False
    done.append(
        "Wrennie listens to BirdNET-Pi's live stream again."
        if switched
        else "Wrennie couldn't be set back to BirdNET-Pi's stream: choose it in Settings → Listening."
    )
    kept = (state or {}).get("keep_free_gb")
    if isinstance(kept, (int, float)) and not isinstance(kept, bool):
        # (As much of the disk free as it kept beside BirdNET-Pi, whose room that is again.)
        try:
            _as_station(host, "room", "--data", str(host.data), "--keep-free-gb", str(kept))
        except _FAILS:
            pass  # (Settings → Storage has it)
    try:
        host.drop_in.unlink()
        done.append("Wrennie answers on its own port only.")
    except FileNotFoundError:
        pass
    except OSError as exc:
        done.append(
            f"Wrennie couldn't be kept off port 80 ({exc.strerror or exc}): {host.drop_in} is still there."
        )
    try:
        host.drop_in.parent.rmdir()  # (the folder made for it, unless something else is kept there)
    except OSError:
        pass
    control("daemon-reload")
    try:
        resumed = _crontab(host, resume_jobs)
        if resumed:
            done.append(
                f"BirdNET-Pi's {resumed} scheduled job{'s are' if resumed != 1 else ' is'} running again."
            )
    except OSError as exc:
        held.append(f"its scheduled jobs in {host.crontab} ({exc.strerror or exc})")
    try:
        known = birdnet_pi_units(host)
    except _FAILS:  # (PHP's, named by its version, is the only one looked for)
        known = [*LISTENING, *ANALYSING, *THE_REST]
    if state and isinstance(state.get("units"), dict):
        # Only BirdNET-Pi's own services, whatever the note says. What Wrennie masked: the ones it
        # wrote down, and any other that is masked now and wasn't before (a switch cut short).
        units = {u: s for u, s in state["units"].items() if u in known and isinstance(s, dict)}
        noted = state.get("masked") or []
        masked = [
            u
            for u, stood in units.items()
            if stood.get("enabled") != "masked"
            and (u in noted or (stands(u) or {}).get("enabled") == "masked")
        ]
        links = state.get("links") if isinstance(state.get("links"), dict) else {}
    else:
        # No word of how they stood (going back by hand, after the note was lost): each is unmasked,
        # which leaves it starting at boot or not as it did before, and each that starts at boot is
        # started. One its owner had masked is unmasked too, but not started.
        masked = [u for u in known if (stands(u) or {}).get("enabled") == "masked"]
        for unit in masked:
            control("unmask", unit)
        units = {
            u: {"enabled": s["enabled"], "active": s["enabled"] == "enabled"}
            for u in known
            if (s := stands(u))
        }
        masked, links = [], {}
    for unit in masked:
        try:
            _unmask(host, unit, links.get(unit))
        except _FAILS:
            pass  # (looked at again below)
    if masked:
        control("daemon-reload")
    silent = []
    for unit in _start_order(list(units)):
        stood = units[unit]
        if stood.get("enabled") == "masked" and state:
            continue  # (its owner's own mask)
        if (stands(unit) or {}).get("enabled") == "masked":
            held.append(unit)
            continue
        if stood.get("enabled") == "enabled":
            control("enable", unit)
        if stood.get("active") and not control("start", unit):
            silent.append(unit)
    if silent:
        done.append(
            f"{', '.join(silent)} didn't start. Restarting the computer starts what starts with it: "
            "BirdNET-Pi's services are no longer held back."
        )
    if not held and not silent:
        done.append("BirdNET-Pi's services are as they were, and it listens again.")
    control("start", f"{host.service}.service")
    return done, held


def back(host: Host) -> list[str]:
    """Go back (see the module's notes). Refused, with the note of how things stood kept so that it
    can be asked for again, while something of BirdNET-Pi's is still held back."""
    state = _state(host)
    with _signals(heed=False):  # (stopped half way, neither app would listen)
        done, held = put_back(host, state)
        if not held:
            try:
                host.state.unlink()
            except OSError:
                pass  # (none was left; or it can't be deleted just now, and going back again is harmless)
    if held:
        raise Refused(
            f"Going back to BirdNET-Pi didn't finish: Wrennie still holds back {', '.join(held)}. "
            "Everything else was put back. Go back once more to finish it."
        )
    return done


def handle(request_file: Path, host: Host) -> int:
    """Read the request, remove it, do it, and leave word of how it went."""
    request = asroot.read_request(request_file)
    status: dict = {"at_utc_ms": round(host.clock() * 1000), "action": None, "ok": False, "steps": []}
    asked = request is not None and request.get("action") in ACTIONS
    if asked:
        # Word that it is under way, left before the request goes (so the app never sees neither):
        # Wrennie itself stops and starts while it is done.
        status["action"] = request["action"]
        asroot.leave_word(
            host.data / STATUS,
            {**status, "working": True, "switched": bool((_state(host) or {}).get("switched"))},
        )
    try:
        request_file.unlink(missing_ok=True)  # handled: the path unit mustn't start this again
    except OSError:
        pass
    if not asked:
        status["message"] = "The request couldn't be read."
    else:
        microphone = request.get("microphone")
        try:
            if request["action"] == "over":
                status["steps"] = over(host, microphone if isinstance(microphone, str) else None)
                status["message"] = "Wrennie has taken over from BirdNET-Pi."
            else:
                status["steps"] = back(host)
                status["message"] = "BirdNET-Pi is back, and Wrennie listens beside it again."
            status["ok"] = True
        except Refused as exc:
            status["message"] = str(exc)
        except Exception as exc:  # (whatever it was, the app is told: it waits for this word)
            traceback.print_exc()
            status["message"] = f"Something went wrong that wasn't expected: {type(exc).__name__}: {exc}"[
                :300
            ]
    status["switched"] = bool((_state(host) or {}).get("switched"))
    status = named_all(status, called(host))
    asroot.leave_word(host.data / STATUS, status)
    print(status["message"], file=sys.stdout if status["ok"] else sys.stderr)
    return 0  # handled either way: a refusal isn't the service failing (see wrennie/power.py)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="wrennie.switch", description="Switch over from the BirdNET-Pi beside Wrennie, or go back to it."
    )
    sub = parser.add_subparsers(dest="command")
    here = units.installed()  # (typed by hand with nothing said of where: the station its service runs)
    for name, text in (
        ("over", "switch over from BirdNET-Pi (as root)"),
        ("back", "go back to BirdNET-Pi (as root)"),
        ("status", "say whether Wrennie has taken over"),
        ("handle", "do what the app asked (as root, from wrennie-switch.service)"),
    ):
        p = sub.add_parser(name, help=text)
        p.add_argument("--data", default=here.get("data", "/var/lib/wrennie"))
        p.add_argument("--user", default=here.get("user", "wrennie"))
        p.add_argument("--service", default="wrennie")
        if name == "over":
            p.add_argument(
                "--microphone", help="the microphone Wrennie listens to, like plughw:CARD=Device,DEV=0"
            )
            p.add_argument(
                "--pick",
                action="store_true",
                help="choose it as the installer does: what Wrennie has of its own, else BirdNET-Pi's microphone",
            )
        if name == "handle":
            p.add_argument("--request", required=True)
    p = sub.add_parser("level", help="(the station's user) how much sound a microphone gives")
    p.add_argument("--device", required=True)
    p = sub.add_parser("birdnet", help="(the station's user) whether Wrennie has BirdNET to name birds with")
    p.add_argument("--data", required=True)
    p = sub.add_parser("sources", help="(the station's user) listen to the microphone or BirdNET-Pi's stream")
    p.add_argument("--data", required=True)
    p.add_argument("--to", choices=("microphone", "own", "stream"), required=True)
    p.add_argument("--device")
    p.add_argument("--check", action="store_true", help="only say whether it can be done")
    p = sub.add_parser("room", help="(the station's user) how much of the disk the station keeps free")
    p.add_argument("--data", required=True)
    p.add_argument("--keep-free-gb", type=float, required=True)
    p.add_argument("--at-most", action="store_true", help="only when it keeps more than that now")
    args = parser.parse_args(argv)
    if args.command == "level":
        print(json.dumps(level(args.device)))
        return 0
    if args.command == "birdnet":
        from .runtime import model_problem
        from .settings import DataDir

        data = DataDir(Path(args.data))
        problem = model_problem(data.load(), data)
        if problem is not None:
            print(
                f"{problem[1]} Without it Wrennie can't name a bird, so BirdNET-Pi goes on running the station.",
                file=sys.stderr,
            )
        return int(problem is not None)
    if args.command in ("sources", "room"):
        from .settings import DataDir

        if hasattr(os, "geteuid") and os.geteuid() == 0:
            print("Run this as the station's own user (its settings are its files).", file=sys.stderr)
            return 1
        os.umask(0o077)  # (as the station's service writes its files)
        try:
            if args.command == "room":
                print(
                    json.dumps(keep_free(DataDir(Path(args.data)), args.keep_free_gb, at_most=args.at_most))
                )
            else:
                print(listen_to(DataDir(Path(args.data)), args.to, args.device, check=args.check))
        except (Refused, ValueError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
        return 0
    if args.command is None:
        parser.print_help()
        return 1
    host = Host(data=Path(args.data), user=args.user, service=args.service)
    if args.command == "status":
        state = _state(host)
        said = (
            "Wrennie has taken over from BirdNET-Pi."
            if (state or {}).get("switched")
            else "BirdNET-Pi runs as it did."
        )
        print(named(said, called(host)))
        return 0
    if hasattr(os, "geteuid") and os.geteuid() != 0:
        print("Run this as root (sudo).", file=sys.stderr)
        return 1
    if args.command == "handle":
        return handle(Path(args.request), host)
    try:
        if args.command == "over":
            microphone = args.microphone
            if args.pick and not microphone and not (_state(host) or {}).get("switched"):
                undo_unfinished(host)  # (what Wrennie listens to is chosen by how things stood before it)
                microphone = choose(host)
            steps = over(host, microphone)
        else:
            steps = back(host)
    except Refused as exc:
        print(named(str(exc), called(host)), file=sys.stderr)
        return 1
    steps = named_all(steps, called(host))
    print("\n".join(steps))
    asroot.leave_word(
        host.data / STATUS,
        {
            "at_utc_ms": round(host.clock() * 1000),
            "action": args.command,
            "ok": True,
            "steps": steps,
            "message": "Done from the computer itself.",
            "switched": bool((_state(host) or {}).get("switched")),
        },
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
