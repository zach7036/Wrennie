"""The station's own weather: hourly temperature, sky and wind at its place, for Insights → Weather,
the Journal and each detection.

Two places it can come from, together or alone:

- **Open-Meteo.** The place is sent rounded to about a kilometre and nothing else; no account or
  key is needed. The first time it fills in the past 92 days, then keeps the last two up to date
  every hour (and after days without it, fills those in too). On as a station comes, and asked
  for nothing until the station has a place; Settings → Station turns it off.
- **The station's own sensors, through Home Assistant** (a thermometer in the garden, a weather
  station): read every ten minutes over the home network and averaged over the hour. What they
  measured stays, whatever Open-Meteo estimates for that hour: each hour remembers which of its
  fields are its own (``weather_hourly.own``), and Open-Meteo only fills in the rest. A sensor
  Home Assistant hasn't heard from for an hour (a flat battery), or calls unavailable, is left out,
  as BirdNET-Pi left it out: a reading frozen days ago isn't the weather.
"""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from . import USER_AGENT
from .config import SecretStore, redact
from .settings import DataDir
from .sun import sun_times
from .timeutil import from_utc_ms

URL = "https://api.open-meteo.com/v1/forecast"
BACKFILL_DAYS = 92
HOURLY = "temperature_2m,weather_code,is_day,wind_speed_10m,wind_direction_10m"

Opener = Callable[..., object]

# Home Assistant's words for the sky, as the WMO codes the rest of Wrennie reads (Open-Meteo's).
# "windy" and "exceptional" say nothing about the sky, so they aren't here.
SKY = {
    "sunny": 0,
    "clear-night": 0,
    "partlycloudy": 2,
    "cloudy": 3,
    "fog": 45,
    "rainy": 63,
    "pouring": 65,
    "snowy": 73,
    "snowy-rainy": 66,
    "hail": 96,
    "lightning": 95,
    "lightning-rainy": 95,
}
SKY_WORDS = {
    0: "clear",
    2: "partly cloudy",
    3: "cloudy",
    45: "fog",
    63: "rain",
    65: "heavy rain",
    66: "sleet",
    73: "snow",
    95: "a thunderstorm",
    96: "hail",
}
# To metres a second, from what Home Assistant may give a wind speed in.
WIND = {"m/s": 1.0, "km/h": 1 / 3.6, "mph": 0.44704, "kn": 0.514444, "ft/s": 0.3048, "Beaufort": None}
# A wind's bearing may come as a point of the compass.
COMPASS = {
    name: i * 22.5
    for i, name in enumerate(
        ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
    )
}
# A sensor Home Assistant last heard from longer ago than this is out of date (and one from further
# ahead than the other, a clock that is wrong).
STALE_MS = 3_600_000
AHEAD_MS = 300_000


class SensorError(RuntimeError):
    """Why the station's own sensors couldn't be read, in plain words (nothing secret in it)."""


class _StayPut(urllib.request.HTTPRedirectHandler):
    """Home Assistant is asked with a token, and a token mustn't follow a redirect to wherever
    it points: the answer is refused instead, and the station says so."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


# How Home Assistant is reached: like urlopen, but going nowhere it wasn't sent.
open_sensors: Opener = urllib.request.build_opener(_StayPut).open


def fetch(opener: Opener, latitude: float, longitude: float, past_days: int) -> dict:
    query = urlencode(
        {
            "latitude": f"{latitude:.2f}",  # to about a kilometre
            "longitude": f"{longitude:.2f}",
            "hourly": HOURLY,
            "wind_speed_unit": "ms",
            "timeformat": "unixtime",
            "timezone": "GMT",
            "past_days": past_days,
            "forecast_days": 1,
        }
    )
    request = urllib.request.Request(f"{URL}?{query}", headers={"User-Agent": USER_AGENT})
    with opener(request, timeout=30) as response:
        return json.loads(response.read())


def store(con: sqlite3.Connection, answer: dict, tz: ZoneInfo, now_ms: int) -> int:
    """Keep the hours that have happened, by the station's local date and hour. (In the autumn's
    repeated hour the later reading stands; in spring's missing hour there is none.) What the
    station's own sensors measured in an hour is left as it is."""
    hourly = answer.get("hourly") or {}
    times = hourly.get("time") or []
    rows = []
    for i, t in enumerate(times):
        ms = int(t) * 1000
        if ms > now_ms:
            break
        local = from_utc_ms(ms, tz)

        def value(key, i=i):
            series = hourly.get(key) or []
            return series[i] if i < len(series) else None

        rows.append(
            (
                local.date().isoformat(),
                local.hour,
                value("temperature_2m"),
                value("weather_code"),
                value("is_day"),
                value("wind_speed_10m"),
                value("wind_direction_10m"),
            )
        )
    con.executemany(
        "INSERT INTO weather_hourly (local_date, local_hour, temp_c, condition_code, is_day, wind_ms, wind_dir, source) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, 'open-meteo') ON CONFLICT (local_date, local_hour) DO UPDATE SET "
        "temp_c = CASE WHEN instr(own, 'temp') THEN temp_c ELSE excluded.temp_c END, "
        "condition_code = CASE WHEN instr(own, 'sky') THEN condition_code ELSE excluded.condition_code END, "
        "is_day = excluded.is_day, "
        "wind_ms = CASE WHEN instr(own, 'wind') THEN wind_ms ELSE excluded.wind_ms END, "
        "wind_dir = CASE WHEN instr(own, 'wind') THEN wind_dir ELSE excluded.wind_dir END, "
        "source = CASE WHEN own = '' THEN 'open-meteo' ELSE source END",
        rows,
    )
    return len(rows)


