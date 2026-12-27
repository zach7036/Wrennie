"""What the computer under the station is doing: its load, memory, temperature, power, clock and
addresses, read from the kernel's own files (``/proc`` and ``/sys``) without any extra tool or
privilege. On a computer that doesn't have them (a laptop trying Wrennie out) the answer for each
is None, and the app leaves it out.

A Raspberry Pi says whether its power supply has sagged or it has slowed itself down to cool:
that is the firmware's ``get_throttled`` number, read here from sysfs (``vcgencmd`` gives the same
number but needs a group the station's user isn't in).
"""

from __future__ import annotations

import ipaddress
import json
import os
import platform
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from . import __version__

# Where a Raspberry Pi's firmware says how its power and temperature have been (kernel-dependent).
THROTTLED = (
    "sys/devices/platform/soc/soc:firmware/get_throttled",
    "sys/class/hwmon/hwmon0/device/get_throttled",
)
# The bits of that number: what is so now, and what has been so since it started.
THROTTLE_BITS = {
    "under_voltage": 0,
    "frequency_capped": 1,
    "throttled": 2,
    "soft_temperature_limit": 3,
}
PAST_SHIFT = 16
HOT_C = 80.0  # a Pi slows itself down from here
WARM_C = 70.0

Run = Callable[..., subprocess.CompletedProcess]


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except (OSError, ValueError):
        return None


def load(root: Path) -> list[float] | None:
    """How busy the processors have been over the last 1, 5 and 15 minutes (1.0 is one of them
    kept fully busy)."""
    text = _read(root / "proc/loadavg")
    if text:
        try:
            return [float(part) for part in text.split()[:3]]
        except ValueError:
            return None
    try:
        return [round(v, 2) for v in os.getloadavg()]
    except (AttributeError, OSError):
        return None


def memory(root: Path) -> dict | None:
    """Memory in all, and what programs could still have (what's used for caches counts as free)."""
    text = _read(root / "proc/meminfo")
    if not text:
        return None
    values: dict[str, int] = {}
    for line in text.splitlines():
        name, _, rest = line.partition(":")
        number = rest.strip().split(" ")[0]
        if number.isdigit():
            values[name] = int(number) * 1024
    if "MemTotal" not in values:
        return None
    available = values.get("MemAvailable", values.get("MemFree", 0) + values.get("Cached", 0))
    return {"total_bytes": values["MemTotal"], "available_bytes": available}


def temperature(root: Path) -> float | None:
    """The processor's temperature, in °C."""
    text = _read(root / "sys/class/thermal/thermal_zone0/temp")
    try:
        value = float(text) if text else None
    except ValueError:
        return None
    if value is None:
        return None
    value = value / 1000 if value > 1000 else value  # most kernels give thousandths of a degree
    return round(value, 1) if -40 <= value <= 150 else None


def throttled(root: Path) -> dict | None:
    """A Raspberry Pi's own account of its power and heat: what is wrong now, and what has been
    since it started. None on anything that isn't a Pi."""
    for candidate in THROTTLED:
        text = _read(root / candidate)
        if text is None:
            continue
        try:
            number = int(text.split("=")[-1], 16)  # "0x50005", as the firmware writes it
        except ValueError:
            return None
        return {
            "now": [name for name, bit in THROTTLE_BITS.items() if number >> bit & 1],
            "since_start": [name for name, bit in THROTTLE_BITS.items() if number >> (bit + PAST_SHIFT) & 1],
        }
    return None


def uptime(root: Path) -> float | None:
    """Seconds since the computer started."""
    text = _read(root / "proc/uptime")
    try:
        return float(text.split()[0]) if text else None
    except (ValueError, IndexError):
        return None


def machine(root: Path) -> str | None:
    """What the computer is, as it says itself: "Raspberry Pi 4 Model B Rev 1.4"."""
    text = _read(root / "proc/device-tree/model") or _read(root / "sys/firmware/devicetree/base/model")
    return text.replace("\x00", "").strip() or None if text else None


def os_name(root: Path) -> str:
    text = _read(root / "etc/os-release") or ""
    for line in text.splitlines():
        if line.startswith("PRETTY_NAME="):
            return line.split("=", 1)[1].strip().strip('"')
    return f"{platform.system()} {platform.release()}".strip()


