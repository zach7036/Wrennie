"""Looking after the station: what the computer says of itself, the check-up, logs, pausing and
restarting listening, one side of a stereo microphone, the root helper and the units it runs
under, starting over, and the look for a newer version. Everything outside the station (the
kernel's files, systemctl, GitHub) is a stand-in here."""

from __future__ import annotations

import datetime as dt
import io
import json
import logging
import os
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import zipfile

import numpy as np
import pytest

import wrennie.runtime
from tests.conftest import RATE, signed_in
from tests.test_engine import Endless
from tests.test_notify import NOW, TODAY, TZ, Station, at, day
from wrennie import (
    __version__,
    asroot,
    checkup,
    logs,
    power,
    releases,
    runtime,
    startover,
    system,
    units,
    update,
)
from wrennie.api import create_app
from wrennie.api.livefeed import sse_messages
from wrennie.audio.sources import ProcessSource
from wrennie.clips import ClipStore
from wrennie.config import SecretStore, SettingsStore
from wrennie.engine import RESTART_KEY
from wrennie.jobs import tasks
from wrennie.notify import delivery
from wrennie.notify.targets import Targets
from wrennie.runtime import beside_birdnet_pi, birdnet_pi_stream, build_engine, live_sources, not_listening
from wrennie.settings import Detection, FrontPage, Pause, Settings, Source
from wrennie.store import Repository, connect
from wrennie.timeutil import local_stamp

DAY_MS = 24 * 3600 * 1000

CARDINAL = ("Cardinalis cardinalis", "Northern Cardinal")
WREN = ("Thryothorus ludovicianus", "Carolina Wren")


# -- what the computer says of itself --------------------------------------------------------------


def _pi(root) -> None:
    """The kernel's files as a Raspberry Pi has them."""
    for name, text in {
        "proc/loadavg": "0.52 0.41 0.30 1/312 4242\n",
        "proc/meminfo": "MemTotal:        3884432 kB\nMemFree:          210000 kB\nMemAvailable:    2512000 kB\n",
        "proc/uptime": "372812.55 1400000.00\n",
        "proc/device-tree/model": "Raspberry Pi 4 Model B Rev 1.4\x00",
        "sys/class/thermal/thermal_zone0/temp": "48312\n",
        "sys/class/hwmon/hwmon0/device/get_throttled": "0x50005\n",
        "etc/os-release": 'NAME="Debian"\nPRETTY_NAME="Debian GNU/Linux 12 (bookworm)"\n',
        "run/systemd/timesync/synchronized": "",
    }.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _tools(clock: str = "yes"):
    """Stand-ins for the two tools asked: ``ip`` for the addresses, ``timedatectl`` for the clock."""

    def run(command, **_kwargs):
        if command[0] == "ip":
            links = [
                {"ifname": "lo", "addr_info": [{"local": "127.0.0.1", "scope": "host"}]},
                {"ifname": "wlan0", "addr_info": [{"local": "192.168.1.42", "scope": "global"}]},
                {"ifname": "tailscale0", "addr_info": [{"local": "100.101.102.103", "scope": "global"}]},
            ]
            return subprocess.CompletedProcess(command, 0, json.dumps(links), "")
        if command[0] == "timedatectl":
            return subprocess.CompletedProcess(command, 0, clock + "\n", "")
        raise FileNotFoundError(command[0])

    return run


def test_what_the_computer_says_of_itself(tmp_path):
    _pi(tmp_path)
    details = system.info(tmp_path, _tools())
    assert details["machine"] == "Raspberry Pi 4 Model B Rev 1.4"
    assert details["os"] == "Debian GNU/Linux 12 (bookworm)" and details["wrennie"] == __version__
    assert details["load"] == [0.52, 0.41, 0.30] and details["uptime_s"] == 372812.55
    assert details["memory"] == {"total_bytes": 3884432 * 1024, "available_bytes": 2512000 * 1024}
    assert details["temperature_c"] == 48.3
    # The firmware's number: the supply sagging and the Pi slowed down, now and since it started.
    assert details["power"] == {
        "now": ["under_voltage", "throttled"],
        "since_start": ["under_voltage", "throttled"],
    }
    assert details["addresses"] == [
        {"interface": "wlan0", "address": "192.168.1.42"},
        {"interface": "tailscale0", "address": "100.101.102.103"},
    ]
    assert details["clock"]["synced"] is True
    text = system.version_text(details, 12, "BirdNET 2.4")
    assert (
        text.splitlines()[0] == f"Wrennie {__version__}"
        and "Raspberry Pi 4" in text
        and "Database format 12" in text
    )

    # Where a phone at home finds the station: at the address the app was just asked at, or else the first
    # on a network at home (never a VPN's, or one that only this computer has).
    for served, found in (
        (("192.168.1.7", 8390), "http://192.168.1.7:8390"),
        (("::ffff:10.0.0.5", 80), "http://10.0.0.5"),
        (("127.0.0.1", 8390), "http://192.168.1.42:8390"),
        (("fe80::1", 8390), "http://192.168.1.42:8390"),
        (("100.101.102.103", 80), "http://192.168.1.42"),
        (("testserver", 80), "http://192.168.1.42"),
        (None, "http://192.168.1.42"),
    ):
        assert system.home_url(served, _tools()) == found
    nowhere = subprocess.CompletedProcess(
        (), 0, '[{"ifname": "docker0", "addr_info": [{"local": "172.17.0.1"}]}]'
    )
    assert system.home_url(("127.0.0.1", 8390), lambda *_, **__: nowhere) is None

    # Not synced by the network: the tool says so. A power supply that only sagged earlier.
    (tmp_path / "run/systemd/timesync/synchronized").unlink()
    assert system.clock_synced(tmp_path, _tools("no")) is False
    (tmp_path / "sys/class/hwmon/hwmon0/device/get_throttled").write_text("0x50000")
    assert system.throttled(tmp_path) == {"now": [], "since_start": ["under_voltage", "throttled"]}

    # A computer with none of it (a laptop trying Wrennie out): each answer is "no telling".
    bare = tmp_path / "bare"
    bare.mkdir()
    nothing = system.info(bare, _tools())
    for key in ("machine", "memory", "temperature_c", "power", "uptime_s"):
        assert nothing[key] is None, key
    assert system.clock_synced(bare, _tools()) is None
    (bare / "sys/class/thermal/thermal_zone0").mkdir(parents=True)
    (bare / "sys/class/thermal/thermal_zone0/temp").write_text("nonsense")
    assert system.temperature(bare) is None


# -- logs ------------------------------------------------------------------------------------------


def test_logs_are_kept_for_the_app_and_never_hold_a_password(tmp_path):
    logs.setup()
    log = logging.getLogger("wrennie.test-logs")
    try:
        logs.keep_in(tmp_path / "logs")
        log.info("listening on Yard")
        log.warning("Roof: could not open rtsp://camera:hunter2@roof.local/audio (retrying)")
        log.debug("a window scored in 41 ms")  # not written: detailed logs are off
        lines = logs.RING.tail(contains="wrennie.test-logs")
        assert [line["level"] for line in lines[-2:]] == ["info", "warning"]
        assert "hunter2" not in lines[-1]["text"] and "rtsp://***@roof.local/…" in lines[-1]["text"]
        assert [line["text"] for line in logs.RING.tail(level="warning", contains="roof")] == [
            lines[-1]["text"]
        ]
        assert logs.RING.tail(contains="nothing says this") == []
        assert len(logs.RING.tail(contains="wrennie.test-logs", limit=1)) == 1

        logs.set_detailed(True)
        assert logs.detailed()
        log.debug("a window scored in 41 ms")
        assert logs.RING.tail(level="debug", contains="scored")[-1]["level"] == "debug"

        # What an error says, and the lines it happened on, are kept without an address's password too.
        try:
            raise OSError("no answer from rtsp://10.0.0.9/user=admin&password=hunter2/1")
        except OSError:
            log.exception("the stream stopped")
        assert "hunter2" not in logs.RING.tail(contains="stream stopped")[-1]["text"]

        kept = logs.text(tmp_path / "logs")
        assert "no answer from rtsp://10.0.0.9/…" in kept
        assert "listening on Yard" in kept and "hunter2" not in kept and "a window scored" in kept
        assert [p.name for p in logs.files(tmp_path / "logs")] == ["wrennie.log"]
    finally:
        logs.set_detailed(False)
        logs.keep_in(tmp_path / "elsewhere")  # let go of the file, so the folder can be removed
        logging.getLogger().removeHandler(logs._file)
        logs._file.close()
        logs._file = None


# -- listening: paused, resumed, restarted, and one side of a stereo input ---------------------------


def test_what_a_station_is_told_to_listen_to():
    assert Pause(until_utc_ms=NOW + 1).active(NOW) and not Pause(until_utc_ms=NOW).active(NOW)
    assert Pause().active(NOW)  # until someone starts it again
    fresh = Settings()
    assert not_listening(fresh, NOW) is None
    assert [s.name for s in live_sources(fresh, RATE)] == ["Microphone"]  # the default, where none was set up
    yard = Source(name="Yard", kind="alsa", device="plughw:1,0", channel="left")
    roof = Source(name="Roof", kind="stream", url="rtsp://roof.local/audio", enabled=False)
    both = Settings(sources=[yard, roof])
    assert [s.name for s in live_sources(both, RATE)] == ["Yard"]
    # Every one turned off: nothing listens (no falling back to a microphone nobody chose).
    off = Settings(sources=[yard.model_copy(update={"enabled": False}), roof])
    assert not_listening(off, NOW) == "sources" and live_sources(off, RATE) == []
    paused = both.model_copy(update={"pause": Pause(until_utc_ms=NOW + 60_000)})
    assert not_listening(paused, NOW) == "pause" and live_sources(paused, RATE, now_ms=NOW) == []
    assert (
        not_listening(paused, NOW + 60_000) is None
        and len(live_sources(paused, RATE, now_ms=NOW + 60_000)) == 1
    )
    with pytest.raises(ValueError):
        Source(name="Yard", kind="alsa", channel="middle")

    # One side of a stereo input: both are recorded, and that one kept.
    left = live_sources(both, RATE)[0]
    assert left.command[left.command.index("-c") + 1] == "2" and (left.channels, left.pick) == (2, 0)
    mixed = ProcessSource.alsa("Yard", "default", RATE)
    assert mixed.command[mixed.command.index("-c") + 1] == "1" and mixed.channels == 1
    right = ProcessSource.stream("Roof", "rtsp://roof.local/audio", RATE, "right")
    assert right.command[right.command.index("-af") + 1] == "pan=mono|c0=c1" and right.channels == 1
    assert "-af" not in ProcessSource.stream("Roof", "rtsp://roof.local/audio", RATE).command
    assert (
        left.settings_key
        != live_sources(Settings(sources=[yard.model_copy(update={"channel": "mix"})]), RATE)[0].settings_key
    )


