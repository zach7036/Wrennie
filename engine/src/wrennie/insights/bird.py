"""The deeper numbers for one bird, shown on its page under "More detail"."""

from __future__ import annotations

import datetime as dt

from .context import COUNTED, Ctx, iso, parse, year_after
from .migration import category, stays
from .records import streaks
from .stats import quantile


def _monthly_presence(ctx: Ctx, species_id: int, year: int) -> list[float | None]:
    heard = {d for d in ctx.presence.get(species_id, []) if d.startswith(str(year))}
    out = []
    for month in range(1, 13):
        first = dt.date(year, month, 1)
        last = dt.date(year + (month == 12), month % 12 + 1, 1) - dt.timedelta(days=1)
        days = [iso(first + dt.timedelta(days=k)) for k in range((last - first).days + 1)]
        listening = [d for d in days if parse(d) <= ctx.today and ctx.effort.is_listening_day(d)]
        out.append(
            round(sum(d in heard for d in listening) / len(listening), 2) if len(listening) >= 5 else None
        )
    return out


def _confidence(ctx: Ctx, species_id: int) -> dict:
    edges = [0.5, 0.6, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 1.01]
    bins = [0] * (len(edges) - 1)
    values = []
    for (conf,) in ctx.con.execute(
        f"SELECT max_conf FROM events WHERE species_id = ? AND status IN {COUNTED}", (species_id,)
    ):
        values.append(conf)
        for i in range(len(bins)):
            if edges[i] <= conf < edges[i + 1]:
                bins[i] += 1
                break
    return {
        "bins": [
            {"from": edges[i], "to": min(1.0, edges[i + 1]), "events": bins[i]} for i in range(len(bins))
        ],
        "median": round(quantile(values, 0.5), 3) if values else None,
    }


def _window(ctx: Ctx, species_id: int, days: int = 60) -> dict | None:
    """When the bird is usually heard: minutes from sunrise (day birds) or clock time (night birds)."""
    since = iso(ctx.today - dt.timedelta(days=days))
    rows = ctx.con.execute(
        f"SELECT local_date, start_utc_ms FROM events WHERE species_id = ? AND local_date >= ? AND status IN {COUNTED}",
        (species_id, since),
    ).fetchall()
    if len(rows) < 10:
        return None
    if species_id in ctx.night_species or not ctx.has_location:
        minutes = [ctx.local_minutes(ms) for _, ms in rows]
        return {
            "basis": "clock",
            "early": round(quantile(minutes, 0.1)),
            "middle": round(quantile(minutes, 0.5)),
            "late": round(quantile(minutes, 0.9)),
            "events": len(rows),
        }
    offsets = []
    for day, ms in rows:
        rise = ctx.sunrise_ms(parse(day))
        if rise is not None:
            offsets.append((ms - rise) / 60000)
    return {
        "basis": "sunrise",
        "early": round(quantile(offsets, 0.1)),
        "middle": round(quantile(offsets, 0.5)),
        "late": round(quantile(offsets, 0.9)),
        "events": len(offsets),
    }


PEAK_WEEKS = 4  # how long a stretch is called the bird's peak
YEAR_WEEKS = 40  # weeks of the year the station must have listened in before a peak is named
PEAK_ABOVE = 0.15  # how far above its year-round share a peak has to stand


def peak(ctx: Ctx, species_id: int) -> dict:
    """The four weeks of the year a bird is heard most: the share of listening days it was heard
    on, week of the year by week of the year, over all the station's years.

    Nothing is named until the station has listened through most of a year: before that, the
    weeks it knows are the only weeks there are, and "now" would always be the peak. A bird heard
    about as often all year round has no peak, and is said to be here all year.
    """
    heard = set(ctx.presence.get(species_id, []))
    listened, hits = [0] * 52, [0] * 52
    for d in ctx.listening_days:
        week = min(51, (parse(d).timetuple().tm_yday - 1) // 7)
        listened[week] += 1
        hits[week] += d in heard
    known = [w for w in range(52) if listened[w] >= 4]
    if len(known) < YEAR_WEEKS or sum(hits) < 10:
        return {"available": False, "weeks": len(known), "needed": YEAR_WEEKS}
    share = {w: hits[w] / listened[w] for w in known}
    overall = sum(hits[w] for w in known) / sum(listened[w] for w in known)
    best, best_start = -1.0, 0
    for start in range(52):  # the year is a circle: a peak can run from December into January
        window = [share[w % 52] for w in range(start, start + PEAK_WEEKS) if w % 52 in share]
        if len(window) == PEAK_WEEKS and sum(window) / PEAK_WEEKS > best:
            best, best_start = sum(window) / PEAK_WEEKS, start
    if best - overall < PEAK_ABOVE:
        return {"available": True, "even": True, "share": round(overall, 2)}
    first = dt.date(2001, 1, 1) + dt.timedelta(days=7 * best_start)  # (any year that isn't a leap year)
    last = dt.date(2001, 1, 1) + dt.timedelta(days=(7 * (best_start + PEAK_WEEKS) - 1) % 364)
    this_week = min(51, (ctx.today.timetuple().tm_yday - 1) // 7)
    return {
        "available": True,
        "even": False,
        "from": first.strftime("%m-%d"),
        "to": last.strftime("%m-%d"),
        "share": round(best, 2),
        "year_share": round(overall, 2),
        "now": (this_week - best_start) % 52 < PEAK_WEEKS,
    }


def bird(ctx: Ctx, species_id: int) -> dict | None:
    if species_id not in ctx.species:
        return None
    runs = stays(ctx, species_id)
    seasons = []
    for i, run in enumerate(runs):
        previous = None
        if run["arrival"]:
            target = parse(run["start"])
            candidates = [r for r in runs[:i] if abs((year_after(parse(r["start"])) - target).days) <= 90]
            previous = min(
                candidates, key=lambda r: abs((year_after(parse(r["start"])) - target).days), default=None
            )
        seasons.append(
            {
                "start": run["start"],
                "end": run["end"],
                "days": run["days"],
                "arrival": run["arrival"],
                "reliable": run["reliable"],
                "departed": run["departed"],
                "delta_days": (parse(run["start"]) - year_after(parse(previous["start"]))).days
                if previous
                else None,
            }
        )
    streak = next(iter(streaks(ctx, species_id)), None)
    return {
        "species": ctx.species[species_id],
        "category": category(ctx, species_id, runs) if runs else None,
        "seasons": seasons[-6:],
        "streak": {
            "longest": streak["longest"],
            "from": streak["from"],
            "to": streak["to"],
            "current": streak["current"],
        }
        if streak
        else None,
        "months": {
            str(ctx.today.year): _monthly_presence(ctx, species_id, ctx.today.year),
            str(ctx.today.year - 1): _monthly_presence(ctx, species_id, ctx.today.year - 1),
        },
        "confidence": _confidence(ctx, species_id),
        "window": _window(ctx, species_id),
        "peak": peak(ctx, species_id),
    }
