"""Switching over from the BirdNET-Pi beside Wrennie, and going back (wrennie/switch.py), against a
stand-in computer: its services, its crontab, BirdNET-Pi's settings and recordings, and Wrennie's
own settings. Nothing runs as root and no real service is touched."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
from array import array
from pathlib import Path

import pytest

from wrennie import switch
from wrennie.settings import DataDir, Settings, Source

CRONTAB = """\
# /etc/crontab: system-wide crontab
SHELL=/bin/sh
17 *	* * *	root	cd / && run-parts --report /etc/cron.hourly
#birdnet
0 3 * * 0 pi /usr/local/bin/update_birdnet.sh -a >/dev/null 2>&1
#birdnet
*/5 * * * * pi /usr/local/bin/disk_check.sh >/dev/null 2>&1
#birdnet
0 2 * * * pi /usr/local/bin/disk_species_clean.sh >/dev/null 2>&1
#birdnet
*/3 * * * * pi /usr/local/bin/cleanup.sh >/dev/null 2>&1
#birdnet
@reboot pi /usr/local/bin/cleanup.sh >/dev/null 2>&1
#birdnet weather sync
0 * * * * pi /home/pi/BirdNET-Pi/birdnet/bin/python3 /home/pi/BirdNET-Pi/scripts/utils/weather.py >/dev/null 2>&1
#birdnet
0 1 * * 1 pi /usr/local/bin/weekly_report.sh >/dev/null 2>&1
"""
MIC = "plughw:CARD=Device,DEV=0"
# BirdNET-Pi's own services, linked into /etc/systemd/system from its folder (as its installer
# leaves them): a link there is in the way of a mask.
LINKED = (
    "birdnet_recording.service",
    "livestream.service",
    "birdnet_analysis.service",
    "spectrogram_viewer.service",
    "chart_viewer.service",
    "birdnet_log.service",
)
BUSY = b"arecord: main:831: audio open error: Device or resource busy"
# The sound cards, as "arecord -l" lists them: the board's own first, a USB microphone second.
CARDS = """\
**** List of CAPTURE Hardware Devices ****
card 0: Headphones [bcm2835 Headphones], device 0: bcm2835 Headphones [bcm2835 Headphones]
  Subdevices: 8/8
card 2: Device [USB PnP Sound Device], device 0: USB Audio [USB Audio]
  Subdevices: 1/1