# Until when nothing is asked, on a station still being set up (``wait_until``).
NOT_BEFORE_KEY = "weather.not_before"
# The last day Open-Meteo answered (the station's own sensors may have filled the hours since).
ANSWERED_KEY = "weather.answered"


def wait_until(con: sqlite3.Connection, utc_ms: int) -> None:
    """Ask for no weather before ``utc_ms``. A station being set up is given its place on one step
    and shows the weather's switch on the next: until its owner has had that in front of them,
    nothing about the place leaves the station, whichever round of the job comes first."""
    con.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (NOT_BEFORE_KEY, str(utc_ms)),
    )


def run(data: DataDir, *, now_ms: int | None = None, opener: Opener = urllib.request.urlopen) -> str:
    """The hourly job."""
    from .store import connect

    settings = data.load()
    if not settings.weather:
        return "weather is off"
    loc = settings.location
    if not loc.is_set:
        return "the station's place isn't set"
    now = now_ms if now_ms is not None else round(time.time() * 1000)
    tz = ZoneInfo(loc.timezone)
    con = connect(data.db_path)
    try:
        hold = con.execute("SELECT value FROM meta WHERE key = ?", (NOT_BEFORE_KEY,)).fetchone()
        if hold and now < int(hold[0]):
            return "waiting until the station's owner has seen the weather's switch"
        have = con.execute("SELECT 1 FROM weather_hourly WHERE source = 'open-meteo' LIMIT 1").fetchone()
        days = BACKFILL_DAYS
        if have:  # the last two days, or back to the last hour it has after a while without it
            answered = con.execute("SELECT value FROM meta WHERE key = ?", (ANSWERED_KEY,)).fetchone()
            last = (answered or con.execute("SELECT max(local_date) FROM weather_hourly").fetchone())[0]
            away = (from_utc_ms(now, tz).date() - dt.date.fromisoformat(last)).days if last else 0
            days = min(BACKFILL_DAYS, max(2, away + 1))
        answer = fetch(opener, loc.latitude, loc.longitude, days)
        hours = store(con, answer, tz, now)
        con.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            (ANSWERED_KEY, from_utc_ms(now, tz).date().isoformat()),
        )
    finally:
        con.close()
    return f"{hours} hours of weather" + ("" if have else " (the last 92 days filled in)")


# -- the station's own sensors, through Home Assistant ---------------------------------------------


def _plain(exc: Exception, entity: str | None = None) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code in (401, 403):
            return (
                "Home Assistant turned the station away: check the token (a long-lived access token, made "
                "on your profile page in Home Assistant)."
            )
        if exc.code == 404:
            return f"Home Assistant doesn’t know {entity}." if entity else "Home Assistant answered 404."
        if 300 <= exc.code < 400:
            return (
                "That address sends the station on to another one, and the token doesn’t follow. Use the "
                "address Home Assistant itself answers at (https:// if that is where it lives)."
            )
        return f"Home Assistant answered with an error ({exc.code})."
    text = str(exc).lower()
    if any(
        s in text for s in ("getaddrinfo", "name resolution", "nodename", "no address", "name or service")
    ):
        return "Home Assistant’s address couldn’t be found. Check it, and that the station is on the same network."
    if "timed out" in text or "timeout" in text:
        return "Home Assistant didn’t answer in time."
    if "refused" in text:
        return "Home Assistant refused the connection. Is it running, and is the port right (usually 8123)?"
    return redact(f"Home Assistant couldn’t be reached: {exc}")