def test_beside_a_birdnet_pi_its_microphone_is_never_taken(tmp_path, monkeypatch):
    fresh = Settings()
    # On its own, a station where nothing was ever set up listens to the default microphone; beside a
    # BirdNET-Pi that microphone is BirdNET-Pi's, so nothing is listened to, and that is said.
    assert [s.name for s in live_sources(fresh, RATE, beside=False)] == ["Microphone"]
    assert not_listening(fresh, NOW, beside=True) == "none"
    assert live_sources(fresh, RATE, beside=True) == []
    # Beside one is as the service is told: where BirdNET-Pi's folder is (the installer's unit says).
    monkeypatch.delenv("WRENNIE_BIRDNET_PI", raising=False)
    assert not beside_birdnet_pi() and not_listening(fresh, NOW) is None
    monkeypatch.setenv("WRENNIE_BIRDNET_PI", str(tmp_path / "BirdNET-Pi"))  # (there or not: named is enough)
    assert beside_birdnet_pi() and not_listening(fresh, NOW) == "none" and live_sources(fresh, RATE) == []
    # Its live stream, or a microphone someone set up, is listened to as on any station.
    theirs = Source(name="BirdNET-Pi", kind="stream", url="http://127.0.0.1:8000/stream")
    assert [s.name for s in live_sources(Settings(sources=[theirs]), RATE)] == ["BirdNET-Pi"]
    yard = Source(name="Yard", kind="alsa", device="plughw:1,0")
    assert [s.name for s in live_sources(Settings(sources=[yard]), RATE)] == ["Yard"]

    # Which stream is a BirdNET-Pi's on this computer.
    through_caddy = theirs.model_copy(update={"url": "http://localhost/stream/"})
    assert birdnet_pi_stream(theirs) and birdnet_pi_stream(through_caddy)
    assert not birdnet_pi_stream(theirs.model_copy(update={"url": "http://192.168.1.9:8000/stream"}))
    assert not birdnet_pi_stream(Source(name="Roof", kind="stream", url="rtsp://roof.local/audio"))
    assert not birdnet_pi_stream(yard)
    # The microphone in its place: the stream is kept, turned off; the microphone set up is turned on,
    # or the default one added.
    roof = Source(name="Roof", kind="stream", url="rtsp://roof.local/audio")
    swapped = Settings.model_validate({"sources": runtime.with_microphone(Settings(sources=[theirs, roof]))})
    assert [(s.name, s.kind, s.enabled) for s in swapped.sources] == [
        ("BirdNET-Pi", "stream", False),
        ("Roof", "stream", True),
        ("Microphone", "alsa", True),
    ]
    off = yard.model_copy(update={"enabled": False})
    again = Settings.model_validate({"sources": runtime.with_microphone(Settings(sources=[theirs, off]))})
    assert [(s.name, s.enabled) for s in again.sources] == [("BirdNET-Pi", False), ("Yard", True)]


def test_whether_another_program_records_from_the_microphone(tmp_path):
    # A stand-in for the kernel's list of what runs: BirdNET-Pi's arecord, and something else.
    for pid, name in (("812", "arecord"), ("990", "python3")):
        (tmp_path / "proc" / pid).mkdir(parents=True)
        (tmp_path / "proc" / pid / "comm").write_text(name + "\n", encoding="utf-8")
    (tmp_path / "proc" / "self").mkdir()
    owner = (tmp_path / "proc" / "812").stat().st_uid
    assert system.others_recording(tmp_path, me=owner + 1)  # another user's arecord: BirdNET-Pi records
    assert not system.others_recording(tmp_path, me=owner)  # Wrennie's own capture doesn't count
    (tmp_path / "proc" / "812" / "comm").write_text("ffmpeg\n", encoding="utf-8")
    assert not system.others_recording(tmp_path, me=owner + 1)
    assert not system.others_recording(tmp_path / "nowhere")  # a computer that doesn't say


def test_one_side_of_a_stereo_microphone():
    # A stand-in for arecord: a second of stereo, the left silent and the right at half scale.
    script = (
        "import sys, struct; "
        "sys.stdout.buffer.write(struct.pack('<' + 'hh' * 4800, *([0, 16384] * 4800))); sys.stdout.flush()"
    )
    for pick, expected in ((0, 0.0), (1, 0.5)):
        source = ProcessSource("Yard", [sys.executable, "-c", script], 4800)
        source.channels, source.pick = 2, pick
        source.open()
        try:
            samples = source.read(4800)
        finally:
            source.close()
        assert samples.dtype == np.float32 and len(samples) == 4800
        assert np.allclose(samples, expected)


def _wait(done, seconds: float = 8.0) -> bool:
    deadline = time.monotonic() + seconds
    while not done() and time.monotonic() < deadline:
        time.sleep(0.05)
    return done()


def test_listening_pauses_resumes_and_restarts_while_the_station_runs(repo, data, monkeypatch):
    data.save(Settings(detection=Detection(model="fake"), sources=[Source(name="Yard", kind="alsa")]))
    store = SettingsStore(data)
    monkeypatch.setattr(
        wrennie.runtime,
        "live_sources",
        lambda settings, rate, secrets=None, now_ms=None: (
            []
            if not_listening(settings, now_ms)
            else [Endless(s.name, key=(s.kind, s.device)) for s in settings.sources if s.enabled]
        ),
    )
    engine = build_engine(store.current(), data, repo)
    stop = threading.Event()
    worker = threading.Thread(
        target=engine.run_live,
        args=([Endless("Yard", key=("alsa", "default"))], stop),
        kwargs={"heartbeat_seconds": 0.2},
    )
    worker.start()

    watching = connect(data.db_path)  # (a connection of the test's own: the engine's is in use on its thread)

    def said() -> dict:
        return json.loads(Repository(watching).get_meta("engine.status") or "{}")

    try:
        assert _wait(lambda: said().get("running") and len(said()["sources"]) == 1)
        first = engine._streams[0]
        assert said()["paused"] is None

        # Paused from the app: the microphone is let go within a couple of seconds, and the engine says so.
        until = round(time.time() * 1000) + 3_600_000
        store.set(pause={"until_utc_ms": until})
        assert _wait(lambda: not engine._streams)
        assert first.source.closed and first.stop.is_set()
        assert _wait(lambda: (said().get("paused") or {}).get("by") == "pause")
        assert said()["paused"]["until_utc_ms"] == until and said()["running"] is True

        # Resumed: listening again, on a fresh capture.
        store.set(pause=None)
        assert _wait(lambda: len(engine._streams) == 1 and said().get("paused") is None)
        second = engine._streams[0]
        assert second is not first

        # A pause that runs out ends by itself, without anyone saving anything.
        store.set(pause={"until_utc_ms": round(time.time() * 1000) + 2500})
        assert _wait(lambda: not engine._streams)
        assert _wait(lambda: len(engine._streams) == 1, 10)

        # "Restart listening": every source is started afresh.
        third = engine._streams[0]
        app = connect(data.db_path)  # as the app does: another connection

        Repository(app).bump_meta(RESTART_KEY)
        app.close()
        assert _wait(lambda: len(engine._streams) == 1 and engine._streams[0] is not third)
        assert third.source.closed

        # Every source turned off is a way of not listening too.
        body = {k: v for k, v in store.current().model_dump(mode="json").items() if k != "revision"}
        body["sources"][0]["enabled"] = False
        store.update(body, store.current().revision)
        assert _wait(lambda: not engine._streams and (said().get("paused") or {}).get("by") == "sources")
    finally:
        stop.set()
        worker.join(timeout=15)
        watching.close()


def test_beside_a_birdnet_pi_with_nothing_set_up_the_station_listens_to_nothing(repo, data, monkeypatch):
    monkeypatch.setenv("WRENNIE_BIRDNET_PI", str(data.root / "BirdNET-Pi"))
    data.save(Settings(detection=Detection(model="fake")))
    engine = build_engine(data.load(), data, repo)
    sources = live_sources(data.load(), RATE)
    assert sources == []  # not the default microphone: that one is BirdNET-Pi's
    stop = threading.Event()
    worker = threading.Thread(target=engine.run_live, args=(sources, stop), kwargs={"heartbeat_seconds": 0.2})
    worker.start()

    watching = connect(data.db_path)  # (a connection of the test's own: the engine's is in use on its thread)

    def said() -> dict:
        return json.loads(Repository(watching).get_meta("engine.status") or "{}")

    try:
        assert _wait(lambda: said().get("running") and (said().get("paused") or {}).get("by") == "none")
        assert not engine._streams and said()["sources"] == []
    finally:
        stop.set()
        worker.join(timeout=15)
        watching.close()


# -- the root helper, and the units it runs under -----------------------------------------------------


class Root:
    """Records what the helper asks of the system; says whether the clock is kept by the network."""

    def __init__(self, synced: bool = False, fail: str | None = None) -> None:
        self.commands: list[list[str]] = []
        self.synced, self.fail = synced, fail

    def __call__(self, command, **_kwargs):
        self.commands.append(list(command))
        if command[0] == "timedatectl":
            return subprocess.CompletedProcess(command, 0, "yes\n" if self.synced else "no\n", "")
        if self.fail and command[0] == self.fail:
            return subprocess.CompletedProcess(command, 1, "", "Operation not permitted")
        return subprocess.CompletedProcess(command, 0, "", "")