card 3: Mic [Field Recorder], device 1: USB Audio [USB Audio]
"""


class Computer:
    """A stand-in for the computer's services and the commands the switch runs."""

    def __init__(self, tmp: Path, *, sound: bool = True, stereo_only: bool = False) -> None:
        self.units = {
            "birdnet_recording.service": {"enabled": "enabled", "active": True},
            "custom_recording.service": {"enabled": "disabled", "active": False},
            "livestream.service": {"enabled": "enabled", "active": True},
            "birdnet_analysis.service": {"enabled": "enabled", "active": True},
            "icecast2.service": {"enabled": "generated", "active": True},
            "spectrogram_viewer.service": {"enabled": "enabled", "active": True},
            "chart_viewer.service": {"enabled": "enabled", "active": True},
            "birdnet_stats.service": {"enabled": "disabled", "active": False},
            "birdnet_log.service": {"enabled": "enabled", "active": True},
            "web_terminal.service": {"enabled": "disabled", "active": False},  # its owner masked it
            "caddy.service": {"enabled": "enabled", "active": True},
            "php8.2-fpm.service": {"enabled": "enabled", "active": True},
            "wrennie.service": {"enabled": "enabled", "active": True},
        }
        self.masked: set[str] = {"web_terminal.service"}
        self.links = {u: f"/home/pi/BirdNET-Pi/templates/{u}" for u in LINKED}
        self.commands: list[list[str]] = []
        self.sound, self.stereo_only = sound, stereo_only
        self.birdnet = True  # Wrennie has BirdNET's files
        self.busy = 0  # how many more times the microphone is still held by something else
        self.cards = CARDS
        self.word_while_working: dict | None = None
        self.data = DataDir(tmp / "wrennie")
        self.data.save(
            Settings(
                station_name="Oak Hill",
                sources=[Source(name="BirdNET-Pi", kind="stream", url="http://127.0.0.1:8000/stream")],
            )
        )
        self.recs = tmp / "BirdSongs"
        (self.recs / "StreamData").mkdir(parents=True)
        for i in range(3):  # recordings BirdNET-Pi hasn't analysed yet
            (self.recs / "StreamData" / f"2026-10-15-birdnet-06-0{i}-00.wav").write_bytes(b"RIFF")
        conf = tmp / "birdnet.conf"
        conf.write_text(f'BIRDNET_USER=pi\nRECS_DIR="{self.recs}"\n', encoding="utf-8")
        crontab = tmp / "crontab"
        crontab.write_text(CRONTAB, encoding="utf-8")
        self.host = switch.Host(
            data=self.data.root,
            state=tmp / "root" / "state.json",
            crontab=crontab,
            conf=conf,
            drop_in=tmp / "systemd" / "wrennie.service.d" / "birdnet-pi.conf",
            system=tmp / "systemd",
            readlink=self._readlink,
            symlink=self._symlink,
            run=self,
            sleep=self.analyse_one,
            clock=lambda: 1_790_000_000.0,
            port_free=lambda port: True,
            disk=lambda path: (1, 1000 * switch.GB),  # one big disk, BirdNET-Pi's recordings on it too
        )

    def analyse_one(self, seconds: float) -> None:
        """BirdNET-Pi's analysis takes one recording from StreamData while the switch waits."""
        waiting = sorted((self.recs / "StreamData").glob("*.wav"))
        if waiting and self.units["birdnet_analysis.service"]["active"]:
            waiting[0].unlink()

    def _readlink(self, path) -> str:
        unit = Path(path).name
        if unit in self.masked:
            return "/dev/null"
        if unit in self.links:
            return self.links[unit]
        raise FileNotFoundError(unit)

    def _symlink(self, target: str, path) -> None:
        self.links[Path(path).name] = target

    def __call__(self, command, **kwargs) -> subprocess.CompletedProcess:
        self.commands.append(list(command))
        if command[0] == "runuser":
            return self._as_station(command[command.index("wrennie.switch") + 1 :])
        if command[0] == "arecord":
            return subprocess.CompletedProcess(command, 0, self.cards, "")
        assert command[0] == "systemctl", command
        verb, *rest = command[1:]
        unit = rest[-1] if rest else ""
        known = self.units.get(unit)
        if verb == "stop" and self.word_while_working is None:
            self.word_while_working = switch.last(self.data.root) or {}
        out, code = "", 0
        if verb == "is-enabled":
            if known is None:
                return subprocess.CompletedProcess(
                    command, 1, "", f"Failed to get unit file state for {unit}"
                )
            out = "masked" if unit in self.masked else known["enabled"]
        elif verb == "is-active":
            out = "active" if known and known["active"] else "inactive"
        elif verb == "list-unit-files":
            out = "php8.2-fpm.service enabled enabled\n"
        elif verb == "stop" and known:
            known["active"] = False
        elif verb == "start" and known:
            if unit in self.masked:
                return subprocess.CompletedProcess(
                    command, 1, "", f"Failed to start {unit}: Unit {unit} is masked."
                )
            known["active"] = True
        elif verb == "mask" and known:
            if unit in self.links and "--force" not in rest:
                return subprocess.CompletedProcess(
                    command, 1, "", f"Failed to mask unit: File '/etc/systemd/system/{unit}' already exists."
                )
            self.links.pop(unit, None)  # (the mask takes the link's place)
            self.masked.add(unit)
        elif verb == "unmask":
            self.masked.discard(unit)
        elif verb == "enable" and known:
            known["enabled"] = "enabled"
        elif verb == "disable" and known:
            known["enabled"] = "disabled"
        return subprocess.CompletedProcess(command, code, out + "\n", "")

    def _as_station(self, args: list[str]) -> subprocess.CompletedProcess:
        if args[0] == "level":
            if self.busy:
                self.busy -= 1
                run = lambda command, **kwargs: subprocess.CompletedProcess(command, 1, b"", BUSY)  # noqa: E731
                return subprocess.CompletedProcess(args, 0, json.dumps(switch.level(MIC, run=run)), "")
            heard = switch.level(args[args.index("--device") + 1], run=self._arecord)
            return subprocess.CompletedProcess(args, 0, json.dumps(heard), "")
        if args[0] == "birdnet":
            said = (
                ""
                if self.birdnet
                else "BirdNET hasn't been downloaded yet. BirdNET-Pi goes on running the station."
            )
            return subprocess.CompletedProcess(args, int(not self.birdnet), "", said)
        assert args[0] in ("sources", "room")
        out, said = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(said):
            code = switch.main(args)
        return subprocess.CompletedProcess(args, code, out.getvalue(), said.getvalue())

    def _arecord(self, command, **kwargs) -> subprocess.CompletedProcess:
        channels = int(command[command.index("-c") + 1])
        if self.stereo_only and channels == 1:
            return subprocess.CompletedProcess(
                command, 1, b"", b"arecord: set_params: Channels count non available"
            )
        samples = array("h", [(i * 37) % 900 - 450 if self.sound else 0 for i in range(48000 * channels)])
        return subprocess.CompletedProcess(command, 0, samples.tobytes(), b"")

    def sources(self) -> list[tuple[str, bool]]:
        return [(s.device if s.kind == "alsa" else s.url, s.enabled) for s in self.data.load().sources]

    def standing(self) -> dict:
        return {
            u: (("masked" if u in self.masked else s["enabled"]), s["active"]) for u, s in self.units.items()
        }


