"""Daily rhythm: when the yard sings, measured against the sun rather than the clock.

Everything is divided by listening time or limited to mornings the station heard, so an hour it
missed never looks quiet.
"""

from __future__ import annotations

import bisect
import datetime as dt
from collections import Counter

from .context import COUNTED, Ctx, clock, finding, iso, parse, plural
from .stats import median, quantile

PROFILE_BIN = 20  # minutes
PROFILE_FROM, PROFILE_TO = -120, 840  # minutes from sunrise
DAWN_FROM, DAWN_TO = -120, 360  # minutes from sunrise where a morning's first song can fall
SONG_MS = 20_000  # a first detection this long is song, not a passing call...
SUSTAIN_MS = 30 * 60_000  # ...and so is one the bird follows with another within half an hour
DAWN_LIST_MAX = 120  # a bird whose first song is typically later than this isn't a dawn singer


def _events_per_hour(ctx: Ctx, first: dt.date) -> dict[tuple[str, int], int]:
    return {
        (r[0], r[1]): r[2]
        for r in ctx.con.execute(
            "SELECT local_date, local_hour, sum(events) FROM hourly_species WHERE local_date >= ? "
            "GROUP BY local_date, local_hour",
            (iso(first),),
        )
    }


def chorus_clock(ctx: Ctx, weeks: int = 52) -> dict:
    """Detections per listening hour, hour by hour, week by week (with sunrise and sunset)."""
    start = ctx.today - dt.timedelta(days=7 * weeks - 1)
    counts = _events_per_hour(ctx, start)
    rows, rates_seen = [], []
    for w in range(weeks):
        first = start + dt.timedelta(days=7 * w)
        days = [first + dt.timedelta(days=k) for k in range(7) if first + dt.timedelta(days=k) <= ctx.today]
        rates = []
        for hour in range(24):
            seconds = sum(ctx.effort.seconds(iso(d), hour) for d in days)
            if seconds < 1800:
                rates.append(None)
                continue
            rate = sum(counts.get((iso(d), hour), 0) for d in days) / (seconds / 3600)
            rates.append(round(rate, 2))
            rates_seen.append(rate)
        middle = first + dt.timedelta(days=3)
        rise, fall = ctx.sunrise_ms(middle), ctx.sunset_ms(middle)
        rows.append(
            {
                "start": iso(first),
                "sunrise": round(ctx.local_minutes(rise)) if rise else None,
                "sunset": round(ctx.local_minutes(fall)) if fall else None,
                "rates": rates,
            }
        )
    top = quantile(rates_seen, 0.98) if rates_seen else 0.0
    return {"weeks": rows, "max": round(top or 0.0, 2)}


def _listened(ctx: Ctx, a_ms: int, b_ms: int) -> bool:
    """Whether the station listened through most of every hour from a to b (up to now)."""
    b_ms = min(b_ms, ctx.now_ms)
    t = a_ms
    while t < b_ms:
        stamp = dt.datetime.fromtimestamp(t / 1000, ctx.tz)
        top_ms = round(stamp.replace(minute=0, second=0, microsecond=0).timestamp() * 1000)
        end_ms = top_ms + 3_600_000
        need = 2700.0 if end_ms <= ctx.now_ms else 0.75 * (ctx.now_ms - top_ms) / 1000
        if ctx.effort.seconds(iso(stamp.date()), stamp.hour) < need:
            return False
        t = end_ms
    return True