def test_the_helper_does_only_what_is_listed(tmp_path, monkeypatch):
    monkeypatch.setattr(power.shutil, "which", lambda name: None)  # no clock chip to write to
    request = tmp_path / power.REQUEST

    def asked(action, root, **details):
        power.ask(tmp_path, action, **details)
        assert json.loads(request.read_text())["action"] == action
        power.handle(request, tmp_path, run=root)
        assert not request.exists()  # removed, so it is never done twice
        return power.last(tmp_path)

    for action, command in (
        ("restart", ["systemctl", "restart", "wrennie"]),
        ("reboot", ["systemctl", "reboot"]),
        ("shutdown", ["systemctl", "poweroff"]),
    ):
        root = Root()
        status = asked(action, root)
        assert root.commands == [command] and status["ok"] and status["action"] == action

    # The clock is set to the time given, but only when the computer isn't keeping it itself.
    moment = 1_790_000_000_000
    root = Root(synced=False)
    assert asked("clock", root, utc_ms=moment)["ok"]
    assert root.commands[-1] == ["date", "-u", "-s", f"@{moment // 1000}"]
    root = Root(synced=True)
    refused = asked("clock", root, utc_ms=moment)
    assert not refused["ok"] and "already set automatically" in refused["message"]
    assert not any(c[0] == "date" for c in root.commands)
    for odd in (5, moment * 10, "noon", True, None):
        root = Root()
        assert not asked("clock", root, utc_ms=odd)["ok"] and not any(c[0] == "date" for c in root.commands)

    # Anything else is refused, whatever the request says; so is a request that can't be read.
    with pytest.raises(power.Refused):
        power.ask(tmp_path, "format the card")
    root = Root()
    request.write_text(json.dumps({"action": "systemctl", "args": ["stop", "ssh"]}))
    assert power.handle(request, tmp_path, run=root) == 0  # handled: refusing isn't the service failing
    assert root.commands == [] and not power.last(tmp_path)["ok"] and not request.exists()
    request.write_text("{not json")
    power.handle(request, tmp_path, run=root)
    assert root.commands == [] and power.last(tmp_path)["message"] == "The request couldn't be read."
    root = Root(fail="systemctl")
    assert not asked("restart", root)["ok"] and "didn't work" in power.last(tmp_path)["message"]

    # Only a station set up by the installer, with the helper in place, can be asked.
    monkeypatch.delenv("WRENNIE_INSTALL_ROOT", raising=False)
    assert power.available() is False


def _leftovers(folder) -> list[str]:
    return [p.name for p in folder.iterdir() if p.name.endswith(".new")]


def test_root_reads_and_writes_in_the_stations_folder_with_care(tmp_path):
    # A request is a small ordinary file holding one JSON object: nothing else is read as one.
    request = tmp_path / power.REQUEST
    request.write_text(json.dumps({"action": "restart"}))
    assert asroot.read_request(request) == {"action": "restart"}
    request.write_text(json.dumps(["restart"]))
    assert asroot.read_request(request) is None
    request.write_text(json.dumps({"action": "restart", "padding": "x" * asroot.MAX_REQUEST}))
    assert asroot.read_request(request) is None
    request.unlink()
    assert asroot.read_request(request) is None
    request.mkdir()  # a folder where the request should be: not one, and nothing is run
    assert asroot.read_request(request) is None
    root = Root()
    assert power.handle(request, tmp_path, run=root) == 0 and root.commands == []
    assert power.last(tmp_path)["message"] == "The request couldn't be read."
    request.rmdir()

    # Word of how it went is put in place whole, over whatever was there, leaving nothing behind.
    status = tmp_path / power.STATUS
    assert asroot.leave_word(status, {"ok": True}) and json.loads(status.read_text()) == {"ok": True}
    assert asroot.leave_word(status, {"ok": False}) and json.loads(status.read_text()) == {"ok": False}
    (tmp_path / "taken").mkdir()
    assert asroot.leave_word(tmp_path / "taken", {"ok": True}) is False  # a folder there: left alone
    assert _leftovers(tmp_path) == []


@pytest.mark.skipif(os.name == "nt", reason="the helpers run on Linux (links need admin on Windows)")
def test_a_link_left_in_the_stations_folder_is_never_followed(tmp_path):
    elsewhere = tmp_path / "etc" / "shadow"  # something only root may touch
    elsewhere.parent.mkdir()
    elsewhere.write_text(json.dumps({"action": "reboot"}))
    before = elsewhere.read_text()
    station = tmp_path / "station"
    station.mkdir()
    request, status = station / power.REQUEST, station / power.STATUS

    # A link where the request should be isn't read, whatever it points at: it is only removed.
    request.symlink_to(elsewhere)
    root = Root()
    power.handle(request, station, run=root)
    assert root.commands == [] and not request.is_symlink() and elsewhere.read_text() == before
    # A link where the word goes is replaced by the word: what it pointed at is untouched.
    status.unlink()
    status.symlink_to(elsewhere)
    power.ask(station, "restart")
    power.handle(request, station, run=root)
    assert root.commands == [["systemctl", "restart", "wrennie"]] and power.last(station)["ok"]
    assert not status.is_symlink() and elsewhere.read_text() == before
    # A pipe in place of the request doesn't hold the helper up.
    os.mkfifo(request)
    assert asroot.read_request(request) is None
    request.unlink()

    # The updater leaves its word the same way.
    layout = update.Layout(root=tmp_path / "opt", data=station)
    layout.status_file.symlink_to(elsewhere)
    update._status(layout, state="failed", error="no")
    assert not layout.status_file.is_symlink() and elsewhere.read_text() == before
    assert json.loads(layout.status_file.read_text())["state"] == "failed"
    assert _leftovers(station) == []


def test_the_units_come_with_the_code(tmp_path, capsys):
    values = {"root": "/opt/wrennie", "data": "/var/lib/wrennie", "port": 8391, "user": "birds"}
    for name in units.NAMES:
        text = units.render(name, **values)
        assert "@" not in text.replace("@ROOT@", ""), name  # nothing left to fill in
        assert "[Unit]" in text
    service = units.render("wrennie.service", **values)
    assert (
        "User=birds" in service and "--port 8391" in service and "ReadWritePaths=/var/lib/wrennie" in service
    )
    helper = units.render("wrennie-power.service", **values)
    assert "-m wrennie.power --request /var/lib/wrennie/power-request" in helper
    assert "PathExists=/var/lib/wrennie/power-request" in units.render("wrennie-power.path", **values)
    # And the one that takes BirdNET-Pi's place, or gives it back: asked the same way.
    helper = units.render("wrennie-switch.service", **values)
    assert (
        "-m wrennie.switch handle --request /var/lib/wrennie/switch-request --data /var/lib/wrennie" in helper
    )
    assert "--user birds --service wrennie" in helper  # (the station's own user tries the microphone)
    assert "PathExists=/var/lib/wrennie/switch-request" in units.render("wrennie-switch.path", **values)

    ran: list[list[str]] = []
    changed = units.install(tmp_path, run=lambda command, **_k: ran.append(command), **values)
    assert sorted(changed) == sorted(units.NAMES) and sorted(p.name for p in tmp_path.iterdir()) == sorted(
        units.NAMES
    )
    assert ran == [
        ["systemctl", "daemon-reload"],
        ["systemctl", "enable", "--now", "wrennie-update.path", "wrennie-power.path", "wrennie-switch.path"],
    ]
    # What is installed says which folders, port and user the station runs with: an update keeps them.
    assert units.installed(tmp_path) == values
    assert units.install(tmp_path, run=None, **values) == []  # nothing changed, nothing rewritten
    assert units.main(["install", "--folder", str(tmp_path), "--files-only", "--port", "8400"]) == 0
    assert "wrennie.service" in capsys.readouterr().out and units.installed(tmp_path)["port"] == 8400
    assert units.installed(tmp_path)["user"] == "birds"  # what wasn't given stays as it was
    assert units.installed(tmp_path / "nowhere") == {}


# -- the check-up ----------------------------------------------------------------------------------

PI = {
    "clock": {"synced": True},
    "temperature_c": 48.0,
    "power": {"now": [], "since_start": []},
    "memory": {"total_bytes": 4 * 1024**3, "available_bytes": 2 * 1024**3},
}


def _engine_says(s: Station, **status) -> None:
    said = {"started_utc_ms": NOW - 3_600_000, "updated_utc_ms": NOW - 5_000, "running": True, "sources": []}
    s.repo.set_meta("engine.status", json.dumps({**said, **status}))


def _checked(s: Station, details=None, **how) -> dict:
    result = checkup.run(s.con, s.data, s.data.load(), now_ms=NOW, tz=TZ, details=details or PI, **how)
    return {i["key"]: i for i in result["items"]} | {"_": result}


def _disk(free_gb: float):
    return lambda _path: type("Usage", (), {"total": 64 * 1024**3, "free": int(free_gb * 1024**3)})()