def test_switching_over_and_back_leaves_birdnet_pi_as_it_was(tmp_path):
    pc = Computer(tmp_path)
    before, linked = pc.standing(), dict(pc.links)
    steps = switch.over(pc.host, MIC)
    assert steps[0] == "BirdNET-Pi stopped recording."
    assert "finished analyzing what it had recorded" in steps[1]  # it was let finish
    assert not list((pc.recs / "StreamData").glob("*.wav"))
    # Every service of BirdNET-Pi's is stopped and masked (the one its owner masked stays masked).
    after = pc.standing()
    birdnet_pi = [u for u in before if u != "wrennie.service"]
    assert all(after[u] == ("masked", False) for u in birdnet_pi)
    assert after["wrennie.service"] == ("enabled", True)  # and Wrennie runs, on the microphone
    assert pc.sources() == [("http://127.0.0.1:8000/stream", False), (MIC, True)]
    # The microphone was tried as the station's user, before anything of BirdNET-Pi's was masked.
    tried = next(i for i, c in enumerate(pc.commands) if c[0] == "runuser" and "level" in c)
    assert pc.commands[tried][:7] == ["runuser", "-u", "wrennie", "-g", "wrennie", "-G", "audio"]
    assert tried < min(i for i, c in enumerate(pc.commands) if c[1:2] == ["mask"])
    # Its jobs are paused, its marks kept (so its updater doesn't put them back), and port 80 is Wrennie's.
    # (All but its tidying, which keeps the disk from filling: see the test of it below.)
    paused = pc.host.crontab.read_text(encoding="utf-8")
    assert paused.count(switch.PAUSED) == 6 and paused.count("#birdnet") == 7
    assert "\n0 1 * * 1 pi /usr/local/bin/weekly_report.sh" not in paused
    assert "\n*/5 * * * * pi /usr/local/bin/disk_check.sh" in paused
    assert any("tidying of its recordings carries on" in step for step in steps)
    assert "WRENNIE_ALSO_PORT=80" in pc.host.drop_in.read_text(encoding="utf-8")
    noted = json.loads(pc.host.state.read_text(encoding="utf-8"))
    assert noted["switched"] is True
    # A service linked from BirdNET-Pi's folder was masked over its link, and the link written down.
    assert noted["links"] == linked and not pc.links
    assert ["systemctl", "mask", "--force", "birdnet_analysis.service"] in pc.commands
    assert ["systemctl", "mask", "--force", "caddy.service"] not in pc.commands  # (not linked: a plain mask)
    with pytest.raises(switch.Refused, match="already taken over"):
        switch.over(pc.host, MIC)

    mark = len(pc.commands)
    steps = switch.back(pc.host)
    assert pc.standing() == before  # each service as it stood, the owner's masked one still masked
    assert pc.links == linked  # and linked where it was
    assert not pc.host.drop_in.parent.exists()  # nothing of the port-80 setting is left, its folder neither
    assert pc.host.crontab.read_text(encoding="utf-8") == CRONTAB  # every job as it was written
    assert not pc.host.drop_in.exists() and not pc.host.state.exists()
    assert pc.sources() == [("http://127.0.0.1:8000/stream", True), (MIC, False)]
    assert steps[-1] == "BirdNET-Pi's services are as they were, and it listens again."
    # Wrennie let go of the microphone and port 80 before BirdNET-Pi took them back, and started last.
    going_back = pc.commands[mark:]
    recording = going_back.index(["systemctl", "start", "birdnet_recording.service"])
    assert going_back.index(["systemctl", "stop", "wrennie.service"]) < recording
    assert next(i for i, c in enumerate(going_back) if c[0] == "runuser" and "stream" in c) < recording
    assert going_back.index(["systemctl", "start", "caddy.service"]) < recording
    assert going_back[-1] == ["systemctl", "start", "wrennie.service"]


def test_a_note_in_another_alphabet_doesnt_stand_in_the_way(tmp_path):
    """/etc/crontab with a note saved by an old editor (Latin-1, not UTF-8). Reading it failed: such a
    station couldn't be moved, and with one added after the move, going back ended there, with
    BirdNET-Pi still held back and Wrennie stopped."""
    pc = Computer(tmp_path)
    before, note = pc.standing(), "# sauvegarde d\u00e9marr\u00e9e la nuit\n".encode("latin-1")
    jobs = note + CRONTAB.encode()
    pc.host.crontab.write_bytes(jobs)
    switch.over(pc.host, MIC)
    assert pc.host.crontab.read_bytes().startswith(note + b"# /etc/crontab")
    assert pc.host.crontab.read_bytes().count(switch.PAUSED.encode()) == 6
    pc.host.crontab.write_bytes(pc.host.crontab.read_bytes() + note)
    switch.back(pc.host)
    assert pc.host.crontab.read_bytes() == jobs + note and pc.standing() == before


@pytest.mark.skipif(os.name == "nt", reason="Windows has no such permissions")
def test_a_crontab_closed_to_others_stays_closed(tmp_path):
    """Some keep a password in a job, and /etc/crontab closed to everyone else for it. The move opened it."""
    pc = Computer(tmp_path)
    for mode in (0o600, 0o644):
        pc.host.crontab.chmod(mode)
        assert switch._crontab(pc.host, switch.pause_jobs) and switch._crontab(pc.host, switch.resume_jobs)
        assert pc.host.crontab.stat().st_mode & 0o777 == mode


def test_a_microphone_that_gives_no_sound_changes_nothing(tmp_path):
    pc = Computer(tmp_path, sound=False)
    before, sources = pc.standing(), pc.sources()
    with pytest.raises(switch.Refused, match="no sound at all.*BirdNET-Pi was put back as it was"):
        switch.over(pc.host, MIC)
    assert pc.standing() == before and pc.sources() == sources
    assert pc.host.crontab.read_text(encoding="utf-8") == CRONTAB
    assert not pc.host.drop_in.exists() and not pc.host.state.exists()


