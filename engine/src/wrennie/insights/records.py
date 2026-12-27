"""Records: the yard list and how it grew, firsts, streaks and each year's highlights.

Everything counts days heard (or visits), never raw detections, so a chatty bird can't win a
record by talking a lot.
"""

from __future__ import annotations

from .. import likely
from ..store.queries import CONFIRMED
from .context import Ctx, clock, finding, in_words, long_date, parse, plural
from .rhythm import DAWN_FROM, mornings
from .stats import chao2


def streaks(ctx: Ctx, only: int | None = None) -> list[dict]:
    """Each bird's longest run of listening days heard in a row (days the station was off are skipped).

    A streak is current if it reaches the latest full listening day (today is still under way).
    """
    listening = ctx.listening_days
    position = {d: i for i, d in enumerate(listening)}
    out = []
    for sid, dates in ctx.presence.items():
        if only is not None and sid != only:
            continue
        idx = sorted(position[d] for d in dates if d in position)
        if not idx:
            continue
        best, best_start, best_end = 1, idx[0], idx[0]
        run_start = idx[0]
        for prev, i in zip(idx, idx[1:], strict=False):
            if i != prev + 1:
                run_start = i
            if i - run_start + 1 > best:
                best, best_start, best_end = i - run_start + 1, run_start, i
        last_run = idx[-1] - run_start + 1
        current = last_run if idx[-1] >= len(listening) - 2 else 0
        out.append(
            {
                **ctx.species[sid],
                "longest": best,
                "from": listening[best_start],
                "to": listening[best_end],
                "current": current,
            }
        )
    out.sort(key=lambda r: (-r["longest"], r["common_name"]))
    return out


def year_summary(ctx: Ctx, year: int) -> dict | None:
    lo, hi = f"{year}-01-01", f"{year}-12-31"
    row = ctx.con.execute(
        "SELECT count(DISTINCT species_id) AS species, count(DISTINCT local_date) AS days FROM daily_species "
        "WHERE local_date BETWEEN ? AND ?",
        (lo, hi),
    ).fetchone()
    if not row["days"]:
        return None
    top = ctx.con.execute(
        "SELECT species_id, count(*) AS days FROM daily_species WHERE local_date BETWEEN ? AND ? "
        "GROUP BY species_id ORDER BY days DESC, sum(events) DESC LIMIT 1",
        (lo, hi),
    ).fetchone()
    busiest = ctx.con.execute(
        "SELECT local_date, count(*) AS n FROM daily_species WHERE local_date BETWEEN ? AND ? "
        "GROUP BY local_date ORDER BY n DESC, local_date LIMIT 1",
        (lo, hi),
    ).fetchone()
    new = ctx.con.execute(
        "SELECT count(*) FROM (SELECT species_id, min(local_date) AS f FROM daily_species GROUP BY species_id) "
        "WHERE f BETWEEN ? AND ?",
        (lo, hi),
    ).fetchone()[0]
    listening = sum(1 for d in ctx.listening_days if d.startswith(str(year)))
    return {
        "year": year,
        "species": row["species"],
        "listening_days": listening,
        "new_species": new,
        "top": {**ctx.species.get(top["species_id"], {}), "days": top["days"]} if top else None,
        "busiest_day": {"date": busiest["local_date"], "species": busiest["n"]},
    }


def _records(ctx: Ctx, runs: list[dict]) -> list[dict]:
    out = []
    biggest = ctx.con.execute(
        "SELECT local_date, count(*) AS n FROM daily_species GROUP BY local_date ORDER BY n DESC, local_date DESC LIMIT 1"
    ).fetchone()
    if biggest:
        out.append(
            {
                "key": "biggest_day",
                "title": "Most species in a day",
                "value": plural(biggest["n"], "species", "species"),
                "detail": long_date(biggest["local_date"]) + f", {biggest['local_date'][:4]}",
                "link": f"/journal/{biggest['local_date']}",
            }
        )
    hour = ctx.con.execute(
        "SELECT local_date, local_hour, count(*) AS n FROM hourly_species GROUP BY local_date, local_hour "
        "ORDER BY n DESC, local_date DESC LIMIT 1"
    ).fetchone()
    if hour:
        out.append(
            {
                "key": "busiest_hour",
                "title": "Most species in an hour",
                "value": plural(hour["n"], "species", "species"),
                "detail": f"{long_date(hour['local_date'])}, {clock(hour['local_hour'] * 60)}",
                "link": f"/journal/{hour['local_date']}",
            }
        )
    if runs:
        s = runs[0]
        out.append(
            {
                "key": "streak",
                "title": "Longest streak",
                "value": plural(s["longest"], "day"),
                "detail": f"{s['common_name']}, {long_date(s['from'])} to {long_date(s['to'])}",
                "link": f"/birds/{s['species_id']}",
            }
        )
    if ctx.has_location and ctx.first_date is not None:
        best = None
        span = min(366, (ctx.today - ctx.first_date).days + 1)
        for day, firsts in mornings(ctx, span).items():
            for sid, minutes in firsts.items():
                if 0 < -minutes <= 180 and (best is None or -minutes > best[0]):
                    best = (-minutes, sid, day)
        if best:
            lead, sid, day = best
            out.append(
                {
                    "key": "early_bird",
                    "title": "Earliest dawn song",
                    # Near the edge of the dawn window the bird may have started earlier still.
                    "value": "2 hours or more before sunrise"
                    if lead >= -DAWN_FROM - 10
                    else f"{round(lead)} min before sunrise",
                    "detail": f"{ctx.species[sid]['common_name']}, {long_date(day)}",
                    "link": f"/journal/{day}",
                }
            )
    return out


