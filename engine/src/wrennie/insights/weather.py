"""Weather: how rain, wind, cloud and warmth change the song, compared fairly.

Each daylight hour's detections per listening hour are set against what is usual for that
same hour of the day within a week either side of the date, so time of day and season cancel
out. Temperature is used as "warmer or colder than usual" for the hour and season, for the same
reason. Each result says how many hours it rests on and gives a 90% range.

Birds have busy and quiet days whatever the weather, and one wet day is one look at rain however many
hours it rained. So the range goes by separate days, not hours, and with some fourteen kinds of
weather looked at on one page, a difference is only called one when chance would show it on fewer
than about 1 page in 20 (``SURE``).

Rain and wind also make birds harder for a microphone to hear, so part of any drop in those
conditions is the station hearing less, not the birds singing less.
"""

from __future__ import annotations

import bisect
import datetime as dt
import math

from .. import fmt
from .context import Ctx, finding, iso
from .stats import grouped_ratio, quantile

MIN_LISTEN = 2700  # seconds of audio an hour needs to be compared
WINDOW = 7  # days either side for "usual"
MIN_DAYS = 8  # separate days with this weather, before anything is said of it
MANY_DAYS = 25  # from here on it is said without "early"
SURE = 0.05 / 14  # the most that chance may explain, for each of the fourteen kinds of weather
BIRD_HOURS = 20  # hours a bird was heard in, with a temperature, before it is listed

TEMP_BANDS = [
    ("much_colder", "Much colder than usual", -99, -5),
    ("colder", "Colder than usual", -5, -2),
    ("usual", "About usual", -2, 2),
    ("warmer", "Warmer than usual", 2, 5),
    ("much_warmer", "Much warmer than usual", 5, 99),
]
WIND_BANDS = [
    ("calm", "Calm", 0, 2),
    ("light", "Light breeze", 2, 5),
    ("breezy", "Breezy", 5, 8),
    ("windy", "Windy", 8, 99),
]


def _sky(code: int | None) -> str | None:
    if code is None:
        return None
    if code in (0, 1):
        return "clear"
    if code in (2, 3):
        return "cloudy"
    if code in (45, 48):
        return "fog"
    if 71 <= code <= 77 or code in (85, 86):
        return "snow"
    if code >= 51:
        return "rain"
    return None


class _Usual:
    """Mean of a value for one hour of the day over nearby dates, excluding the date itself."""

    def __init__(self, points: dict[int, list[tuple[int, float]]]):
        self.points = {h: sorted(v) for h, v in points.items()}
        self.days = {h: [d for d, _ in v] for h, v in self.points.items()}
        self.prefix = {}
        for h, v in self.points.items():
            acc, out = 0.0, [0.0]
            for _, x in v:
                acc += x
                out.append(acc)
            self.prefix[h] = out

    def around(self, hour: int, day: int, own: float) -> float | None:
        days = self.days.get(hour)
        if not days:
            return None
        lo = bisect.bisect_left(days, day - WINDOW)
        hi = bisect.bisect_right(days, day + WINDOW)
        n = hi - lo - 1  # the date itself is in the window
        if n < 4:
            return None
        return (self.prefix[hour][hi] - self.prefix[hour][lo] - own) / n


def _summarize(key: str, label: str, pairs: list[tuple[float, float, int]]) -> dict:
    """Detections in these hours against what was usual for them: the change, with a 90% range.
    (Each of ``pairs`` is the hour's detections, the usual for it, and its day.)"""
    n = len(pairs)
    if n == 0:
        return {
            "key": key,
            "label": label,
            "hours": 0,
            "days": 0,
            "change": None,
            "low": None,
            "high": None,
            "verdict": "not_enough",
        }
    days = len({day for _, _, day in pairs})
    ratio, lo, hi, p = grouped_ratio(
        [o for o, _, _ in pairs], [e for _, e, _ in pairs], [day for _, _, day in pairs]
    )
    if math.isnan(ratio):
        ratio = lo = hi = 1.0  # (nothing is ever heard at these hours, in any weather)
    change, low, high = ratio - 1, lo - 1, hi - 1
    if n < 10 or days < MIN_DAYS:
        verdict = "not_enough"
    elif low > 0.05 and p < SURE:
        verdict = "busier"
    elif high < -0.05 and p < SURE:
        verdict = "quieter"
    elif high - low < 0.3:
        verdict = "no_difference"
    else:
        verdict = "not_enough"
    return {
        "key": key,
        "label": label,
        "hours": n,
        "days": days,
        "change": round(change, 3),
        "low": round(low, 3),
        "high": round(high, 3),
        "verdict": verdict,
    }


