"""The few things only root can do for a station, asked for by the app and done here: restart
Wrennie, restart or shut down the computer, and set a clock that isn't being kept right.

The app runs as an ordinary user and can do none of them. It writes a small request
(``power-request`` in the station's folder); ``wrennie-power.path`` notices and starts
``wrennie-power.service``, which runs this module as root. Nothing but what ``ACTIONS`` lists can
be asked for, the request is removed before anything is done (so nothing is done twice), and the
clock is set only when the computer isn't keeping it itself: a station that is in step with the
network's time can't be put out of it from the app.

The station's folder isn't root's, so nothing found in it is trusted: the request is read only as
a small ordinary file, and the word left of how it went replaces whatever is there
(``wrennie/asroot.py``).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from . import asroot

ACTIONS = ("restart", "reboot", "shutdown", "clock")
REQUEST = "power-request"
STATUS = "power-status.json"
UNIT = Path("/etc/systemd/system/wrennie-power.path")
# A clock is never set outside these: a mistyped or made-up time can't send the station to 1970.
EARLIEST_MS = 1_704_067_200_000  # 2024-01-01
LATEST_MS = 4_102_444_800_000  # 2100-01-01

Run = Callable[..., subprocess.CompletedProcess]


class Refused(RuntimeError):
    """Why a request wasn't carried out, in plain words."""


# -- the app's side ----------------------------------------------------------------------------------


def available() -> bool:
    """Whether this station can be asked: set up by Wrennie's installer, with the helper in place."""
    return bool(os.environ.get("WRENNIE_INSTALL_ROOT")) and UNIT.exists()


def ask(data_root: Path, action: str, **details) -> None:
    """Leave a request for the helper (written whole, so it is never read half-made)."""
    if action not in ACTIONS:
        raise Refused("That isn't something the station can be asked to do.")
    body = json.dumps({"action": action, "asked_utc_ms": round(time.time() * 1000), **details})
    temp = data_root / (REQUEST + ".tmp")
    temp.write_text(body, encoding="utf-8")
    temp.replace(data_root / REQUEST)


def last(data_root: Path) -> dict | None:
    """What came of the last request."""
    try:
        return json.loads((data_root / STATUS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# -- root's side -------------------------------------------------------------------------------------


def _synced(run: Run) -> bool:
    """Whether the computer keeps its own clock right over the network."""
    if Path("/run/systemd/timesync/synchronized").exists():
        return True
    done = run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"], capture_output=True, text=True)
    return done.returncode == 0 and (done.stdout or "").strip().lower() == "yes"


def set_clock(utc_ms: object, run: Run) -> str:
    if not isinstance(utc_ms, int) or isinstance(utc_ms, bool) or not EARLIEST_MS <= utc_ms <= LATEST_MS:
        raise Refused("That isn't a time the clock can be set to.")
    if _synced(run):
        raise Refused("The clock is already set automatically from the internet, so it wasn't changed.")
    done = run(["date", "-u", "-s", f"@{utc_ms // 1000}"], capture_output=True, text=True)
    if done.returncode != 0:
        raise Refused(f"The clock couldn't be set: {(done.stderr or done.stdout or '').strip()[-200:]}")
    # Keep it across a restart where the computer has a way to: a real clock chip, or (on a Pi,
    # which has none) the file its clock starts from.
    for keep in (["hwclock", "--systohc"], ["fake-hwclock", "save"]):
        if shutil.which(keep[0]):
            run(keep, capture_output=True)
    return "The clock was set."


def carry_out(request: dict, *, service: str, run: Run) -> str:
    """Do what was asked; returns what was done, in plain words."""
    action = request.get("action")
    if action not in ACTIONS:
        raise Refused("That isn't something the station can be asked to do.")
    if action == "clock":
        return set_clock(request.get("utc_ms"), run)
    command, said = {
        "restart": (["systemctl", "restart", service], "Wrennie was restarted."),
        "reboot": (["systemctl", "reboot"], "The computer is restarting."),
        "shutdown": (["systemctl", "poweroff"], "The computer is shutting down."),
    }[action]
    done = run(command, capture_output=True, text=True)
    if done.returncode != 0:
        raise Refused(f"That didn't work: {(done.stderr or done.stdout or '').strip()[-200:]}")
    return said


def handle(
    request_file: Path, data_root: Path, *, service: str = "wrennie", run: Run = subprocess.run
) -> int:
    """Read the request, remove it, do it, and leave word of how it went."""
    request = asroot.read_request(request_file)
    try:
        request_file.unlink(missing_ok=True)  # handled: the path unit mustn't start this again
    except OSError:
        pass
    status = {"at_utc_ms": round(time.time() * 1000), "action": None, "ok": False}
    if request is None:
        status["message"] = "The request couldn't be read."
    else:
        status["action"] = request.get("action") if request.get("action") in ACTIONS else None
        try:
            status["message"] = carry_out(request, service=service, run=run)
            status["ok"] = True
        except Refused as exc:
            status["message"] = str(exc)
    asroot.leave_word(data_root / STATUS, status)
    print(status["message"], file=sys.stdout if status["ok"] else sys.stderr)
    # Handled either way (the status says how it went). A refusal isn't a failure of the service:
    # were it one, a few in a row would have systemd stop listening for requests altogether.
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="wrennie.power", description="Do what the app asked root to do.")
    parser.add_argument("--request", required=True)
    parser.add_argument("--data", required=True)
    parser.add_argument("--service", default="wrennie")
    args = parser.parse_args(argv)
    return handle(Path(args.request), Path(args.data), service=args.service)


if __name__ == "__main__":
    sys.exit(main())