def test_a_microphone_still_held_is_waited_for(tmp_path):
    """BirdNET-Pi records through PulseAudio, which keeps the sound card for some seconds after the
    recording stops: the microphone is tried again, not given up on."""
    pc = Computer(tmp_path)
    pc.busy = 2
    steps = switch.over(pc.host, MIC)
    assert "The microphone was tried, and it hears." in steps and pc.sources()[-1] == (MIC, True)
    # Held for good (another program records from it), it is given up on, and nothing has changed.
    pc = Computer(tmp_path / "held")
    pc.busy = 10_000
    ticks = iter(range(0, 10_000, 10))
    pc.host.clock = lambda: 1_790_000_000.0 + next(ticks)
    before, linked = pc.standing(), dict(pc.links)
    with pytest.raises(switch.Refused, match="busy.*BirdNET-Pi was put back as it was"):
        switch.over(pc.host, MIC)
    assert pc.standing() == before and pc.links == linked and not pc.host.state.exists()


def test_a_switch_cut_short_is_still_undone(tmp_path):
    """The power goes while services are being masked: what was masked by then is written down,
    and going back unmasks those and any other that is masked now and wasn't before."""
    pc = Computer(tmp_path)
    before, linked = pc.standing(), dict(pc.links)
    switch.over(pc.host, MIC)
    noted = json.loads(pc.host.state.read_text(encoding="utf-8"))
    noted.update(switched=False, masked=noted["masked"][:3])  # as it stood part of the way through
    pc.host.state.write_text(json.dumps(noted), encoding="utf-8")
    switch.back(pc.host)
    assert pc.standing() == before
    # (A link the note no longer has is made again by enabling the service, as systemd itself does:
    # the stand-in doesn't, so only the ones written down are back here.)
    assert {u: t for u, t in pc.links.items() if u in noted["links"]} == {
        u: t for u, t in linked.items() if u in noted["links"]
    }


@pytest.mark.parametrize("cut", ["masking", "listening", "analysing"])
def test_a_switch_cut_short_and_tried_again_still_has_its_way_back(tmp_path, monkeypatch, cut):
    """The power goes part of the way through, and the move is started again: what the first one had
    done is undone from its own note before the second writes one, so going back gives BirdNET-Pi as
    it was before either. (The second used to take the services the first had masked for ones their
    owner had: they stayed masked for good, and nothing listened.)"""

    class PowerCut(BaseException):
        pass

    pc = Computer(tmp_path)
    before, linked, jobs = pc.standing(), dict(pc.links), pc.host.crontab.read_text(encoding="utf-8")
    sources = pc.sources()

    def power_cut(*_args, **_kwargs):
        raise PowerCut

    with monkeypatch.context() as m:
        m.setattr(switch, "put_back", power_cut)  # (nothing runs after a power cut)
        if cut == "masking":
            real, count = switch._mask, []

            def mask(host, unit, state):
                if len(count) == 4:
                    power_cut()
                count.append(unit)
                real(host, unit, state)

            m.setattr(switch, "_mask", mask)
        elif cut == "listening":
            m.setattr(switch, "keep_free", power_cut)
        else:
            m.setattr(switch, "recordings_waiting", power_cut)
        with pytest.raises(PowerCut):
            switch.over(pc.host, MIC)
    assert pc.standing() != before and not json.loads(pc.host.state.read_text(encoding="utf-8"))["switched"]
    switch.over(pc.host, MIC)
    assert pc.sources()[-1] == (MIC, True)
    switch.back(pc.host)
    assert pc.standing() == before and pc.links == linked and not pc.host.state.exists()
    assert pc.host.crontab.read_text(encoding="utf-8") == jobs
    assert dict(pc.sources())[sources[0][0]] is True


@pytest.mark.parametrize("how", [KeyboardInterrupt, switch.Stopped("it was stopped"), RuntimeError("a bug")])
def test_a_switch_stopped_from_outside_puts_birdnet_pi_back(tmp_path, how):
    """Ctrl+C, the window it runs in closed, or a fault nobody foresaw: BirdNET-Pi listens again."""
    pc = Computer(tmp_path)
    before = pc.standing()

    def stopped(_seconds):
        raise how

    pc.host.sleep = stopped
    expected = RuntimeError if isinstance(how, RuntimeError) else switch.Refused
    with pytest.raises(
        expected, match="a bug" if expected is RuntimeError else "It was stopped. BirdNET-Pi was put"
    ):
        switch.over(pc.host, MIC)
    assert pc.standing() == before and not pc.host.state.exists()


def test_a_way_back_that_couldnt_be_taken_yet_is_kept(tmp_path):
    """While the computer shuts down nothing can be started or unmasked: the note stays, and the
    next switch, or going back, finishes what this one couldn't."""
    pc = Computer(tmp_path)
    before = pc.standing()
    switch.over(pc.host, MIC)
    noted = json.loads(pc.host.state.read_text(encoding="utf-8"))
    pc.host.state.write_text(json.dumps({**noted, "switched": False}), encoding="utf-8")
    real, pc.deaf = pc.host.run, True

    def run(command, **kwargs):
        if pc.deaf and command[0] == "systemctl" and command[1] in ("unmask", "start", "enable"):
            return subprocess.CompletedProcess(command, 1, "", "Transaction is destructive")
        return real(command, **kwargs)

    pc.host.run = run
    assert switch.undo_unfinished(pc.host) and pc.host.state.exists()
    pc.deaf = False
    assert switch.undo_unfinished(pc.host) and not pc.host.state.exists()
    assert {u: s for u, s in pc.standing().items() if u != "wrennie.service"} == {
        u: s for u, s in before.items() if u != "wrennie.service"
    }
    assert switch.undo_unfinished(pc.host) is False  # (nothing left to undo)


