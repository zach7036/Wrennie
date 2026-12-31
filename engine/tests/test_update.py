"""Updating an installed station: only signed, intact releases; a backup first; the switch; and
going back, database included, when the new version doesn't come up healthy. The machine (pip,
systemctl, the health check) is a stand-in here."""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import tarfile
import time

import pytest

from wrennie import backup, releases, update
from wrennie.update import Layout, System, UpdateError

needs_symlinks = pytest.mark.skipif(
    os.name == "nt", reason="the updater runs on Linux (symlinks need admin on Windows)"
)


def bundle(path, version: str, *, tamper: bool = False, remover: bytes | None = None):
    files = {
        f"wrennie_engine-{version}-py3-none-any.whl": b"wheel " + version.encode(),
        "requirements.txt": b"numpy==2.0 --hash=sha256:abc\n",
        "web/index.html": b"<!doctype html><title>Wrennie</title>",
    }
    if remover is not None:
        files["uninstall.sh"] = remover
    manifest = {
        "version": version,
        "wheel": f"wrennie_engine-{version}-py3-none-any.whl",
        "requirements": "requirements.txt",
        "files": {name: hashlib.sha256(body).hexdigest() for name, body in files.items()},
    }
    if tamper:
        files["web/index.html"] = b"<script>something else</script>"
    with tarfile.open(path, "w:gz") as tar:
        for name, body in {**files, "manifest.json": json.dumps(manifest).encode()}.items():
            info = tarfile.TarInfo(name)
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
    return path


class Machine:
    """Records what the updater asks of the system; answers health checks as told."""

    def __init__(self, healthy_version: str | None) -> None:
        self.commands: list[list[str]] = []
        self.healthy_version = healthy_version
        self.signature_ok = True
        self.restore_ok = True
        self.status = "ok"  # what the station says of itself, before and after
        self.files: set[str] = set()  # versions whose files from BirdNET aren't all here
        self.download_ok = True

    def run(self, command, **_kwargs):
        self.commands.append(list(command))
        if command[0] == "ssh-keygen":
            return subprocess.CompletedProcess(command, 0 if self.signature_ok else 255, "", "")
        if "models" in command:
            version = next(v for v in ("0.1.0", "0.2.0") if any(v in part for part in command))
            if "install" in command and self.download_ok:
                self.files.discard(version)
            return subprocess.CompletedProcess(command, int(version in self.files), "", "no internet")
        if "restore" in command and not self.restore_ok:
            return subprocess.CompletedProcess(command, 1, "", "Wrennie is running on this station")
        out = (
            "Backed up to /var/lib/wrennie/backups/wrennie-update-20260929-210000.tar.gz (30.1 MB).\n"
            if "backup" in command and "restore" not in command
            else ""
        )
        return subprocess.CompletedProcess(command, 0, out, "")

    def health(self, port):
        return {"status": self.status, "version": self.healthy_version} if self.healthy_version else None

    def system(self) -> System:
        return System(run=self.run, sleep=lambda _s: None, health=self.health)


@pytest.fixture
def installed(tmp_path, monkeypatch):
    monkeypatch.setattr(update, "HEALTH_WAIT_S", 0)
    layout = Layout(
        root=tmp_path / "opt", data=tmp_path / "var", allowed_signers=tmp_path / "opt" / "allowed_signers"
    )
    (layout.releases / "0.1.0" / "venv" / "bin").mkdir(parents=True)
    layout.data.mkdir()
    return layout


def test_a_damaged_or_unsigned_release_is_refused(tmp_path, installed):
    machine = Machine("0.2.0")
    with pytest.raises(UpdateError, match="damaged"):
        update.unpack(bundle(tmp_path / "bad.tar.gz", "0.2.0", tamper=True), tmp_path / "unpacked")
    good = bundle(tmp_path / "wrennie-0.2.0.tar.gz", "0.2.0")
    with pytest.raises(UpdateError, match="no signature"):
        update.verify_signature(good, tmp_path / "missing.sig", installed.allowed_signers, machine.system())
    (tmp_path / "wrennie-0.2.0.tar.gz.sig").write_text("sig")
    machine.signature_ok = False
    with pytest.raises(UpdateError, match="signature isn't valid"):
        update.verify_signature(
            good, tmp_path / "wrennie-0.2.0.tar.gz.sig", installed.allowed_signers, machine.system()
        )