def test_the_check_up_says_what_is_wrong_and_what_to_do(tmp_path, monkeypatch):
    s = Station(tmp_path)
    s.data.save(s.data.load().model_copy(update={"detection": Detection(model="fake")}))
    s.heard(*CARDINAL, at(TODAY, "07:00"))
    monkeypatch.setattr(checkup.shutil, "disk_usage", _disk(40))
    # As while Wrennie runs: something holds the lease on the station's background work.
    s.repo.set_meta("jobs.leader", json.dumps({"owner": "test", "pid": 1, "expires_utc_ms": NOW + 30_000}))

    # A station that has never listened: nothing is wrong, most things are simply not in use.
    idle = _checked(s)
    assert idle["listening"]["state"] == "off" and idle["listening"]["fix"] is None
    assert idle["last-bird"]["text"].startswith("Northern Cardinal, at {{t|07:00}}")
    assert idle["place"]["state"] == "ok" and idle["alerts"]["state"] == "off"
    # The weather record is on as a station comes, and this one's first look-up is still to come.
    assert idle["weather"]["text"] == "Not fetched yet." and idle["weather"]["fix"]["name"] == "weather"
    s.data.save(s.data.load().model_copy(update={"weather": False}))
    off = _checked(s)["weather"]
    assert off["state"] == "off" and off["link"]["label"] == "Turn it on"
    assert idle["backup"]["state"] == "look" and idle["backup"]["fix"] == {
        "name": "backup",
        "label": "Back up now",
    }
    assert idle["clock"]["state"] == "ok" and idle["temperature"]["text"] == "The processor is at {{c|48.0}}."
    # Sizes as the app writes them everywhere (a GB is a thousand MB), in the reader's numbers.
    assert idle["memory"]["text"] == "{{n|2.1}} GB free of {{n|4.3}} GB."
    assert idle["disk"]["text"] == "{{n|42.9}} GB free (38% used)."
    # Never started isn't a fault, and isn't "working": the one line says so, as the Station page does.
    assert checkup.summary(idle["_"]).startswith("Not listening yet, with")

    # Just started, so its microphone isn't up yet: on its way, and nothing to see to.
    yard = {"name": "Yard", "kind": "alsa", "state": "running", "restarts": 0, "dropped_seconds": 0}
    _engine_says(s, sources=[{**yard, "state": "starting"}])
    began = _checked(s)
    assert began["listening"]["text"] == "The microphone is starting. Wrennie will be listening in a moment."
    assert began["listening"]["state"] == began["source:Yard"]["state"] == "ok"
    assert began["source:Yard"]["text"] == "This microphone is starting." and not began["source:Yard"]["fix"]
    _engine_says(s, sources=[{**yard, "kind": "stream", "state": "starting"}])
    assert _checked(s)["listening"]["text"].startswith("The stream is starting.")
    _engine_says(s, sources=[yard, {**yard, "name": "Pond", "state": "starting"}])
    assert _checked(s)["listening"]["text"] == "The station is listening."  # (one is enough)

    # Listening, with one microphone capturing and a stream that keeps failing.
    roof = {
        "name": "Roof",
        "kind": "stream",
        "state": "error",
        "message": "Connection refused",
        "restarts": 7,
    }
    _engine_says(s, sources=[yard, roof])
    listening = _checked(s)
    assert listening["listening"]["state"] == "ok" and listening["source:Yard"]["state"] == "ok"
    assert (
        listening["source:Roof"]["state"] == "problem"
        and "Connection refused" in listening["source:Roof"]["text"]
    )
    assert listening["source:Roof"]["fix"]["name"] == "restart-listening"
    assert checkup.summary(listening["_"]) == "1 thing needs attention"
    hiccups = {**yard, "restarts": 2, "dropped_seconds": 14.5}
    _engine_says(s, sources=[hiccups])
    skipping = _checked(s)["source:Yard"]
    assert "reconnected 2 times and skipped 14 seconds" in skipping["text"].replace("15", "14")
    assert skipping["link"] is None  # (this station listens with the stand-in model)
    # Sound is skipped when the model can't keep up: with the full BirdNET+ V3.0, the light one is offered.
    heavy = s.data.load()
    heavy.detection.model, heavy.detection.model_size = "birdnet-3.0", "full"
    told = checkup.run(s.con, s.data, heavy, now_ms=NOW, tz=TZ, details=PI)
    skipping = {i["key"]: i for i in told["items"]}["source:Yard"]
    assert "can’t keep up with the full model" in skipping["text"]
    assert skipping["link"] == {"href": "/station/settings/advanced", "label": "Choose the light model"}
    heavy.detection.model_size = "light"
    told = checkup.run(s.con, s.data, heavy, now_ms=NOW, tz=TZ, details=PI)
    assert {i["key"]: i for i in told["items"]}["source:Yard"]["link"] is None

    # Paused, with when it ends; every source off; gone quiet; waiting for BirdNET.
    _engine_says(s, paused={"by": "pause", "until_utc_ms": at(TODAY, "09:41")})
    paused = _checked(s)["listening"]
    assert paused["state"] == "look" and paused["text"] == "Listening is paused until {{t|09:41}}."
    assert paused["fix"] == {"name": "resume", "label": "Listen again now"}
    _engine_says(s, paused={"by": "pause", "until_utc_ms": None})
    assert _checked(s)["listening"]["text"] == "Listening is paused until someone starts it again."
    _engine_says(s, paused={"by": "sources", "until_utc_ms": None})
    off = _checked(s)["listening"]
    assert (
        "every microphone and stream is turned off" in off["text"]
        and off["link"]["href"] == "/station/settings/listening"
    )
    # Beside a BirdNET-Pi with nothing set up: why nothing is heard, and the ways out of it.
    _engine_says(s, paused={"by": "none", "until_utc_ms": None})
    nothing = _checked(s, beside=True)["listening"]
    assert nothing["state"] == "problem" and "BirdNET-Pi is using the microphone" in nothing["text"]
    assert "http://127.0.0.1:8000/stream" in nothing["text"] and nothing["link"] == {
        "href": "/station/settings/listening",
        "label": "Microphones and streams",
    }
    assert nothing["fix"] == {"name": "use-microphone", "label": "Use the microphone"}
    _engine_says(s, paused={"by": "sources", "until_utc_ms": None})
    assert "every microphone and stream is turned off" in _checked(s, beside=False)["listening"]["text"]
    # Its live stream, all the station listens to, has stopped answering (BirdNET-Pi was removed, say).
    theirs = Source(name="BirdNET-Pi", kind="stream", url="http://127.0.0.1:8000/stream")
    s.data.save(s.data.load().model_copy(update={"sources": [theirs]}))
    dead = {
        "name": "BirdNET-Pi",
        "kind": "stream",
        "state": "error",
        "message": "Nothing answered at that address. Check the address and make sure the other device is turned on.",
        "restarts": 4,
    }
    _engine_says(s, sources=[dead])
    deaf = _checked(s, beside=True)["source:BirdNET-Pi"]
    assert deaf["state"] == "problem" and "BirdNET-Pi’s live stream isn’t giving any sound" in deaf["text"]
    assert "no birds are being heard" in deaf["text"] and "If BirdNET-Pi was removed" in deaf["text"]
    assert deaf["fix"] == {"name": "use-microphone", "label": "Use the microphone"}
    # With a microphone capturing as well, it is one source among others.
    _engine_says(s, sources=[dead, yard])
    assert _checked(s, beside=True)["source:BirdNET-Pi"]["fix"]["name"] == "restart-listening"
    s.data.save(s.data.load().model_copy(update={"sources": []}))
    _engine_says(s, updated_utc_ms=NOW - 600_000)
    quiet = _checked(s, power_ready=True)["listening"]
    assert quiet["state"] == "problem" and quiet["fix"]["name"] == "restart-wrennie"
    assert _checked(s)["listening"]["fix"] is None  # nothing to restart it with: no such offer
    _engine_says(
        s,
        running=False,
        waiting="model",
        message="BirdNET hasn't been downloaded yet, so birds can't be identified.",
    )
    assert _checked(s)["listening"]["state"] == "problem"

    # Listening for days without a bird is worth a look.
    _engine_says(s, started_utc_ms=NOW - 5 * 86_400_000, sources=[yard])
    s.con.execute("UPDATE events SET start_utc_ms = ?", (NOW - 3 * 86_400_000,))
    silent = _checked(s)["last-bird"]
    assert (
        silent["state"] == "look"
        and "listened for 3 days since then without counting another" in silent["text"]
    )

    # The computer: a clock nobody keeps (and the offer to set it), heat, a sagging supply, little memory.
    adrift = {**PI, "clock": {"synced": False}}
    assert _checked(s, adrift)["clock"]["fix"] is None
    assert _checked(s, adrift, power_ready=True)["clock"]["fix"] == {
        "name": "clock",
        "label": "Set it from this device",
    }
    assert _checked(s, {**PI, "clock": {"synced": None}})["clock"]["state"] == "off"
    assert _checked(s, {**PI, "temperature_c": 82.5})["temperature"]["state"] == "problem"
    assert _checked(s, {**PI, "temperature_c": 71.0})["temperature"]["state"] == "look"
    sagging = _checked(s, {**PI, "power": {"now": ["under_voltage"], "since_start": ["under_voltage"]}})[
        "power"
    ]
    assert sagging["state"] == "problem" and "official power supply" in sagging["text"]
    earlier = _checked(s, {**PI, "power": {"now": [], "since_start": ["throttled"]}})["power"]
    assert earlier["state"] == "look" and "it ran slower than normal" in earlier["text"]
    assert (
        _checked(s, {**PI, "memory": {"total_bytes": 1000, "available_bytes": 50}})["memory"]["state"]
        == "look"
    )
    laptop = _checked(s, {"clock": {"synced": None}})
    assert not {"temperature", "power", "memory"} & set(laptop)

    # Short of room on the disk.
    monkeypatch.setattr(checkup.shutil, "disk_usage", _disk(1))
    full = _checked(s)["disk"]
    assert full["state"] == "problem" and "new recordings aren’t saved" in full["text"]
    assert full["text"].startswith("Only {{n|1.1}} GB free, less than the {{n|2.1}} GB the station keeps")
    # The same while the BirdNET-Pi beside it runs the station, which keeps the disk nearly full on
    # purpose: said, and nothing to see to. A disk that is really running out is a problem still.
    monkeypatch.setattr(checkup.shutil, "disk_usage", _disk(1.5))
    shared = _checked(s, theirs=True)["disk"]
    assert shared["state"] == "ok" and shared["link"] is None
    assert shared["text"] == (
        "{{n|1.6}} GB free. A nearly full disk is normal while BirdNET-Pi runs the station. Wrennie still "
        "counts birds, but won’t save new recordings until {{n|2.1}} GB is free."
    )
    assert _checked(s)["disk"]["state"] == "problem"
    monkeypatch.setattr(checkup.shutil, "disk_usage", _disk(0.9))
    assert _checked(s, theirs=True)["disk"]["state"] == "problem"
    # (On a small card, 95% full is less than half of what Wrennie keeps: normal all the same.)
    card = type("Usage", (), {"total": 15 * 1024**3, "free": round(0.75 * 1024**3)})()
    assert checkup.full_as_theirs(card, 2.0 * 1024**3, True)
    assert not checkup.full_as_theirs(card, 2.0 * 1024**3, False)
    # Room enough, on a disk more than nine tenths full: nothing to see to. (A station whose old
    # recordings make room for new ones is that full for good, on purpose.)
    monkeypatch.setattr(checkup.shutil, "disk_usage", _disk(4))
    nearly = _checked(s)["disk"]
    assert nearly["state"] == "ok"
    assert nearly["text"] == "{{n|4.3}} GB free (94% used, more than the {{n|2.1}} GB the station keeps)."
    # Set to thin old recordings: a little under the room it keeps is the thinning at work, and
    # well under is the thinning not keeping up.
    thin = s.data.load()
    thin.storage.when_full = "thin"
    s.data.save(thin)
    monkeypatch.setattr(checkup.shutil, "disk_usage", _disk(1.5))
    thinning = _checked(s)["disk"]
    assert thinning["state"] == "ok" and "old recordings are being removed to make space" in thinning["text"]
    monkeypatch.setattr(checkup.shutil, "disk_usage", _disk(0.5))
    behind = _checked(s)["disk"]
    assert behind["state"] == "problem" and "there isn’t enough yet" in behind["text"]
    thin.storage.when_full = "stop"
    s.data.save(thin)
    monkeypatch.setattr(checkup.shutil, "disk_usage", _disk(40))

    # Weather that failed, alerts that are paused, a backup that is there, a place that isn't set.
    settings = s.data.load()
    s.data.save(
        settings.model_copy(
            update={
                "weather": True,
                "location": settings.location.model_copy(update={"latitude": None, "longitude": None}),
            }
        )
    )
    s.con.execute(
        "INSERT INTO job_state (name, last_run_utc_ms, last_status, last_message) VALUES ('weather', ?, 'failed', ?)",
        (NOW - 60_000, "Open-Meteo didn't answer in time"),
    )
    targets = Targets(s.con, SecretStore(s.data.root))
    hook = targets.add("webhook", "Kitchen", now_ms=NOW, secret={"url": "http://127.0.0.1:9/hook"})
    s.con.execute(
        "UPDATE notify_targets SET failures = 10, paused_until_utc_ms = ?, last_error = 'refused' WHERE id = ?",
        (NOW + 3_600_000, hook),
    )
    s.data.backups.mkdir(parents=True, exist_ok=True)
    (s.data.backups / "wrennie-daily-20260928-031500.tar.gz").write_bytes(b"x")
    later = _checked(s)
    assert later["weather"]["state"] == "look" and later["weather"]["fix"]["name"] == "weather"
    assert "Open-Meteo didn't answer in time" in later["weather"]["text"]
    # On, with no place to ask about (and nothing that went wrong): it waits, and nothing needs doing
    # under Weather. The place has its own line, with the button.
    s.con.execute("DELETE FROM job_state WHERE name = 'weather'")
    waiting = _checked(s)["weather"]
    assert waiting["state"] == "off" and waiting["fix"] is None and waiting["link"] is None
    assert waiting["text"].startswith("This will start once you set the station’s location")
    # (Looked for an hour ago with no place, it had nothing to fetch: that isn't "last fetched".)
    s.con.execute(
        "INSERT INTO job_state (name, last_run_utc_ms, last_status, last_message) VALUES ('weather', ?, 'ok', ?)",
        (NOW - 60_000, "the station's place isn't set"),
    )
    assert _checked(s)["weather"]["text"].startswith("This will start once you set the station’s location")
    assert (
        later["alerts"]["state"] == "problem"
        and "Kitchen: paused after failing for more than an hour" in later["alerts"]["text"]
    )
    assert (
        later["backup"]["state"] == "ok"
        and later["backup"]["text"] == "The newest is from yesterday at {{t|22:15}}."
    )
    assert later["place"]["state"] == "look" and later["place"]["link"]["href"].endswith("#where-title")
    assert later["background"]["state"] == "ok" and later["birdnet"]["state"] == "off"
    # One failed try in the background is nothing to see to. It is once it goes on failing, said by what
    # the work is, with the name the logs have for it.
    s.con.execute(
        "INSERT INTO job_state (name, last_run_utc_ms, last_status, last_message) VALUES ('notify', ?, 'failed', ?)",
        (NOW - 5_000, "database is locked"),
    )
    minute = 60_000
    for since, times in ((None, 0), (NOW - 5_000, 1), (NOW - minute, 6), (NOW - 60 * minute, 1)):
        if since is not None:
            s.repo.set_meta("jobs.failing.notify", json.dumps({"since_utc_ms": since, "times": times}))
        assert _checked(s)["background"]["state"] == "ok", (since, times)
    s.repo.set_meta("jobs.failing.notify", json.dumps({"since_utc_ms": NOW - 6 * minute, "times": 36}))
    failing = _checked(s)["background"]
    assert failing["state"] == "look" and failing["link"]["href"] == "/station/logs"
    assert failing["text"] == (
        "This keeps failing: sending alerts (“notify” in the logs). Everything else in the background is running."
    )
    # While an update is installed, neither that nor the restart at its end is anything wrong.
    with monkeypatch.context() as during:
        during.setattr("wrennie.releases.underway", lambda _data: True)
        assert _checked(s)["background"]["state"] == "ok"
        s.con.execute("DELETE FROM meta WHERE key = 'jobs.leader'")
        updating = _checked(s)["background"]
        assert updating["state"] == "ok" and updating["text"].startswith("An update is being installed.")
    s.con.execute("DELETE FROM job_state WHERE name = 'notify'")
    assert _checked(s)["background"]["state"] == "problem"  # nothing is keeping the station's jobs up
    # Just after a start, the work and the listening are on their way: not stopped, nothing to press.
    _engine_says(s, running=False)
    soon = _checked(s, listens_soon=True, works_soon=True)
    assert {soon[key]["state"] for key in ("background", "listening")} == {"ok"}
    assert soon["listening"]["fix"] is None and "in a moment" in soon["listening"]["text"]
    assert _checked(s)["listening"]["state"] == "problem"

    # An update that was undone is said once more, in plain words.
    (s.data.root / "update-status.json").write_text(
        json.dumps(
            {"state": "rolled back", "version": "0.3.0", "back_to": "0.2.0", "at_utc_ms": NOW - 7_200_000}
        )
    )
    undone = _checked(s)["software"]
    assert undone["state"] == "look" and "went back to 0.2.0" in undone["text"]
    assert "You didn’t lose anything" in undone["text"]
    # One undone because no sound came is said as that; and that it wasn't the update, when it wasn't.
    silent = {
        "state": "rolled back", "version": "0.3.0", "back_to": "0.2.0", "at_utc_ms": NOW, "why": "sound",
    }  # fmt: skip
    (s.data.root / "update-status.json").write_text(json.dumps(silent))
    text = _checked(s)["software"]["text"]
    assert "didn’t get any sound from your microphone or camera" in text and "start properly" not in text
    assert "isn’t the cause" not in text
    (s.data.root / "update-status.json").write_text(json.dumps({**silent, "old_too": True}))
    text = _checked(s)["software"]["text"]
    assert "0.2.0 didn’t get any sound then either, so the update isn’t the cause." in text
    assert text.endswith("Wrennie will try the update again overnight.")
    # When its database couldn't be put back, that is said, with the backup to restore; and no longer
    # once one has been restored since.
    copy = "/var/lib/wrennie/backups/wrennie-update-20260928-101500.tar.gz"
    (s.data.root / "update-status.json").write_text(
        json.dumps(
            {
                "state": "rolled back",
                "version": "0.3.0",
                "back_to": "0.2.0",
                "at_utc_ms": NOW - 7_200_000,
                "restored": False,
                "backup": copy,
            }
        )
    )
    lost = _checked(s)["software"]
    assert lost["state"] == "problem" and "Restore wrennie-update-20260928-101500.tar.gz" in lost["text"]
    assert (
        "You didn’t lose anything" not in lost["text"] and lost["link"]["href"] == "/station/settings/backups"
    )
    s.data.backups.mkdir(parents=True, exist_ok=True)
    done = dt.datetime.fromtimestamp((NOW - 3_600_000) / 1000, dt.UTC).strftime("%Y%m%d-%H%M%S")
    (s.data.backups / f"wrennie-restore-{done}.tar.gz").write_bytes(b"x")
    assert _checked(s)["software"]["state"] == "look"


