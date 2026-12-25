import datetime as dt

import pytest

from wrennie.sun import sun_times
from wrennie.timeutil import birdnet_week, day_bounds_utc_ms, local_stamp, local_to_utc_ms, zone


@pytest.mark.parametrize(
    ("day", "week"),
    [
        ("2026-01-01", 1),
        ("2026-01-07", 1),
        ("2026-01-08", 2),
        ("2026-01-21", 3),
        ("2026-01-22", 4),
        ("2026-01-31", 4),
        ("2026-02-01", 5),
        ("2024-02-24", 8),
        ("2026-09-28", 36),
        ("2026-12-31", 48),
    ],
)
def test_birdnet_week(day, week):
    assert birdnet_week(dt.date.fromisoformat(day)) == week


def test_birdnet_week_uses_every_value_once_a_month_block():
    seen = set()
    day = dt.date(2024, 1, 1)
    while day.year == 2024:
        week = birdnet_week(day)
        assert 1 <= week <= 48
        seen.add(week)
        day += dt.timedelta(days=1)
    assert seen == set(range(1, 49))


def test_iso_week_is_not_the_birdnet_week():
    """The bug in BirdNET-Pi: late September is ISO week 40 but BirdNET week 36."""
    day = dt.date(2026, 9, 28)
    assert day.isocalendar()[1] == 40
    assert birdnet_week(day) == 36


def test_spring_forward_gap():
    tz = zone("America/Chicago")
    before = local_to_utc_ms("2026-03-08", "01:59:00", tz)
    after = local_to_utc_ms("2026-03-08", "03:00:00", tz)
    assert after - before == 60_000
    assert local_stamp(before, tz).offset_min == -360
    assert local_stamp(after, tz).offset_min == -300


def test_repeated_hour_in_autumn():
    tz = zone("America/Chicago")
    first = local_to_utc_ms("2026-11-01", "01:30:00", tz)
    second = local_to_utc_ms("2026-11-01", "01:30:00", tz, fold=1)
    assert second - first == 3_600_000
    assert local_stamp(first, tz).offset_min == -300
    assert local_stamp(second, tz).offset_min == -360
    assert local_stamp(first, tz).local_hour == local_stamp(second, tz).local_hour == 1


def test_day_lengths_on_clock_change_days():
    tz = zone("America/Chicago")
    start, end = day_bounds_utc_ms(dt.date(2026, 3, 8), tz)
    assert end - start == 23 * 3_600_000
    start, end = day_bounds_utc_ms(dt.date(2026, 11, 1), tz)
    assert end - start == 25 * 3_600_000


def _minutes(moment: dt.datetime) -> int:
    return moment.hour * 60 + moment.minute


@pytest.mark.parametrize(
    ("place", "lat", "lon", "tzname", "day", "sunrise", "sunset"),
    [
        ("New York, solstice", 40.7128, -74.0060, "America/New_York", "2026-06-21", "05:25", "20:31"),
        ("London, midwinter", 51.5074, -0.1278, "Europe/London", "2026-12-21", "08:04", "15:54"),
    ],
)
def test_sun_times(place, lat, lon, tzname, day, sunrise, sunset):
    times = sun_times(dt.date.fromisoformat(day), lat, lon, zone(tzname))
    for got, expected in ((times.sunrise, sunrise), (times.sunset, sunset)):
        h, m = map(int, expected.split(":"))
        assert abs(_minutes(got) - (h * 60 + m)) <= 3, f"{place}: {got:%H:%M} vs {expected}"


@pytest.mark.parametrize(
    ("tzname", "lat", "lon"),
    [
        ("Pacific/Tongatapu", -21.13, -175.20),
        ("Pacific/Apia", -13.83, -171.77),
        ("Pacific/Chatham", -43.95, -176.55),
        ("Pacific/Kiritimati", 1.87, -157.43),
        ("Pacific/Auckland", -36.85, 174.76),
        ("Pacific/Pago_Pago", -14.28, -170.70),
    ],
)
@pytest.mark.parametrize("day", ["2026-01-01", "2026-06-10", "2026-11-03"])
def test_the_suns_times_are_that_days_on_both_sides_of_the_date_line(tzname, lat, lon, day):
    """Tonga, Samoa and the Chatham Islands keep the date of the far side of the line: a morning
    there was given the next day's sunrise, so no morning was ever measured from its own."""
    day = dt.date.fromisoformat(day)
    times = sun_times(day, lat, lon, zone(tzname))
    assert times.sunrise.date() == times.solar_noon.date() == times.sunset.date() == day
    assert times.sunrise < times.solar_noon < times.sunset


def test_equator_at_the_equinox():
    """About 12 h 7 min of daylight (refraction adds a few minutes); noon shifted by the equation of time."""
    times = sun_times(dt.date(2026, 3, 20), 0.0, 0.0, zone("UTC"))
    day_minutes = (times.sunset - times.sunrise).total_seconds() / 60
    assert 725 <= day_minutes <= 730
    assert 12 * 60 + 5 <= _minutes(times.solar_noon) <= 12 * 60 + 10


def test_polar_night_and_midnight_sun():
    tz = zone("Europe/Oslo")
    winter = sun_times(dt.date(2026, 12, 21), 69.65, 18.96, tz)
    summer = sun_times(dt.date(2026, 6, 21), 69.65, 18.96, tz)
    assert winter.sunrise is None and winter.sunset is None
    assert summer.sunrise is None and summer.sunset is None