def test_a_release_brings_its_remover_and_pip_keeps_no_copies(tmp_path, installed):
    """The remover that comes with a release is kept with it, and takes the place of the one beside
    the releases once that release runs. pip is told to keep no copies of what it fetched: they
    would stay behind in root's home when Wrennie is removed."""
    machine = Machine("0.2.0")
    newer, older = b"#!/bin/bash\n# 0.2.0\n", b"#!/bin/bash\n# 0.1.0\n"
    work = tmp_path / "work"
    manifest = update.unpack(bundle(tmp_path / "wrennie-0.2.0.tar.gz", "0.2.0", remover=newer), work)
    target = update.install_release(work, manifest, installed, machine.system())
    assert (target / "uninstall.sh").read_bytes() == newer
    pips = [c for c in machine.commands if c[0].endswith("pip")]
    assert len(pips) == 2 and all("--no-cache-dir" in c for c in pips)
    (installed.root / "uninstall.sh").write_bytes(older)
    update._keep_remover(installed, target)
    assert (installed.root / "uninstall.sh").read_bytes() == newer
    # A release from before there was a remover leaves the one that is there.
    (target / "uninstall.sh").unlink()
    (installed.root / "uninstall.sh").write_bytes(older)
    update._keep_remover(installed, target)
    assert (installed.root / "uninstall.sh").read_bytes() == older


@needs_symlinks
def test_a_healthy_update(tmp_path, installed):
    update.point_current(installed, installed.releases / "0.1.0")
    machine = Machine("0.2.0")
    good = bundle(tmp_path / "wrennie-0.2.0.tar.gz", "0.2.0", remover=b"#!/bin/bash\n")
    (tmp_path / "wrennie-0.2.0.tar.gz.sig").write_text("sig")
    assert update.apply(good, None, layout=installed, system=machine.system()) == "Updated to Wrennie 0.2.0."
    assert installed.current.resolve().name == "0.2.0"
    ran = [" ".join(c) for c in machine.commands]
    assert any(c.startswith("ssh-keygen -Y verify") for c in ran)
    backup_at = next(i for i, c in enumerate(ran) if "backup --reason update" in c)
    restart_at = next(i for i, c in enumerate(ran) if c == "systemctl restart wrennie")
    assert backup_at < restart_at  # backed up before the switch
    assert (installed.releases / "0.2.0" / "web" / "index.html").exists()
    assert (installed.root / "uninstall.sh").read_bytes() == b"#!/bin/bash\n"  # the remover it came with
    assert json.loads(installed.status_file.read_text())["state"] == "done"


@needs_symlinks
def test_new_files_from_birdnet_come_before_the_switch(tmp_path, installed):
    """A version that needs newer files from BirdNET's makers fetches them while the old one listens.
    When they can't be had, the station stays as it is: it never turns into one that waits."""
    update.point_current(installed, installed.releases / "0.1.0")
    good = bundle(tmp_path / "wrennie-0.2.0.tar.gz", "0.2.0")
    (tmp_path / "wrennie-0.2.0.tar.gz.sig").write_text("sig")
    machine = Machine("0.2.0")
    machine.files, machine.download_ok = {"0.2.0"}, False
    with pytest.raises(UpdateError, match="couldn't be downloaded.*still listening"):
        update.apply(good, None, layout=installed, system=machine.system())
    assert installed.current.resolve().name == "0.1.0" and not (installed.releases / "0.2.0").exists()
    assert not any(c[0] == "systemctl" for c in machine.commands)
    machine = Machine("0.2.0")
    machine.files = {"0.2.0"}
    update.apply(good, None, layout=installed, system=machine.system())
    ran = [" ".join(c) for c in machine.commands]
    fetched = next(i for i, c in enumerate(ran) if "models install" in c)
    assert "0.2.0" in ran[fetched] and ran[fetched].startswith("runuser -u wrennie")
    assert (
        fetched < next(i for i, c in enumerate(ran) if "backup" in c) < ran.index("systemctl restart wrennie")
    )


@needs_symlinks
def test_a_station_that_never_had_birdnet_isnt_made_to_fetch_it(tmp_path, installed):
    update.point_current(installed, installed.releases / "0.1.0")
    good = bundle(tmp_path / "wrennie-0.2.0.tar.gz", "0.2.0")
    (tmp_path / "wrennie-0.2.0.tar.gz.sig").write_text("sig")
    machine = Machine("0.2.0")
    machine.files, machine.status = {"0.1.0", "0.2.0"}, "waiting"
    update.apply(good, None, layout=installed, system=machine.system())  # it waited, and waits: well enough
    assert installed.current.resolve().name == "0.2.0"
    assert not any("models" in c and "install" in c for c in machine.commands)