# -- starting over ---------------------------------------------------------------------------------


def test_starting_over_removes_what_was_heard_and_keeps_the_station(tmp_path, monkeypatch):
    s = Station(tmp_path)
    for d in range(-20, 0):
        s.heard(*CARDINAL, at(day(d), "07:00"))
    wren = s.heard(*WREN, at(TODAY, "07:10"), status="unconfirmed")
    s.repo.add_clip(wren, "x/1.flac", codec="flac", sample_rate=48000, duration_ms=6000, size_bytes=4)
    (s.data.clips / "x").mkdir(parents=True)
    (s.data.clips / "x" / "1.flac").write_bytes(b"fLaC" * 1000)
    (s.data.clips / "x" / "stray.flac").write_bytes(b"left behind")  # a file no detection points at
    (s.data.trash / "y").mkdir(parents=True)
    (s.data.trash / "y" / "2.flac").write_bytes(b"fLaC")
    s.repo.record_review(wren, "yes")
    s.repo.settle_question(s.repo.ensure_species(*WREN), "left", now_ms=NOW)
    cardinal = s.repo.ensure_species(*CARDINAL)
    s.repo.set_pref(cardinal, favorite=1, alerts="every")
    s.repo.add_note(species_id=cardinal, event_id=wren, local_date=TODAY, body="At the feeder")
    highest = gone = s.heard(*CARDINAL, at(TODAY, "08:00"))
    s.repo.set_meta("notify.cursor", str(highest))
    s.repo.move_to_deleted([gone], user_id=None, now_ms=NOW)
    targets = Targets(s.con, SecretStore(s.data.root))
    targets.add("webhook", "Kitchen", now_ms=NOW, secret={"url": "http://127.0.0.1:9/hook"})
    before = s.data.load()

    going = startover.what_goes(s.con, s.data)
    assert (going["detections"], going["recordings"], going["answers"], going["days"]) == (21, 1, 1, 21)
    assert (going["other_recordings"], going["linked"], going["deleted"]) == (0, 0, 1)
    assert going["bytes"] == 4000 + 11 + 4  # the recording, the stray file, what waited in the trash
    # The station listens all the while. A recording it saves once the old ones are out of the
    # way belongs to the new history, and stays.
    set_aside = startover._set_aside

    def and_a_bird_sings(data):
        going = set_aside(data)
        (data.clips / "new").mkdir(parents=True)
        (data.clips / "new" / "1.flac").write_bytes(b"fLaC")
        return going

    monkeypatch.setattr(startover, "_set_aside", and_a_bird_sings)
    removed = startover.start_over(s.data)
    assert removed["detections"] == 21 and removed["recordings"] == 1

    def count(table: str) -> int:
        return s.con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]

    for table in startover.TABLES:
        assert count(table) == 0, table
    assert not (s.data.clips / "x").exists() and not s.data.trash.exists()
    assert (s.data.clips / "new" / "1.flac").exists()
    assert not list(s.data.root.glob("*.starting-over-*"))  # what was moved out of the way is gone too
    # The station itself is as it was: its settings, what was decided about each bird, where alerts
    # go, and the notes (which no longer point at a detection).
    assert s.data.load() == before
    assert s.con.execute("SELECT favorite, alerts FROM species_prefs").fetchone()[:] == (1, "every")
    assert [t.name for t in targets.all()] == ["Kitchen"]
    assert s.con.execute("SELECT body, event_id FROM notes").fetchone()[:] == ("At the feeder", None)
    assert count("species") == 2
    assert s.con.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    # And it carries on: the next bird is the first of a new history.
    again = s.heard(*WREN, at(TODAY, "09:00"))
    assert s.con.execute("SELECT count(*) FROM daily_species").fetchone()[0] == 1
    # Under a number of its own: alerts, and the pages someone has open, go by the last one they were
    # told of, and would have kept quiet until the new history had grown as long as the old one.
    assert again > highest
    assert [m.split("\n")[0] for m in sse_messages(s.con, highest)[0]] == [f"id: {again}"]
    assert delivery.follow(s.con, targets.all(), NOW, TZ, s.data.load().location) == 1