def _breaks(pc, how, *, times=99):
    """The commands ``how(command)`` names never end, as many ``times`` as it takes."""
    real, left = pc.host.run, [times]

    def run(command, **kwargs):
        if left[0] and how(command):
            left[0] -= 1
            raise subprocess.TimeoutExpired(command, kwargs.get("timeout") or 90)
        return real(command, **kwargs)

    pc.host.run = run


@pytest.mark.parametrize(
    "stuck",
    [
        lambda c: "sources" in c and "stream" in c,  # setting Wrennie back to BirdNET-Pi's stream
        lambda c: "room" in c,
        lambda c: c[:2] == ["systemctl", "stop"],
        lambda c: c[:2] == ["systemctl", "daemon-reload"],
        lambda c: c[:2] == ["systemctl", "list-unit-files"],
    ],
)
def test_no_step_that_never_ends_leaves_the_computer_without_a_station(tmp_path, stuck):
    """Going back once stopped at the first step that failed, with BirdNET-Pi still masked and
    Wrennie stopped: neither app listened."""
    pc = Computer(tmp_path)
    before = pc.standing()
    switch.over(pc.host, MIC)
    _breaks(pc, stuck)
    switch.ask(pc.data.root, "back")
    switch.handle(pc.data.root / switch.REQUEST, pc.host)
    said = switch.last(pc.data.root)
    after = pc.standing()
    assert after["birdnet_recording.service"] == before["birdnet_recording.service"] == ("enabled", True)
    assert after["birdnet_analysis.service"] == ("enabled", True)
    assert after["wrennie.service"] == ("enabled", True)
    assert said["ok"] and not said["switched"] and pc.host.crontab.read_text(encoding="utf-8") == CRONTAB
    assert not pc.host.state.exists()


def test_a_full_disk_keeps_its_way_back(tmp_path, monkeypatch):
    """Nothing can be written: BirdNET-Pi runs again all the same, and the jobs that couldn't be put
    back in /etc/crontab are put back when it is asked for once more."""
    pc = Computer(tmp_path)
    before = pc.standing()
    switch.over(pc.host, MIC)
    paused = pc.host.crontab.read_text(encoding="utf-8")
    real = switch.os.write

    def full(fd, data):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(switch.os, "write", full)
    with pytest.raises(switch.Refused, match="scheduled jobs in .*No space left.* Go back once more"):
        switch.back(pc.host)
    assert pc.standing() == before  # it listens, and Wrennie runs beside it
    assert pc.host.crontab.read_text(encoding="utf-8") == paused  # whole, never half-written
    assert not [p for p in pc.host.crontab.parent.iterdir() if ".wrennie-" in p.name]
    assert json.loads(pc.host.state.read_text(encoding="utf-8"))["switched"]
    monkeypatch.setattr(switch.os, "write", real)
    switch.back(pc.host)
    assert pc.host.crontab.read_text(encoding="utf-8") == CRONTAB and not pc.host.state.exists()
    assert pc.standing() == before


def test_a_disk_that_fills_part_way_is_written_whole_or_not_at_all(tmp_path, monkeypatch):
    path, real = tmp_path / "crontab", switch.os.write
    path.write_text("as it was", encoding="utf-8")
    monkeypatch.setattr(switch.os, "write", lambda fd, data: real(fd, bytes(data[:7])))
    switch._write_root_file(path, CRONTAB, 0o644)
    assert path.read_text(encoding="utf-8") == CRONTAB


def test_a_service_still_held_back_can_be_asked_for_again(tmp_path):
    pc = Computer(tmp_path)
    before = pc.standing()
    switch.over(pc.host, MIC)
    _breaks(pc, lambda c: c == ["systemctl", "unmask", "birdnet_recording.service"], times=1)
    switch.ask(pc.data.root, "back")
    request = pc.data.root / switch.REQUEST
    switch.handle(request, pc.host)
    said = switch.last(pc.data.root)
    assert not said["ok"] and said["switched"]  # the app still offers to go back
    assert "still holds back birdnet_recording.service" in said["message"]
    assert pc.standing()["birdnet_analysis.service"] == ("enabled", True)  # the rest runs
    switch.ask(pc.data.root, "back")
    switch.handle(request, pc.host)
    assert switch.last(pc.data.root)["ok"] and pc.standing() == before


def test_a_service_that_wont_start_is_named(tmp_path):
    pc = Computer(tmp_path)
    switch.over(pc.host, MIC)
    _breaks(pc, lambda c: c == ["systemctl", "start", "birdnet_analysis.service"])
    done = switch.back(pc.host)
    assert any(s.startswith("birdnet_analysis.service didn't start.") for s in done)
    assert not any("it listens again" in s for s in done)


