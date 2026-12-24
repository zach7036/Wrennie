"""Build a Wrennie release: one .tar.gz holding the engine's wheel, hash-pinned requirements for a
station (with the BirdNET runtime, Apprise and MQTT), the built web app, the remover
(deploy/uninstall.sh, which the installer keeps on the station) and a manifest of every file's
SHA-256; signed with the project's SSH key when one is given.

    uv run python scripts/build_release.py [--sign path/to/key] [--out dist]

Needs the web app built first (web/build). deploy/install.sh installs a release; wrennie.update
applies one to a running station.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from contextlib import contextmanager
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
REPO = ENGINE.parent
WEB_BUILD = REPO / "web" / "build"
INIT = ENGINE / "src" / "wrennie" / "__init__.py"
REMOVER = REPO / "deploy" / "uninstall.sh"
EXTRAS = ("tflite", "notify", "mqtt", "push")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def run(*command: str) -> str:
    done = subprocess.run(command, cwd=ENGINE, capture_output=True, text=True)
    if done.returncode != 0:
        sys.exit(f"{' '.join(command)} failed:\n{done.stderr or done.stdout}")
    return done.stdout


@contextmanager
def called(version: str | None):
    """Have the engine say it is this version while its wheel is built. A trial (0.2.0-test.3) is
    its own number before the hyphen; a wheel can't carry the rest in its name, and the station
    has to tell one trial from the next."""
    text = INIT.read_bytes()
    own = re.search(rb'^__version__ = "([^"]+)"', text, re.M).group(1).decode()
    if version is None or "-" not in version:
        yield
        return
    if version.partition("-")[0] != own:
        sys.exit(f"{version} isn't a trial of {own}, the version in {INIT.relative_to(REPO)}")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+-[a-z]+\.[0-9]+", version):
        sys.exit(f"{version} isn't a trial's version (like {own}-test.3)")
    try:
        INIT.write_bytes(
            text.replace(f'__version__ = "{own}"'.encode(), f'__version__ = "{version}"'.encode(), 1)
        )
        yield
    finally:
        INIT.write_bytes(text)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", default=str(ENGINE / "dist"))
    parser.add_argument("--sign", help="an SSH private key to sign the release with (ssh-keygen -Y sign)")
    parser.add_argument(
        "--version",
        help="the release's version, when it isn't the engine's own: a trial of it (0.2.0-test.3), which "
        "the engine then says it is",
    )
    args = parser.parse_args()

    if not (WEB_BUILD / "index.html").is_file():
        sys.exit("Build the web app first: cd web && npm run build")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as work_dir:
        work = Path(work_dir)
        with called(args.version):
            run("uv", "build", "--wheel", "--out-dir", str(work))
        wheel = next(work.glob("wrennie_engine-*.whl"))
        version = args.version or wheel.name.split("-")[1]
        extras = [flag for extra in EXTRAS for flag in ("--extra", extra)]
        requirements = run(
            "uv",
            "export",
            "--format",
            "requirements-txt",
            "--locked",
            "--no-dev",
            "--no-emit-project",
            *extras,
        )
        stage = work / f"wrennie-{version}"
        stage.mkdir()
        shutil.copy(wheel, stage / wheel.name)
        (stage / "requirements.txt").write_text(requirements, encoding="utf-8")
        shutil.copytree(WEB_BUILD, stage / "web")
        # The remover goes onto the station with the release, so Wrennie can always be taken off again
        # (with the line ends a station's shell reads, whatever this checkout has).
        (stage / REMOVER.name).write_bytes(REMOVER.read_bytes().replace(b"\r\n", b"\n"))
        # Credits and the licenses of what the release includes (the fonts and the web app's code).
        for name in ("NOTICE", "LICENSE"):
            if (REPO / name).is_file():
                shutil.copy(REPO / name, stage / name)
        shutil.copytree(REPO / "licenses", stage / "licenses")
        files = {
            str(p.relative_to(stage)).replace("\\", "/"): sha256(p)
            for p in sorted(stage.rglob("*"))
            if p.is_file()
        }
        manifest = {
            "version": version,
            "created": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
            "python": ">=3.11",
            "wheel": wheel.name,
            "requirements": "requirements.txt",
            "files": files,
        }
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        bundle = out / f"wrennie-{version}.tar.gz"
        with tarfile.open(bundle, "w:gz") as tar:
            for path in sorted(stage.rglob("*")):
                tar.add(path, arcname=str(path.relative_to(stage)).replace("\\", "/"), recursive=False)
    print(f"built {bundle} ({bundle.stat().st_size / 1e6:.1f} MB)")
    if args.sign:
        subprocess.run(
            ["ssh-keygen", "-Y", "sign", "-n", "wrennie-release", "-f", args.sign, str(bundle)], check=True
        )
        print(f"signed {bundle}.sig")
    return 0


if __name__ == "__main__":
    sys.exit(main())
