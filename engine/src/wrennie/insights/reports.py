"""Reports: a week, a month or a year at the station, set against the one before.

A period is a calendar week (Monday to Sunday), month or year. What is counted is compared
fairly. Totals are given per listening day, so a week with an outage isn't a "quiet" week; and a
period still under way is set against the same stretch of the one before (Monday to Wednesday
against Monday to Wednesday), never against the whole of it, and without today, which isn't over. Two
stretches are only compared when the station listened on about as many days of each (``_alike``): more
days bring more kinds of birds, whatever the birds do. Birds are ranked by the days they were
heard on, not by how many detections they made: a chatty bird can't lead by talking a lot.
"""

from __future__ import annotations

import datetime as dt

from ..notify.news import away_since
from .context import Ctx, iso, parse

PERIODS = ("week", "month", "year")
TOP = 12  # birds listed
ENOUGH = {"week": 3, "month": 5, "year": 14}  # listening days in each, before two are compared
ALIKE = 0.8  # the fewer of the two is at least this share of the other
EVENING = 20  # from this hour on, today is as good as over
REGULAR = 0.5  # heard on at least this share of the days before: missed when it isn't heard now


def bounds(period: str, day: dt.date) -> tuple[dt.date, dt.date]:
    """The first and last day of the week, month or year that ``day`` is in."""
    if period == "week":
        first = day - dt.timedelta(days=day.weekday())
        return first, first + dt.timedelta(days=6)
    if period == "month":
        first = day.replace(day=1)
        return first, (first.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)
    if period == "year":
        return dt.date(day.year, 1, 1), dt.date(day.year, 12, 31)
    raise ValueError(f"period is one of {PERIODS}")


def before(period: str, first: dt.date) -> tuple[dt.date, dt.date]:
    """The period just before the one starting on ``first``."""
    return bounds(period, first - dt.timedelta(days=1))


def _days(first: dt.date, last: dt.date) -> list[str]:
    return [iso(first + dt.timedelta(days=k)) for k in range((last - first).days + 1)]


def _stretch(ctx: Ctx, first: dt.date, last: dt.date) -> dict:
    """What was heard from ``first`` to ``last``: by day, by bird and by hour of the day."""
    lo, hi = iso(first), iso(last)
    by_day = {
        r[0]: (r[1], r[2])
        for r in ctx.con.execute(
            "SELECT local_date, count(*), sum(events) FROM daily_species WHERE local_date BETWEEN ? AND ? "
            "GROUP BY local_date",
            (lo, hi),
        )
    }
    by_bird = {
        r[0]: (r[1], r[2])
        for r in ctx.con.execute(
            "SELECT species_id, count(*), sum(events) FROM daily_species WHERE local_date BETWEEN ? AND ? "
            "GROUP BY species_id",
            (lo, hi),
        )
        if r[0] in ctx.species
    }
    days = _days(first, last)
    listening = [d for d in days if ctx.effort.is_listening_day(d)]
    detections = sum(n for _, n in by_day.values())
    return {
        "days": days,
        "by_day": by_day,
        "by_bird": by_bird,
        "listening": listening,
        "hours": round(sum(ctx.effort.hours(d) for d in days)),
        "species": len(by_bird),
        "detections": detections,
        "per_day": round(detections / len(listening), 1) if listening else None,
        "species_per_day": round(sum(by_day.get(d, (0, 0))[0] for d in listening) / len(listening), 1)
        if listening
        else None,
    }


def _alike(period: str, a: dict, b: dict) -> bool:
    """Whether the station listened enough in both stretches, and about as much in each."""
    fewer, more = sorted((len(a["listening"]), len(b["listening"])))
    return fewer >= ENOUGH[period] and fewer >= ALIKE * more


def _totals(s: dict) -> dict:
    return {
        "species": s["species"],
        "detections": s["detections"],
        "per_day": s["per_day"],
        "species_per_day": s["species_per_day"],
        "listening_days": len(s["listening"]),
        "days": len(s["days"]),
        "hours": s["hours"],
    }


def _peak_hour(ctx: Ctx, first: dt.date, last: dt.date) -> dict | None:
    rows = ctx.con.execute(
        "SELECT local_hour, sum(events) FROM hourly_species WHERE local_date BETWEEN ? AND ? GROUP BY local_hour",
        (iso(first), iso(last)),
    ).fetchall()
    total = sum(r[1] for r in rows)
    if not total:
        return None
    hour, events = max(rows, key=lambda r: (r[1], -r[0]))
    return {"hour": hour, "share": round(events / total, 2)}


def _months(ctx: Ctx, year: int, through: dt.date) -> list[dict]:
    """A year, month by month (for its chart)."""
    out = []
    for month in range(1, 13):
        first, last = bounds("month", dt.date(year, month, 1))
        if first > through:
            out.append({"month": iso(first)[:7], "species": None, "detections": None, "listening_days": 0})
            continue
        s = _stretch(ctx, first, min(last, through))
        out.append(
            {
                "month": iso(first)[:7],
                "species": s["species"] if s["listening"] else None,
                "detections": s["detections"] if s["listening"] else None,
                "listening_days": len(s["listening"]),
            }
        )
    return out