def temperatures(ctx: Ctx, since: dt.date) -> dict:
    """How warm it was in the hours each bird was heard, over the last year: the middle of those
    hours, and the range the middle half of them fell in. An hour counts once however much the bird
    sang in it, so one loud afternoon doesn't set a bird's temperature.

    This says when a bird was here and singing, not what it likes: a summer visitor is heard in
    the warm because it is here in summer. The station's own hours are given beside, to read it against.
    """
    by_bird: dict[int, list[float]] = {}
    for sid, temp in ctx.con.execute(
        "SELECT h.species_id, w.temp_c FROM hourly_species h JOIN weather_hourly w "
        "ON w.local_date = h.local_date AND w.local_hour = h.local_hour "
        "WHERE h.local_date >= ? AND w.temp_c IS NOT NULL",
        (iso(since),),
    ):
        if sid in ctx.species:
            by_bird.setdefault(sid, []).append(temp)

    def middle(temps: list[float]) -> dict:
        return {
            "hours": len(temps),
            "low": round(quantile(temps, 0.25), 1),
            "middle": round(quantile(temps, 0.5), 1),
            "high": round(quantile(temps, 0.75), 1),
        }

    birds = [
        {**ctx.species[sid], **middle(temps)} for sid, temps in by_bird.items() if len(temps) >= BIRD_HOURS
    ]
    birds.sort(key=lambda r: (r["middle"], r["common_name"]))
    every = [
        r[0]
        for r in ctx.con.execute(
            "SELECT temp_c FROM weather_hourly WHERE local_date >= ? AND temp_c IS NOT NULL", (iso(since),)
        )
    ]
    return {"birds": birds, "all_hours": middle(every) if every else None, "min_hours": BIRD_HOURS}


