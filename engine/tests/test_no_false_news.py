"""Insights at stations where nothing changes: they have next to nothing to say, whatever chance
does. (Each of these once found news at most of them.) And where something did change, it is found."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pytest

from tests.test_notify import TZ, Station, at
from wrennie.insights import rhythm, station, trends, weather
from wrennie.insights.context import Ctx

STATIONS = 25


def _hours(seed: int, days: int, *, rain: float = 1.0) -> dict[str, dict]:
    """What the weather page makes of a yard with busy days and quiet days, where rain leaves this much
    of the song, by kind of weather."""
    rng = np.random.default_rng(seed)
    rates: dict[int, list[tuple[int, float]]] = {}
    hours, swing, warm, temps = [], 0.0, 0.0, {}
    for k in range(days):
        swing = 0.3 * swing + rng.normal(0, 0.38)
        warm = 0.7 * warm + rng.normal(0, 2.5)
        begins = int(rng.integers(6, 16)) if rng.random() < 0.25 else None
        wind = max(0.0, rng.normal(3, 1.6))
        for h in range(6, 19):
            wet = begins is not None and begins <= h < begins + 5
            n = float(rng.poisson(12 * np.exp(swing) * (1.6 if h <= 9 else 1) * (rain if wet else 1)))
            hours.append((h, k, n, 15 + warm, "rain" if wet else "clear", wind))
            rates.setdefault(h, []).append((k, n))
            temps.setdefault(h, []).append((k, 15 + warm))
    usual, usual_temp = weather._Usual(rates), weather._Usual(temps)
    bins: dict[str, list[tuple[float, float, int]]] = {}
    for h, k, n, temp, sky, wind in hours:
        if (u := usual.around(h, k, n)) is None:
            continue
        off = temp - usual_temp.around(h, k, temp)
        for key in (
            sky,
            next(key for key, _, lo, hi in weather.WIND_BANDS if lo <= wind < hi),
            next(key for key, _, lo, hi in weather.TEMP_BANDS if lo <= off < hi),
        ):
            bins.setdefault(key, []).append((n, u, k))
    return {key: weather._summarize(key, key, pairs) for key, pairs in bins.items()}


@pytest.mark.parametrize("days", [92, 200])
def test_weather_that_does_nothing_is_said_to_do_nothing(days):
    told = [
        [b for b in _hours(seed, days).values() if b["verdict"] in ("busier", "quieter")]
        for seed in range(STATIONS)
    ]
    assert sum(map(bool, told)) <= 3  # (it was 10 stations in 12)
    # Rain that takes two thirds of the song is found everywhere, and one that takes 40% nearly so.
    assert all(_hours(seed, days, rain=0.35)["rain"]["verdict"] == "quieter" for seed in range(STATIONS))
    found = sum(_hours(seed, days, rain=0.6)["rain"]["verdict"] == "quieter" for seed in range(STATIONS))
    assert found >= 0.8 * STATIONS


def test_a_few_wet_days_are_too_few():
    """Fifty rainy hours on five days are five looks at rain."""
    pairs = [(2.0, 10.0, day) for day in range(5) for _ in range(10)]
    assert weather._summarize("rain", "Rain", pairs)["verdict"] == "not_enough"
    again = weather._summarize("rain", "Rain", [(2.0 + day % 2, 10.0, day) for day in range(12)])
    assert (again["verdict"], again["days"], again["hours"]) == ("quieter", 12, 12)
    # An hour no bird is ever heard in, whatever the weather, compares to nothing.
    assert weather._summarize("fog", "Fog", [(0.0, 0.0, day) for day in range(12)])["change"] == 0


class Yard(Station):
    """A station with this many birds, each heard on its own share of days (``chances``)."""

    def __init__(self, tmp_path, chances: list[float], first: dt.date) -> None:
        super().__init__(tmp_path)
        self.first, self.chances = first, chances
        self.ids = [self.repo.ensure_species(f"Genus sp{i}", f"Bird {i}") for i in range(len(chances))]

    def fill(self, days: int, rng, *, again: float = 0.0, changed: dict[int, float] | None = None) -> None:
        """``again``: how often a bird does as it did the day before. ``changed``: the birds whose share
        is another in the last 30 days."""
        rows, listening = [], []
        on = [rng.random() < p for p in self.chances]
        for k in range(days):
            date = (self.first + dt.timedelta(days=k)).isoformat()
            listening += [(date, h, self.source, 3600.0) for h in range(24)]
            for i, usual in enumerate(self.chances):
                p = (changed or {}).get(i, usual) if k >= days - 31 else usual
                if rng.random() >= again:
                    on[i] = rng.random() < p
                if on[i]:
                    ms = at(date, "07:00")
                    rows.append((date, self.ids[i], 3, ms, ms, 0.9))
        self.con.execute("BEGIN")
        self.con.executemany("INSERT INTO daily_species VALUES (?,?,?,?,?,?)", rows)
        self.con.executemany("INSERT INTO listening_hourly VALUES (?,?,?,?)", listening)
        self.con.execute("COMMIT")


def test_a_year_like_the_last_has_no_birds_up_or_down(tmp_path):
    """Forty birds, each heard as often as a year ago, and likely to do as they did yesterday."""
    rng = np.random.default_rng(4)
    chances = [float(p) for p in rng.choice([0.1, 0.2, 0.4, 0.6, 0.8, 0.95], 40)]
    y = Yard(tmp_path, chances, dt.date(2025, 1, 1))
    y.fill(430, rng, again=0.5)
    told = []
    for back in (0, 15, 29):
        now = at((y.first + dt.timedelta(days=429 - back)).isoformat(), "12:00")
        found = trends.changes(Ctx(y.con, TZ, now))
        assert found["available"]
        told += found["up"] + found["down"]
    assert len(told) <= 1  # (it was 6 or 7 birds at each look)


def test_a_bird_that_came_or_went_since_last_year_is_found(tmp_path):
    rng = np.random.default_rng(5)
    y = Yard(tmp_path, [0.9, 0.05, 0.5, 0.6, 0.3, 0.8, 0.2, 0.95], dt.date(2025, 1, 1))
    y.fill(430, rng, changed={0: 0.05, 1: 0.9})
    found = trends.changes(Ctx(y.con, TZ, at((y.first + dt.timedelta(days=429)).isoformat(), "12:00")))
    assert [b["common_name"] for b in found["up"]] == ["Bird 1"]
    assert [b["common_name"] for b in found["down"]] == ["Bird 0"]


def _week_titles(y: Yard, days: range) -> list[str]:
    out = []
    for k in days:
        ctx = Ctx(y.con, TZ, at((y.first + dt.timedelta(days=k)).isoformat(), "10:00"))
        r = {"week": trends.week_summary(ctx), "unusual": {"busy": [], "quiet": []}, "species_per_day": []}
        r["changes"] = {"available": False, "up": [], "down": []}
        found = trends._findings(ctx, r)
        assert all(f["strength"] == "early" for f in found)
        out += [f["title"] for f in found]
    return out


def test_two_weeks_alike_are_said_to_be_alike(tmp_path):
    rng = np.random.default_rng(6)
    y = Yard(tmp_path / "same", [0.9] * 4 + [0.4] * 6 + [0.1] * 20, dt.date(2026, 1, 1))
    y.fill(150, rng)
    titles = _week_titles(y, range(20, 150, 2))
    same = titles.count("About as many kinds of birds as the week before")
    assert len(titles) == 65 and same >= 60  # (it was called a change on 4 days in 10)
    # A week that did bring more: twenty birds that weren't there before.
    grown = Yard(tmp_path / "more", [0.9] * 8 + [0.02] * 20, dt.date(2026, 1, 1))
    rows = [
        ((grown.first + dt.timedelta(days=k)).isoformat(), sid, 3, 0, 0, 0.9)
        for k in range(20, 27)
        for sid in grown.ids[8:14]
    ]
    grown.fill(27, rng)
    grown.con.executemany("INSERT OR REPLACE INTO daily_species VALUES (?,?,?,?,?,?)", rows)
    assert _week_titles(grown, range(27, 28)) == ["More kinds of birds than the week before"]


def test_the_first_singer_is_the_one_that_was_first(tmp_path):
    """A bird heard early on five mornings isn't the one that "usually sings first": the robin, first
    on the other twenty-five, is."""
    s = Station(tmp_path)
    today = dt.date(2026, 3, 30)
    place = (41.8781, -87.6298)

    def ctx(on: dt.date = today) -> Ctx:
        return Ctx(s.con, TZ, at(on.isoformat(), "12:00"), *place)

    def sing(sci: str, name: str, ms: int) -> None:
        s.heard(sci, name, ms)
        s.heard(sci, name, ms + 5 * 60_000)

    for k in range(1, 40):
        date = today - dt.timedelta(days=k)
        rise = ctx().sunrise_ms(date)
        s.con.executemany(
            "INSERT INTO listening_hourly VALUES (?,?,?,?)",
            [(date.isoformat(), h, s.source, 3600.0) for h in range(24)],
        )
        if k % 6 == 0:
            sing("Genus rara", "Early But Rare", rise - 60 * 60_000)
        sing("Turdus migratorius", "American Robin", rise - 45 * 60_000)

    found = rhythm.rhythm(ctx())
    first = found["usually_first"]
    assert (first["common_name"], first["of"]) == ("American Robin", 29) and first["mornings"] >= 24
    said = found["findings"][0]
    assert said["body"].startswith("This week, the first bird sang around")
    assert said["body"].endswith("American Robin usually sings first.")
    # Three weeks later, with nothing heard since: that week isn't "this week".
    later = rhythm.rhythm(ctx(today + dt.timedelta(days=21)))
    assert later["first_song"] and not later["findings"]


def test_a_new_model_isnt_a_wet_microphone(tmp_path):
    """BirdNET's newer model scores the same calls lower: that is no reason to look at the microphone."""

    def clarity(moved: bool, falls: bool) -> tuple[dict, list[str]]:
        s = Station(tmp_path / f"{moved}{falls}")
        rng = np.random.default_rng(1)
        first = dt.date(2026, 6, 1)
        for k in range(119):
            date = (first + dt.timedelta(days=k)).isoformat()
            low = (moved and k >= 85) or (falls and k >= 91)
            for i in range(8):
                s.heard(
                    f"Genus sp{i}",
                    f"Bird {i}",
                    at(date, f"07:0{i}"),
                    conf=(0.84 if low else 0.9) + float(rng.uniform(-0.05, 0.05)),
                    origin="import" if moved and k < 85 else "live",
                )
            if not moved or k >= 85:
                s.con.executemany(
                    "INSERT INTO listening_hourly VALUES (?,?,?,?)",
                    [(date, h, s.source, 3600.0) for h in range(24)],
                )
        ctx = Ctx(s.con, TZ, at((first + dt.timedelta(days=119)).isoformat(), "12:00"))
        r = station.station(ctx)
        return r["clarity"], [f["title"] for f in r["findings"]]

    told = "Birds are coming through less clearly"
    moved, titles = clarity(moved=True, falls=False)
    assert moved["change"] is None and told not in titles
    fell, titles = clarity(moved=False, falls=True)
    assert fell["change"] < -0.03 and fell["differs"] and told in titles