def mornings(ctx: Ctx, days: int, species_id: int | None = None) -> dict[str, dict[int, float]]:
    """Each morning's first song of each day bird, in minutes from sunrise, over the last ``days`` days.

    A morning counts only when the station listened from two hours before sunrise to an hour after.
    A bird already heard earlier that night (from an hour after sunset until two hours before
    sunrise) is left out of that morning: night calls are often migrants passing over, or not birds
    at all, and would make the chorus look hours early. And a first song is one the bird keeps
    up: a detection lasting 20 seconds, or followed by another within half an hour. A migrant's
    single call as it passes over before dawn isn't song.
    """
    if not ctx.has_location:
        return {}
    first = ctx.today - dt.timedelta(days=days - 1)
    sql = f"SELECT species_id, start_utc_ms, end_utc_ms FROM events WHERE local_date >= ? AND status IN {COUNTED}"
    args: tuple = (iso(first - dt.timedelta(days=1)),)
    if species_id is not None:
        sql += " AND species_id = ?"
        args += (species_id,)
    rows = sorted(ctx.con.execute(sql, args).fetchall(), key=lambda r: r[1])
    times = [r[1] for r in rows]
    out: dict[str, dict[int, float]] = {}
    for k in range(days):
        day = first + dt.timedelta(days=k)
        rise, dusk = ctx.sunrise_ms(day), ctx.sunset_ms(day - dt.timedelta(days=1))
        if rise is None or dusk is None:
            continue
        opens = rise + DAWN_FROM * 60_000
        if opens >= ctx.now_ms or not _listened(ctx, opens, rise + 3_600_000):
            continue
        night = bisect.bisect_left(times, dusk + 3_600_000)
        lo = bisect.bisect_left(times, opens)
        hi = bisect.bisect_left(times, min(rise + DAWN_TO * 60_000, ctx.now_ms))
        callers = {rows[i][0] for i in range(night, lo)}
        heard: dict[int, list[tuple[int, int]]] = {}
        for i in range(lo, hi):
            sid, start, end = rows[i]
            if sid not in callers and sid not in ctx.night_species and sid in ctx.species:
                heard.setdefault(sid, []).append((start, end))
        firsts: dict[int, float] = {}
        for sid, spans in heard.items():
            for k, (start, end) in enumerate(spans):
                if end - start >= SONG_MS or (k + 1 < len(spans) and spans[k + 1][0] - start <= SUSTAIN_MS):
                    firsts[sid] = (start - rise) / 60_000
                    break
        out[iso(day)] = firsts
    return out


def dawn_order(ctx: Ctx, songs: dict[str, dict[int, float]], days: int = 30) -> list[dict]:
    """Each day bird's typical first song over the last ``days`` days, in minutes from sunrise."""
    since = iso(ctx.today - dt.timedelta(days=days - 1))
    offsets: dict[int, list[float]] = {}
    for day, firsts in songs.items():
        if day >= since:
            for sid, minutes in firsts.items():
                offsets.setdefault(sid, []).append(minutes)
    out = [
        {
            **ctx.species[sid],
            "median": round(median(v)),
            "q1": round(quantile(v, 0.25)),
            "q3": round(quantile(v, 0.75)),
            "days": len(v),
        }
        for sid, v in offsets.items()
        if len(v) >= 5
    ]
    out.sort(key=lambda r: r["median"])
    return out


def usually_first(ctx: Ctx, songs: dict[str, dict[int, float]], days: int = 30) -> dict | None:
    """The bird that was the morning's first on the most mornings of the last ``days`` days, and on how
    many of them. (Not the one with the earliest usual time: a bird heard on five early mornings has
    one, whoever sang first on the other twenty-five.)"""
    since = iso(ctx.today - dt.timedelta(days=days - 1))
    led = [min(firsts, key=firsts.__getitem__) for day, firsts in songs.items() if day >= since and firsts]
    if len(led) < 7:
        return None
    sid, mornings = Counter(led).most_common(1)[0]
    return {**ctx.species[sid], "mornings": mornings, "of": len(led)}