@needs_symlinks
def test_a_station_that_listened_must_listen_afterwards(tmp_path, installed):
    update.point_current(installed, installed.releases / "0.1.0")
    good = bundle(tmp_path / "wrennie-0.2.0.tar.gz", "0.2.0")
    (tmp_path / "wrennie-0.2.0.tar.gz.sig").write_text("sig")
    machine = Machine("0.2.0")

    def run(command, **kwargs):
        if command[:2] == ["systemctl", "restart"]:
            machine.status = "waiting"
        return Machine.run(machine, command, **kwargs)

    system = System(run=run, sleep=lambda _s: None, health=machine.health)
    with pytest.raises(UpdateError, match="went back to 0.1.0"):
        update.apply(good, None, layout=installed, system=system)
    assert installed.current.resolve().name == "0.1.0"


class Hearing(Machine):
    """A station whose versions get sound, or don't: ``sound`` says which of them do. Version 0.1.0 runs
    until the restart, 0.2.0 after it, and 0.1.0 again once it is started."""

    def __init__(self, sound: dict[str, bool], before: str = "ok") -> None:
        super().__init__("0.1.0")
        self.sound, self.status = sound, before
        self.fresh, self.last, self.restarted = before == "ok", None, False

    def run(self, command, **kwargs):
        if command[:2] == ["systemctl", "restart"]:
            self.healthy_version, self.fresh, self.restarted = "0.2.0", self.sound["0.2.0"], True
        elif command[:2] == ["systemctl", "start"]:
            self.healthy_version, self.fresh = "0.1.0", self.sound["0.1.0"]
        return super().run(command, **kwargs)

    def health(self, port):
        if self.fresh:  # (told apart by a second: this stand-in restarts within a millisecond)
            self.last = round(time.time() * 1000) + (1000 if self.restarted else -1000)
        return {**super().health(port), "heard_utc_ms": self.last}


def _update(tmp_path, installed, machine) -> dict:
    """0.1.0 is updated to 0.2.0. Returns what the station is told of it, with ``message``."""
    update.point_current(installed, installed.releases / "0.1.0")
    good = bundle(tmp_path / "wrennie-0.2.0.tar.gz", "0.2.0")
    (tmp_path / "wrennie-0.2.0.tar.gz.sig").write_text("sig")
    try:
        message = update.apply(good, None, layout=installed, system=machine.system())
    except update.RolledBack as exc:
        message = str(exc)
    return {**json.loads(installed.status_file.read_text()), "message": message}


@needs_symlinks
def test_an_update_that_gets_no_sound_from_a_microphone_that_worked_is_undone(tmp_path, installed):
    machine = Hearing({"0.1.0": True, "0.2.0": False})
    told = _update(tmp_path, installed, machine)
    assert told["state"] == "rolled back" and told["why"] == "sound" and "old_too" not in told
    assert "didn't get any sound" in told["message"] and "went back to 0.1.0" in told["message"]
    assert installed.current.resolve().name == "0.1.0" and not (installed.releases / "0.2.0").exists()
    assert any("restore" in c for c in machine.commands)


@needs_symlinks
def test_an_update_isnt_blamed_for_a_microphone_that_was_unplugged(tmp_path, installed):
    told = _update(tmp_path, installed, Hearing({"0.1.0": False, "0.2.0": False}))
    assert told["state"] == "rolled back" and told["old_too"] is True
    assert "0.1.0 doesn't get any either, so the update isn't the cause" in told["message"]


@needs_symlinks
@pytest.mark.parametrize(
    "sound, before",
    [
        ({"0.1.0": True, "0.2.0": True}, "ok"),  # it hears as it did
        ({"0.1.0": True, "0.2.0": False}, "paused"),  # someone had it paused: nobody knows if it works
    ],
)
def test_an_update_that_hears_as_before_stays(tmp_path, installed, sound, before):
    told = _update(tmp_path, installed, Hearing(sound, before))
    assert told["state"] == "done" and installed.current.resolve().name == "0.2.0"


@needs_symlinks
def test_a_microphone_that_gave_nothing_before_an_update_isnt_asked_for_sound_after(tmp_path, installed):
    machine = Hearing({"0.1.0": False, "0.2.0": False})
    machine.fresh, machine.last = False, round(time.time() * 1000) - 3_600_000  # (an hour ago)
    assert _update(tmp_path, installed, machine)["state"] == "done"