def test_a_fault_nobody_foresaw_is_said_too(tmp_path, monkeypatch):
    pc = Computer(tmp_path)

    def fault(*_args):
        raise RuntimeError("a bug")

    monkeypatch.setattr(switch, "over", fault)
    switch.ask(pc.data.root, "over", microphone=MIC)
    switch.handle(pc.data.root / switch.REQUEST, pc.host)
    said = switch.last(pc.data.root)
    assert not said["ok"] and "a bug" in said["message"] and "working" not in said


def test_no_station_is_taken_over_without_birdnet(tmp_path):
    pc = Computer(tmp_path)
    pc.birdnet = False
    before = pc.standing()
    with pytest.raises(switch.Refused, match="BirdNET hasn't been downloaded yet"):
        switch.over(pc.host, MIC)
    assert pc.standing() == before and not pc.host.state.exists()
    assert not any(c[:2] == ["systemctl", "stop"] for c in pc.commands)


def test_the_microphones_here():
    listed = """**** List of CAPTURE Hardware Devices ****
card 0: Loopback [Loopback], device 0: Loopback PCM [Loopback PCM]
  Subdevices: 8/8
  Subdevice #0: subdevice #0
card 2: Device [USB PnP Sound Device], device 0: USB Audio [USB Audio]
  Subdevices: 0/1
  Subdevice #0: subdevice #0
card 3: Weird;Name [Odd Card], device 0: Odd [Odd]
"""
    asked = []

    def run(command, **kwargs):
        asked.append(command)
        return subprocess.CompletedProcess(command, 0, listed, "")

    assert switch.microphones(run) == [
        {"device": "plughw:CARD=Device,DEV=0", "name": "USB PnP Sound Device"},  # USB first
        {"device": "plughw:CARD=Loopback,DEV=0", "name": "Loopback"},
    ]  # (and nothing whose name couldn't be a microphone's)
    assert asked == [["arecord", "-l"]]  # listed, never opened

    def missing(command, **kwargs):
        raise FileNotFoundError("arecord")

    assert switch.microphones(missing) == []


def test_a_card_that_only_records_in_stereo_is_tried_in_stereo(tmp_path):
    pc = Computer(tmp_path, stereo_only=True)
    switch.over(pc.host, MIC)
    assert pc.sources()[-1] == (MIC, True)


def test_without_a_microphone_wrennie_keeps_to_its_own_streams(tmp_path):
    pc = Computer(tmp_path)
    before = pc.standing()
    with pytest.raises(switch.Refused, match="Choose a microphone or a stream"):
        switch.over(pc.host, None)  # nothing else to listen to: nothing is stopped at all
    assert pc.standing() == before and not any(c[1:2] == ["stop"] for c in pc.commands)
    settings = pc.data.load()
    settings.sources.append(Source(name="Camera", kind="stream", url="rtsp://camera.local/audio"))
    pc.data.save(settings)
    switch.over(pc.host, None)
    assert pc.sources() == [("http://127.0.0.1:8000/stream", False), ("rtsp://camera.local/audio", True)]


def test_port_80_taken_by_something_else_is_left_to_it(tmp_path):
    pc = Computer(tmp_path)
    pc.host.port_free = lambda port: False
    steps = switch.over(pc.host, MIC)
    assert "stays on its own port only" in steps[-1] and not pc.host.drop_in.exists()


def test_no_birdnet_pi_here(tmp_path):
    pc = Computer(tmp_path)
    del pc.units["birdnet_analysis.service"]
    with pytest.raises(switch.Refused, match="no BirdNET-Pi on this computer"):
        switch.over(pc.host, MIC)
    assert not any(c[1:2] == ["stop"] for c in pc.commands)


def test_going_back_by_hand_without_the_note(tmp_path):
    """The note of how things stood is lost: every service of BirdNET-Pi's is unmasked, and the
    ones that start at boot are started."""
    pc = Computer(tmp_path)
    switch.over(pc.host, MIC)
    pc.host.state.unlink()
    switch.back(pc.host)
    standing = pc.standing()
    assert standing["birdnet_recording.service"] == ("enabled", True)
    assert standing["birdnet_stats.service"] == ("disabled", False)
    assert standing["web_terminal.service"] == ("disabled", False)  # unmasked, but never started
    assert pc.host.crontab.read_text(encoding="utf-8") == CRONTAB


def test_pausing_jobs_is_exact_and_done_once():
    paused, count = switch.pause_jobs(CRONTAB)
    assert count == 7 and switch.pause_jobs(paused) == (paused, 0)  # paused already: left so
    assert "17 *\t* * *\troot\tcd / && run-parts" in paused  # nothing else of the crontab is touched
    assert switch.resume_jobs(paused) == (CRONTAB, 7)
    assert switch.resume_jobs(CRONTAB) == (CRONTAB, 0)
    # With its tidying left running, that one job stays as it is written, and the rest are paused.
    paused, count = switch.pause_jobs(CRONTAB, keep_tidying=True)
    assert count == 6 and switch.pause_jobs(paused, keep_tidying=True) == (paused, 0)
    assert "#birdnet\n*/5 * * * * pi /usr/local/bin/disk_check.sh >/dev/null 2>&1\n" in paused
    assert switch.PAUSED + "0 2 * * * pi /usr/local/bin/disk_species_clean.sh" in paused
    assert switch.resume_jobs(paused) == (CRONTAB, 6)


