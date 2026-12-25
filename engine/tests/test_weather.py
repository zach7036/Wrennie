"""The station's weather from Open-Meteo (a stand-in here): on as a station comes, asked for nothing
until the station has a place or once it is turned off, the place sent to
about a kilometre, 92 days filled in the first time, and the clock changes handled."""

from __future__ import annotations

import datetime as dt
import io
import json
from urllib.parse import parse_qs, urlparse

from wrennie import weather
from wrennie.settings import DataDir, Location, Settings
from wrennie.store import connect, migrate


class OpenMeteo:
    def __init__(self, start: dt.datetime, hours: int) -> None:
        self.start, self.hours = start, hours
        self.asked: list[dict] = []

    def __call__(self, request, timeout=30):
        q = {k: v[0] for k, v in parse_qs(urlparse(request.full_url).query).items()}
        self.asked.append(q)
        first = int(self.start.timestamp())
        times = [first + 3600 * i for i in range(self.hours)]
        body = {
            "hourly": {
                "time": times,
                "temperature_2m": [10.0 + i * 0.1 for i in range(self.hours)],
                "weather_code": [3] * self.hours,
                "is_day": [0] * self.hours,
                "wind_speed_10m": [2.5] * self.hours,
                "wind_direction_10m": [180] * self.hours,
            }
        }
        return io.BytesIO(json.dumps(body).encode())


def station(tmp_path, on=True) -> DataDir:
    data = DataDir(tmp_path / "wx")
    data.save(
        Settings(
            station_name="Oak Hill",
            weather=on,
            location=Location(latitude=38.62714, longitude=-90.19941, timezone="America/Chicago"),
        )
    )
    con = connect(data.db_path)
    migrate(con)
    con.close()
    return data


def rows(data: DataDir, date: str) -> list[tuple]:
    con = connect(data.db_path)
    try:
        return con.execute(
            "SELECT local_hour, temp_c FROM weather_hourly WHERE local_date = ? ORDER BY local_hour", (date,)
        ).fetchall()
    finally:
        con.close()


def test_on_as_a_station_comes_and_nothing_is_asked_without_a_place_or_once_turned_off(tmp_path):
    assert Settings().weather is True  # its record starts with its first birds
    api = OpenMeteo(dt.datetime(2026, 9, 27, tzinfo=dt.UTC), 48)
    # A new station doesn't know where it is yet: there is nothing to ask about.
    new = DataDir(tmp_path / "new")
    new.save(Settings())
    assert weather.run(new, opener=api) == "the station's place isn't set" and not api.asked
    # Turned off, it asks nothing either.
    data = station(tmp_path, on=False)
    assert weather.run(data, opener=api) == "weather is off" and not api.asked


def test_while_a_station_is_set_up_nothing_is_asked_until_its_owner_has_seen_the_switch(tmp_path):
    # Setting up gives the place on one step and shows the switch on the next: no round of the job,
    # the hourly one included, asks before then. After it, the record starts as it always does.
    data = station(tmp_path / "held")
    api = OpenMeteo(dt.datetime(2026, 9, 27, tzinfo=dt.UTC), 48)
    now = int(dt.datetime(2026, 9, 28, 20, 0, tzinfo=dt.UTC).timestamp() * 1000)
    con = connect(data.db_path)
    weather.wait_until(con, now + 120_000)
    con.commit()
    con.close()
    assert "owner has seen" in weather.run(data, now_ms=now + 119_000, opener=api) and not api.asked
    assert "92 days" in weather.run(data, now_ms=now + 120_000, opener=api) and len(api.asked) == 1


def test_the_first_time_fills_in_92_days_then_two_and_after_an_outage_the_days_missed(tmp_path):
    data = station(tmp_path)
    api = OpenMeteo(dt.datetime(2026, 9, 27, tzinfo=dt.UTC), 48)
    now = int(dt.datetime(2026, 9, 28, 20, 0, tzinfo=dt.UTC).timestamp() * 1000)
    note = weather.run(data, now_ms=now, opener=api)
    assert "92 days" in note and api.asked[0]["past_days"] == "92"
    assert (
        api.asked[0]["latitude"] == "38.63" and api.asked[0]["longitude"] == "-90.20"
    )  # to about a kilometre
    assert api.asked[0]["wind_speed_unit"] == "ms"
    weather.run(data, now_ms=now, opener=api)
    assert api.asked[1]["past_days"] == "2"
    # hours still to come aren't kept
    con = connect(data.db_path)
    newest = con.execute(
        "SELECT max(local_date || ' ' || printf('%02d', local_hour)) FROM weather_hourly"
    ).fetchone()[0]
    con.close()
    assert newest == "2026-09-28 15"  # 20:00 UTC is 15:00 in Chicago
    # After five days without it (the station was off), those days are filled in too.
    later = int(dt.datetime(2026, 10, 3, 20, 0, tzinfo=dt.UTC).timestamp() * 1000)
    weather.run(data, now_ms=later, opener=api)
    assert api.asked[2]["past_days"] == "6"


def test_days_without_the_internet_are_filled_in_though_the_stations_sensors_went_on(tmp_path):
    """A thermometer on the home network goes on giving its temperature while Open-Meteo can't be
    asked: the sky and the wind of those days are still missing."""
    data = station(tmp_path)
    api = OpenMeteo(dt.datetime(2026, 9, 27, tzinfo=dt.UTC), 48)
    now = int(dt.datetime(2026, 9, 28, 20, 0, tzinfo=dt.UTC).timestamp() * 1000)
    weather.run(data, now_ms=now, opener=api)
    con = connect(data.db_path)
    for hour in range(1, 5 * 24):
        weather.store_reading(
            con, {"temp_c": 15.0}, weather.ZoneInfo("America/Chicago"), now + hour * 3_600_000
        )
    con.close()
    weather.run(data, now_ms=now + 5 * 86_400_000, opener=api)
    assert api.asked[-1]["past_days"] == "6"
    weather.run(data, now_ms=now + 5 * 86_400_000, opener=api)
    assert api.asked[-1]["past_days"] == "2"


def test_the_clock_changes(tmp_path):
    data = station(tmp_path)
    now = int(dt.datetime(2026, 12, 1, tzinfo=dt.UTC).timestamp() * 1000)
    # Autumn: Chicago's 1 AM happens twice on 1 November 2026. Spring: 2 AM never happens on 8 March.
    fall = OpenMeteo(dt.datetime(2026, 11, 1, 5, 0, tzinfo=dt.UTC), 25)  # midnight CDT to 11 PM CST
    weather.run(data, now_ms=now, opener=fall)
    day = rows(data, "2026-11-01")
    assert [h for h, _ in day] == list(range(24))  # 25 readings, 24 hours: the repeated hour holds one
    assert dict(day)[1] == 10.2  # the later of the two 1 AM readings

    spring_data = station(tmp_path / "spring")
    spring = OpenMeteo(dt.datetime(2026, 3, 8, 6, 0, tzinfo=dt.UTC), 23)  # midnight CST to 11 PM CDT
    weather.run(spring_data, now_ms=now, opener=spring)
    hours = [h for h, _ in rows(spring_data, "2026-03-08")]
    assert 2 not in hours and len(hours) == 23
