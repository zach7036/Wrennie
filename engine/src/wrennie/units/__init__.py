"""The systemd units a station runs under, kept with the code they start: the installer writes
them, and an update writes them again, so a change to a unit arrives with the version that needs it.

``python -m wrennie.units install --root /opt/wrennie --data /var/lib/wrennie --port 8390 --user wrennie``
(as root) writes them into /etc/systemd/system and has systemd read them. Run without the values,
it keeps the ones the installed ``wrennie.service`` has.

Beside a BirdNET-Pi (``--birdnet-pi``, its own folder; ``--birdnet-pi-recordings``, the folder
holding ``By_Date``) the service is shown those two folders and nothing else of anyone's home, and
may read them, never change them: its settings can be looked through in the app, its history
brought in, and its recordings played where they lie. Installed with ``--no-import``
(``--birdnet-pi-unread``) it is shown none of them: BirdNET-Pi is only named, so that Wrennie knows
the microphone is BirdNET-Pi's and never takes it.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from collections.abc import Callable
from importlib import resources
from pathlib import Path

NAMES = (
    "wrennie.service",
    "wrennie-update.service",
    "wrennie-update.path",
    "wrennie-power.service",
    "wrennie-power.path",
    "wrennie-switch.service",
    "wrennie-switch.path",
)
# What starts at boot: Wrennie itself, and the three that wait for the app to ask for something.
ENABLED = ("wrennie.service", "wrennie-update.path", "wrennie-power.path", "wrennie-switch.path")
SYSTEM = Path("/etc/systemd/system")


HOME_HIDDEN = "ProtectHome=yes\n"
# (A "-" before a path: when BirdNET-Pi is removed one day, Wrennie still starts.)
BESIDE = """\
# Beside a BirdNET-Pi: of everyone's home folders Wrennie sees only these of BirdNET-Pi's, and may
# read them, never change them.
ProtectHome=tmpfs
BindReadOnlyPaths={shown}
{told}"""
NAMED = """\
# Beside a BirdNET-Pi, none of whose folders Wrennie is shown: it is named only so that Wrennie knows
# the microphone is BirdNET-Pi's, and never takes it.
Environment=WRENNIE_BIRDNET_PI={home}
"""
_FOLDER = re.compile(r"/[A-Za-z0-9._+@/-]+")


def _folder(path: str) -> str:
    """A folder's path as a unit can hold it (nothing that would need quoting, and no way up)."""
    path = path.rstrip("/")
    if not _FOLDER.fullmatch(path) or ".." in path.split("/"):
        raise ValueError(f"{path!r} can't be put in a unit: it must be a plain absolute path")
    return path


def shown(birdnet_pi: str = "", recordings: str = "") -> list[str]:
    """The folders of a BirdNET-Pi's that the service is shown: its own, and its recordings. Those
    are shown whole, so a day or a bird kept in another of its folders through a link plays too,
    and By_Date on its own as well, for when it is itself a link (to another disk, say)."""
    folders = [_folder(birdnet_pi)] if birdnet_pi else []
    if recordings:
        folders += [_folder(recordings), _folder(recordings) + "/By_Date"]
    return folders


def replaced(folders: list[str], stat: Callable[[str], os.stat_result] = os.stat) -> dict[str, bool]:
    """Each of ``folders`` that the service sees, and whether it was deleted since it was shown:
    BirdNET-Pi restoring a backup puts a new By_Date where the old one was, and the service goes on
    seeing the old one (empty, with no name left to it) until it starts again. A folder that isn't
    there at all is left out."""
    seen = {}
    for folder in folders:
        try:
            seen[folder] = stat(folder).st_nlink == 0
        except OSError:
            continue
    return seen


def render(
    name: str,
    *,
    root: str,
    data: str,
    port: int,
    user: str,
    birdnet_pi: str = "",
    recordings: str = "",
    unread: bool = False,
) -> str:
    """A unit with this station's folders, port and user filled in; and, beside a BirdNET-Pi, what
    of it Wrennie may read (``unread``: nothing; it is only named)."""
    text = resources.files(__package__).joinpath(name).read_text(encoding="utf-8")
    for mark, value in (("@ROOT@", root), ("@DATA@", data), ("@PORT@", str(port)), ("@USER@", user)):
        text = text.replace(mark, value)
    if name == "wrennie.service" and (birdnet_pi or recordings):
        if text.count(HOME_HIDDEN) != 1:
            raise ValueError("wrennie.service no longer says how it hides the home folders")
        if unread:
            named = NAMED.format(home=_folder(birdnet_pi)) if birdnet_pi else ""
            return text.replace(HOME_HIDDEN, HOME_HIDDEN + named)
        told = []
        if birdnet_pi:
            told.append(f"Environment=WRENNIE_BIRDNET_PI={_folder(birdnet_pi)}\n")
        if recordings:
            told.append(f"Environment=WRENNIE_BIRDNET_PI_RECORDINGS={_folder(recordings)}\n")
        folders = " ".join("-" + folder for folder in shown(birdnet_pi, recordings))
        text = text.replace(HOME_HIDDEN, BESIDE.format(shown=folders, told="".join(told)))
    return text