def test_its_tidying_carries_on_and_wrennie_fills_the_disk_as_birdnet_pi_did(tmp_path):
    """BirdNET-Pi kept its disk nearly full, deleting its oldest recordings to stay under a limit.
    Having taken over, Wrennie's recordings are what fills the disk: BirdNET-Pi's tidying is left
    running to make room for them, and Wrennie keeps less free than BirdNET-Pi's limit leaves (or
    it would stop keeping recordings before that tidying ever started). Going back undoes both."""
    pc = Computer(tmp_path)
    pc.host.disk = lambda path: (1, 64 * switch.GB)  # a 64 GB card: BirdNET-Pi deletes with 3.2 GB free
    settings = pc.data.load()
    settings.storage.min_free_gb = 3.7  # as the installer set it beside BirdNET-Pi: its 3.2 GB and more
    pc.data.save(settings)
    assert switch.room_to_keep(pc.host) == 1.6
    steps = switch.over(pc.host, MIC)
    assert pc.data.load().storage.min_free_gb == 1.6
    assert "Wrennie keeps 1.6 GB of the disk free now (beside BirdNET-Pi it kept 3.7 GB free)." in steps
    assert json.loads(pc.host.state.read_text(encoding="utf-8"))["keep_free_gb"] == 3.7
    assert "\n*/5 * * * * pi /usr/local/bin/disk_check.sh" in pc.host.crontab.read_text(encoding="utf-8")
    switch.back(pc.host)
    assert pc.data.load().storage.min_free_gb == 3.7
    assert pc.host.crontab.read_text(encoding="utf-8") == CRONTAB

    # A station that already keeps less free than that is left as it is (nothing to put back).
    settings = pc.data.load()
    settings.storage.min_free_gb = 1.0
    pc.data.save(settings)
    steps = switch.over(pc.host, MIC)
    assert pc.data.load().storage.min_free_gb == 1.0 and not any("of the disk free" in s for s in steps)
    assert "keep_free_gb" not in json.loads(pc.host.state.read_text(encoding="utf-8"))
    switch.back(pc.host)
    assert pc.data.load().storage.min_free_gb == 1.0

    # A small card, and a limit that isn't a number: never under the least the setting takes.
    pc.host.disk = lambda path: (1, 8 * switch.GB)
    assert switch.room_to_keep(pc.host) == 0.5
    pc.host.conf.write_text(f'RECS_DIR="{pc.recs}"\nPURGE_THRESHOLD=lots\n', encoding="utf-8")
    pc.host.disk = lambda path: (1, 64 * switch.GB)
    assert switch.room_to_keep(pc.host) == 1.6  # (BirdNET-Pi's own default: 95)
    # Its recordings on another disk than Wrennie's: nothing of its tidying is Wrennie's.
    pc.host.disk = lambda path: (2 if path == pc.recs else 1, 64 * switch.GB)
    assert switch.room_to_keep(pc.host) is None


def test_set_never_to_delete_recordings_its_tidying_is_paused_too(tmp_path):
    """Its owner chose that BirdNET-Pi never deletes recordings (Disk Management: Keep): then its
    disk job deletes nothing and would only stop its services, so it is paused with the rest, and
    Wrennie keeps as much of the disk free as it did (it stops keeping new recordings when the disk
    is nearly full, and says so: its own default)."""
    pc = Computer(tmp_path)
    pc.host.disk = lambda path: (1, 64 * switch.GB)
    pc.host.conf.write_text(f'BIRDNET_USER=pi\nRECS_DIR="{pc.recs}"\nFULL_DISK=keep\n', encoding="utf-8")
    settings = pc.data.load()
    settings.storage.min_free_gb = 3.7
    pc.data.save(settings)
    steps = switch.over(pc.host, MIC)
    assert pc.host.crontab.read_text(encoding="utf-8").count(switch.PAUSED) == 7
    assert pc.data.load().storage.min_free_gb == 3.7
    assert not any("tidying" in step or "of the disk free" in step for step in steps)
    switch.back(pc.host)
    assert pc.host.crontab.read_text(encoding="utf-8") == CRONTAB