def _state(opener: Opener, url: str, token: str, entity: str) -> dict:
    request = urllib.request.Request(
        f"{url}/api/states/{entity}",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json", "User-Agent": USER_AGENT},
    )
    try:
        with opener(request, timeout=10) as response:
            return json.loads(response.read())
    except SensorError:
        raise
    except Exception as exc:
        raise SensorError(_plain(exc, entity).replace(token, "***")) from exc


def _number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def _celsius(value, unit: str | None) -> float | None:
    number = _number(value)
    if number is None:
        return None
    if unit and "F" in unit.upper():
        number = (number - 32) * 5 / 9
    elif unit and unit.strip().upper() == "K":
        number -= 273.15
    return round(number, 2) if -90 <= number <= 65 else None  # anything else isn't air temperature


def _bearing(value) -> int | None:
    if isinstance(value, str) and value.strip().upper() in COMPASS:
        return round(COMPASS[value.strip().upper()])
    number = _number(value)
    return round(number) % 360 if number is not None and 0 <= number <= 360 else None


def _out_of_date(state: dict, now_ms: int) -> str | None:
    """Why an entity's state isn't the weather now (it is unavailable, or Home Assistant hasn't
    heard from it for an hour), or None when it is. A state with no time on it is taken as it is."""
    said = str(state.get("state") or "")
    if said in ("unknown", "unavailable"):
        return f"says it is {said}"
    stamp = next((state[k] for k in ("last_reported", "last_updated", "last_changed") if state.get(k)), None)
    if not isinstance(stamp, str):
        return None
    try:
        when = dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        return None
    age = now_ms - round(when.timestamp() * 1000)
    if age > STALE_MS:
        hours = age // 3_600_000
        return f"hasn’t reported for {'over an hour' if hours < 2 else f'{hours} hours'}"
    if age < -AHEAD_MS:
        return "reports a time ahead of the station’s clock"
    return None


def read_sensors(
    opener: Opener,
    url: str,
    token: str,
    temperature: str = "",
    weather: str = "",
    *,
    now_ms: int | None = None,
) -> dict:
    """What the station's own sensors say now: some of ``temp_c``, ``condition_code``, ``wind_ms``
    and ``wind_dir`` (only what they give, and only from entities Home Assistant heard from in the
    last hour). Raises SensorError, in plain words, when Home Assistant can't be asked, doesn't know
    an entity, or has nothing up to date."""
    if not url or not (temperature or weather):
        raise SensorError("Say where Home Assistant is, and which of its entities to read.")
    if not token:
        raise SensorError(
            "Home Assistant needs a token: make a long-lived access token on your profile page there."
        )
    now = now_ms if now_ms is not None else round(time.time() * 1000)
    out: dict = {}
    stale: list[str] = []
    if weather:
        state = _state(opener, url, token, weather)
        if why := _out_of_date(state, now):
            stale.append(f"{weather} {why}")
            state = {}
        attributes = state.get("attributes") or {}
        code = SKY.get(str(state.get("state") or "").lower())
        if code is not None:
            out["condition_code"] = code
        temp = _celsius(attributes.get("temperature"), attributes.get("temperature_unit"))
        if temp is not None:
            out["temp_c"] = temp
        speed, factor = (
            _number(attributes.get("wind_speed")),
            WIND.get(attributes.get("wind_speed_unit") or "km/h"),
        )
        if speed is not None and factor is not None and 0 <= speed * factor <= 120:
            out["wind_ms"] = round(speed * factor, 2)
            bearing = _bearing(attributes.get("wind_bearing"))
            if bearing is not None:
                out["wind_dir"] = bearing % 360
    if temperature:
        state = _state(opener, url, token, temperature)
        said = str(state.get("state"))
        dated = _out_of_date(state, now) if said not in ("unknown", "unavailable") else None
        temp = None if dated else _celsius(said, (state.get("attributes") or {}).get("unit_of_measurement"))
        if temp is not None:
            out["temp_c"] = temp  # the thermometer chosen for it beats the weather entity's own
        elif not out:  # (with the weather entity's temperature to go on, that one is used)
            raise SensorError(
                f"{temperature} {dated}."
                if dated
                else f"{temperature} isn’t giving a temperature just now (it says “{said[:40]}”)."
            )
    if not out:
        if stale:
            raise SensorError(f"Nothing up to date from Home Assistant: {'; '.join(stale)}.")
        raise SensorError(
            "Home Assistant answered, but with nothing Wrennie can use: no temperature, sky or wind."
        )
    return out