def no_word(command, **_how):
    """A system that says nothing of its services."""
    return subprocess.CompletedProcess(command, 0, "", "")


def test_how_a_version_came_up(installed, monkeypatch):
    """What the wait makes of each answer (on any system: nothing is installed here)."""
    now = round(time.time() * 1000)

    def came(body, **how):
        return update.wait_healthy(
            installed, System(run=no_word, sleep=lambda _s: None, health=lambda _p: body), "0.2.0", **how
        )

    up = {"status": "ok", "version": "0.2.0"}
    assert came(None) == "down" and came({**up, "version": "0.1.0"}) == "down"
    assert came(up) == "well" and came({**up, "status": "waiting"}) == "well"
    assert came({**up, "status": "waiting"}, at_work=True) == "down"
    asked = {"at_work": True, "heard_after": now}
    assert came({**up, "heard_utc_ms": now + 1}, **asked) == "well"
    # Sound from before the restart is the old version's; none at all is none.
    assert (
        came({**up, "heard_utc_ms": now - 1}, **asked)
        == came({**up, "heard_utc_ms": None}, **asked)
        == "silent"
    )
    assert came(up, **asked) == "well"  # (a version that doesn't say isn't held to it)
    # A camera that takes a while: it is waited for, not judged by the first answer.
    monkeypatch.setattr(update, "HEALTH_WAIT_S", 60)
    answers = iter([None, {**up, "heard_utc_ms": None}, {**up, "heard_utc_ms": now + 5}])
    system = System(run=no_word, sleep=lambda _s: None, health=lambda _p: next(answers))
    assert update.wait_healthy(installed, system, "0.2.0", **asked) == "well"


