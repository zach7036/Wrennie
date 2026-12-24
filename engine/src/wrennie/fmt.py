"""Times, numbers, temperatures and wind in the sentences the station writes, shown each reader's way.

"First heard at 6:12 AM" can't be written once for everyone: some people read a 24-hour clock,
1,234 is 1.234 or 1 234 elsewhere, and 21 °C is 70 °F to others. So the station writes such values as
small tokens (``{{t|06:12}}``, ``{{n|1234}}``, ``{{c|21.4}}``, ``{{w|5.2}}``) and they are filled in when
the text is shown: by the API for whoever is asking (``api.middleware.FormatsMiddleware``, from the
choices the app sends with each request), and by alerts with the station's own choices.

A choice left automatic follows the customs of the station's place, worked out from its time zone.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import lru_cache
from importlib import resources
from pathlib import Path
from zoneinfo import ZoneInfo

from .settings import Settings
from .timeutil import from_utc_ms

CLOCKS = ("12", "24")
NUMBERS = ("point", "comma", "space")
TEMPERATURES = ("c", "f")
WINDS = ("mph", "kmh", "ms")

HEADER = "x-wrennie-formats"


@dataclass(frozen=True)
class Formats:
    clock: str = "12"
    numbers: str = "point"
    temperature: str = "c"
    wind: str = "kmh"


_CHOICES = {"clock": CLOCKS, "numbers": NUMBERS, "temperature": TEMPERATURES, "wind": WINDS}

# -- writing ---------------------------------------------------------------------------------------


def at(minutes: float) -> str:
    """A clock time, given as minutes after local midnight."""
    m = round(minutes) % 1440
    return f"{{{{t|{m // 60:02d}:{m % 60:02d}}}}}"


def at_ms(ms: int, tz: ZoneInfo) -> str:
    """The clock time of a moment, in the station's time zone."""
    t = from_utc_ms(ms, tz)
    return at(t.hour * 60 + t.minute)


def count(n: float, digits: int = 0) -> str:
    """A number, to ``digits`` decimal places. Whole numbers under a thousand read the same
    everywhere, so they're written as they are; anything else is filled in later with the reader's
    separators."""
    text = f"{n:.{digits}f}"
    if digits == 0:
        text = "0" if text == "-0" else text
        if abs(int(text)) < 1000:
            return text
    return f"{{{{n|{text}}}}}"


def degrees(celsius: float) -> str:
    """A temperature, with its unit."""
    return f"{{{{c|{celsius:.1f}}}}}"


def wind(ms: float) -> str:
    """A wind speed (given in metres a second), with its unit."""
    return f"{{{{w|{ms:.1f}}}}}"


# -- filling in ------------------------------------------------------------------------------------

_SEPARATORS = {"point": (",", "."), "comma": (".", ","), "space": (" ", ",")}


def _time(value: str, f: Formats) -> str:
    h, m = (int(part) for part in value.split(":"))
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError(value)
    if f.clock == "24":
        return f"{h:02d}:{m:02d}"
    return f"{h % 12 or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"


def _number(value: str, f: Formats) -> str:
    sign = "-" if value.startswith("-") else ""
    whole, _, fraction = value.lstrip("-").partition(".")
    group, decimal = _SEPARATORS[f.numbers]
    return sign + f"{int(whole):,}".replace(",", group) + (decimal + fraction if fraction else "")


def _temperature(value: str, f: Formats) -> str:
    c = float(value)
    return f"{round(c * 9 / 5 + 32)}°F" if f.temperature == "f" else f"{round(c)}°C"


def _wind(value: str, f: Formats) -> str:
    ms = float(value)
    if f.wind == "mph":
        return f"{round(ms * 2.23694)} mph"
    if f.wind == "ms":
        return f"{round(ms)} m/s"
    return f"{round(ms * 3.6)} km/h"


_FILL: dict[str, Callable[[str, Formats], str]] = {"t": _time, "n": _number, "c": _temperature, "w": _wind}
_TOKEN = re.compile(r"\{\{([tncw])\|([0-9:.\-]{1,24})\}\}")
_TOKEN_BYTES = re.compile(_TOKEN.pattern.encode())


def _filled(kind: str, value: str, formats: Formats) -> str | None:
    try:
        return _FILL[kind](value, formats)
    except (ValueError, KeyError):
        return None  # not one of ours after all: leave the text as it is


def fill(text: str, formats: Formats) -> str:
    """``text`` with its tokens written out the way ``formats`` says."""
    if "{{" not in text:
        return text
    return _TOKEN.sub(lambda m: _filled(m[1], m[2], formats) or m[0], text)


def fill_bytes(body: bytes, formats: Formats) -> bytes:
    """The same for a JSON body. Nothing a token is filled in with needs escaping in JSON."""
    if b"{{" not in body:
        return body

    def one(m: re.Match[bytes]) -> bytes:
        text = _filled(m[1].decode(), m[2].decode(), formats)
        return m[0] if text is None else text.encode()

    return _TOKEN_BYTES.sub(one, body)


