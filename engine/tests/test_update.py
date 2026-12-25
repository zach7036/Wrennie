"""Updating an installed station: only signed, intact releases; a backup first; the switch; and
going back, database included, when the new version doesn't come up healthy. The machine (pip,
systemctl, the health check) is a stand-in here."""

from __future__ import annotations

import hashlib
import io
import json
import os
import signal
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from wrennie import update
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
    with pytest.raises(UpdateError, match="doesn't check out"):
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
    with pytest.raises(UpdateError, match="couldn't be downloaded.*listens as before"):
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
        raise update.RolledBack("Wrennie 0.2.0 didn't start healthy, so the station went back to 0.1.0.")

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


@needs_symlinks
def test_an_old_release_under_a_newer_number_is_not_installed(tmp_path, installed, monkeypatch):
    """An old release has Wrennie's signature like any other: whoever could put files on the releases
    page, and has not the key, could offer it as the newest and bring back what was wrong with it."""
    (installed.releases / "0.2.0").mkdir()
    update.point_current(installed, installed.releases / "0.2.0")
    machine = Machine("0.1.0")
    old = bundle(tmp_path / "old.tar.gz", "0.1.0")

    def download(url, dest):
        assert "/v9.9.9/wrennie-9.9.9.tar.gz" in url
        dest.write_bytes(b"sig" if url.endswith(".sig") else old.read_bytes())

    monkeypatch.setattr(update, "_download", download)
    monkeypatch.setattr(update, "System", machine.system)
    monkeypatch.setattr(update.units, "installed", dict)
    request = installed.data / "update-request"
    request.write_text('{"version": "9.9.9"}', encoding="utf-8")
    asked = ["--request", str(request), "--root", str(installed.root), "--data", str(installed.data)]
    assert update.main(asked) == 1
    assert installed.current.resolve().name == "0.2.0"
    said = json.loads(installed.status_file.read_text())
    assert said["state"] == "failed" and "is really 0.1.0" in said["error"]
    # By hand, going back to an older release is its owner's to choose.
    (tmp_path / "old.tar.gz.sig").write_text("sig")
    assert update.apply(old, None, layout=installed) == "Updated to Wrennie 0.1.0."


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


@needs_symlinks
def test_a_unit_is_never_left_half_written(tmp_path):
    """An update writes the units that changed. With the disk full it emptied the one it was writing
    before it found there was no room: after the next restart Wrennie didn't start any more."""
    import resource

    values = {"root": "/opt/wrennie", "data": "/var/lib/wrennie", "user": "wrennie"}
    update.units.install(tmp_path, port=8390, run=None, **values)
    before = {p.name: p.read_text() for p in tmp_path.iterdir()}
    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (100, hard))  # (no file can grow past this, as on a full disk)
    try:
        with pytest.raises(OSError):
            update.units.install(tmp_path, port=8400, run=None, **values)
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))
    assert {p.name: p.read_text() for p in tmp_path.iterdir()} == before
    assert update.units.install(tmp_path, port=8400, run=None, **values) == ["wrennie.service"]
    assert update.units.installed(tmp_path)["port"] == 8400


@needs_symlinks
def test_a_release_the_disk_has_no_room_for_is_taken_off_it_again(tmp_path, installed, monkeypatch):
    """With the disk filled by its last files, the half of a release that fitted stayed there and kept
    the disk full, and the app said the release couldn't be fetched."""
    update.point_current(installed, installed.releases / "0.1.0")
    good = bundle(tmp_path / "wrennie-0.2.0.tar.gz", "0.2.0")
    (tmp_path / "wrennie-0.2.0.tar.gz.sig").write_text("sig")

    def full(_from, to):
        to.mkdir()
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(update.shutil, "copytree", full)
    with pytest.raises(UpdateError, match="Installing the release failed: .*No space left"):
        update.apply(good, None, layout=installed, system=Machine("0.1.0").system())
    assert installed.current.resolve().name == "0.1.0" and not (installed.releases / "0.2.0").exists()


@needs_symlinks
def test_two_updates_never_run_at_once(tmp_path, installed):
    """The app's Update button, and the installer run by hand while it works. The second took the
    first's release away and put its own there, and the first, failing, took that away: nothing of
    Wrennie was left to start."""
    update.point_current(installed, installed.releases / "0.1.0")
    good = bundle(tmp_path / "wrennie-0.2.0.tar.gz", "0.2.0")
    (tmp_path / "wrennie-0.2.0.tar.gz.sig").write_text("sig")
    machine, refused = Machine("0.2.0"), []

    def run(command, **kwargs):
        if "--require-hashes" in command:
            with pytest.raises(UpdateError, match="Another update is under way") as second:
                update.apply(good, None, layout=installed, system=machine.system())
            refused.append(second)
        return machine.run(command, **kwargs)

    first = System(run=run, sleep=lambda _s: None, health=machine.health)
    assert update.apply(good, None, layout=installed, system=first) == "Updated to Wrennie 0.2.0."
    assert len(refused) == 1 and (installed.current / "web" / "index.html").is_file()
    # Once it is done, the next may.
    assert "already installed" in update.apply(good, None, layout=installed, system=machine.system())