def first_song_weeks(ctx: Ctx, songs: dict[str, dict[int, float]], weeks: int = 12) -> list[dict]:
    """Week by week, the median time of each morning's first song, against sunrise."""
    since = ctx.today - dt.timedelta(days=7 * weeks)
    out = []
    for w in range(weeks):
        start = since + dt.timedelta(days=7 * w)
        song, rise = [], []
        for k in range(7):
            day = start + dt.timedelta(days=k)
            sunrise = ctx.sunrise_ms(day)
            if day >= ctx.today or sunrise is None:
                continue
            rise.append(ctx.local_minutes(sunrise))
            firsts = songs.get(iso(day))
            if firsts:
                song.append(rise[-1] + min(firsts.values()))
        if len(song) >= 3:
            out.append(
                {
                    "week_start": iso(start),
                    "first_song_min": round(median(song)),
                    "sunrise_min": round(median(rise)),
                    "mornings": len(song),
                }
            )
    return out


def _typical_first_songs(ctx: Ctx, songs: dict[str, dict[int, float]]) -> dict[int, dict]:
    """Each bird's typical first song from a run of mornings, for birds heard on at least three."""
    clock_times: dict[int, list[float]] = {}
    offsets: dict[int, list[float]] = {}
    for day, firsts in songs.items():
        rise = ctx.sunrise_ms(parse(day))
        if rise is None:
            continue
        for sid, minutes in firsts.items():
            offsets.setdefault(sid, []).append(minutes)
            clock_times.setdefault(sid, []).append(ctx.local_minutes(rise) + minutes)
    out = {}
    for sid, v in offsets.items():
        if len(v) >= 3:
            m = round(median(clock_times[sid]))
            out[sid] = {
                "clock": f"{m // 60:02d}:{m % 60:02d}",
                "vs_sunrise": round(median(v)),
                "mornings": len(v),
            }
    return out


def first_song(ctx: Ctx, species_id: int, days: int = 30) -> dict | None:
    """One day bird's typical first song over the last ``days`` days, for its page."""
    if species_id in ctx.night_species or species_id not in ctx.species:
        return None
    return _typical_first_songs(ctx, mornings(ctx, days, species_id)).get(species_id)


def first_songs(ctx: Ctx, days: int = 30) -> dict[int, dict]:
    """Every day bird's typical first song, in one pass over the mornings (for the Insights snapshot)."""
    return _typical_first_songs(ctx, mornings(ctx, days))


