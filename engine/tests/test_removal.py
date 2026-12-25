"""Taking Wrennie off a computer again (deploy/uninstall.sh), as far as it can be checked without a
computer to take it off: that the remover and the code it removes agree on what is there. It reads
the installed service the way ``wrennie.units`` does, knows every unit by name, and knows a station
that has taken over from BirdNET-Pi by the same marks ``wrennie.switch`` leaves. (CI removes a real
installation: the install and upgrade workflows.)"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from wrennie import switch, units

ENGINE = Path(__file__).resolve().parents[1]
DEPLOY = ENGINE.parent / "deploy"
REMOVER = (DEPLOY / "uninstall.sh").read_text(encoding="utf-8")


def _first(pattern: str, text: str) -> str:
    """What sed takes from the first line the pattern matches (as the remover's ``says`` does)."""
    return next(m.group(1) for line in text.splitlines() if (m := re.search(pattern, line)))


def test_the_remover_reads_the_service_as_the_units_do(tmp_path):
    values = {"root": "/srv/wrennie", "data": "/mnt/disk/station", "port": 8402, "user": "birds"}
    units.install(tmp_path, run=None, **values)
    service = (tmp_path / "wrennie.service").read_text(encoding="utf-8")
    # What it looks for in wrennie.service, each with the one value it takes from the line.
    looked_for = re.findall(r"""(\w+)="\$\(says '([^']+)'\)"$""", REMOVER, re.M)
    assert [name for name, _ in looked_for] == ["ROOT", "DATA", "PORT", "USER_NAME"]
    read = {name: _first(pattern, service) for name, pattern in looked_for}
    there = units.installed(tmp_path)
    assert read == {
        "ROOT": there["root"],
        "DATA": there["data"],
        "PORT": str(there["port"]),
        "USER_NAME": there["user"],
    }
    # Beside a BirdNET-Pi the service says more, and the same four are still read from it.
    units.install(
        tmp_path, run=None, birdnet_pi="/home/pi/BirdNET-Pi", recordings="/home/pi/BirdSongs", **values
    )
    beside = (tmp_path / "wrennie.service").read_text(encoding="utf-8")
    assert {name: _first(pattern, beside) for name, pattern in looked_for} == read
    # With no service left, it looks where the installer puts things.
    assert 'ROOT="${ROOT:-/opt/wrennie}" DATA="${DATA:-/var/lib/wrennie}" PORT="${PORT:-8390}"' in REMOVER


def test_the_remover_knows_every_unit():
    for name in units.NAMES:
        assert f" {name}" in REMOVER, name
        # One a newer release brings, which an older remover can't know by name, says whose it is.
        told = units.render(name, root="/opt/wrennie", data="/var/lib/wrennie", port=8390, user="wrennie")
        assert "\nDescription=Wrennie: " in told, name
    assert "grep -q '^Description=Wrennie: '" in REMOVER
    # The helper that switches over from BirdNET-Pi, and what it adds to Wrennie's own service.
    assert f" {switch.UNIT.name}" in REMOVER and f" {switch.UNIT.stem}.service" in REMOVER
    assert switch.Host(data=Path("/var/lib/wrennie")).drop_in.parent.name == "wrennie.service.d"
    assert "for name in wrennie.service " in REMOVER  # (whose .d folder goes, service or no service)


def test_the_remover_knows_a_station_that_took_over(tmp_path):
    host = switch.Host(data=tmp_path, state=tmp_path / "root" / "state.json")
    # Root's note of it, where the helper keeps it and as the helper writes it.
    assert f"SWITCH={switch.Host(data=tmp_path).state.parent.as_posix()} " in REMOVER
    assert f"$SWITCH/{switch.Host(data=tmp_path).state.name}" in REMOVER
    says_switched = re.search(r"grep -Eq '([^']+)' \"\$SWITCH/state.json\"", REMOVER).group(1)
    switch._write_root_file(host.state, json.dumps({"switched": True, "units": {}}, indent=1), 0o600)
    assert re.search(says_switched, host.state.read_text(encoding="utf-8"))
    switch._write_root_file(host.state, json.dumps({"switched": False, "units": {}}, indent=1), 0o600)
    assert not re.search(says_switched, host.state.read_text(encoding="utf-8"))
    # A job of BirdNET-Pi's that Wrennie paused, as it stands in /etc/crontab.
    paused, count = switch.pause_jobs("#birdnet\n*/5 * * * * pi /usr/local/bin/disk_check.sh\n")
    assert count == 1
    mark = "^" + switch.PAUSED
    assert set(re.findall(r"grep -q '([^']+)' \"\$CRONTAB\"", REMOVER)) == {mark}
    assert any(re.search(mark, line) for line in paused.splitlines())
    # It goes back the way the helper says to, from a shell.
    assert '"$PYTHON" -m wrennie.switch back --data "$DATA" --user "$USER_NAME"' in REMOVER
    assert switch.main(["status", "--data", str(tmp_path), "--user", "wrennie"]) == 0  # (those options exist)


@pytest.mark.parametrize("name", ["install.sh", "uninstall.sh"])
def test_help_is_the_note_at_the_top(name):
    """--help prints the script's opening note: all of it, and nothing after it."""
    lines = (DEPLOY / name).read_text(encoding="utf-8").split("\n")
    last = int(re.search(r"sed -n '2,(\d+)p' \"\$0\"", "\n".join(lines)).group(1))
    assert all(line.startswith("#") for line in lines[1:last]), name
    assert lines[last] == "set -euo pipefail", name
    assert "\r" not in "".join(lines), name  # (a station's shell reads Unix line ends)


def test_a_release_carries_the_remover():
    spec = importlib.util.spec_from_file_location("build_release", ENGINE / "scripts" / "build_release.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    assert build.REMOVER == DEPLOY / "uninstall.sh" and build.REMOVER.is_file()
    # The installer takes it from the release (or, from a checkout, from beside itself) and keeps it
    # beside the releases, where an update leaves it; and says where it is when it is done.
    installer = (DEPLOY / "install.sh").read_text(encoding="utf-8")
    assert (
        'REMOVER="$WORK/uninstall.sh"' in installer and 'REMOVER="$SOURCE/deploy/uninstall.sh"' in installer
    )
    assert 'install -m 0755 "$REMOVER" "$ROOT/uninstall.sh"' in installer
    assert "sudo bash $ROOT/uninstall.sh" in installer


def test_a_wrennie_that_cannot_go_back_is_said_to_need_installing_again(tmp_path):
    """Before it goes back to BirdNET-Pi, the remover sees whether Wrennie's programs still run. One
    whose Python is there and whose files aren't was told to try the very same thing by itself."""
    if not (bash := shutil.which("bash")):
        pytest.skip("no bash here")
    step = REMOVER[REMOVER.index('    PYTHON="$ROOT/current/venv/bin/python"') :]
    step = step[: step.index('    "$PYTHON" -m wrennie.switch back')]
    python = tmp_path / "current" / "venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    script = f'set -euo pipefail\nROOT="$PWD"\nfail() {{ echo "$*"; exit 1; }}\n{step}echo "goes back"\n'
    for runs, says in ((True, "goes back"), (False, "Install Wrennie again, then run this again.")):
        python.write_text(f"#!/bin/sh\nexit {0 if runs else 1}\n")
        python.chmod(0o755)
        done = subprocess.run([bash, "-c", script], cwd=tmp_path, capture_output=True, text=True)
        assert done.stdout.strip().endswith(says), done.stdout + done.stderr