@pytest.mark.parametrize(
    "answers_after, restarts_every, came, by",
    [
        (700, None, "well", 710),  # years of history are brought up to date first
        (None, None, "down", 910),  # at work, but never answering: there is an end to it
        (None, 20, "down", 190),  # it stops and starts over: that is known in three minutes
        (400, 300, "down", 310),  # it had long enough, and then it stopped
    ],
)
def test_a_version_that_is_busy_starting_is_given_time(
    installed, monkeypatch, answers_after, restarts_every, came, by
):
    clock = [0.0]
    monkeypatch.setattr(update, "HEALTH_WAIT_S", 180)
    monkeypatch.setattr(update.time, "monotonic", lambda: clock[0])

    def sleep(seconds: float) -> None:
        clock[0] += seconds

    def run(command, **_how):
        assert command[:3] == ["systemctl", "show", "wrennie"]
        process = 100 + (int(clock[0] // restarts_every) if restarts_every else 0)
        return subprocess.CompletedProcess(command, 0, f"{process}\n", "")

    def health(_port):
        up = answers_after is not None and clock[0] >= answers_after
        return {"status": "ok", "version": "0.2.0"} if up else None

    system = System(run=run, sleep=sleep, health=health)
    assert update.wait_healthy(installed, system, "0.2.0", at_work=True) == came
    assert by - 15 <= clock[0] <= by


def test_one_that_took_long_to_answer_still_gets_its_time_to_listen(installed, monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(update, "HEALTH_WAIT_S", 180)
    monkeypatch.setattr(update.time, "monotonic", lambda: clock[0])

    def health(_port):
        if clock[0] < 500:
            return None
        return {"status": "ok" if clock[0] > 600 else "waiting", "version": "0.2.0"}

    def sleep(seconds: float) -> None:
        clock[0] += seconds

    def run(command, **_how):
        return subprocess.CompletedProcess(command, 0, "77\n", "")

    system = System(run=run, sleep=sleep, health=health)
    assert update.wait_healthy(installed, system, "0.2.0", at_work=True) == "well" and clock[0] < 610


@needs_symlinks
def test_an_unhealthy_update_is_undone_database_and_all(tmp_path, installed):
    update.point_current(installed, installed.releases / "0.1.0")
    machine = Machine("0.1.0")  # the new version never answers as healthy
    good = bundle(tmp_path / "wrennie-0.2.0.tar.gz", "0.2.0")
    (tmp_path / "wrennie-0.2.0.tar.gz.sig").write_text("sig")
    with pytest.raises(UpdateError, match="went back to 0.1.0"):
        update.apply(good, None, layout=installed, system=machine.system())
    assert installed.current.resolve().name == "0.1.0"
    assert not (installed.releases / "0.2.0").exists()
    ran = [" ".join(c) for c in machine.commands]
    assert any(
        "backup restore /var/lib/wrennie/backups/wrennie-update-20260929-210000.tar.gz --yes" in c
        for c in ran
    )
    assert ran[-1] == "systemctl start wrennie"
    assert json.loads(installed.status_file.read_text())["state"] == "rolled back"


@pytest.mark.parametrize("when", ["before", "meanwhile"])
def test_an_update_waits_for_a_restore(tmp_path, installed, when):
    """Undone, the update would put back the database of before both, and leave the recordings that the
    restore had put in the station's place."""
    installed.current.mkdir()  # (a folder stands in for the link: nothing is changed over here)
    (installed.current / "manifest.json").write_text(json.dumps({"version": "0.1.0"}))
    machine = Machine("0.1.0")
    waiting = installed.data / backup.PENDING
    run = machine.run

    def chosen_meanwhile(command, **how):
        if "backup" in command:
            waiting.write_text("full")
        return run(command, **how)

    if when == "before":
        waiting.write_text("full")
    else:
        machine.run = chosen_meanwhile
    good = bundle(tmp_path / "wrennie-0.2.0.tar.gz", "0.2.0")
    (tmp_path / "wrennie-0.2.0.tar.gz.sig").write_text("sig")
    with pytest.raises(UpdateError, match="You chose to restore a backup"):
        update.apply(good, None, layout=installed, system=machine.system())
    assert not any(c[0] == "systemctl" for c in machine.commands)  # (it runs on, as it was)
    assert not (installed.releases / "0.2.0").exists() and waiting.read_text() == "full"
    # By the command, the status says why, and doesn't count against that version.
    assert update.main(["--bundle", str(good), "--root", str(installed.root), "--data", str(installed.data), "--unsigned"]) == 1  # fmt: skip
    status = json.loads(installed.status_file.read_text())
    assert status["state"] == "failed" and "Finish or cancel the restore" in status["error"]


@needs_symlinks
def test_an_undone_update_says_when_the_database_could_not_be_put_back(tmp_path, installed):
    update.point_current(installed, installed.releases / "0.1.0")
    machine = Machine("0.1.0")
    machine.restore_ok = False
    good = bundle(tmp_path / "wrennie-0.2.0.tar.gz", "0.2.0")
    (tmp_path / "wrennie-0.2.0.tar.gz.sig").write_text("sig")
    with pytest.raises(UpdateError, match="couldn't be put back"):
        update.apply(good, None, layout=installed, system=machine.system())
    assert installed.current.resolve().name == "0.1.0"  # the old version runs regardless
    status = json.loads(installed.status_file.read_text())
    assert status["state"] == "rolled back" and status["restored"] is False and status["backup"]


def test_the_command_keeps_the_status_an_undone_update_leaves(tmp_path, installed, monkeypatch):
    def undone(*_args, layout, **_kwargs):
        update._status(layout, state="rolled back", version="0.2.0", back_to="0.1.0")
        raise update.RolledBack("Wrennie 0.2.0 didn't start properly, so the station went back to 0.1.0.")

    monkeypatch.setattr(update, "apply", undone)
    args = ["--bundle", str(tmp_path / "wrennie-0.2.0.tar.gz"), "--root", str(installed.root)]
    assert update.main([*args, "--data", str(installed.data)]) == 1
    # The Station page says the update didn't start well and the station went back, not "failed".
    assert json.loads(installed.status_file.read_text())["state"] == "rolled back"


@needs_symlinks
def test_the_same_version_is_left_alone(tmp_path, installed):
    update.point_current(installed, installed.releases / "0.1.0")
    machine = Machine("0.1.0")
    same = bundle(tmp_path / "wrennie-0.1.0.tar.gz", "0.1.0")
    (tmp_path / "wrennie-0.1.0.tar.gz.sig").write_text("sig")
    assert "already installed" in update.apply(same, None, layout=installed, system=machine.system())
    assert not any("systemctl" in c for c in machine.commands)


@needs_symlinks
def test_the_version_that_runs_can_be_installed_again_beside_itself(tmp_path, installed):
    """The release that runs is never touched while its own version is made ready once more, nor when
    that doesn't work. And there are never more than two."""
    running = installed.releases / "0.1.0"
    (running / "manifest.json").write_text(json.dumps({"version": "0.1.0"}))
    update.point_current(installed, running)
    (installed.releases / "0.0.9").mkdir()
    machine = Machine("0.1.0")
    good = bundle(tmp_path / "wrennie-0.1.0.tar.gz", "0.1.0")
    (tmp_path / "wrennie-0.1.0.tar.gz.sig").write_text("sig")
    seen = []
    real = machine.run

    def run(command, **kw):
        seen.append(running.is_dir() and installed.current.resolve() == running.resolve())
        if "--require-hashes" in command and len(seen) < 6:
            return subprocess.CompletedProcess(command, 1, "", "no route to PyPI")
        return real(command, **kw)

    def again(system):
        return update.apply(good, None, layout=installed, system=system, again=True)

    no_internet = System(run=run, sleep=lambda _s: None, health=machine.health)
    with pytest.raises(UpdateError, match="no route to PyPI"):
        again(no_internet)
    assert all(seen) and running.is_dir() and installed.current.resolve() == running.resolve()
    assert not (installed.releases / "0.1.0~2").exists() and not (installed.releases / "0.0.9").exists()
    assert again(machine.system()) == "Updated to Wrennie 0.1.0."
    assert installed.current.resolve().name == "0.1.0~2" and running.is_dir()
    assert update.version_of(installed.current.resolve()) == "0.1.0"
    assert again(machine.system()) == "Updated to Wrennie 0.1.0."  # (and back to the plain name)
    assert installed.current.resolve().name == "0.1.0"
    assert sorted(p.name for p in installed.releases.iterdir()) == ["0.1.0", "0.1.0~2"]


@needs_symlinks
def test_a_trial_is_updated_like_any_version(tmp_path, installed):
    """One trial is told from the next, so installing one is an update: with a backup, and the way back."""
    update.point_current(installed, installed.releases / "0.1.0")
    machine = Machine("0.1.0-test.12")
    good = bundle(tmp_path / "wrennie-0.1.0-test.12.tar.gz", "0.1.0-test.12")
    (tmp_path / "wrennie-0.1.0-test.12.tar.gz.sig").write_text("sig")
    assert (
        update.apply(good, None, layout=installed, system=machine.system())
        == "Updated to Wrennie 0.1.0-test.12."
    )
    assert installed.current.resolve().name == "0.1.0-test.12"
    # The version it is a trial of is newer than it, and so offered when it is out.
    from wrennie import releases, whatsnew

    assert releases.newer("0.1.0", "0.1.0-test.12") and not releases.newer(None, "0.1.0-test.12")
    # The version before that one isn't: a station trying 1.0.1 would have gone back to 1.0.0 overnight.
    assert not releases.newer("1.0.0", "1.0.1-test.1") and not releases.newer("0.9.12", "1.0.1-test.1")
    assert releases.newer("1.0.1", "1.0.1-test.1") and releases.newer("1.1.0", "1.0.1-test.1")
    assert releases.newer("1.0.1", "1.0.0") and not releases.newer("1.0.0", "1.0.0")
    assert whatsnew.numbers("0.1.0-test.12") == whatsnew.numbers("0.1.0")


def test_the_station_is_asked_where_it_answers(tmp_path, monkeypatch):
    """The user and the port are the installed service's own: asked at another port, a station that
    is well seems down, and every update of it was undone."""
    seen = {}
    monkeypatch.setattr(update.units, "installed", lambda: {"port": 9000, "user": "birds"})
    monkeypatch.setattr(update, "apply", lambda bundle, sig, **kw: seen.update(kw) or "done")
    assert update.main(["--bundle", str(tmp_path / "x.tar.gz"), "--again"]) == 0
    assert (seen["layout"].port, seen["layout"].user) == (9000, "birds")
    assert seen["again"] is True and seen["require_signature"] is True


def test_a_request_can_name_nothing_but_a_version(tmp_path, monkeypatch):
    def fetched(*_args):
        raise AssertionError("nothing is fetched for a request like that")

    monkeypatch.setattr(update, "fetch_release", fetched)
    data = tmp_path / "station"
    data.mkdir()
    request = data / "update-request"
    command = ["--request", str(request), "--root", str(tmp_path / "opt"), "--data", str(data)]
    # The request becomes part of an address and a file name, read by root from a folder that isn't
    # root's: anything but "latest" or a version number is refused, and so is what isn't a request.
    odd = [
        {"version": "1.0.0/../../../someone/else"},
        {"version": "v1.2.3"},
        {"version": "1.2"},
        {"version": 12},
        ["latest"],
        "{not json",
    ]
    for asked in odd:
        request.write_text(asked if isinstance(asked, str) else json.dumps(asked))
        assert update.main(command) == 1 and not request.exists(), asked
        status = json.loads((data / "update-status.json").read_text())
        assert status["state"] == "failed" and "couldn't be read" in status["error"], asked
    assert all(update.VERSION.fullmatch(fine) for fine in ("latest", "0.2.0", "12.34.5"))


def test_asking_for_an_update_from_the_app(tmp_path, monkeypatch):
    from tests.conftest import signed_in
    from wrennie.api import create_app
    from wrennie.settings import DataDir, Settings
    from wrennie.store import connect, migrate

    data = DataDir(tmp_path / "station")
    data.save(Settings())
    con = connect(data.db_path)
    migrate(con)
    con.close()
    app = create_app(data)
    admin, member = signed_in(app, data), signed_in(app, data, "member")
    monkeypatch.delenv("WRENNIE_INSTALL_ROOT", raising=False)
    refused = admin.post("/api/v2/update", json={})
    assert refused.status_code == 409 and "installer" in refused.json()["detail"]
    monkeypatch.setenv("WRENNIE_INSTALL_ROOT", "/opt/wrennie")
    assert member.post("/api/v2/update", json={}).status_code == 403
    assert admin.post("/api/v2/update", json={"version": "1.2"}).status_code == 422
    asked = admin.post("/api/v2/update", json={"version": "latest"})
    assert asked.status_code == 202 and asked.json()["requested"] is True
    assert json.loads((data.root / "update-request").read_text()) == {"version": "latest"}


def test_a_restore_and_an_update_wait_for_each_other(tmp_path, monkeypatch):
    from tests.conftest import signed_in
    from wrennie import fullbackup
    from wrennie.api import create_app
    from wrennie.settings import DataDir, Settings
    from wrennie.store import connect, migrate

    monkeypatch.setenv("WRENNIE_INSTALL_ROOT", "/opt/wrennie")
    data = DataDir(tmp_path / "station")
    data.save(Settings())
    con = connect(data.db_path)
    migrate(con)
    con.close()
    whole = b"".join(fullbackup.Outgoing(data).pieces())
    ordinary = backup.make(data, "manual").name
    app = create_app(data, run_jobs=False)
    admin = signed_in(app, data)
    request, status = data.root / "update-request", data.root / "update-status.json"

    # A restore waits for a restart: no update is asked for, by hand or at night.
    assert admin.get("/api/v2/update").json()["restore_waits"] is False
    assert admin.post(f"/api/v2/backups/{ordinary}/restore").status_code == 200
    assert admin.get("/api/v2/update").json()["restore_waits"] is True
    refused = admin.post("/api/v2/update", json={})
    assert refused.status_code == 409 and "Finish or cancel the restore" in refused.json()["detail"]
    out = {"available": True, "version": "99.1.0", "published": "2026-01-01T09:00:00Z"}
    monkeypatch.setattr(releases, "check", lambda _con, **_how: out)
    assert "once the restore that is waiting is done or canceled" in releases.run(data)
    assert not request.exists()
    # Called off, both are as they were.
    assert admin.delete("/api/v2/backups/restore").status_code == 200
    assert releases.run(data) == "asked for the update to Wrennie 99.1.0" and request.exists()

    # An update has been asked for, or is being installed: a backup can be sent and looked at, and
    # is restored when that is over.
    offered = admin.post("/api/v2/backups/upload", content=whole).json()["staged"]
    chosen = {"offer_id": offered["offer_id"]}
    accept = "/api/v2/backups/restore/accept"

    def waits() -> None:
        assert releases.underway(data)
        for answer in (admin.post(accept, json=chosen), admin.post(f"/api/v2/backups/{ordinary}/restore")):
            assert answer.status_code == 422 and "Wrennie is being updated" in answer.json()["detail"]
        assert backup.pending(data) is None and backup.offered(data) == offered

    waits()
    request.unlink()
    now = time.time() * 1000
    for state in ("downloading", "installing"):
        status.write_text(json.dumps({"state": state, "version": "99.1.0", "at_utc_ms": now - 60_000}))
        waits()
    # Not for good: one that a power cut stopped is over once the computer has started again, or
    # after two hours, and any other state is no update.
    with monkeypatch.context() as patch:
        patch.setattr(releases, "_started", lambda: time.time() - 30)
        assert not releases.underway(data)
    for over in (
        {"state": "installing", "at_utc_ms": now - 121 * 60_000},
        {"state": "done", "at_utc_ms": now},
        {"state": "rolled back", "at_utc_ms": now},
        {"state": "installing"},
        ["odd"],
    ):
        status.write_text(json.dumps(over))
        assert not releases.underway(data), over
    assert admin.post(accept, json=chosen).status_code == 200 and backup.pending(data) == backup.FULL
    app.state.wrennie.pool.close()


def test_every_page_can_say_that_an_update_is_being_installed(tmp_path, monkeypatch):
    """From the moment it is asked for until the updater is done, /health says which version is being
    installed and how far it is, so a page says that and not that something is wrong."""
    from fastapi.testclient import TestClient

    from tests.conftest import signed_in
    from wrennie import __version__, releases, system
    from wrennie.api import create_app
    from wrennie.settings import DataDir
    from wrennie.store import connect, migrate

    monkeypatch.setenv("WRENNIE_INSTALL_ROOT", str(tmp_path / "opt"))
    monkeypatch.setattr(releases, "_started", lambda: 0.0)
    data = DataDir(tmp_path)
    con = connect(data.db_path)
    migrate(con)
    con.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?)", (releases.KEY, json.dumps({"version": "99.1.0"}))
    )
    con.commit()
    con.close()
    app = create_app(data, run_jobs=False)
    admin, visitor = signed_in(app, data), TestClient(app)
    request, status = data.root / "update-request", data.root / "update-status.json"

    def said() -> dict | None:
        """As the Station page's own question has it too. (Someone not signed in isn't told what
        kind of computer it is.)"""
        told, visitors = (c.get("/api/v2/health").json()["updating"] for c in (admin, visitor))
        assert told == admin.get("/api/v2/update").json()["updating"]
        assert visitors == (told and {"version": told["version"], "stage": told["stage"]})
        return told

    assert said() is None
    asked = admin.post("/api/v2/update", json={"version": "latest"}).json()
    assert asked["updating"] == {"version": "99.1.0", "stage": "installing", "pi": False} == said()
    # Asked for, and nobody there to take it up: nothing is being installed.
    long_ago = time.time() - releases.TAKEN_UP_S - 5
    os.utime(request, (long_ago, long_ago))
    assert said() is None and releases.underway(data)
    request.unlink()

    now = round(time.time() * 1000)
    monkeypatch.setattr(system, "machine", lambda _root: "Raspberry Pi 5 Model B Rev 1.0")
    for state, version, stage in (
        ("downloading", "latest", "installing"),
        ("installing", "99.1.0", "installing"),
        ("installing", __version__, "finishing"),  # the new version answers by now
    ):
        status.write_text(json.dumps({"state": state, "version": version, "at_utc_ms": now}))
        shown = __version__ if stage == "finishing" else "99.1.0"
        assert said() == {"version": shown, "stage": stage, "pi": True}, state
    for over in ("done", "failed", "rolled back"):
        status.write_text(json.dumps({"state": over, "version": "99.1.0", "at_utc_ms": now}))
        assert said() is None, over
    app.state.wrennie.pool.close()


def test_the_newest_release_is_wrennies_own(tmp_path, monkeypatch):
    """ "latest" is worked out from the repository's releases, never taken from the one GitHub calls
    latest: the repository may hold another app's too, numbered higher than Wrennie's."""

    def release(tag, name, **more):
        return {"tag_name": tag, "draft": False, "prerelease": False, "assets": [{"name": name}], **more}

    listing = [
        release("v9.9.9", "another-app.zip"),
        release("v0.4.0", "wrennie-0.4.0.tar.gz", prerelease=True),
        release("v0.3.0", "wrennie-0.3.0.tar.gz"),
        release("v0.3.1", "wrennie-0.3.1.tar.gz"),
    ]
    asked = []

    def urlopen(request, timeout=0):
        asked.append(request.full_url)
        return io.BytesIO(json.dumps(listing).encode())

    monkeypatch.setattr(update.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(update, "_download", lambda url, dest: asked.append(url))
    bundle, signature = update.fetch_release("latest", tmp_path)
    assert bundle.name == "wrennie-0.3.1.tar.gz" and signature.name == "wrennie-0.3.1.tar.gz.sig"
    assert asked[0] == update.RELEASES and "/releases/latest" not in asked[0]
    assert asked[1].endswith("/releases/download/v0.3.1/wrennie-0.3.1.tar.gz")
    # With only another app's and a trial there, there is nothing of Wrennie's to install.
    del listing[2:]
    with pytest.raises(update.UpdateError, match="No release of Wrennie has been published yet"):
        update.fetch_release("latest", tmp_path)