def clock_synced(root: Path, run: Run | None = None) -> bool | None:
    """Whether the computer's clock is being kept right over the network. None when there is no
    telling (not Linux, or no systemd). A Pi has no clock of its own: unsynced, it carries on from
    wherever it was when it last shut down."""
    if not (root / "run/systemd").exists() and not (root / "proc/uptime").exists():
        return None
    if (root / "run/systemd/timesync/synchronized").exists():
        return True
    try:
        done = (run or subprocess.run)(
            ["timedatectl", "show", "-p", "NTPSynchronized", "--value"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    answer = (done.stdout or "").strip().lower()
    return answer == "yes" if done.returncode == 0 and answer in ("yes", "no") else None


def others_recording(root: Path | str = "/", me: int | None = None) -> bool:
    """Whether another program records from a microphone right now, the way BirdNET-Pi does (with
    ``arecord``, as its own user). Wrennie's own recording runs as Wrennie's user (``me``) and isn't
    counted. False on a computer that doesn't say (no ``/proc``)."""
    me = me if me is not None else getattr(os, "getuid", lambda: -1)()
    try:
        processes = [p for p in (Path(root) / "proc").iterdir() if p.name.isdigit()]
    except OSError:
        return False
    for process in processes:
        try:
            if _read(process / "comm") == "arecord" and process.stat().st_uid != me:
                return True
        except OSError:
            continue  # it ended meanwhile
    return False


def addresses(run: Run | None = None) -> list[dict]:
    """The addresses this computer has on its networks (never the loopback one), each with the
    interface it is on: where the app can be opened from."""
    found: list[dict] = []
    try:
        done = (run or subprocess.run)(
            ["ip", "-j", "-4", "addr", "show"], capture_output=True, text=True, timeout=5
        )
        if done.returncode == 0:
            for link in json.loads(done.stdout or "[]"):
                for info in link.get("addr_info", []):
                    if info.get("scope") == "host" or not info.get("local"):
                        continue
                    found.append({"interface": link.get("ifname") or "", "address": info["local"]})
    except (OSError, ValueError, subprocess.SubprocessError):
        found = []
    if found:
        return found
    # Without the ``ip`` tool: the address this computer would use to reach the network (nothing is sent).
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("192.0.2.1", 9))
        address = probe.getsockname()[0]
    except OSError:
        return []
    finally:
        probe.close()
    return [] if address.startswith("127.") else [{"interface": "", "address": address}]


HOME = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
_NOT_HOME = ("docker", "br-", "veth", "virbr", "tailscale", "tun", "wg", "zt")


def home_url(served: tuple[str, int | None] | None, run: Run | None = None) -> str | None:
    """The station's address on the network at home by number, like http://192.168.1.20:8390, which
    any phone there finds (not every one finds a name ending in .local). ``served`` is the address
    and port a request came in on: that address, if it is one, or else the first this computer has."""
    host, port = served or (None, None)
    others = (a["address"] for a in addresses(run) if not a["interface"].startswith(_NOT_HOME))
    for address in filter(None, [host, *others]):
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            continue
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if ip.version == 4 and any(ip in network for network in HOME):
            return f"http://{ip}" + (f":{port}" if port and port != 80 else "")
    return None


def info(root: Path | str = "/", run: Run | None = None) -> dict:
    """Everything the System card shows."""
    root = Path(root)
    return {
        "hostname": socket.gethostname(),
        "machine": machine(root),
        "os": os_name(root),
        "kernel": platform.release(),
        "python": platform.python_version(),
        "wrennie": __version__,
        "processors": os.cpu_count(),
        "load": load(root),
        "memory": memory(root),
        "temperature_c": temperature(root),
        "power": throttled(root),
        "uptime_s": uptime(root),
        "addresses": addresses(run),
        "clock": {"synced": clock_synced(root, run), "utc_ms": round(time.time() * 1000)},
        "platform": sys.platform,
    }


def version_text(details: dict, schema: int | None = None, model: str | None = None) -> str:
    """The versions, in lines to paste into a message asking for help."""
    lines = [
        f"Wrennie {details['wrennie']}",
        f"Python {details['python']}",
        details["os"] + (f" (kernel {details['kernel']})" if details.get("kernel") else ""),
    ]
    if details.get("machine"):
        lines.append(details["machine"])
    if model:
        lines.append(model)
    if schema is not None:
        lines.append(f"Database format {schema}")
    return "\n".join(lines)