def installed(folder: Path = SYSTEM) -> dict:
    """The folders, port and user the installed ``wrennie.service`` runs with (what it has of them).
    (deploy/uninstall.sh reads the same four from the service by itself, for a station whose
    programs are no longer whole: how the service says them is kept in step by the tests.)"""
    try:
        text = (folder / "wrennie.service").read_text(encoding="utf-8")
    except OSError:
        return {}
    found: dict = {}
    if m := re.search(r"^User=(\S+)", text, re.M):
        found["user"] = m.group(1)
    if m := re.search(r"^Environment=WRENNIE_INSTALL_ROOT=(\S+)", text, re.M):
        found["root"] = m.group(1)
    if m := re.search(r"^ExecStart=.* --data (\S+)", text, re.M):
        found["data"] = m.group(1)
    if m := re.search(r"^ExecStart=.* --port (\d+)", text, re.M):
        found["port"] = int(m.group(1))
    if m := re.search(r"^Environment=WRENNIE_BIRDNET_PI=(\S+)", text, re.M):
        found["birdnet_pi"] = m.group(1)
        if not re.search(r"^BindReadOnlyPaths=", text, re.M):
            found["unread"] = True  # named only, none of its folders shown
    if m := re.search(r"^Environment=WRENNIE_BIRDNET_PI_RECORDINGS=(\S+)", text, re.M):
        found["recordings"] = m.group(1)
    return found


def _put(path: Path, text: str) -> None:
    """Put a unit in place whole (a new file, moved over the old one). On a full disk the old one
    stays as it was: written over, it was left empty, and Wrennie never started again."""
    fresh = path.with_name(f".{path.name}.new")
    try:
        with open(fresh, "w", encoding="utf-8") as out:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        fresh.chmod(0o644)
        fresh.replace(path)
    except OSError:
        fresh.unlink(missing_ok=True)
        raise


def install(
    folder: Path = SYSTEM,
    *,
    root: str,
    data: str,
    port: int,
    user: str,
    birdnet_pi: str = "",
    recordings: str = "",
    unread: bool = False,
    run: Callable[..., subprocess.CompletedProcess] | None = subprocess.run,
) -> list[str]:
    """Write every unit into ``folder`` and have systemd read them, starting the ones that wait
    for the app (never Wrennie itself: whoever calls this starts or restarts it). Returns the
    names of the units whose text changed. ``run`` None only writes the files."""
    changed = []
    for name in NAMES:
        text = render(
            name,
            root=root,
            data=data,
            port=port,
            user=user,
            birdnet_pi=birdnet_pi,
            recordings=recordings,
            unread=unread,
        )
        path = folder / name
        try:
            same = path.read_text(encoding="utf-8") == text
        except OSError:
            same = False
        if not same:
            _put(path, text)
            changed.append(name)
    if run is not None:
        run(["systemctl", "daemon-reload"], capture_output=True)
        waiting = [name for name in ENABLED if name.endswith(".path")]
        run(["systemctl", "enable", "--now", *waiting], capture_output=True)
    return changed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="wrennie.units", description="Write the station's systemd units.")
    parser.add_argument("command", choices=["install", "show"])
    parser.add_argument("--root")
    parser.add_argument("--data")
    parser.add_argument("--port", type=int)
    parser.add_argument("--user")
    parser.add_argument("--birdnet-pi", dest="birdnet_pi", help="a BirdNET-Pi's own folder on this computer")
    parser.add_argument(
        "--birdnet-pi-recordings",
        dest="recordings",
        help="where its recordings are (the folder holding By_Date)",
    )
    parser.add_argument(
        "--birdnet-pi-unread",
        dest="unread",
        action=argparse.BooleanOptionalAction,
        help="show the service none of BirdNET-Pi's folders: it is only told BirdNET-Pi is there",
    )
    parser.add_argument("--folder", default=str(SYSTEM))
    parser.add_argument("--files-only", action="store_true", help="write the files; leave systemd alone")
    args = parser.parse_args(argv)
    folder = Path(args.folder)
    # Whatever isn't given stays as the installed service has it, then as the installer's defaults
    # (a station on its own: no BirdNET-Pi beside it).
    values = {
        "root": "/opt/wrennie",
        "data": "/var/lib/wrennie",
        "port": 8390,
        "user": "wrennie",
        "birdnet_pi": "",
        "recordings": "",
        "unread": False,
    }
    values.update(installed(folder))
    values.update({k: v for k, v in vars(args).items() if k in values and v is not None})
    if args.command == "show":
        for name in NAMES:
            print(f"# {name}\n{render(name, **values)}")
        return 0
    try:
        changed = install(folder, run=None if args.files_only else subprocess.run, **values)
    except (OSError, ValueError) as exc:
        print(f"The units couldn't be written: {exc}", file=sys.stderr)
        return 1
    print("units written: " + (", ".join(changed) if changed else "all as they were"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