def weather(ctx: Ctx) -> dict:
    since = ctx.today - dt.timedelta(days=365)
    rows = ctx.con.execute(
        "SELECT local_date, local_hour, temp_c, condition_code, wind_ms, is_day FROM weather_hourly "
        "WHERE local_date >= ? AND local_date <= ?",
        (iso(since), iso(ctx.today)),
    ).fetchall()
    # Where the weather came from, for its credit: Open-Meteo (fetched by the station, or by the
    # BirdNET-Pi Enhanced whose history was imported), or the demo's made-up weather.
    sources = [
        r[0]
        for r in ctx.con.execute(
            "SELECT DISTINCT source FROM weather_hourly WHERE local_date >= ? ORDER BY source", (iso(since),)
        )
    ]
    if len(rows) < 24 * 14:
        return {
            "available": False,
            "reason": "This page needs at least two weeks of hourly weather. Turn on the weather record and set "
            "the station’s location in Settings → Station. The station then collects the weather every "
            "hour, and the first time it also fills in the last 92 days.",
            "sources": sources,
            "findings": [],
            "teaser": "Needs weather history",
        }
    counts = {
        (r[0], r[1]): r[2]
        for r in ctx.con.execute(
            "SELECT local_date, local_hour, sum(events) FROM hourly_species WHERE local_date >= ? GROUP BY local_date, local_hour",
            (iso(since),),
        )
    }
    hours, rate_points, temp_points = [], {}, {}
    for day, hour, temp, code, wind, is_day in rows:
        if not is_day or ctx.effort.seconds(day, hour) < MIN_LISTEN:
            continue
        if day == iso(ctx.today) and hour >= ctx.now.hour:
            continue
        ordinal = dt.date.fromisoformat(day).toordinal()
        rate = counts.get((day, hour), 0) / (ctx.effort.seconds(day, hour) / 3600)
        hours.append((day, hour, ordinal, rate, temp, code, wind))
        rate_points.setdefault(hour, []).append((ordinal, rate))
        if temp is not None:
            temp_points.setdefault(hour, []).append((ordinal, temp))
    usual_rate, usual_temp = _Usual(rate_points), _Usual(temp_points)

    by_temp: dict[str, list[tuple[float, float, int]]] = {}
    by_wind: dict[str, list[tuple[float, float, int]]] = {}
    by_sky: dict[str, list[tuple[float, float, int]]] = {}
    compared = 0
    for _day, hour, ordinal, rate, temp, code, wind in hours:
        usual = usual_rate.around(hour, ordinal, rate)
        if usual is None:
            continue
        compared += 1
        relative = (rate, usual, ordinal)
        if temp is not None and (t_usual := usual_temp.around(hour, ordinal, temp)) is not None:
            anomaly = temp - t_usual
            key = next(k for k, _, lo, hi in TEMP_BANDS if lo <= anomaly < hi)
            by_temp.setdefault(key, []).append(relative)
        if wind is not None:
            key = next(k for k, _, lo, hi in WIND_BANDS if lo <= wind < hi)
            by_wind.setdefault(key, []).append(relative)
        if (sky := _sky(code)) is not None:
            by_sky.setdefault(sky, []).append(relative)

    sky_labels = {"clear": "Clear", "cloudy": "Cloudy", "fog": "Fog", "rain": "Rain", "snow": "Snow"}
    factors = [
        {
            "key": "rain",
            "title": "Rain and snow",
            "note": "Rain is also noisy, which makes birds harder for the microphone to hear.",
            "bins": [
                _summarize(k, sky_labels[k], by_sky.get(k, []))
                for k in ("clear", "cloudy", "fog", "rain", "snow")
                if by_sky.get(k)
            ],
        },
        {
            "key": "wind",
            "title": "Wind",
            "note": "Wind noise makes birds harder for the microphone to hear, which explains part of this.",
            "bins": [
                _summarize(k, label, by_wind.get(k, [])) for k, label, _, _ in WIND_BANDS if by_wind.get(k)
            ],
            "bands_ms": [[lo, hi] for _, _, lo, hi in WIND_BANDS],
        },
        {
            "key": "temperature",
            "title": "Warmer or colder than usual",
            "note": "Compared with the usual temperature for that time of day and year.",
            "bins": [
                _summarize(k, label, by_temp.get(k, [])) for k, label, _, _ in TEMP_BANDS if by_temp.get(k)
            ],
            "bands_c": [[lo, hi] for _, _, lo, hi in TEMP_BANDS],
        },
    ]
    result = {
        "available": True,
        "hours_compared": compared,
        "factors": factors,
        "sources": sources,
        "temperatures": temperatures(ctx, since),
    }
    result["findings"] = _findings(result)
    result["teaser"] = _teaser(result)
    return result


def _strongest(factor: dict) -> dict | None:
    """The condition with the clearest effect (hours of ordinary warmth are what the others are
    measured against, so they are never the news)."""
    decided = [b for b in factor["bins"] if b["verdict"] in ("quieter", "busier") and b["key"] != "usual"]
    return max(decided, key=lambda b: abs(b["change"])) if decided else None