@needs_symlinks
def test_a_release_is_on_the_card_before_it_is_switched_to(tmp_path, installed, monkeypatch):
    """The system puts new files on the card in its own time, and a link sooner. Unplugged some seconds
    after an update, a station came back with ``current`` at a release whose files were all empty."""
    update.point_current(installed, installed.releases / "0.1.0")
    good = bundle(tmp_path / "wrennie-0.2.0.tar.gz", "0.2.0")
    (tmp_path / "wrennie-0.2.0.tar.gz.sig").write_text("sig")
    put = []

    def sync():
        whole = (installed.releases / "0.2.0" / "manifest.json").is_file()
        put.append((installed.current.resolve().name, whole))

    monkeypatch.setattr(update.os, "sync", sync)
    update.apply(good, None, layout=installed, system=Machine("0.2.0").system())
    assert put == [("0.1.0", True)] and installed.current.resolve().name == "0.2.0"
    installer = (Path(__file__).resolve().parents[2] / "deploy" / "install.sh").read_text(encoding="utf-8")
    assert installer.index("\nsync  # ") < installer.index('\nln -sfn "$TARGET" "$ROOT/current.new"')


@needs_symlinks
def test_what_an_update_cut_short_left_is_cleared_by_the_next(tmp_path, installed):
    """Killed while it worked (the power gone, or its half hour over on a slow line, night after night),
    an update leaves the release it had fetched and unpacked. Nothing ever took those away."""
    update.point_current(installed, installed.releases / "0.1.0")
    code = """
import os, signal, sys, pathlib
sys.path.insert(0, sys.argv[1])
from tests.test_update import Layout, Machine, System, update
root, good = pathlib.Path(sys.argv[2]), pathlib.Path(sys.argv[3])
killed = System(run=lambda command, **kw: os.kill(os.getpid(), signal.SIGTERM))
update._python_ok = lambda *_: None
update.apply(good, None, layout=Layout(root=root, data=root.parent / "var"), system=killed, require_signature=False)
"""
    good = bundle(tmp_path / "wrennie-0.2.0.tar.gz", "0.2.0")
    tests = Path(__file__).resolve().parents[1]
    done = subprocess.run([sys.executable, "-c", code, str(tests), str(installed.root), str(good)])
    assert done.returncode == -signal.SIGTERM
    left = [p for p in installed.root.iterdir() if (p / "manifest.json").is_file()]
    assert len(left) == 1
    # What is being installed now, fetched into such a folder itself, stays while it is.
    fetched = installed.root / f"{update.WORK}now"
    fetched.mkdir()
    good = good.rename(fetched / good.name)
    good.with_name(good.name + ".sig").write_text("sig")
    assert update.apply(good, None, layout=installed, system=Machine("0.2.0").system()).startswith("Updated")
    assert not left[0].exists() and good.is_file()


def test_by_hand_it_is_the_station_the_service_runs(tmp_path, monkeypatch):
    """The commands the guide gives name no folder. For a station kept in one of its own, an update looked
    for another station's, and going back to BirdNET-Pi left Wrennie on the microphone."""
    from wrennie import switch

    where = {"root": "/srv/wrennie", "data": "/mnt/disk/station", "port": 8402, "user": "birds"}
    monkeypatch.setattr(update.units, "installed", lambda: where)
    seen = {}
    monkeypatch.setattr(update, "apply", lambda bundle, sig, **kw: seen.update(kw) or "done")
    assert update.main(["--bundle", str(tmp_path / "x.tar.gz")]) == 0
    layout = seen["layout"]
    assert (layout.root, layout.data) == (Path("/srv/wrennie"), Path("/mnt/disk/station"))
    assert layout.allowed_signers == Path("/srv/wrennie/allowed_signers")
    asked = []
    monkeypatch.setattr(switch, "back", lambda host: asked.append((host.data, host.user)) or [])
    monkeypatch.setattr(switch.os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setattr(switch.asroot, "leave_word", lambda *_: True)
    assert switch.main(["back"]) == 0 and switch.main(["back", "--data", "/else", "--user", "me"]) == 0
    assert asked == [(Path("/mnt/disk/station"), "birds"), (Path("/else"), "me")]
