"""Explore: any birds, any period, any measure, and the numbers behind it as a table or CSV.

Every measure is divided by listening time, so periods with outages compare fairly:
- days: the share of listening days a bird was heard (all birds: species heard per day)
- visits: visits per listening day (a visit is a run of detections with no gap longer than the
  station's visit gap: five minutes unless it says otherwise)
- detections: detections per listening day
- rate: detections per listening hour
"""

from __future__ import annotations

import csv
import datetime as dt
import io
from dataclasses import dataclass

from .context import COUNTED, Ctx, iso

MEASURES = ("days", "visits", "detections", "rate")
GROUPS = ("day", "week", "month", "hour")
MAX_SERIES = 6
MAX_SPAN_DAYS = 3 * 366

UNITS = {
    ("days", True): "Share of listening days heard",
    ("days", False): "Species heard per listening day",
    ("visits", True): "Visits per listening day",
    ("visits", False): "Visits per listening day, all birds",
    ("detections", True): "Detections per listening day",
    ("detections", False): "Detections per listening day, all birds",
    ("rate", True): "Detections per listening hour",
    ("rate", False): "Detections per listening hour, all birds",
}


@dataclass(frozen=True)
class Query:
    species: tuple[int, ...]
    first: dt.date
    last: dt.date
    measure: str = "days"
    by: str = "week"


def _bucket(day: dt.date, by: str) -> str:
    if by == "week":
        return iso(day - dt.timedelta(days=day.weekday()))
    if by == "month":
        return day.isoformat()[:7]
    return iso(day)


def _visits(ctx: Ctx, species: list[int] | None, first: str, last: str) -> dict[tuple[int, str], int]:
    sql = (
        f"SELECT species_id, local_date, start_utc_ms, end_utc_ms FROM events WHERE local_date BETWEEN ? AND ? "
        f"AND status IN {COUNTED}"
    )
    args: list = [first, last]
    if species:
        sql += f" AND species_id IN ({','.join('?' * len(species))})"
        args += species
    out: dict[tuple[int, str], int] = {}
    last_end: dict[tuple[int, str], int] = {}
    for sid, day, start, end in ctx.con.execute(sql + " ORDER BY species_id, start_utc_ms", args):
        key = (sid, day)
        if key not in last_end or start - last_end[key] > ctx.counting.visit_gap_ms:
            out[key] = out.get(key, 0) + 1
        last_end[key] = max(end, last_end.get(key, 0))
    return out


