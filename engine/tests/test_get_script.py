"""deploy/get.sh, the one line someone installs Wrennie with, run for real against a stand-in for
GitHub: it takes Wrennie's own newest release, runs nothing that doesn't carry Wrennie's signature,
and hands the rest to the installer (tests/test_install_script.py)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"
SCRIPT = (DEPLOY / "get.sh").read_text(encoding="utf-8")
BASH = shutil.which("bash")
if sys.platform == "win32":  # (not the one of Windows' own Linux, which this PC may not have)
    git = Path(shutil.which("git") or "").resolve().parents
    BASH = next((str(g / "bin" / "bash.exe") for g in git if (g / "bin" / "bash.exe").is_file()), None)

pytestmark = pytest.mark.skipif(not BASH, reason="no bash here")

# Answers for GitHub: a file of the folder for the address asked for, by the last part of it.
CURL = """#!/usr/bin/env bash
while [[ $# -gt 0 ]]; do
  case "$1" in --output) out=$2; shift 2 ;; http*) url=$1; shift ;; *) shift ;; esac
done
printf '%s\\n' "$url" >> "$HUB/asked"
name="${url##*/}"; name="${name%%\\?*}"
[[ -f $HUB/$name ]] || { echo "curl: (22) 404" >&2; exit 22; }
cp "$HUB/$name" "$out"
"""
INSTALLER = """#!/usr/bin/env bash
printf '%s\\n' "$@" > "$HUB/ran"
[[ -f "$2.sig" && -f "$(dirname "$2")/allowed_signers" ]] && echo beside >> "$HUB/ran"
read -r answer && echo "read $answer" >> "$HUB/ran"
exit "${INSTALLER_SAYS:-0}"
"""


def bash(path: Path) -> str:
    """A path as bash writes it."""
    text = path.as_posix()
    return f"/{text[0].lower()}{text[2:]}" if text[1:2] == ":" else text


def release(tag: str, names: list[str], **more) -> dict:
    base = f"https://github.com/someone/somewhere/releases/download/{tag}"
    assets = [{"name": n, "browser_download_url": f"{base}/{n}"} for n in names]
    return {"tag_name": tag, "draft": False, "prerelease": False, "assets": assets, **more}


@pytest.fixture
def hub(tmp_path):
    """A GitHub with a release of Wrennie on it, signed with a key of its own, and a computer to run
    the script on: (run it, its folder)."""
    hub, programs = tmp_path / "hub", tmp_path / "bin"
    hub.mkdir()
    programs.mkdir()
    keygen = shutil.which("ssh-keygen")
    if not keygen:
        pytest.skip("no ssh-keygen here")
    key = tmp_path / "key"
    subprocess.run([keygen, "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
    public = " ".join(key.with_suffix(".pub").read_text().split()[:2])
    (hub / "install.sh").write_text(INSTALLER, encoding="utf-8", newline="\n")
    (hub / "wrennie-1.0.2.tar.gz").write_bytes(b"the release")
    for name in ("install.sh", "wrennie-1.0.2.tar.gz"):
        sign = [keygen, "-q", "-Y", "sign", "-n", "wrennie-release", "-f", str(key), str(hub / name)]
        subprocess.run(sign, check=True, capture_output=True)
    ours = ["wrennie-1.0.2.tar.gz", "wrennie-1.0.2.tar.gz.sig", "install.sh", "install.sh.sig"]
    (hub / "releases").write_text(
        json.dumps(
            [
                release("v2.9.0", []),  # (one without a bundle isn't taken, however high its number)
                release("v1.1.0-test.1", ["wrennie-1.1.0-test.1.tar.gz"], prerelease=True),
                release("v1.2.0", ["wrennie-1.2.0.tar.gz"], draft=True),
                release("v1.0.0", ["wrennie-1.0.0.tar.gz"]),
                release("v1.0.2", ours),
            ]
        ),
        encoding="utf-8",
    )
    (programs / "curl").write_text(CURL, encoding="utf-8", newline="\n")
    python = f'#!/usr/bin/env bash\nexec "{bash(Path(sys.executable))}" "$@"\n'
    (programs / "python3").write_text(python, encoding="utf-8", newline="\n")
    for program in programs.iterdir():
        program.chmod(0o755)

    # (Not root here, and with the key of these tests in place of Wrennie's own.)
    line = (DEPLOY / "allowed_signers").read_text(encoding="utf-8").strip()
    script = SCRIPT.replace("[[ $EUID -eq 0 ]] ||", "true ||")
    script = script.replace(line, f'wrennie-release namespaces="wrennie-release" {public}')
    assert script.count(public) == 1

    def run(*args: str, cut: int | None = None, **env: str) -> subprocess.CompletedProcess:
        piped = (script if cut is None else script[:cut]).encode()
        environ = {**os.environ, "HUB": bash(hub), "WRENNIE_BIN": bash(programs), **env}
        # As it is run: read from a pipe, with what the installer takes after it.
        going = [BASH, "-c", 'PATH="$WRENNIE_BIN:$PATH" exec bash -s -- "$@"', "get", *args]
        return subprocess.run(going, input=piped, env=environ, capture_output=True, timeout=60)

    return run, hub


def test_the_newest_wrennie_is_installed_with_what_was_asked(hub):
    run, folder = hub
    done = run("--beside", "--port", "8400")
    assert done.returncode == 0, done.stderr.decode()
    ran = (folder / "ran").read_text().splitlines()
    assert ran[0] == "--bundle" and ran[1].endswith("/wrennie-1.0.2.tar.gz")
    # Its signature and the key are beside it (the installer looks again), and nothing is left on
    # the pipe for the installer to take for an answer.
    assert ran[2:] == ["--beside", "--port", "8400", "beside"]
    assert "Wrennie 1.0.2" in done.stdout.decode()
    asked = (folder / "asked").read_text().splitlines()
    assert all(url.startswith("https://") for url in asked) and len(asked) == 5
    # How the installer ended is how this ends (4: BirdNET-Pi was started again as it was).
    assert run(INSTALLER_SAYS="4").returncode == 4


@pytest.mark.parametrize("name", ["install.sh", "wrennie-1.0.2.tar.gz"])
def test_nothing_unsigned_is_run(hub, name):
    run, folder = hub
    with open(folder / name, "ab") as f:
        f.write(b"\n# and something else\n")
    done = run()
    assert done.returncode == 1 and b"signature" in done.stderr
    assert not (folder / "ran").exists()


def test_what_cannot_be_reached_is_said_and_changes_nothing(hub):
    run, folder = hub
    kept = (folder / "releases").read_text(encoding="utf-8")
    (folder / "releases").write_text(json.dumps([release("v2.9.0", [])]), encoding="utf-8")
    assert b"No release of Wrennie" in run().stderr
    (folder / "releases").unlink()
    assert b"Check that this computer is online" in run().stderr
    (folder / "releases").write_text(kept, encoding="utf-8")
    (folder / "install.sh.sig").unlink()
    assert b"couldn't be downloaded just now" in run().stderr
    assert not (folder / "ran").exists()


def test_a_script_cut_short_does_nothing(hub):
    run, folder = hub
    for cut in (len(SCRIPT) // 3, len(SCRIPT) // 2, len(SCRIPT) - 40):
        run(cut=cut)
        assert not (folder / "asked").exists() and not (folder / "ran").exists()


def test_it_goes_by_the_key_and_the_address_the_station_goes_by():
    from wrennie import update

    assert (DEPLOY / "allowed_signers").read_text(encoding="utf-8").strip() in SCRIPT.splitlines()
    assert f'releases="{update.RELEASES}"' in SCRIPT
    # Nothing outside main() but the line that runs it.
    assert SCRIPT.rstrip().endswith('}\n\nmain "$@"')
