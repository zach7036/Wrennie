"""Sunrise, sunset and solar noon from NOAA's general solar position equations.

Accurate to about a minute at mid latitudes, which is plenty for "the chorus started
37 minutes before sunrise" and for shading night on a timeline.
"""

from __future__ import annotations

import datetime as dt
import math
from typing import NamedTuple
from zoneinfo import ZoneInfo

_ZENITH_DEG = 90.833  # the sun's upper limb on the horizon, with standard refraction


class SunTimes(NamedTuple):
    sunrise: dt.datetime | None  # None during polar night or midnight sun
    sunset: dt.datetime | None
    solar_noon: dt.datetime


def _equation_and_declination(day: dt.date) -> tuple[float, float]:
    """Return (equation of time in minutes, solar declination in radians) at local noon."""
    day_of_year = day.timetuple().tm_yday
    days_in_year = 366 if _is_leap(day.year) else 365
    gamma = 2 * math.pi / days_in_year * (day_of_year - 1)
    eqtime = 229.18 * (
        0.000075
        + 0.001868 * math.cos(gamma)
        - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2 * gamma)
        - 0.040849 * math.sin(2 * gamma)
    )
    decl = (
        0.006918
        - 0.399912 * math.cos(gamma)
        + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2 * gamma)
        + 0.000907 * math.sin(2 * gamma)
        - 0.002697 * math.cos(3 * gamma)
        + 0.00148 * math.sin(3 * gamma)
    )
    return eqtime, decl


def _is_leap(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def sun_times(day: dt.date, latitude: float, longitude: float, tz: ZoneInfo) -> SunTimes:
    """When the sun rises, sets and stands highest there that day. Worked out for the place to about
    a kilometre (two decimals), as the app shows it: the times are sent to whoever may look at the
    station, a share link's visitors too, and from exact ones the exact place could be worked back.
    It moves them by a few seconds at most."""
    latitude, longitude = round(latitude, 2), round(longitude, 2)
    eqtime, decl = _equation_and_declination(day)
    lat = math.radians(latitude)
    midnight_utc = dt.datetime.combine(day, dt.time(0), tzinfo=dt.UTC)

    def at(minutes_utc: float) -> dt.datetime:
        return (midnight_utc + dt.timedelta(minutes=minutes_utc)).astimezone(tz)

    noon = at(720 - 4 * longitude - eqtime)
    if noon.date() != day:
        # Where the clock keeps another day than the longitude does (Samoa, Tonga and the Chatham
        # Islands lie just past the date line), that was the noon of the day after.
        midnight_utc += dt.timedelta(days=(day - noon.date()).days)
        noon = at(720 - 4 * longitude - eqtime)
    cos_ha = math.cos(math.radians(_ZENITH_DEG)) / (math.cos(lat) * math.cos(decl)) - math.tan(
        lat
    ) * math.tan(decl)
    if cos_ha > 1 or cos_ha < -1:
        return SunTimes(None, None, noon)
    ha = math.degrees(math.acos(cos_ha))
    sunrise = at(720 - 4 * (longitude + ha) - eqtime)
    sunset = at(720 - 4 * (longitude - ha) - eqtime)
    return SunTimes(sunrise, sunset, noon)


def sun_json(day: dt.date, latitude: float | None, longitude: float | None, tz: ZoneInfo) -> dict | None:
    """Sun times for ``day`` as epoch milliseconds, the shape the API returns; None without a location."""
    if latitude is None or longitude is None:
        return None
    times = sun_times(day, latitude, longitude, tz)
    return {
        "sunrise_utc_ms": round(times.sunrise.timestamp() * 1000) if times.sunrise else None,
        "sunset_utc_ms": round(times.sunset.timestamp() * 1000) if times.sunset else None,
        "solar_noon_utc_ms": round(times.solar_noon.timestamp() * 1000),
    }