def report(ctx: Ctx, period: str, day: dt.date) -> dict:
    """The report for the week, month or year that ``day`` is in (never one still to come)."""
    first, last = bounds(period, min(day, ctx.today))
    through = min(last, ctx.today)  # a period under way is reported as far as it has got
    complete = last < ctx.today
    earlier_first, earlier_last = before(period, first)
    now = _stretch(ctx, first, through)
    # Its days that are over, and what they are set against: the whole period before, or as much of it.
    over = through if complete or ctx.now.hour >= EVENING else through - dt.timedelta(days=1)
    done = now if over == through else _stretch(ctx, first, over)
    span = (over - first).days
    against_last = earlier_last if complete else min(earlier_last, earlier_first + dt.timedelta(days=span))
    then = _stretch(ctx, earlier_first, against_last)
    comparable = _alike(period, done, then)

    start = iso(first)
    new, back, birds = [], [], []
    for sid, (days, detections) in now["by_bird"].items():
        dates = ctx.presence.get(sid, [])
        in_period = next((d for d in dates if d >= start), None)
        if in_period is None:
            continue
        ref = ctx.species[sid]
        earlier = [d for d in dates if d < in_period]
        if not earlier:
            new.append({**ref, "date": in_period})
        else:
            returned, back_after = parse(in_period), ctx.counting.back_after_days
            away = (returned - parse(earlier[-1])).days
            if away >= back_after and earlier[-1] < away_since(ctx.con, returned, back_after):
                back.append({**ref, "date": in_period, "days_away": away})
        birds.append(
            {
                **ref,
                "days": days,
                "detections": detections,
                "days_before": then["by_bird"].get(sid, (0, 0))[0] if comparable else None,
                "days_over": done["by_bird"].get(sid, (0, 0))[0],  # (those the days before are set beside)
                "new": not earlier,
            }
        )
    birds.sort(key=lambda b: (-b["days"], -b["detections"], b["common_name"]))
    new.sort(key=lambda b: b["date"])
    back.sort(key=lambda b: b["date"])
    every_day = [b for b in birds if 3 <= len(done["listening"]) <= b["days_over"]]

    # Regulars of the period before that haven't been heard in this one.
    missing = []
    if comparable and len(then["listening"]) >= 5:
        for sid, (days, _) in then["by_bird"].items():
            if sid not in now["by_bird"] and days / len(then["listening"]) >= REGULAR:
                missing.append({**ctx.species[sid], "days_before": days})
        missing.sort(key=lambda b: (-b["days_before"], b["common_name"]))

    busiest = max(
        ((d, *now["by_day"][d]) for d in now["days"] if d in now["by_day"]),
        key=lambda r: (r[1], r[2], r[0]),
        default=None,
    )
    first_listening = ctx.first_date
    earliest = bounds(period, first_listening)[0] if first_listening else first
    following = last + dt.timedelta(days=1)
    result = {
        "period": period,
        "first": start,
        "last": iso(last),
        "through": iso(through),
        "complete": complete,
        "today": iso(ctx.today),
        "previous": iso(earlier_first) if earlier_first >= earliest else None,
        "next": iso(following) if following <= ctx.today else None,
        "now": {
            **_totals(now),
            "per_day": done["per_day"],
            "species_per_day": done["species_per_day"],
        },
        # The days of it that are over, which is what is compared (all of them once it is complete).
        "over": {**_totals(done), "last": iso(over)} if done["days"] else None,
        "before": {**_totals(then), "first": iso(earlier_first), "last": iso(against_last)}
        if comparable
        else None,
        "birds": birds[:TOP],
        "birds_total": len(birds),
        "new": new,
        "back": back,
        "every_day": [{k: b[k] for k in ("species_id", "sci_name", "common_name")} for b in every_day],
        "missing": missing[:8],
        "busiest_day": {"date": busiest[0], "species": busiest[1], "detections": busiest[2]}
        if busiest
        else None,
        "peak_hour": _peak_hour(ctx, first, through),
        "back_after_days": ctx.counting.back_after_days,
    }
    if period == "year":
        result["months"] = _months(ctx, first.year, through)
    else:
        # Every day of the period, so a week always has its seven columns: those the station
        # didn't listen on have no count (not a count of none), and those still to come say so.
        result["days"] = [
            {
                "date": d,
                "species": now["by_day"].get(d, (0, 0))[0]
                if d in now["listening"] or d in now["by_day"]
                else None,
                "detections": now["by_day"].get(d, (0, 0))[1],
                "listening": d in now["listening"],
                "to_come": parse(d) > through,
            }
            for d in _days(first, last)
        ]
    return result