def profile(ctx: Ctx, days: int = 30) -> dict:
    """How many kinds of birds are heard in each 20 minutes of the day, from two hours before sunrise.

    Counting kinds rather than detections keeps one chatty bird, or a night of migrants calling
    overhead, from drowning out the chorus. Windows the station mostly missed are left out.
    """
    if not ctx.has_location:
        return {"bins": [], "days": 0}
    first = ctx.today - dt.timedelta(days=days)
    heard: dict[str, list[tuple[int, int]]] = {}
    for day, sid, ms in ctx.con.execute(
        f"SELECT local_date, species_id, start_utc_ms FROM events WHERE local_date >= ? AND status IN {COUNTED}",
        (iso(first),),
    ):
        heard.setdefault(day, []).append((sid, ms))
    n_bins = (PROFILE_TO - PROFILE_FROM) // PROFILE_BIN
    span = 60 // PROFILE_BIN  # bins in an hour
    kinds, windows = [0] * n_bins, [0] * n_bins
    hour_kinds, hour_windows = [0] * n_bins, [0] * n_bins
    used = 0
    for k in range(days + 1):
        day = first + dt.timedelta(days=k)
        rise = ctx.sunrise_ms(day)
        if rise is None or not ctx.effort.is_listening_day(iso(day)):
            continue
        used += 1
        seen: list[set[int]] = [set() for _ in range(n_bins)]
        for sid, ms in heard.get(iso(day), []):
            b = int(((ms - rise) / 60_000 - PROFILE_FROM) // PROFILE_BIN)
            if 0 <= b < n_bins:
                seen[b].add(sid)
        listened = [False] * n_bins
        for b in range(n_bins):
            at = rise + (PROFILE_FROM + b * PROFILE_BIN) * 60_000
            if at + PROFILE_BIN * 60_000 > ctx.now_ms:
                continue
            stamp = dt.datetime.fromtimestamp(at / 1000, ctx.tz)
            if ctx.effort.seconds(iso(stamp.date()), stamp.hour) < 2700:
                continue
            listened[b] = True
            windows[b] += 1
            kinds[b] += len(seen[b])
        for b in range(n_bins - span + 1):
            if all(listened[b : b + span]):
                hour_windows[b] += 1
                hour_kinds[b] += len(set().union(*seen[b : b + span]))
    bins = [
        {
            "offset": PROFILE_FROM + b * PROFILE_BIN,
            "species": round(kinds[b] / windows[b], 1) if windows[b] >= 3 else None,
        }
        for b in range(n_bins)
    ]
    hours = [(hour_kinds[b] / hour_windows[b], b) for b in range(n_bins) if hour_windows[b] >= 3]
    best = max(hours) if hours else None
    busiest = {"offset": PROFILE_FROM + best[1] * PROFILE_BIN, "species": round(best[0], 1)} if best else None
    return {"bins": bins, "days": used, "bin_minutes": PROFILE_BIN, "busiest_hour": busiest}


def night_voices(ctx: Ctx, nights: int = 60) -> dict:
    """Detections between an hour after sunset and an hour before the next sunrise, night by night."""
    if not ctx.has_location:
        return {"nights": [], "species": [], "median": None, "big_nights": []}
    windows = []
    for k in range(nights, 0, -1):
        evening = ctx.today - dt.timedelta(days=k)
        dusk, dawn = ctx.sunset_ms(evening), ctx.sunrise_ms(evening + dt.timedelta(days=1))
        if dusk and dawn:
            windows.append((iso(evening), dusk + 3_600_000, dawn - 3_600_000))
    if not windows:
        return {"nights": [], "species": [], "median": None, "big_nights": []}
    starts = [w[1] for w in windows]
    per_night = [0] * len(windows)
    per_species: dict[int, int] = {}
    for sid, ms in ctx.con.execute(
        f"SELECT species_id, start_utc_ms FROM events WHERE start_utc_ms >= ? AND start_utc_ms < ? AND status IN {COUNTED}",
        (windows[0][1], windows[-1][2]),
    ):
        i = bisect.bisect_right(starts, ms) - 1
        if i >= 0 and ms < windows[i][2]:
            per_night[i] += 1
            per_species[sid] = per_species.get(sid, 0) + 1
    rows = []
    for (day, a, b), calls in zip(windows, per_night, strict=True):
        covered = 0.0
        t = a
        while t < b:
            stamp = dt.datetime.fromtimestamp(t / 1000, ctx.tz)
            covered += ctx.effort.seconds(iso(stamp.date()), stamp.hour) / 3600
            t += 3_600_000
        rows.append({"date": day, "calls": calls, "listening": covered >= 0.5 * (b - a) / 3_600_000})
    # A big night is in the top tenth of the nights with calls, and well above a typical one.
    active = [r["calls"] for r in rows if r["listening"] and r["calls"] >= 5]
    typical = median(active) if len(active) >= 5 else None
    top = quantile(active, 0.9) if len(active) >= 5 else None
    for r in rows:
        r["big"] = bool(
            r["listening"] and top is not None and r["calls"] >= max(30.0, top, 1.5 * (typical or 0))
        )
    species = sorted(
        ({**ctx.species[sid], "calls": n} for sid, n in per_species.items() if sid in ctx.species),
        key=lambda r: -r["calls"],
    )
    return {
        "nights": rows,
        "species": species[:8],
        "median": typical,
        "active_nights": len(active),
        "big_nights": [r["date"] for r in rows if r["big"]],
    }


def rhythm(ctx: Ctx) -> dict:
    songs = mornings(ctx, 7 * 12 + 1)
    dawn = dawn_order(ctx, songs)
    result = {
        "has_location": ctx.has_location,
        "clock": chorus_clock(ctx),
        "dawn": [d for d in dawn if d["median"] <= DAWN_LIST_MAX],
        "dawn_later": [d for d in dawn if d["median"] > DAWN_LIST_MAX],
        "first_song": first_song_weeks(ctx, songs),
        "usually_first": usually_first(ctx, songs),
        "profile": profile(ctx),
        "night": night_voices(ctx),
    }
    result["findings"] = _findings(ctx, result)
    result["teaser"] = _teaser(result)
    return result


def _ref(row: dict) -> dict:
    return {k: row[k] for k in ("species_id", "sci_name", "common_name")}


def _findings(ctx: Ctx, r: dict) -> list[dict]:
    out = []
    weeks = r["first_song"]
    this_week = iso(ctx.today - dt.timedelta(days=7))
    if weeks and weeks[-1]["week_start"] == this_week:  # (an older week's would be old news)
        latest = weeks[-1]
        lead = latest["sunrise_min"] - latest["first_song_min"]
        body = f"This week, the first bird sang around {clock(latest['first_song_min'])}"
        month_ago = iso(ctx.today - dt.timedelta(days=35))
        earlier = next((w for w in weeks if w["week_start"] == month_ago), None)
        if earlier is not None:
            then = earlier["sunrise_min"] - earlier["first_song_min"]
            if abs(lead - then) >= 8:
                body += f". Measured from sunrise, that’s {abs(lead - then)} minutes {'earlier' if lead > then else 'later'} than a month ago"
        leader = r["usually_first"]
        if leader and leader["mornings"] >= 0.6 * leader["of"]:
            body += f". {leader['common_name']} usually sings first"
        elif leader and leader["mornings"] >= 0.3 * leader["of"]:
            body += (
                f". {leader['common_name']} sang first on {leader['mornings']} of the last "
                f"{leader['of']} mornings"
            )
        out.append(
            finding(
                "rhythm.first_song",
                "rhythm",
                f"The chorus starts {abs(lead)} minutes {'before' if lead >= 0 else 'after'} sunrise",
                body + ".",
                strength="clear" if len(weeks) >= 3 else "early",
                how="The first song of each morning, starting two hours before sunrise, compared with "
                "sunrise at your location. The time shown is the middle one for the week. Night birds, "
                "birds that were already calling overnight (often migrants passing over) and mornings "
                "the station wasn't listening are left out.",
                score=0.35,
                birds=[_ref(d) for d in r["dawn"][:4]],
                link="/insights/daily-song",
            )
        )
    night = r["night"]
    if night["nights"]:
        last = night["nights"][-1]
        if last["big"]:
            times = last["calls"] / night["median"] if night["median"] else None
            out.append(
                finding(
                    "rhythm.big_night",
                    "rhythm",
                    "Last night was a big night",
                    f"{plural(last['calls'], 'call')} between dusk and dawn"
                    + (f", {times:.1f} times a typical night with calls" if times else "")
                    + (
                        f". Most came from {night['species'][0]['common_name']}." if night["species"] else "."
                    ),
                    strength="clear"
                    if len([n for n in night["nights"] if n["listening"]]) >= 14
                    else "early",
                    how="Calls are counted from an hour after sunset to an hour before sunrise. A big night "
                    "is one of the busiest 10% of the last 60 nights that had calls, with at least 1.5 "
                    "times as many calls as a typical one. Many come from migrating birds calling in "
                    "flight.",
                    score=0.8,
                    spark=[n["calls"] for n in night["nights"][-21:]],
                    link="/insights/nights",
                )
            )
    return out


def _teaser(r: dict) -> str:
    if r["first_song"]:
        w = r["first_song"][-1]
        lead = w["sunrise_min"] - w["first_song_min"]
        return f"The chorus starts {abs(lead)} min {'before' if lead >= 0 else 'after'} sunrise"
    return "Needs the station's location" if not r["has_location"] else "Needs a week of listening"