def records(ctx: Ctx) -> dict:
    firsts = sorted(
        ({**ctx.species[sid], "date": dates[0]} for sid, dates in ctx.presence.items()),
        key=lambda r: r["date"],
    )
    curve: list[dict] = []
    for seen, f in enumerate(firsts, start=1):
        f["number"] = seen
        if curve and curve[-1]["date"] == f["date"]:
            curve[-1]["species"] = seen
        else:
            curve.append({"date": f["date"], "species": seen})
    days = [len(v) for v in ctx.presence.values()]
    estimate = chao2(days, len(ctx.listening_days))
    # With few birds on exactly two days the estimate swings wildly: say nothing rather than guess.
    if estimate and (sum(1 for d in days if d == 2) < 3 or estimate[2] > 2 * estimate[0]):
        estimate = None
    runs = streaks(ctx)
    this_year = str(ctx.today.year)
    result = {
        "yard_list": {
            "total": len(firsts),
            "curve": curve,
            "estimate": {
                "species": round(estimate[0]),
                "low": round(estimate[1]),
                "high": round(estimate[2]),
                "one_day": sum(1 for d in days if d == 1),
                "two_days": sum(1 for d in days if d == 2),
            }
            if estimate
            else None,
            "listening_days": len(ctx.listening_days),
        },
        "firsts": list(reversed(firsts)),
        "firsts_this_year": [
            {**ctx.species[sid], "date": next(d for d in dates if d.startswith(this_year))}
            for sid, dates in ctx.presence.items()
            if any(d.startswith(this_year) for d in dates)
        ],
        "records": _records(ctx, runs),
        "streaks": runs[:10],
        "years": [y for y in (year_summary(ctx, ctx.today.year), year_summary(ctx, ctx.today.year - 1)) if y],
    }
    result["firsts_this_year"].sort(key=lambda r: r["date"])
    result["findings"] = _findings(ctx, result)
    result["teaser"] = _teaser(result)
    return result


NEW_DAYS = 7  # a new bird is news for this long
SETTLED_DAYS = 14  # listening days before a bird is told of as new: at first every one is


def _confirmed(ctx: Ctx, species_id: int) -> bool:
    """Whether a person has said yes to the bird, or to one of its detections."""
    return (
        ctx.con.execute(
            "SELECT 1 FROM species_verdicts WHERE species_id = ? AND verdict = 'here' UNION ALL "
            f"SELECT 1 FROM events WHERE species_id = ? AND {CONFIRMED} LIMIT 1",
            (species_id, species_id),
        ).fetchone()
        is not None
    )


def _new_birds(ctx: Ctx, r: dict) -> dict | None:
    """The birds new to the list this week, told of together."""
    if len(ctx.listening_days) < SETTLED_DAYS:
        return None
    new = [f for f in r["firsts"] if (ctx.today - parse(f["date"])).days <= NEW_DAYS]
    if not new:
        return None
    birds = [
        {
            **{k: f[k] for k in ("species_id", "sci_name", "common_name", "date")},
            "confirmed": _confirmed(ctx, f["species_id"]),
            "heard_utc_ms": ctx.con.execute(
                "SELECT first_utc_ms FROM daily_species WHERE species_id = ? AND local_date = ?",
                (f["species_id"], f["date"]),
            ).fetchone()[0],
        }
        for f in new
    ]
    names = [b["common_name"] for b in birds]
    if len(names) == 1:
        title = f"{names[0]} is new here"
    elif len(names) <= 3:
        title = f"{('Two', 'Three')[len(names) - 2]} new birds: {in_words(names)}"
    else:
        title = f"{len(names)} new birds this week"
    one = len(names) == 1
    if all(b["confirmed"] for b in birds):
        body = "You’ve confirmed it by ear." if one else "You’ve confirmed them by ear."
    elif likely.known(ctx.con):
        body = f"{'It’s' if one else 'They’re'} likely here at this time of year, so {'it already counts' if one else 'they already count'}."
    else:
        body = f"BirdNET heard {'it' if one else 'them'} clearly, so {'it already counts' if one else 'they already count'}."
    return finding(
        "records.new",
        "records",
        title,
        f"{body} That makes {plural(r['yard_list']['total'], 'bird')} on your list.",
        strength="clear" if all(b["confirmed"] for b in birds) else "early",
        how="The first time each bird was heard clearly enough to count. Settings → Detection shows what counts.",
        score=0.95,
        birds=birds,
        link="/birds?show=new",
    )


def _findings(ctx: Ctx, r: dict) -> list[dict]:
    new = _new_birds(ctx, r)
    return [new] if new else []


def _teaser(r: dict) -> str:
    est = r["yard_list"]["estimate"]
    base = f"{plural(r['yard_list']['total'], 'species', 'species')} so far"
    return base + (
        f", perhaps {est['species']} in all" if est and est["species"] > r["yard_list"]["total"] else ""
    )