def store_reading(con: sqlite3.Connection, reading: dict, tz: ZoneInfo, now_ms: int, location=None) -> None:
    """Add a reading from the station's own sensors to the hour it falls in: temperature and wind
    are averaged over the hour's readings, the sky is the latest. Those fields then belong to the
    station (``own``), and Open-Meteo no longer writes over them for that hour."""
    local = from_utc_ms(now_ms, tz)
    date, hour = local.date().isoformat(), local.hour
    row = con.execute(
        "SELECT temp_c, condition_code, is_day, wind_ms, wind_dir, own, own_n FROM weather_hourly "
        "WHERE local_date = ? AND local_hour = ?",
        (date, hour),
    ).fetchone()
    temp, sky, is_day, wind, wind_dir, own, n = tuple(row) if row else (None, None, None, None, None, "", 0)
    mine = _own(own)

    def averaged(old: float | None, new: float, field: str) -> float:
        """The hour's mean so far, over the readings that carried this field (a sensor that
        joins or drops out part-way through the hour doesn't skew it)."""
        seen = mine.get(field, 0)
        mine[field] = seen + 1
        return round((old * seen + new) / (seen + 1), 2) if seen and old is not None else new

    if "temp_c" in reading:
        temp = averaged(temp, reading["temp_c"], "temp")
    if "wind_ms" in reading:
        wind = averaged(wind, reading["wind_ms"], "wind")
        wind_dir = reading.get("wind_dir", wind_dir)
    if "condition_code" in reading:
        sky = reading["condition_code"]
        mine["sky"] = mine.get("sky", 0) + 1
    if is_day is None and location is not None and location.is_set:
        sun = sun_times(local.date(), location.latitude, location.longitude, tz)
        if sun.sunrise and sun.sunset:
            is_day = int(sun.sunrise <= local < sun.sunset)
    con.execute(
        "INSERT INTO weather_hourly (local_date, local_hour, temp_c, condition_code, is_day, wind_ms, wind_dir, source, "
        "own, own_n) VALUES (?, ?, ?, ?, ?, ?, ?, 'home-assistant', ?, ?) ON CONFLICT (local_date, local_hour) "
        "DO UPDATE SET temp_c = excluded.temp_c, condition_code = excluded.condition_code, is_day = excluded.is_day, "
        "wind_ms = excluded.wind_ms, wind_dir = excluded.wind_dir, source = 'home-assistant', own = excluded.own, "
        "own_n = excluded.own_n",
        (
            date,
            hour,
            temp,
            sky,
            is_day,
            wind,
            wind_dir,
            ",".join(f"{k}={mine[k]}" for k in sorted(mine)),
            n + 1,
        ),
    )


def _own(text: str) -> dict[str, int]:
    """``weather_hourly.own`` read back: the fields the station measured itself in an hour, each
    with how many readings it has had ("sky=6,temp=6,wind=2")."""
    out: dict[str, int] = {}
    for part in filter(None, (text or "").split(",")):
        name, _, count = part.partition("=")
        out[name] = int(count) if count.isdigit() else 1
    return out


def run_sensors(data: DataDir, *, now_ms: int | None = None, opener: Opener = open_sensors) -> str:
    """Every ten minutes: read the station's own sensors, when it has any."""
    from .store import connect

    settings = data.load()
    ha = settings.home_assistant
    if not ha.is_set:
        return "no sensors of its own"
    token = SecretStore(data.root).home_assistant().get("token") or ""
    now = now_ms if now_ms is not None else round(time.time() * 1000)
    try:
        reading = read_sensors(opener, ha.url, token, ha.temperature, ha.weather, now_ms=now)
    except SensorError as exc:
        raise RuntimeError(str(exc)) from exc  # the Station page shows the job's failure
    con = connect(data.db_path)
    try:
        store_reading(con, reading, ZoneInfo(settings.location.timezone), now, settings.location)
    finally:
        con.close()
    return "read " + ", ".join(
        word
        for key, word in (("temp_c", "temperature"), ("condition_code", "sky"), ("wind_ms", "wind"))
        if key in reading
    )


def describe(reading: dict) -> str:
    """A reading in words, for the Test button (units are filled in for whoever reads it)."""
    from . import fmt

    parts = []
    if "temp_c" in reading:
        parts.append(fmt.degrees(reading["temp_c"]))
    if "condition_code" in reading:
        parts.append(SKY_WORDS.get(reading["condition_code"], "weather"))
    if "wind_ms" in reading:
        parts.append(f"wind {fmt.wind(reading['wind_ms'])}")
    return ", ".join(parts)