def explore(ctx: Ctx, q: Query) -> dict:
    measure = q.measure if q.measure in MEASURES else "days"
    by = q.by if q.by in GROUPS else "week"
    first = max(q.first, ctx.first_date) if ctx.first_date else q.first
    last = min(q.last, ctx.today)
    if (last - first).days > MAX_SPAN_DAYS:
        first = last - dt.timedelta(days=MAX_SPAN_DAYS)
    ids = [s for s in q.species if s in ctx.species][:MAX_SERIES]
    result = {
        "measure": measure,
        "by": by,
        "from": iso(first),
        "to": iso(last),
        "unit": UNITS[(measure, bool(ids))],
        "series": [],
        "listening": [],
    }
    if ctx.first_date is None or last < first:
        result["series"] = [
            {"key": str(s), "label": ctx.species[s]["common_name"], "points": []} for s in ids
        ] or [{"key": "all", "label": "All birds", "points": []}]
        return result
    days = [first + dt.timedelta(days=k) for k in range((last - first).days + 1)]
    listening = {iso(d) for d in days if ctx.effort.is_listening_day(iso(d))}
    lo, hi = iso(first), iso(last)
    filt = f" AND species_id IN ({','.join('?' * len(ids))})" if ids else ""
    events = {
        (r[0], r[1]): r[2]
        for r in ctx.con.execute(
            f"SELECT species_id, local_date, events FROM daily_species WHERE local_date BETWEEN ? AND ?{filt}",
            [lo, hi, *ids],
        )
    }
    visits = _visits(ctx, ids or None, lo, hi) if measure == "visits" else {}
    targets: list[tuple[str, str, set[int] | None]] = (
        [(str(s), ctx.species[s]["common_name"], {s}) for s in ids] if ids else [("all", "All birds", None)]
    )

    if by == "hour":
        hourly: dict[tuple[str, int], dict[int, int]] = {}
        for sid, day, hour, n in ctx.con.execute(
            f"SELECT species_id, local_date, local_hour, events FROM hourly_species WHERE local_date BETWEEN ? AND ?{filt}",
            [lo, hi, *ids],
        ):
            if day in listening:
                hourly.setdefault((day, hour), {})[sid] = n
        hours_listened = [sum(ctx.effort.seconds(d, h) for d in listening) / 3600 for h in range(24)]
        for key, label, only in targets:
            points = []
            for h in range(24):
                if hours_listened[h] < 1:
                    points.append({"x": h, "y": None, "n": 0})
                    continue
                per_day = [hourly.get((d, h), {}) for d in listening]
                if measure == "days":
                    if only:
                        y = sum(1 for m in per_day if only & m.keys()) / len(listening)
                    else:
                        y = sum(len(m) for m in per_day) / len(listening)
                else:
                    total = sum(n for m in per_day for sid, n in m.items() if only is None or sid in only)
                    y = total / hours_listened[h]
                points.append({"x": h, "y": round(y, 3), "n": round(hours_listened[h], 1)})
            result["series"].append({"key": key, "label": label, "points": points})
        result["unit"] = UNITS[("rate" if measure != "days" else "days", bool(ids))].replace(
            "listening day", "listening day at that hour"
        )
        return result

    buckets: dict[str, list[str]] = {}
    for d in days:
        buckets.setdefault(_bucket(d, by), []).append(iso(d))
    result["listening"] = [
        {
            "x": b,
            "days": sum(d in listening for d in ds),
            "hours": round(sum(ctx.effort.hours(d) for d in ds), 1),
        }
        for b, ds in buckets.items()
    ]
    species_heard: dict[str, int] = {}
    for _sid, day in events:
        species_heard[day] = species_heard.get(day, 0) + 1

    def daily(source: dict[tuple[int, str], int], only: set[int] | None) -> dict[str, int]:
        totals: dict[str, int] = {}
        for (sid, day), n in source.items():
            if only is None or sid in only:
                totals[day] = totals.get(day, 0) + n
        return totals

    for key, label, only in targets:
        heard = set(ctx.presence.get(next(iter(only)), [])) if only else set()
        counts = daily(visits if measure == "visits" else events, only)
        points = []
        for b, ds in buckets.items():
            listened = [d for d in ds if d in listening]
            if not listened:
                points.append({"x": b, "y": None, "n": 0})
                continue
            if measure == "days":
                y = (
                    sum(d in heard for d in listened)
                    if only
                    else sum(species_heard.get(d, 0) for d in listened)
                ) / len(listened)
            elif measure == "rate":
                hours = sum(ctx.effort.hours(d) for d in ds)
                y = sum(counts.get(d, 0) for d in ds) / hours if hours >= 1 else None
            else:
                y = sum(counts.get(d, 0) for d in listened) / len(listened)
            points.append({"x": b, "y": None if y is None else round(y, 3), "n": len(listened)})
        result["series"].append({"key": key, "label": label, "points": points})
    return result


def to_csv(result: dict) -> str:
    """One row per period, one column per series, plus listening days: ready for a spreadsheet."""
    out = io.StringIO()
    writer = csv.writer(out)
    series = result["series"]
    period = "hour" if result["by"] == "hour" else result["by"]
    writer.writerow([period, *[s["label"] for s in series], "listening (days or hours)"])
    if series:
        for i, point in enumerate(series[0]["points"]):
            row = [point["x"]] + [
                s["points"][i]["y"] if s["points"][i]["y"] is not None else "" for s in series
            ]
            writer.writerow([*row, point["n"]])
    return out.getvalue()
