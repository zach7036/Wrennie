"""Updating a station installed by deploy/install.sh, and undoing an update that goes wrong.

A release is one .tar.gz (the engine's wheel, hash-pinned requirements, the built web app and a
manifest of their SHA-256s) signed with the project's SSH key. An update:

1. checks the signature (``ssh-keygen -Y verify``) and every file against the manifest;
2. installs the release beside the running one, in ``/opt/wrennie/releases/<version>`` (the version
   that runs, installed again, goes to ``<version>~2``: what runs is never touched), and fetches what
   the new version needs of BirdNET's files that the station hasn't got yet;
3. backs the station up (reason "update");
4. points ``/opt/wrennie/current`` at the new release, has it write its own systemd units (they
   come with the code: ``wrennie/units``), and restarts Wrennie (which migrates the database on start);
5. waits up to three minutes for the new version to answer as healthy (and, on a station that was
   listening before, to be listening again);
6. if it doesn't, points ``current`` back, restores the backup made in step 3 (a migration may
   have changed the database) and restarts the old version.

It runs as root from ``wrennie-update.service``, started when the app writes an update request (so
the web app never needs sudo), or by hand: ``sudo /opt/wrennie/current/venv/bin/python -m
wrennie.update --bundle wrennie-0.2.0.tar.gz``. The request and the status live in the station's
folder, which isn't root's: they are read and written without trusting what is found there
(``wrennie/asroot.py``), and a request can name nothing but a version.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from . import PRODUCT, asroot, units

NAMESPACE = "wrennie-release"  # what release signatures are made for (ssh-keygen -n)
# What a request may ask for: the newest release, or one by its number. It becomes part of an
# address and a file name, so it can be nothing else.
VERSION = re.compile(r"latest|\d{1,5}\.\d{1,5}\.\d{1,5}")
HEALTH_WAIT_S = 180  # (BirdNET's model alone takes a slow memory card a good part of a minute to read)
UP = ("ok", "paused", "waiting", "idle")  # what /health says of a station that came up well
AT_WORK = ("ok", "paused")  # and of one that listens, or holds off because it was told to
KEEP_RELEASES = 2
WORK = ".update-"  # how the folders an update works in are called, beside the releases
REMOVER = "uninstall.sh"  # the remover a release carries, kept beside the releases (deploy/uninstall.sh)


class UpdateError(RuntimeError):
    """Why an update didn't happen (or was undone), in plain words."""


class RolledBack(UpdateError):
    """The new version didn't come up healthy and the station went back; the status says so already."""


@dataclass
class Layout:
    root: Path = Path("/opt/wrennie")
    data: Path = Path("/var/lib/wrennie")
    service: str = "wrennie"
    user: str = "wrennie"
    port: int = 8390
    allowed_signers: Path = Path("/opt/wrennie/allowed_signers")

    @property
    def releases(self) -> Path:
        return self.root / "releases"

    @property
    def current(self) -> Path:
        return self.root / "current"

    @property
    def status_file(self) -> Path:
        return self.data / "update-status.json"


@dataclass
class System:
    """What an update does to the machine, so tests can stand in for it."""

    run: Callable[..., subprocess.CompletedProcess] = subprocess.run
    sleep: Callable[[float], None] = time.sleep
    health: Callable[[int], dict | None] = field(default=None)  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.health is None:
            self.health = _health


def _health(port: int) -> dict | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/v2/health", timeout=5) as response:
            return json.loads(response.read())
    except Exception:
        return None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def verify_signature(bundle: Path, signature: Path, allowed_signers: Path, system: System) -> None:
    if not signature.is_file():
        raise UpdateError("The release has no signature, so it can't be trusted.")
    with open(bundle, "rb") as fh:
        done = system.run(
            [
                "ssh-keygen",
                "-Y",
                "verify",
                "-f",
                str(allowed_signers),
                "-I",
                NAMESPACE,
                "-n",
                NAMESPACE,
                "-s",
                str(signature),
            ],
            stdin=fh,
            capture_output=True,
            text=True,
        )
    if done.returncode != 0:
        raise UpdateError("The release's signature doesn't check out; it wasn't installed.")