def test_starting_over_names_everything_it_would_remove(tmp_path):
    """A station that has heard only dogs and engines has recordings too, and they go."""
    s = Station(tmp_path)
    assert not any(startover.what_goes(s.con, s.data).values())
    stamp = local_stamp(NOW, TZ)
    mic = s.repo.ensure_source("mic", "alsa")
    dog = s.repo.add_other_sound(
        "Dog", source_id=mic, start_ms=NOW, end_ms=NOW + 3000, stamp=stamp, max_conf=0.9, hits=2
    )
    (s.data.clips / "sounds").mkdir(parents=True)
    (s.data.clips / "sounds" / "1.flac").write_bytes(b"woof")
    s.repo.set_sound_recording(dog, "sounds/1.flac", codec="flac", duration_ms=6000, size_bytes=4)
    going = startover.what_goes(s.con, s.data)
    assert {k: v for k, v in going.items() if v} == {"other_recordings": 1, "bytes": 4}
    # One that only plays from a BirdNET-Pi's own folder isn't the station's to remove.
    theirs = tmp_path / "BirdSongs" / "wren.wav"
    theirs.parent.mkdir()
    theirs.write_bytes(b"a recording BirdNET-Pi keeps")
    wren = s.heard(*WREN, at(TODAY, "07:10"))
    s.repo.add_clip(
        wren, str(theirs), codec="wav", sample_rate=48000, duration_ms=1, size_bytes=28, external=True
    )
    going = startover.what_goes(s.con, s.data)
    assert (going["detections"], going["recordings"], going["linked"]) == (1, 0, 1)
    assert startover.start_over(s.data)["other_recordings"] == 1
    assert not (s.data.clips / "sounds").exists() and theirs.exists()


def _a_station_with_recordings(tmp_path) -> Station:
    s = Station(tmp_path)
    wren = s.heard(*WREN, at(TODAY, "07:10"))
    s.repo.add_clip(wren, "x/1.flac", codec="flac", sample_rate=48000, duration_ms=6000, size_bytes=4)
    for folder, name in ((s.data.clips, "x/1.flac"), (s.data.trash, "y/2.flac")):
        (folder / name).parent.mkdir(parents=True)
        (folder / name).write_bytes(b"fLaC")
    return s


def _whole(s: Station) -> bool:
    """Whether its detection and both of its recordings are where they belong, and nothing is left over."""
    there = (s.data.clips / "x" / "1.flac").is_file() and (s.data.trash / "y" / "2.flac").is_file()
    events = s.con.execute("SELECT count(*) FROM events").fetchone()[0]
    return there and events >= 1 and not list(s.data.root.glob("*.starting-over-*"))


@pytest.mark.parametrize("when", ("beginning", "removing"))
def test_a_start_that_fails_puts_every_recording_back(tmp_path, monkeypatch, when):
    s = _a_station_with_recordings(tmp_path)
    app = create_app(s.data, clock=lambda: NOW)
    admin = signed_in(app, s.data)
    set_aside, real = startover._set_aside, startover.connect

    def and_a_bird_sings(data):
        going = set_aside(data)
        (data.clips / "x").mkdir(parents=True)
        (data.clips / "x" / "2.flac").write_bytes(b"new!")
        return going

    class Busy:
        """The station's database, on a day when it can't be written to."""

        def __init__(self, con):
            self._con = con

        def __getattr__(self, name):
            return getattr(self._con, name)

        def execute(self, sql, *args):
            if sql.startswith("BEGIN" if when == "beginning" else "DELETE FROM outbox"):
                raise sqlite3.OperationalError("database is locked")
            return self._con.execute(sql, *args)

    monkeypatch.setattr(startover, "_set_aside", and_a_bird_sings)
    monkeypatch.setattr(startover, "connect", lambda path: Busy(real(path)))
    failed = admin.post("/api/v2/start-over", json={"confirm": "start over"})
    assert failed.status_code == 503 and "nothing was deleted" in failed.json()["detail"]
    new = s.data.clips / "x" / "2.flac"  # (with the database busy, the recordings were never moved)
    assert _whole(s) and (new.read_bytes() == b"new!" if when == "removing" else not new.exists())
    # And it can be done after all, once the database can be written to.
    monkeypatch.undo()
    assert admin.post("/api/v2/start-over", json={"confirm": "start over"}).json()["detections"] == 1
    assert not s.data.clips.exists()


def test_a_bird_that_sings_meanwhile_waits_and_belongs_to_the_new_history(tmp_path, monkeypatch):
    """The engine saves a detection and its recording together. Saved between the moment the folders were
    moved and the moment the detections were deleted, its detection went and its file stayed for good."""
    s = _a_station_with_recordings(tmp_path)
    set_aside, saved, singing = startover._set_aside, [], []

    def sings():
        con = connect(s.data.db_path)
        repo, clips = Repository(con), ClipStore(s.data.clips, "flac")
        with repo.transaction():
            event = repo.insert_event(
                species_id=1, source_id=1, model_id=1, start_ms=NOW, end_ms=NOW + 3000,
                stamp=local_stamp(NOW, TZ), max_conf=0.9, mean_conf=0.9, hits=2,
            )  # fmt: skip
            rel, codec, size, ms = clips.save(event, TODAY, np.zeros(4800, dtype=np.float32), 48000)
            repo.add_clip(event, rel, codec=codec, sample_rate=48000, duration_ms=ms, size_bytes=size)
        con.close()
        saved.append((event, rel))

    def and_a_bird_sings(data):
        going = set_aside(data)
        singing.append(threading.Thread(target=sings))
        singing[0].start()
        singing[0].join(0.6)
        assert singing[0].is_alive() and not saved  # it waits its turn
        return going

    monkeypatch.setattr(startover, "_set_aside", and_a_bird_sings)
    assert startover.start_over(s.data)["detections"] == 1
    singing[0].join(20)
    ((event, rel),) = saved
    assert [tuple(r) for r in s.con.execute("SELECT event_id, path FROM clips")] == [(event, rel)]
    assert [p for p in s.data.clips.rglob("*") if p.is_file()] == [s.data.clips / rel]


def test_a_start_cut_short_by_a_power_cut_is_settled_at_the_next_one(tmp_path, monkeypatch):
    s = _a_station_with_recordings(tmp_path)
    # The power went before the detections were removed: their recordings go back.
    startover._set_aside(s.data)
    assert not s.data.clips.exists() and not _whole(s)
    con, _ = wrennie.runtime.open_store(s.data)  # (a helper process touches nothing)
    con.close()
    assert not s.data.clips.exists()
    con, _ = wrennie.runtime.open_store(s.data, starting=True)
    con.close()
    assert _whole(s)
    # It went after: they are on their way out, and what the station has saved since stays.
    with monkeypatch.context() as patch:
        patch.setattr(startover.shutil, "rmtree", lambda *_a, **_k: None)
        startover.start_over(s.data)
    assert list(s.data.root.glob("clips.starting-over-*"))
    (s.data.clips / "x").mkdir(parents=True)
    (s.data.clips / "x" / "1.flac").write_bytes(b"new!")
    con, _ = wrennie.runtime.open_store(s.data, starting=True)
    con.close()
    assert (s.data.clips / "x" / "1.flac").read_bytes() == b"new!" and not s.data.trash.exists()
    assert not list(s.data.root.glob("*.starting-over-*"))


# -- a newer version -------------------------------------------------------------------------------


def _release(tag: str, *files: str, **more) -> dict:
    return {
        "tag_name": tag,
        "draft": False,
        "prerelease": False,
        "published_at": "2026-10-01T12:00:00Z",
        "html_url": f"https://example.test/{tag}",
        "assets": [{"name": name} for name in files],
        **more,
    }


# What else the repository holds, newest first as GitHub lists them: the app whose place Wrennie
# takes (numbered higher than Wrennie, and the one GitHub may call "latest"), a trial of Wrennie,
# a draft, and a release that only looks like Wrennie's.
NOT_ITS_OWN = [
    _release("v100.0.0", "BirdNET-Pi-Enhanced.zip"),
    _release("v99.9.0", "wrennie-99.9.0.tar.gz", prerelease=True),
    _release("v99.8.0", "wrennie-99.8.0.tar.gz", draft=True),
    _release("v99.7.0", "wrennie-0.0.1.tar.gz"),
    _release("v2.8.4"),
]


class GitHub:
    """A stand-in for the project's releases: Wrennie's own at a version (or none of them, or no
    answer), among another app's."""

    def __init__(self, version: str | None, error: Exception | None = None, empty: bool = False) -> None:
        self.version, self.error, self.empty, self.asked = version, error, empty, 0

    def __call__(self, request, timeout=20):
        self.asked += 1
        assert request.full_url == releases.URL and b"station" not in (request.data or b"")
        assert "/releases?" in request.full_url  # (never the one GitHub calls "latest")
        if self.error is not None:
            raise self.error
        if self.version is None and not self.empty:
            raise urllib.error.HTTPError(request.full_url, 404, "Not Found", {}, None)
        body = list(NOT_ITS_OWN)
        if self.version is not None:
            own = _release(f"v{self.version}", f"wrennie-{self.version}.tar.gz", "install.sh")
            older = _release("v0.0.2", "wrennie-0.0.2.tar.gz")
            body = [NOT_ITS_OWN[0], older, own, *NOT_ITS_OWN[1:]]
        return io.BytesIO(json.dumps(body).encode())


