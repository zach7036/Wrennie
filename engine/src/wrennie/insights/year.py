"""A year at the station: its numbers, month by month, and the birds that stood out.

The birds that stand out are chosen by days and mornings, not by detections, so the loudest bird
doesn't take every title:

- the bird of the year was heard on the most days;
- the rarest find is a bird that is rare here (Settings, Detection) and was heard that year: one
  somebody confirmed in Review if there is one, otherwise the clearest, said to be unchecked;
- the dawn chorus champion was the first bird heard on the most mornings (between two hours before
  sunrise and six after, on mornings the station was listening; a bird already heard in the night
  isn't that morning's first);
- the night owl is a bird heard mostly at night that year, on the most nights.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter

from ..store.queries import CONFIRMED_BIRDS
from .context import NIGHT_HOURS, Ctx, iso, parse
from .records import year_summary
from .rhythm import DAWN_FROM, DAWN_TO, _listened

MIN_MORNINGS = 10  # mornings needed before anyone is called the dawn chorus's champion
MIN_NIGHTS = 3


def years(ctx: Ctx) -> list[int]:
    """The years the station has heard anything in, newest first."""
    return [
        int(r[0])
        for r in ctx.con.execute(
            "SELECT DISTINCT substr(local_date, 1, 4) FROM daily_species ORDER BY 1 DESC"
        )
    ]


def _ref(ctx: Ctx, species_id: int) -> dict:
    return dict(ctx.species[species_id])


def _dawn(ctx: Ctx, lo: str, hi: str) -> dict | None:
    if not ctx.has_location:
        return None
    by_day: dict[str, list[tuple[int, int]]] = {}
    for day, sid, first_ms in ctx.con.execute(
        "SELECT local_date, species_id, first_utc_ms FROM daily_species WHERE local_date BETWEEN ? AND ?",
        (lo, hi),
    ):
        if sid in ctx.species and sid not in ctx.night_species:
            by_day.setdefault(day, []).append((first_ms, sid))
    wins: Counter[int] = Counter()
    mornings = 0
    for day, firsts in by_day.items():
        rise = ctx.sunrise_ms(parse(day))
        if rise is None or not _listened(ctx, rise + DAWN_FROM * 60_000, rise + 3_600_000):
            continue
        window = [f for f in firsts if rise + DAWN_FROM * 60_000 <= f[0] <= rise + DAWN_TO * 60_000]
        if not window:
            continue
        mornings += 1
        wins[min(window)[1]] += 1
    if mornings < MIN_MORNINGS or not wins:
        return None
    sid, count = max(wins.items(), key=lambda kv: (kv[1], ctx.species[kv[0]]["common_name"]))
    return {**_ref(ctx, sid), "mornings": count, "of": mornings}


def _night(ctx: Ctx, lo: str, hi: str) -> dict | None:
    totals = {
        r[0]: r[1]
        for r in ctx.con.execute(
            "SELECT species_id, sum(events) FROM hourly_species WHERE local_date BETWEEN ? AND ? GROUP BY species_id",
            (lo, hi),
        )
    }
    hours = ",".join(str(h) for h in NIGHT_HOURS)
    nights: dict[int, set[str]] = {}
    at_night: Counter[int] = Counter()
    for sid, day, hour, events in ctx.con.execute(
        f"SELECT species_id, local_date, local_hour, events FROM hourly_species "
        f"WHERE local_date BETWEEN ? AND ? AND local_hour IN ({hours})",
        (lo, hi),
    ):
        if sid not in ctx.species:
            continue
        # A night belongs to the evening it began on: the small hours count for the day before.
        night = day if hour >= 12 else iso(parse(day) - dt.timedelta(days=1))
        nights.setdefault(sid, set()).add(night)
        at_night[sid] += events
    owls = [
        sid
        for sid in nights
        if len(nights[sid]) >= MIN_NIGHTS and totals.get(sid) and at_night[sid] / totals[sid] >= 0.6
    ]
    if not owls:
        return None
    sid = max(owls, key=lambda s: (len(nights[s]), at_night[s]))
    return {**_ref(ctx, sid), "nights": len(nights[sid])}


def _rarest(ctx: Ctx, lo: str, hi: str) -> dict | None:
    # (Whenever it was confirmed: the few reviewed detections have an index of their own.)
    verified = {r[0] for r in ctx.con.execute(CONFIRMED_BIRDS)}
    best = {
        r[0]: r[1]
        for r in ctx.con.execute(
            "SELECT species_id, max(max_conf) FROM daily_species WHERE local_date BETWEEN ? AND ? GROUP BY species_id",
            (lo, hi),
        )
    }
    found = []
    for sid, conf in best.items():
        dates = ctx.presence.get(sid, [])
        if sid not in ctx.species or not dates or len(dates) > ctx.counting.rare_days:
            continue
        in_year = [d for d in dates if lo <= d <= hi]
        found.append((sid in verified, conf, -len(dates), sid, in_year[0] if in_year else dates[0]))
    if not found:
        return None
    confirmed, conf, days, sid, date = max(found)
    return {
        **_ref(ctx, sid),
        "date": date,
        "days_ever": -days,
        "confirmed": confirmed,
        "best_confidence": round(conf, 3),
    }


def _months(ctx: Ctx, year: int) -> list[dict]:
    firsts: Counter[str] = Counter(dates[0][:7] for dates in ctx.presence.values() if dates)
    listening: Counter[str] = Counter(d[:7] for d in ctx.listening_days if d.startswith(str(year)))
    rows = ctx.con.execute(
        "SELECT substr(local_date, 1, 7) AS month, species_id, count(*) AS days, sum(events) AS events "
        "FROM daily_species WHERE local_date BETWEEN ? AND ? GROUP BY month, species_id",
        (f"{year}-01-01", f"{year}-12-31"),
    ).fetchall()
    by_month: dict[str, list] = {}
    for r in rows:
        if r["species_id"] in ctx.species:
            by_month.setdefault(r["month"], []).append(r)
    out = []
    for month in range(1, 13):
        key = f"{year}-{month:02d}"
        if dt.date(year, month, 1) > ctx.today:
            break
        birds = by_month.get(key, [])
        top = max(birds, key=lambda r: (r["days"], r["events"]), default=None)
        days = listening.get(key, 0)
        out.append(
            {
                "month": key,
                "species": len(birds) if days else None,
                "listening_days": days,
                "detections_per_day": round(sum(r["events"] for r in birds) / days, 1) if days else None,
                "new_species": firsts.get(key, 0),
                "top": {**_ref(ctx, top["species_id"]), "days": top["days"]} if top else None,
            }
        )
    return out


def year(ctx: Ctx, which: int) -> dict | None:
    """Everything the Year page shows for ``which``; None for a year nothing was heard in."""
    summary = year_summary(ctx, which)
    if summary is None:
        return None
    lo, hi = f"{which}-01-01", f"{which}-12-31"
    new = sorted(
        ({**_ref(ctx, sid), "date": dates[0]} for sid, dates in ctx.presence.items() if lo <= dates[0] <= hi),
        key=lambda r: r["date"],
    )
    top = [
        {**_ref(ctx, r[0]), "days": r[1]}
        for r in ctx.con.execute(
            "SELECT species_id, count(*) AS days FROM daily_species WHERE local_date BETWEEN ? AND ? "
            "GROUP BY species_id ORDER BY days DESC, sum(events) DESC LIMIT 10",
            (lo, hi),
        )
        if r[0] in ctx.species
    ]
    return {
        **summary,
        "current": which == ctx.today.year,
        "years": years(ctx),
        "new": new,
        "top_birds": top,
        "months": _months(ctx, which),
        "champions": {
            "rarest": _rarest(ctx, lo, hi),
            "dawn": _dawn(ctx, lo, hi),
            "night": _night(ctx, lo, hi),
        },
    }