# What a finding is called: the weather it is about, and which way the yard went in it. (A title
# once said "Rain" whatever the sky had been doing, over a sentence about snow.)
TITLES = {
    ("rain", "quieter"): "Rain quiets the yard",
    ("rain", "busier"): "The yard is busier in the rain",
    ("snow", "quieter"): "Snow quiets the yard",
    ("snow", "busier"): "The yard is busier in the snow",
    ("fog", "quieter"): "Fog quiets the yard",
    ("fog", "busier"): "The yard is busier in fog",
    ("cloudy", "quieter"): "Cloudy hours are quieter",
    ("cloudy", "busier"): "Cloudy hours bring more song",
    ("clear", "quieter"): "Clear hours are quieter",
    ("clear", "busier"): "Clear skies bring more song",
    ("windy", "quieter"): "Wind hides the song",
    ("windy", "busier"): "Birds sing through the wind",
    ("breezy", "quieter"): "A breeze hides the song",
    ("breezy", "busier"): "Birds sing through the breeze",
    ("light", "quieter"): "Light breezes are quieter",
    ("light", "busier"): "A light breeze brings more song",
    ("calm", "quieter"): "Calm hours are quieter",
    ("calm", "busier"): "Calm hours bring more song",
    ("much_colder", "quieter"): "Cold snaps quiet the yard",
    ("much_colder", "busier"): "Cold snaps bring more song",
    ("colder", "quieter"): "Colder hours are quieter",
    ("colder", "busier"): "Colder hours bring more song",
    ("warmer", "quieter"): "Warmer hours are quieter",
    ("warmer", "busier"): "Warm spells lift the yard",
    ("much_warmer", "quieter"): "Unusual warmth quiets the yard",
    ("much_warmer", "busier"): "Unusual warmth lifts the yard",
}
MASKED = ("rain", "windy", "breezy")  # weather a microphone also hears less through


def _findings(r: dict) -> list[dict]:
    out = []
    phrases = {
        "rain": "rainy hours",
        "snow": "snowy hours",
        "fog": "foggy hours",
        "cloudy": "cloudy hours",
        "clear": "clear hours",
        "windy": "windy hours",
        "breezy": "breezy hours",
        "calm": "calm hours",
        "light": "hours with a light breeze",
        "much_colder": "hours much colder than usual",
        "colder": "hours colder than usual",
        "warmer": "hours warmer than usual",
        "much_warmer": "hours much warmer than usual",
    }
    for factor in r["factors"]:
        b = _strongest(factor)
        if b is None:
            continue
        pct = round(abs(b["change"]) * 100)
        quieter = b["verdict"] == "quieter"
        subject = phrases.get(b["key"], b["label"].lower())
        title = TITLES.get(
            (b["key"], b["verdict"]), f"{b['label']} hours are {'quieter' if quieter else 'busier'}"
        )
        body = (
            f"In {subject}, the yard was {pct}% {'quieter' if quieter else 'busier'} than usual for that time of "
            f"day and year ({fmt.count(b['hours'])} hours on {b['days']} days compared)."
        )
        if b["key"] in MASKED and quieter:
            body += " Part of that is because the microphone hears less in this weather."
        out.append(
            finding(
                f"weather.{factor['key']}",
                "weather",
                title,
                body,
                strength="clear" if b["days"] >= MANY_DAYS else "early",
                how=_how(subject, b["hours"], b["days"]),
                score=0.45 if factor["key"] == "rain" else 0.35,
                link="/insights/weather",
            )
        )
    return out


def _how(subject: str, hours: int, days: int) -> str:
    """How a weather finding was measured, for someone who has never met the method: what was set
    beside what, with an hour of the clock to picture it by, and why that is fair. (It once read
    "against what the same hours of the day brought within a week either side, so time of day and
    season cancel out. The range holds 90% of resampled results", which nobody could follow.)"""
    return (
        f"Wrennie looked at the {fmt.count(hours)} {subject} it listened through in daylight, and "
        "compared each one with the same time of day on other days within a week of it. For example, a 9 "
        "AM hour is compared with that week’s other 9 AM hours. That way, the time of day and the season "
        f"don’t affect the result. These hours fell on {days} separate days, and the difference is "
        "larger than the usual ups and downs from one day to the next."
    )


def _teaser(r: dict) -> str:
    for f in r["findings"]:
        return f["title"]
    return f"{fmt.count(r['hours_compared'])} hours compared, no clear effects yet"