def test_looking_for_a_newer_version(tmp_path, monkeypatch):
    assert releases.parts("v0.10.2") == (0, 10, 2) and releases.parts("soon") == ()
    assert (
        releases.newer("0.10.0", "0.9.9")
        and not releases.newer("0.9.9", "0.9.9")
        and not releases.newer(None)
    )
    assert not releases.newer("nonsense", "0.1.0")

    s = Station(tmp_path)
    assert releases.state(s.con) == {"available": False}
    found = releases.check(s.con, now_ms=NOW, opener=GitHub("99.1.0"))
    assert (
        found["version"] == "99.1.0"
        and found["available"]
        and found["checked_utc_ms"] == NOW
        and found["error"] is None
    )
    assert not releases.check(s.con, now_ms=NOW, opener=GitHub(__version__))["available"]
    # No release yet: GitHub answered, and there is nothing newer to have. That isn't a look that
    # failed (a station whose releases aren't out yet would say something was wrong every day).
    releases.check(s.con, now_ms=NOW, opener=GitHub("99.1.0"))
    none = releases.check(s.con, now_ms=NOW + 1, opener=GitHub(None))
    assert none["error"] is None and none["none_out"] and none["failing_since_utc_ms"] is None
    # (One that was out before was withdrawn: it isn't offered any more.)
    assert none["version"] is None and not none["available"]
    # No internet: said plainly, what was known before is kept, and when the looks began to fail.
    releases.check(s.con, now_ms=NOW, opener=GitHub("99.1.0"))
    offline = releases.check(
        s.con, now_ms=NOW, opener=GitHub(None, OSError("[Errno -2] Name or service not known"))
    )
    assert offline["error"] == "The station couldn’t reach the internet." and offline["available"]
    assert offline["failing_since_utc_ms"] == NOW and not offline["none_out"]
    again = releases.check(
        s.con, now_ms=NOW + DAY_MS, opener=GitHub(None, OSError("[Errno -2] Name or service not known"))
    )
    assert again["failing_since_utc_ms"] == NOW  # (since the first of them)
    # One night without the internet is nothing to see to; a week of them is, and it is said
    # under its own name (not as background work that didn't work).
    next_day = checkup.run(s.con, s.data, s.data.load(), now_ms=NOW + DAY_MS, tz=TZ, details=PI)
    assert "updates" not in {i["key"] for i in next_day["items"]}
    week = checkup.run(s.con, s.data, s.data.load(), now_ms=NOW + 8 * DAY_MS, tz=TZ, details=PI)
    late = next(i for i in week["items"] if i["key"] == "updates")
    assert late["state"] == "look" and late["text"].startswith(
        "The station hasn’t been able to check for updates since "
    )
    assert late["text"].endswith(": The station couldn’t reach the internet.")
    assert (
        releases.check(s.con, now_ms=NOW + 9 * DAY_MS, opener=GitHub("99.1.0"))["failing_since_utc_ms"]
        is None
    )
    # A release that isn't numbered like one is never taken for a version (it would be asked for by name).
    # The newest that is numbered like one is what is out.
    odd = releases.check(s.con, now_ms=NOW, opener=GitHub("nightly/../../elsewhere"))
    assert odd["error"] is None and odd["version"] == "0.0.2" and not odd["available"]
    # Another app's releases, a trial and a draft are not Wrennie's, however they are numbered:
    # with nothing else there, no release of Wrennie is out.
    theirs = releases.check(s.con, now_ms=NOW, opener=GitHub(None, empty=True))
    assert theirs["error"] is None and theirs["none_out"] and theirs["version"] is None
    assert releases.newest_release(NOT_ITS_OWN) is None
    assert (
        releases.newest_release([*NOT_ITS_OWN, _release("v0.3.0", "wrennie-0.3.0.tar.gz")])["version"]
        == "0.3.0"
    )

    # An answer that isn't a list of releases is said to be that.
    class Odd(GitHub):
        def __call__(self, request, timeout=20):
            return io.BytesIO(b'{"message": "moved"}')

    assert releases.check(s.con, now_ms=NOW, opener=Odd(None))["error"] == (
        "GitHub’s answer wasn’t what the station expected."
    )

    # The nightly job: looks when asked to, and only then.
    job = tasks.updates(s.data)
    request = s.data.root / "update-request"
    hub = GitHub("99.1.0")
    monkeypatch.setattr(releases.urllib.request, "urlopen", hub)
    settings = s.data.load()
    s.data.save(settings.model_copy(update={"updates": settings.updates.model_copy(update={"check": False})}))
    assert job() == "not looking for updates" and hub.asked == 0
    # Told to look, and to leave installing to its owner: it says what is out, and asks for nothing.
    by_hand = settings.model_copy(
        update={"updates": settings.updates.model_copy(update={"automatic": False})}
    )
    s.data.save(by_hand)
    assert job() == "Wrennie 99.1.0 is out" and hub.asked == 1 and not request.exists()

    # Asked to install by itself, it waits until the release has been out for a day.
    assert settings.updates.automatic is True
    s.data.save(settings)
    monkeypatch.setenv("WRENNIE_INSTALL_ROOT", "/opt/wrennie")
    out = releases.dt.datetime.fromisoformat("2026-10-01T12:00:00Z").timestamp() * 1000
    for hours, says in ((1, "once it has been out for a day"), (23.9, "for a day"), (24, "asked for")):
        assert says in releases.run(s.data, now_ms=round(out + hours * 3_600_000)), hours
        assert request.exists() is (hours == 24)
    request.unlink()
    # One that doesn't say when it came out waits a day from when this station first saw it.
    assert releases.held({}, NOW) is False
    s.con.execute("DELETE FROM meta WHERE key = ?", (releases.KEY,))
    undated = GitHub("99.1.0")
    real = undated.__call__

    def without_a_date(*args, **how):
        answer = real(*args, **how)
        body = json.loads(answer.read())
        for release in body:
            release["published_at"] = "sometime"
        return io.BytesIO(json.dumps(body).encode())

    for hours, says in ((0, "for a day"), (23.9, "for a day"), (24, "asked for")):
        assert says in releases.run(s.data, now_ms=round(out + hours * 3_600_000), opener=without_a_date)
        assert request.exists() is (hours == 24)
    request.unlink()
    # What a station knew from before it noted that: held until it has looked again.
    assert releases.held({"version": "99.1.0", "published": None}, NOW)
    # Withdrawn while it waited: it isn't installed when its day is over. (It used to be, when no
    # other release was out.) Without an answer, what was known stands, and nothing is installed either.
    monkeypatch.setattr(releases.urllib.request, "urlopen", GitHub("99.1.0"))
    for withdrawn in (GitHub(None), GitHub(None, empty=True)):
        assert "for a day" in releases.run(s.data, now_ms=round(out + 3_600_000), opener=GitHub("99.1.0"))
        later = releases.run(s.data, now_ms=round(out + 25 * 3_600_000), opener=withdrawn)
        assert later == "no release of Wrennie is out yet" and not request.exists()

    # Asked to install by itself (as a station comes): only a station the installer set up does,
    # and never a version that already failed here.
    assert settings.updates.automatic is True
    s.data.save(settings)
    monkeypatch.delenv("WRENNIE_INSTALL_ROOT", raising=False)
    assert "can't update itself" in job() and not request.exists()
    monkeypatch.setenv("WRENNIE_INSTALL_ROOT", "/opt/wrennie")
    (s.data.root / "update-status.json").write_text(json.dumps({"state": "rolled back", "version": "99.1.0"}))
    assert "didn't work here before" in job() and not request.exists()
    # (Undone for want of sound, when the version before it got none either: not its fault.)
    (s.data.root / "update-status.json").write_text(
        json.dumps({"state": "rolled back", "version": "99.1.0", "why": "sound", "old_too": True})
    )
    assert job() == "asked for the update to Wrennie 99.1.0"
    request.unlink()
    (s.data.root / "update-status.json").write_text(
        json.dumps({"state": "rolled back", "version": "99.1.0", "why": "sound"})
    )
    assert "didn't work here before" in job() and not request.exists()
    (s.data.root / "update-status.json").write_text(json.dumps({"state": "done", "version": "0.0.9"}))
    assert job() == "asked for the update to Wrennie 99.1.0"
    assert json.loads(request.read_text()) == {"version": "99.1.0"}
    # No release out is the look working (nothing newer to have); no internet is the look failing.
    s.con.execute("DELETE FROM meta WHERE key = ?", (releases.KEY,))
    s.con.commit()
    monkeypatch.setattr(releases.urllib.request, "urlopen", GitHub(None))
    assert job() == "no release of Wrennie is out yet"
    monkeypatch.setattr(
        releases.urllib.request, "urlopen", GitHub(None, OSError("[Errno -2] Name or service not known"))
    )
    with pytest.raises(RuntimeError, match="couldn’t reach the internet"):
        job()  # the Station page shows a look that failed


# -- in the app ------------------------------------------------------------------------------------