def unpack(bundle: Path, into: Path) -> dict:
    """Extract a release and check every file against its manifest."""
    into.mkdir(parents=True, exist_ok=True)
    try:
        with tarfile.open(bundle, "r:gz") as tar:
            tar.extractall(into, filter="data")
    except (tarfile.TarError, OSError) as exc:
        raise UpdateError(f"The release can't be read: {exc}") from exc
    manifest_path = into / "manifest.json"
    if not manifest_path.is_file():
        raise UpdateError("The release has no manifest.")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for name, expected in manifest.get("files", {}).items():
        path = into / name
        if not path.is_file() or _sha256(path) != expected:
            raise UpdateError(f"{name} in the release is damaged or missing.")
    return manifest


def _python_ok(system: System, python: str) -> None:
    done = system.run([python, "-c", "import sys; sys.exit(sys.version_info < (3, 11))"], capture_output=True)
    if done.returncode != 0:
        raise UpdateError("Wrennie needs Python 3.11 or newer on the station.")


def place(layout: Layout, version: str) -> Path:
    """Where a release goes: a folder named by its version, and never the one that is in use."""
    target = layout.releases / version
    running = layout.current.resolve() if layout.current.exists() else None
    return target.with_name(f"{version}~2") if running == target.resolve() else target


def version_of(release: Path) -> str:
    """The version in a release's folder (as its manifest has it; else what the folder is called)."""
    try:
        return str(json.loads((release / "manifest.json").read_text(encoding="utf-8"))["version"])
    except (OSError, ValueError, KeyError, TypeError):
        return release.name.partition("~")[0]