def test_the_installer_has_wrennie_listen_to_what_birdnet_pi_did(tmp_path):
    """Taking over without anyone having chosen a microphone (the installer does, once Wrennie is
    installed): what the station has of its own when it has any, else the sound card BirdNET-Pi
    recorded from, else the first there is (USB first). With nothing to listen to it is refused
    before anything of BirdNET-Pi's is touched."""
    found = switch._cards(Computer(tmp_path / "cards"))
    assert [f["device"] for f in found] == [
        "plughw:CARD=Device,DEV=0",  # plugged in over USB: before the board's own
        "plughw:CARD=Headphones,DEV=0",
        "plughw:CARD=Mic,DEV=1",
    ]
    assert switch.microphones(Computer(tmp_path / "listed"))[0] == {
        "device": MIC,
        "name": "USB PnP Sound Device",
    }
    assert switch.pick({}, found) == MIC
    assert switch.pick({"REC_CARD": "default"}, found) == MIC
    assert switch.pick({"REC_CARD": "hw:3,1"}, found) == "plughw:CARD=Mic,DEV=1"
    assert switch.pick({"REC_CARD": "plughw:3"}, found) == "plughw:CARD=Mic,DEV=1"
    assert switch.pick({"REC_CARD": "dsnoop:CARD=Mic,DEV=1"}, found) == "plughw:CARD=Mic,DEV=1"
    assert switch.pick({"REC_CARD": "sysdefault:CARD=Headphones"}, found) == "plughw:CARD=Headphones,DEV=0"
    assert switch.pick({"REC_CARD": "hw:7,0"}, found) == MIC  # a card that isn't here any more
    assert switch.pick({"REC_CARD": "hw:1,0"}, []) is None

    pc = Computer(tmp_path / "microphone")
    before = pc.standing()
    assert switch.choose(pc.host) == MIC
    assert pc.standing() == before  # (only looked at)
    switch.over(pc.host, switch.choose(pc.host))
    assert pc.sources() == [("http://127.0.0.1:8000/stream", False), (MIC, True)]

    # A station with a stream of its own already: it keeps to that, and no microphone is opened.
    own = Computer(tmp_path / "own")
    settings = own.data.load()
    settings.sources.append(Source(name="Camera", kind="stream", url="rtsp://192.168.1.20/cam"))
    own.data.save(settings)
    assert switch.choose(own.host) is None

    # BirdNET-Pi listens to cameras, whose passwords aren't brought over: Wrennie can't take those
    # over by itself. And a computer with no microphone at all.
    cameras = Computer(tmp_path / "cameras")
    cameras.host.conf.write_text(
        "RTSP_STREAM=rtsp://192.168.1.20/cam,rtsp://192.168.1.21/cam" + chr(10), encoding="utf-8"
    )
    with pytest.raises(switch.Refused, match="listens to 2 camera streams"):
        switch.choose(cameras.host)
    none = Computer(tmp_path / "none")
    none.cards = "**** List of CAPTURE Hardware Devices ****" + chr(10)
    with pytest.raises(switch.Refused, match="No microphone was found"):
        switch.choose(none.host)
    assert none.standing() == before and cameras.standing() == before


def test_the_app_asks_and_hears_how_it_went(tmp_path):
    pc = Computer(tmp_path)
    switch.ask(pc.data.root, "over", microphone=MIC)
    request = pc.data.root / switch.REQUEST
    assert json.loads(request.read_text())["microphone"] == MIC
    switch.handle(request, pc.host)
    assert not request.exists()  # removed, so it is never done twice
    status = switch.last(pc.data.root)
    assert status["ok"] and status["switched"] and status["action"] == "over" and status["steps"]
    assert "working" not in status
    # While it was being done, the word left said so (Wrennie itself stops and starts meanwhile).
    assert pc.word_while_working["working"] is True and pc.word_while_working["action"] == "over"
    assert pc.word_while_working["switched"] is False
    switch.ask(pc.data.root, "back")
    switch.handle(request, pc.host)
    status = switch.last(pc.data.root)
    assert status["ok"] and not status["switched"] and "BirdNET-Pi is back" in status["message"]
    for odd in ("format the card",):
        with pytest.raises(switch.Refused):
            switch.ask(pc.data.root, odd)
    with pytest.raises(switch.Refused):
        switch.ask(pc.data.root, "over", microphone="hw:0; rm -rf /")
    request.write_text('{"action": "everything"}')
    switch.handle(request, pc.host)
    assert switch.last(pc.data.root)["message"] == "The request couldn't be read."


def test_enhanced_is_called_by_its_name_in_all_that_is_said(tmp_path):
    """On a computer whose BirdNET-Pi is BirdNET-Pi Enhanced, the word left of a switch says so: its
    owner never reads a bare "BirdNET-Pi", which is too easily taken for BirdNET, the model."""
    import re

    pc = Computer(tmp_path)
    assert switch.called(pc.host) == "BirdNET-Pi"
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "release_updates.php").write_text("<?php\n")  # (beside its settings)
    assert switch.called(pc.host) == "BirdNET-Pi Enhanced"
    request = pc.data.root / switch.REQUEST
    switch.ask(pc.data.root, "over", microphone=MIC)
    switch.handle(request, pc.host)
    status = switch.last(pc.data.root)
    assert status["ok"] and status["message"] == "Wrennie has taken over from BirdNET-Pi Enhanced."
    said = [status["message"], *status["steps"]]
    assert any("BirdNET-Pi Enhanced" in line for line in status["steps"])
    switch.ask(pc.data.root, "back")
    switch.handle(request, pc.host)
    status = switch.last(pc.data.root)
    assert (
        status["ok"]
        and status["message"] == "BirdNET-Pi Enhanced is back, and Wrennie listens beside it again."
    )
    said += [status["message"], *status["steps"]]
    assert not [line for line in said if re.search(r"(?<![/\w-])BirdNET-Pi(?! Enhanced|[/\w-])", line)]


def test_the_stream_is_birdnet_pis():
    assert switch.is_birdnet_pi_stream("http://127.0.0.1:8000/stream")
    assert switch.is_birdnet_pi_stream("http://localhost:8000/stream/")
    assert not switch.is_birdnet_pi_stream("http://192.168.1.20:8000/stream")
    assert not switch.is_birdnet_pi_stream("rtsp://127.0.0.1:8000/stream")