def test_station_tools_in_the_app(tmp_path, monkeypatch):
    s = Station(tmp_path)
    for d in range(-3, 1):
        s.heard(*CARDINAL, at(day(d), "07:00"))
    app = create_app(s.data, clock=lambda: NOW, run_jobs=False)
    ctx = app.state.wrennie
    admin, member, viewer = (signed_in(app, s.data, role) for role in ("admin", "member", "viewer"))

    # What the computer is doing: anyone signed in may look; the tools are for whoever runs the station.
    details = viewer.get("/api/v2/system").json()
    assert details["wrennie"] == __version__ and details["versions"].startswith(f"Wrennie {__version__}")
    assert details["helper"] == {"available": False, "last": None}
    # (The Pi's account of its power supply keeps its own key: None on anything that isn't one.)
    assert details["power"] is None or set(details["power"]) == {"now", "since_start"}
    for path in (
        "/api/v2/checkup",
        "/api/v2/logs",
        "/api/v2/logs.txt",
        "/api/v2/diagnostics.zip",
        "/api/v2/start-over",
    ):
        assert member.get(path).status_code == 403, path
    for path, body in (
        ("/api/v2/listening/pause", {"for": "hour"}),
        ("/api/v2/listening/resume", {}),
        ("/api/v2/listening/restart", {}),
        ("/api/v2/power", {"action": "reboot"}),
        ("/api/v2/clock", {"utc_ms": NOW}),
        ("/api/v2/start-over", {"confirm": "start over"}),
        ("/api/v2/checkup/fix/backup", {}),
        ("/api/v2/update/check", {}),
    ):
        assert member.post(path, json=body).status_code == 403, path

    # The check-up, with times written the reader's way.
    result = admin.get("/api/v2/checkup").json()
    items = {i["key"]: i for i in result["items"]}
    assert result["summary"] and items["last-bird"]["text"] == "Northern Cardinal, at 7:00 AM."
    assert items["backup"]["fix"]["name"] == "backup"

    # Pausing: an hour, until tomorrow, until resumed; the health of a paused station says so.
    paused = admin.post("/api/v2/listening/pause", json={"for": "hour"}).json()
    assert paused == {"paused": True, "until_utc_ms": NOW + 3_600_000}
    assert s.data.load().pause.until_utc_ms == NOW + 3_600_000 and ctx.settings.pause is not None
    assert admin.post("/api/v2/listening/pause", json={"for": "tomorrow"}).json()["until_utc_ms"] == at(
        day(1), "00:00"
    )
    assert admin.post("/api/v2/listening/pause", json={"for": "resumed"}).json()["until_utc_ms"] is None
    assert admin.post("/api/v2/listening/pause", json={"for": "ever"}).status_code == 422
    # Its health says what was asked, before the engine has caught up with it (or runs at all).
    assert admin.get("/api/v2/health").json()["pause"] == {"by": "pause", "until_utc_ms": None}
    _engine_says(s)  # still capturing: it hasn't looked at its settings yet
    assert admin.get("/api/v2/health").json()["status"] == "paused"
    _engine_says(s, paused={"by": "pause", "until_utc_ms": None})
    assert admin.get("/api/v2/health").json()["status"] == "paused"
    assert delivery.listening(s.con, NOW)  # a pause that was asked for doesn't alarm an uptime monitor
    assert admin.post("/api/v2/checkup/fix/resume").json()["fix"] == "resume" and s.data.load().pause is None
    admin.post("/api/v2/listening/pause", json={"for": "hour"})
    assert admin.post("/api/v2/listening/resume").json() == {"paused": False} and s.data.load().pause is None
    _engine_says(s)
    health = admin.get("/api/v2/health").json()
    assert health["status"] == "ok" and health["pause"] is None

    # Restarting listening rings the engine's counter; fixes ask the jobs to run now.
    assert s.repo.get_meta(RESTART_KEY) is None
    assert admin.post("/api/v2/listening/restart").json() == {"restarting": True}
    admin.post("/api/v2/checkup/fix/restart-listening")
    assert s.repo.get_meta(RESTART_KEY) == "2"
    # Beside a BirdNET-Pi: the microphone in place of its live stream, but never while it records.
    theirs = {"name": "BirdNET-Pi", "kind": "stream", "url": "http://127.0.0.1:8000/stream"}
    ctx.settings = ctx.settings_store.set(sources=[theirs])
    monkeypatch.setattr(system, "others_recording", lambda *_a, **_k: True)
    refused = admin.post("/api/v2/checkup/fix/use-microphone")
    assert refused.status_code == 409 and "still using the microphone" in refused.json()["detail"]
    assert [src.kind for src in s.data.load().sources] == ["stream"]
    monkeypatch.setattr(system, "others_recording", lambda *_a, **_k: False)
    used = admin.post("/api/v2/checkup/fix/use-microphone").json()
    assert used["fix"] == "use-microphone" and used["said"].startswith(
        "Wrennie will start listening to the microphone"
    )
    assert [(src.name, src.enabled) for src in s.data.load().sources] == [
        ("BirdNET-Pi", False),
        ("Microphone", True),
    ]
    ctx.settings = ctx.settings_store.set(sources=[])
    admin.post("/api/v2/checkup/fix/weather")
    admin.post("/api/v2/checkup/fix/photos")
    poked = {
        r[0]
        for r in s.con.execute(
            "SELECT key FROM meta WHERE key LIKE '%weather' OR key LIKE '%photos' OR key LIKE '%sensors'"
        )
    }
    assert len(poked) == 3
    assert admin.post("/api/v2/checkup/fix/backup").json()["said"] == "A backup is being made."
    from wrennie.api.routes.backups import _task

    _task(ctx).wait(30)
    assert any(b["reason"] == "manual" for b in admin.get("/api/v2/backups").json()["items"])
    assert admin.post("/api/v2/checkup/fix/everything").status_code == 404

    # Power and the clock: only a station with the helper can be asked; then a request is left for it.
    for path, body in (("/api/v2/power", {"action": "reboot"}), ("/api/v2/clock", {"utc_ms": NOW})):
        assert admin.post(path, json=body).status_code == 409
    assert admin.post("/api/v2/checkup/fix/restart-wrennie").status_code == 409
    monkeypatch.setattr(power, "available", lambda: True)
    assert admin.post("/api/v2/power", json={"action": "reboot"}).status_code == 202
    assert json.loads((s.data.root / power.REQUEST).read_text())["action"] == "reboot"
    assert admin.post("/api/v2/power", json={"action": "format"}).status_code == 422
    assert admin.post("/api/v2/clock", json={"utc_ms": NOW}).json() == {"asked": "clock"}
    assert json.loads((s.data.root / power.REQUEST).read_text()) | {"asked_utc_ms": 0} == {
        "action": "clock",
        "utc_ms": NOW,
        "asked_utc_ms": 0,
    }
    assert admin.post("/api/v2/clock", json={"utc_ms": 5}).status_code == 422
    assert admin.post("/api/v2/checkup/fix/clock").status_code == 422  # no time given
    assert admin.post("/api/v2/checkup/fix/clock", json={"utc_ms": NOW}).status_code == 200
    admin.post("/api/v2/checkup/fix/restart-wrennie")
    assert json.loads((s.data.root / power.REQUEST).read_text())["action"] == "restart"
    monkeypatch.undo()

    # Logs: the latest lines, by level and by what they say; and everything kept, as a file.
    logs.setup()
    logging.getLogger("wrennie.test-app").warning("Roof: stream ended (retrying in 4 s)")
    shown = admin.get("/api/v2/logs", params={"level": "warning", "q": "roof"}).json()
    assert shown["lines"][-1]["text"] == "Roof: stream ended (retrying in 4 s)" and shown["detailed"] is False
    assert admin.get("/api/v2/logs", params={"level": "loud"}).status_code == 422
    kept = admin.get("/api/v2/logs.txt")
    assert "stream ended" in kept.text and "attachment" in kept.headers["content-disposition"]

    # Detailed logs are a setting, and apply at once.
    current = admin.get("/api/v2/settings").json()
    body = {k: v for k, v in current.items() if k not in ("revision", "applied_revision")}
    body["detailed_logs"] = True
    try:
        assert (
            admin.put(
                "/api/v2/settings", json={"revision": current["revision"], "settings": body}
            ).status_code
            == 200
        )
        assert logs.detailed() and admin.get("/api/v2/logs").json()["detailed"] is True
    finally:
        logs.set_detailed(False)

    # A diagnostics file to send when asking for help: nothing in it says where the station is,
    # or how to reach anything.
    settings = s.data.load()
    s.data.save(
        settings.model_copy(
            update={
                "station_name": "12 Elm Street",
                "sources": [
                    Source(name="Roof", kind="stream", url="rtsp://roof.example.net/audio"),
                    Source(name="Gate", kind="stream", url="http://gate.example.net/hunter2/live"),
                ],
                "front_page": FrontPage(
                    picture="camera",
                    camera_url="http://yard.example.net/snap?usr=a&pwd=hunter3",
                    note="The feeder at 12 Elm Street is filled on Sundays.",
                    caption="From the porch, Elm Street",
                ),
                "web_address": "http://oak-hill.example.net:8390",
                "revision": settings.revision + 1,
            }
        )
    )
    ctx.settings = s.data.load()
    SecretStore(s.data.root).save({"home_assistant": {"token": "long-lived-secret"}})
    # (A log written before addresses were left out of it.)
    s.data.logs.mkdir(parents=True, exist_ok=True)
    with open(s.data.logs / "wrennie.log", "a", encoding="utf-8") as old:
        old.write("2026-09-28 08:00:00 WARNING wrennie: http://gate.example.net/hunter2/live: refused\n")
        old.write("2026-09-28 08:00:01 WARNING wrennie: gate.example.net didn't answer\n")
        old.write("2026-09-28 08:00:02 INFO wrennie: 12 Elm Street is up\n")
    got = admin.get("/api/v2/diagnostics.zip")
    assert got.status_code == 200 and got.headers["content-type"] == "application/zip"
    bundle = zipfile.ZipFile(io.BytesIO(got.content))
    assert sorted(bundle.namelist()) == [
        "about.txt",
        "checkup.json",
        "health.json",
        "logs.txt",
        "settings.json",
        "system.json",
    ]
    everything = "".join(bundle.read(name).decode() for name in bundle.namelist())
    assert "gate" not in bundle.read("logs.txt").decode() and "refused" in bundle.read("logs.txt").decode()
    for private in (
        "38.62",
        "-90.19",
        "roof.example.net",
        "gate.example.net",
        "yard.example.net",
        "hunter",
        "oak-hill.example.net",
        "long-lived-secret",
        "Elm Street",  # (what its owner wrote: the station's name, its note and the picture's caption)
    ):
        assert private not in everything, private
    about = bundle.read("about.txt").decode()
    assert (
        about.startswith("Wrennie diagnostics") and f"Wrennie {__version__}" in about and "Check-up:" in about
    )
    shared = json.loads(bundle.read("settings.json"))
    assert (
        shared["location"] == {"set": True, "timezone": "America/Chicago"} and shared["web_address"] is True
    )
    assert shared["sources"][0]["url"] == "rtsp://…" and "hostname" not in json.loads(
        bundle.read("system.json")
    )

    # Whatever the station is called, its files can be read, and don't say so.
    for name in ("true", "null", "events", "status", "0.00", '"},{"'):
        s.data.save(s.data.load().model_copy(update={"station_name": name}))
        ctx.settings = s.data.load()
        named = zipfile.ZipFile(io.BytesIO(admin.get("/api/v2/diagnostics.zip").content))
        read = {n: json.loads(named.read(n)) for n in named.namelist() if n.endswith(".json")}
        assert read["health.json"]["database"].keys() == {"schema", "detections", "recordings", "bytes"}, name
        assert read["checkup.json"]["items"] and read["settings.json"]["station_name"] == "…"

    # A newer version: looked for when asked, and said with the rest of what the app knows.
    ctx.release_opener = GitHub("99.1.0")
    checked = admin.post("/api/v2/update/check").json()
    assert checked["latest"]["version"] == "99.1.0" and checked["latest"]["available"] is True
    assert checked["check"] is True and checked["automatic"] is True  # (as a station comes)
    assert admin.get("/api/v2/update").json()["latest"]["checked_utc_ms"] == NOW
    # One that was tried here and didn't work is said as that: it won't be installed tonight.
    assert checked["failed_here"] is False
    undone = {"state": "rolled back", "version": "99.1.0", "back_to": __version__, "why": "sound"}
    for old_too in (False, True):  # (unless the version before it got no sound either)
        (s.data.root / "update-status.json").write_text(json.dumps({**undone, "old_too": old_too}))
        assert admin.get("/api/v2/update").json()["failed_here"] is not old_too
    (s.data.root / "update-status.json").unlink()

    # Starting over: said first, then only for the words typed.
    preview = admin.get("/api/v2/start-over").json()
    assert preview["detections"] == 4 and preview["confirm"] == "start over"
    assert admin.post("/api/v2/start-over", json={"confirm": "yes"}).status_code == 422
    done = admin.post("/api/v2/start-over", json={"confirm": " Start Over "}).json()
    assert done["detections"] == 4 and admin.get("/api/v2/start-over").json()["detections"] == 0
    assert admin.get("/api/v2/species").json()["items"] == []
    actions = [r[0] for r in s.con.execute("SELECT action FROM audit_log ORDER BY id")]
    for expected in (
        "listening_paused",
        "listening_resumed",
        "listening_restarted",
        "power_reboot",
        "clock_set",
        "checkup_fix",
        "diagnostics_made",
        "started_over",
    ):
        assert expected in actions, expected