def install_release(
    staged: Path, manifest: dict, layout: Layout, system: System, python: str = "python3"
) -> Path:
    """Build the release's own environment beside the running one."""
    _python_ok(system, python)
    target = place(layout, manifest["version"])
    _prune(layout, keep=1)  # (the one before the running one makes way: there are never three)
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    venv = target / "venv"
    # (pip keeps no copies of what it fetched: they would take room on the disk for nothing, and
    # stay in root's home when Wrennie is removed.)
    pip = [str(venv / "bin" / "pip"), "install", "--no-cache-dir", "--no-deps"]
    steps = [
        [python, "-m", "venv", str(venv)],
        [*pip, "--require-hashes", "-r", str(staged / manifest["requirements"])],
        [*pip, str(staged / manifest["wheel"])],
    ]
    for step in steps:
        done = system.run(step, capture_output=True, text=True)
        if done.returncode != 0:
            shutil.rmtree(target, ignore_errors=True)
            raise UpdateError(f"Installing the release failed: {(done.stderr or done.stdout).strip()[-300:]}")
    try:
        shutil.copytree(staged / "web", target / "web")
        if (staged / REMOVER).is_file():  # (releases carry the remover that knows what they set up)
            shutil.copyfile(staged / REMOVER, target / REMOVER)
        (target / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    except OSError as exc:  # (a full disk, which half a release would keep full)
        shutil.rmtree(target, ignore_errors=True)
        raise UpdateError(f"Installing the release failed: {str(exc)[-300:]}") from exc
    return target


def _keep_remover(layout: Layout, target: Path) -> None:
    """Put the remover that came with the release now running where the installer put the first
    one (``<root>/uninstall.sh``), in one step. A release from before there was one leaves what is
    there, and a remover that couldn't be put there is no reason to undo an update: the one that
    is there still removes Wrennie."""
    remover = target / REMOVER
    if not remover.is_file():
        return
    fresh = layout.root / f".{REMOVER}.new"
    try:
        shutil.copyfile(remover, fresh)
        fresh.chmod(0o755)
        fresh.replace(layout.root / REMOVER)
    except OSError:
        fresh.unlink(missing_ok=True)


def point_current(layout: Layout, target: Path) -> None:
    """Switch ``current`` to ``target`` in one step (a new link renamed over the old). What it is to
    point at is put on the card first: left to the system, that takes half a minute, and with the
    power gone meanwhile the link was there and every file of the release was empty."""
    if hasattr(os, "sync"):
        os.sync()
    temp = layout.root / ".current-new"
    if temp.is_symlink() or temp.exists():
        temp.unlink()
    temp.symlink_to(target, target_is_directory=True)
    os.replace(temp, layout.current)


def refresh_units(release: Path, system: System) -> None:
    """Have a release write the systemd units it comes with, so a unit that changed (or is new)
    arrives with the version that needs it. It keeps the station's own folders, port and user.
    A release from before units came with the code has none to write, and the ones in place stay."""
    done = system.run(
        [str(release / "venv" / "bin" / "python"), "-m", "wrennie.units", "install"],
        capture_output=True,
        text=True,
    )
    if done.returncode != 0:
        print(
            f"The services' units were left as they are: {(done.stderr or '').strip()[-200:]}",
            file=sys.stderr,
        )


def _as_station(layout: Layout, *command: str) -> list[str]:
    return ["runuser", "-u", layout.user, "--", *command]


def _models(layout: Layout, system: System, release: Path, action: str) -> subprocess.CompletedProcess:
    return system.run(
        _as_station(layout, str(release / "venv" / "bin" / "wrennie"), "models", action,
                    "--data", str(layout.data)),
        capture_output=True, text=True,
    )  # fmt: skip


def bring_files(layout: Layout, system: System, previous: Path, target: Path) -> None:
    """Fetch what the new version needs of BirdNET's files before it takes over: a station that
    listens would otherwise wait for them afterwards, with nobody there to press the button. (One
    that has none yet, for the version it runs, goes on waiting for its owner's yes.)"""
    if _models(layout, system, target, "check").returncode == 0:
        return
    if _models(layout, system, previous, "check").returncode != 0:
        return
    done = _models(layout, system, target, "install")
    if done.returncode != 0:
        shutil.rmtree(target, ignore_errors=True)
        why = (done.stderr or done.stdout or "").strip()[-200:]
        raise UpdateError(
            "This version needs newer files from BirdNET's makers, and they couldn't be downloaded, so "
            f"nothing changed and the station listens as before: {why}"
        )


def wait_healthy(layout: Layout, system: System, version: str, *, at_work: bool = False) -> bool:
    """Whether the new version comes up well: up and answering, whether it listens, is paused, waits
    for BirdNET or never listened; or (``at_work``: it was listening before) listening or paused."""
    well = AT_WORK if at_work else UP
    deadline = time.monotonic() + HEALTH_WAIT_S
    while True:
        body = system.health(layout.port)
        if body and body.get("version") == version and body.get("status") in well:
            return True
        if time.monotonic() >= deadline:
            return False
        system.sleep(3)


def _status(layout: Layout, **fields) -> None:
    asroot.leave_word(layout.status_file, {"at_utc_ms": round(time.time() * 1000), **fields})


def apply(bundle: Path, signature: Path | None, *, layout: Layout | None = None, system: System | None = None,
          python: str = "python3", require_signature: bool = True, again: bool = False,
          fetched_as: str | None = None) -> str:  # fmt: skip
    """Update to the release in ``bundle``; undo it if the new version doesn't come up healthy. The
    version that runs already is left alone, unless it is to be installed ``again``. One that was
    downloaded is the version it was ``fetched_as``, or it isn't installed: an old release has
    Wrennie's signature too, and put out under a newer number would take the station back to it."""
    layout = layout or Layout()
    with _alone(layout):
        return _apply(
            bundle, signature, layout, system or System(), python, require_signature, again, fetched_as
        )


@contextmanager
def _alone(layout: Layout) -> Iterator[None]:
    """One update at a time (the app's button, and the installer run by hand meanwhile): a second one
    clears away the release the first is making ready, and the first then the one the second runs."""
    try:
        import fcntl
    except ImportError:  # (Windows, where nothing is installed)
        yield
        return
    with open(layout.root / ".lock", "w") as lock:  # (let go of however this ends)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise UpdateError("Another update is under way already: give it a few minutes.") from exc
        yield


def _apply(bundle: Path, signature: Path | None, layout: Layout, system: System, python: str,
           require_signature: bool, again: bool, fetched_as: str | None) -> str:  # fmt: skip
    if require_signature:
        verify_signature(
            bundle, signature or bundle.with_name(bundle.name + ".sig"), layout.allowed_signers, system
        )
    previous = layout.current.resolve() if layout.current.exists() else None
    before = version_of(previous) if previous is not None else ""
    for left in layout.root.glob(f"{WORK}*"):  # (by an update cut short: the power gone, or its time up)
        if left.is_dir() and left != bundle.parent:
            shutil.rmtree(left, ignore_errors=True)
    with tempfile.TemporaryDirectory(dir=layout.root, prefix=WORK) as work:
        manifest = unpack(bundle, Path(work))
        version = manifest["version"]
        if fetched_as is not None and version != fetched_as:
            raise UpdateError(
                f"What is out as Wrennie {fetched_as} is really {version}; it wasn't installed."
            )
        if before == version and not again:
            return f"Wrennie {version} is already installed."
        _status(layout, state="installing", version=version)
        target = install_release(Path(work), manifest, layout, system, python)
    backup = None
    at_work = False
    if previous is not None:
        bring_files(layout, system, previous, target)
        at_work = (system.health(layout.port) or {}).get("status") in AT_WORK
        done = system.run(
            _as_station(layout, str(previous / "venv" / "bin" / "wrennie"), "backup", "--reason", "update",
                        "--secrets", "--data", str(layout.data)),
            capture_output=True, text=True,
        )  # fmt: skip
        if done.returncode != 0:
            shutil.rmtree(target, ignore_errors=True)
            raise UpdateError(
                f"The backup before updating failed, so nothing changed: {done.stderr.strip()[-200:]}"
            )
        backup = done.stdout.strip().split("Backed up to ", 1)[-1].split(" (", 1)[0]
    point_current(layout, target)
    refresh_units(target, system)
    system.run(["systemctl", "restart", layout.service], capture_output=True)
    if wait_healthy(layout, system, version, at_work=at_work):
        _keep_remover(layout, target)
        _prune(layout)
        _status(layout, state="done", version=version)
        return f"Updated to Wrennie {version}."
    # Undo: the old version, and the database as it was before (a migration may have run).
    if previous is None:
        _status(layout, state="failed", version=version)
        raise UpdateError(f"Wrennie {version} didn't start healthy.")
    system.run(["systemctl", "stop", layout.service], capture_output=True)
    point_current(layout, previous)
    restored = True
    if backup:
        done = system.run(
            _as_station(layout, str(previous / "venv" / "bin" / "wrennie"), "backup", "restore", backup, "--yes",
                        "--data", str(layout.data)),
            capture_output=True, text=True,
        )  # fmt: skip
        restored = done.returncode == 0
    refresh_units(previous, system)
    system.run(["systemctl", "start", layout.service], capture_output=True)
    shutil.rmtree(target, ignore_errors=True)
    if not restored:  # the old version runs, but on the database as the new one left it
        _status(layout, state="rolled back", version=version, back_to=before, restored=False, backup=backup)
        raise RolledBack(
            f"Wrennie {version} didn't start healthy, so the station went back to {before}, but its "
            f"database couldn't be put back as it was: restore {backup} by hand (wrennie backup restore)."
        )
    _status(layout, state="rolled back", version=version, back_to=before)
    raise RolledBack(f"Wrennie {version} didn't start healthy, so the station went back to {before}.")


def _prune(layout: Layout, keep: int = KEEP_RELEASES) -> None:
    """Keep the running release and the one before it (or, with ``keep`` 1, the running one alone)."""
    if not layout.releases.is_dir():
        return
    current = layout.current.resolve()
    others = sorted(
        (p for p in layout.releases.iterdir() if p.is_dir() and p.resolve() != current),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for release in others[keep - 1 :]:
        shutil.rmtree(release, ignore_errors=True)


# The repository Wrennie's releases are in. Were it ever renamed, GitHub would forward this name (its
# API and its downloads alike), so a station that has it would go on finding its updates.
REPO = "zach7036/Wrennie"


def _download(url: str, dest: Path) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": f"{PRODUCT} updater"})
    with urllib.request.urlopen(request, timeout=60) as response, open(dest, "wb") as out:
        shutil.copyfileobj(response, out)


# Where Wrennie looks for its own releases: through the repository's newest, not at the one GitHub
# calls "latest", so that only a whole release is ever taken (its_version says what makes one).
RELEASES = f"https://api.github.com/repos/{REPO}/releases?per_page=100"


def parts(version: str) -> tuple[int, ...]:
    """A version as numbers, for comparing: "0.10.2" → (0, 10, 2). Anything odd compares lowest."""
    try:
        return tuple(int(p) for p in version.strip().lstrip("v").split("."))
    except ValueError:
        return ()


def its_version(release: object) -> str | None:
    """The version of a release that is Wrennie's and out for everyone, or None. It is not a draft
    or a trial, it is tagged with a version number, and it carries that version's bundle: which is
    how a whole release of Wrennie is told from anything else published beside it."""
    if not isinstance(release, dict):
        return None
    if release.get("draft") is not False or release.get("prerelease") is not False:
        return None
    version = str(release.get("tag_name", "")).lstrip("v")
    if version == "latest" or not VERSION.fullmatch(version):
        return None
    assets = release.get("assets")
    names = {a.get("name") for a in assets if isinstance(a, dict)} if isinstance(assets, list) else set()
    return version if f"wrennie-{version}.tar.gz" in names else None


def newest_release(releases: object) -> dict | None:
    """Wrennie's newest release among a repository's (GitHub's list of them, as it answers):
    ``{"version", "published", "url"}``, or None when none of them is Wrennie's."""
    if not isinstance(releases, list):
        raise ValueError("not a list of releases")
    best: dict | None = None
    for release in releases:
        version = its_version(release)
        if version and (best is None or parts(version) > parts(best["version"])):
            best = {
                "version": version,
                "published": release.get("published_at"),
                "url": release.get("html_url"),
            }
    return best


def fetch_release(version: str, into: Path) -> tuple[Path, Path]:
    """Download a release and its signature from the project's GitHub releases."""
    if version == "latest":
        request = urllib.request.Request(
            RELEASES,
            headers={"User-Agent": f"{PRODUCT} updater", "Accept": "application/vnd.github+json"},
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            found = newest_release(json.loads(response.read()))
        if found is None:
            raise UpdateError("No release of Wrennie has been published yet.")
        version = found["version"]
    base = f"https://github.com/{REPO}/releases/download/v{version}/wrennie-{version}.tar.gz"
    bundle = into / f"wrennie-{version}.tar.gz"
    _download(base, bundle)
    _download(base + ".sig", bundle.with_name(bundle.name + ".sig"))
    return bundle, bundle.with_name(bundle.name + ".sig")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="wrennie.update", description="Update an installed Wrennie station."
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--bundle", help="the release (.tar.gz); its .sig beside it")
    source.add_argument("--request", help="an update request the app wrote (fetches the release it names)")
    parser.add_argument("--signature", help="the release's signature (default: <bundle>.sig)")
    parser.add_argument("--root", help="where Wrennie is (default: where its service says)")
    parser.add_argument("--data", help="the station's folder (default: the one its service has)")
    parser.add_argument(
        "--again", action="store_true", help="install the version that runs already once more"
    )
    parser.add_argument(
        "--unsigned", action="store_true", help="a release you built yourself (only with --bundle)"
    )
    args = parser.parse_args(argv)
    here = units.installed()  # (the user and the port the station runs with: asked at another, it seems down)
    root = Path(args.root or here.get("root", Layout.root))
    layout = Layout(
        root=root,
        data=Path(args.data or here.get("data", Layout.data)),
        user=here.get("user", Layout.user),
        port=here.get("port", Layout.port),
        allowed_signers=root / "allowed_signers",
    )
    try:
        if args.request:
            request_file = Path(args.request)
            request = asroot.read_request(request_file)
            request_file.unlink(missing_ok=True)  # handled: the path unit mustn't start us again
            wanted = (request or {}).get("version", "latest")
            if request is None or not isinstance(wanted, str) or not VERSION.fullmatch(wanted):
                raise UpdateError("The update request couldn't be read, so nothing changed.")
            _status(layout, state="downloading", version=wanted)
            # (On the disk: /tmp is kept in memory on newer systems.)
            on = layout.root if layout.root.is_dir() else None
            with tempfile.TemporaryDirectory(dir=on, prefix=WORK) as work:
                bundle, signature = fetch_release(str(wanted), Path(work))
                version = bundle.name.removeprefix("wrennie-").removesuffix(".tar.gz")
                print(apply(bundle, signature, layout=layout, fetched_as=version))
        else:
            print(
                apply(
                    Path(args.bundle),
                    Path(args.signature) if args.signature else None,
                    layout=layout,
                    require_signature=not args.unsigned,
                    again=args.again,
                )
            )
    except RolledBack as exc:  # its status ("rolled back") is what the app should show: keep it
        print(str(exc), file=sys.stderr)
        return 1
    except UpdateError as exc:
        _status(layout, state="failed", error=str(exc))
        print(str(exc), file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError) as exc:
        _status(layout, state="failed", error=f"The release couldn't be fetched: {exc}")
        print(f"The release couldn't be fetched: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