def fill_deep(value, formats: Formats):
    """A message (strings inside dicts and lists) with every token filled in."""
    if isinstance(value, str):
        return fill(value, formats)
    if isinstance(value, dict):
        return {k: fill_deep(v, formats) for k, v in value.items()}
    if isinstance(value, list):
        return [fill_deep(v, formats) for v in value]
    return value


# -- whose way -------------------------------------------------------------------------------------


def _codes(text: str) -> frozenset[str]:
    return frozenset(text.split())


# Where a 12-hour clock, Fahrenheit, miles an hour and each way of writing numbers are the custom
# (ISO country codes, after Unicode's CLDR). Only a starting point: Settings → Appearance & units
# says otherwise, and so can each person.
_TWELVE_HOUR = _codes(
    "AE AG AL AS AU BB BD BH BM BN BS BT CA CO CY DJ DM DO DZ EG ER ET FJ FM GD GH GM GR GU GY HK IN IQ JM "
    "JO KH KI KN KR KW KY LB LC LR LS LY MH MO MP MR MW MX MY NA NZ OM PA PG PH PK PR PS QA SA SB SD SG SL "
    "SO SS SY SZ TC TD TN TO TT TW UM US VC VE VG VI VU WS YE ZM ZW"
)
_FAHRENHEIT = _codes("US LR MM BS BZ KY PW FM MH PR GU VI AS MP UM")
_MILES = _codes("US GB LR MM PR GU VI AS MP UM")
_COMMA = _codes(
    "AD AR AT BA BE BO BR CL CM CO CR CU CY DE DK EC ES FO GL GQ GR HR ID IS IT LU MA ME MK MZ NL PY RO RS "
    "SI SM TR UY VA VE VN"
)
_SPACE = _codes(
    "AL AM AZ BG BY CZ EE FI FR GE HU KG KZ LT LV MD NO PL PT RU SE SK TJ TM UA UZ ZA BF BJ CD CF CG CI GA "
    "GN HT MG ML NC NE PF RE SN TG"
)


def _zone_table() -> str:
    try:
        return resources.files("tzdata.zoneinfo").joinpath("zone1970.tab").read_text(encoding="utf-8")
    except (ModuleNotFoundError, FileNotFoundError, OSError):
        pass
    try:
        return Path("/usr/share/zoneinfo/zone1970.tab").read_text(encoding="utf-8")
    except OSError:
        return ""


@lru_cache(maxsize=1)
def _countries() -> dict[str, str]:
    """Each time zone's main country, from the time zone database's own table."""
    out: dict[str, str] = {}
    for line in _zone_table().splitlines():
        if line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) >= 3:
            out[parts[2]] = parts[0].split(",")[0]
    return out


# Old names the table doesn't list, by how they start.
_OLD_NAMES = {
    "US/": "US",
    "Canada/": "CA",
    "Australia/": "AU",
    "Brazil/": "BR",
    "Mexico/": "MX",
    "Chile/": "CL",
}


def country(timezone: str) -> str | None:
    """The country a time zone's name belongs to (None for UTC and the like)."""
    found = _countries().get(timezone)
    if found:
        return found
    return next((code for start, code in _OLD_NAMES.items() if timezone.startswith(start)), None)


@lru_cache(maxsize=64)
def customs(timezone: str) -> Formats:
    """How people where this time zone is used usually read clocks, numbers, warmth and wind."""
    where = country(timezone)
    if where is None:
        return Formats()
    return Formats(
        clock="12" if where in _TWELVE_HOUR else "24",
        numbers="comma" if where in _COMMA else "space" if where in _SPACE else "point",
        temperature="f" if where in _FAHRENHEIT else "c",
        wind="mph" if where in _MILES else "kmh",
    )


def station_formats(settings: Settings) -> Formats:
    """The station's own way: what its admins chose, and the customs of its place for the rest."""
    chosen = settings.appearance
    usual = customs(settings.location.timezone)
    return Formats(
        clock=chosen.clock or usual.clock,
        numbers=chosen.numbers or usual.numbers,
        temperature=chosen.temperature or usual.temperature,
        wind=chosen.wind or usual.wind,
    )


def from_header(value: str | None, base: Formats) -> Formats:
    """``base`` with whatever the app said its reader uses (``clock=24;numbers=comma``). Anything
    unrecognised is ignored."""
    if not value:
        return base
    chosen = {}
    for part in value.split(";"):
        key, _, choice = part.strip().partition("=")
        if choice in _CHOICES.get(key, ()):
            chosen[key] = choice
    return replace(base, **chosen) if chosen else base


def header(formats: Formats) -> str:
    return ";".join(f"{key}={getattr(formats, key)}" for key in _CHOICES)
