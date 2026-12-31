"""Trends and variety: how busy and varied the yard is, and which birds are up or down on last year.

Presence is the share of listening days a bird was heard, so a week with an outage compares
fairly with a full one. "Up" and "down" need a difference of at least 15 percentage points over the
same 30 days a year apart, and one that chance is unlikely to explain (Fisher's exact test), allowing
for two things: a bird often does what it did the day before, so thirty days are fewer separate
looks than thirty, and with every bird looked at, some would differ by chance. Until the station has
a year of history, the comparison says when it will start.
"""

from __future__ import annotations

import datetime as dt

from .context import Ctx, finding, iso, long_date, parse, year_after, year_before
from .stats import carry_over, fisher_exact, likely_real, means_differ, median

PERIOD = 30
WEEK_SURE = 0.01  # the most that chance may explain of a difference between two weeks
UNUSUAL_SPAN = 90  # days looked back over for days that stood out
AROUND = 14  # days either side that say what is usual for a day
BUSY, QUIET = 1.5, 0.5  # times the usual
MIN_USUAL = 20  # detections a day: below this, one day differs from the next too much by chance


def _species_per_day(ctx: Ctx, first: dt.date, last: dt.date) -> dict[str, int]:
    return {
        r[0]: r[1]
        for r in ctx.con.execute(
            "SELECT local_date, count(*) FROM daily_species WHERE local_date BETWEEN ? AND ? GROUP BY local_date",
            (iso(first), iso(last)),
        )
    }


def species_per_day(ctx: Ctx, span: int = 56) -> list[dict]:
    first = ctx.today - dt.timedelta(days=span - 1)
    now = _species_per_day(ctx, first, ctx.today)
    then = _species_per_day(ctx, year_before(first), year_before(ctx.today))
    out = []
    for i in range(span):
        day = first + dt.timedelta(days=i)
        d, prior = iso(day), iso(year_before(day))
        out.append(
            {
                "date": d,
                "species": now.get(d, 0) if ctx.effort.is_listening_day(d) else None,
                "last_year": then.get(prior, 0) if ctx.effort.is_listening_day(prior) else None,
            }
        )
    return out


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 1) if values else None


def weekly_variety(ctx: Ctx) -> dict:
    """Species heard per week (weeks with at least 5 listening days), this year and last."""
    by_date: dict[str, set[int]] = {}
    for sid, dates in ctx.presence.items():
        for d in dates:
            by_date.setdefault(d, set()).add(sid)
    out = {}
    for label, year in (("this_year", ctx.today.year), ("last_year", ctx.today.year - 1)):
        jan1 = dt.date(year, 1, 1)
        weeks = []
        for w in range(52):
            days = [iso(jan1 + dt.timedelta(days=7 * w + k)) for k in range(7)]
            listening = [d for d in days if parse(d) <= ctx.today and ctx.effort.is_listening_day(d)]
            weeks.append(
                len(set().union(*(by_date.get(d, set()) for d in listening))) if len(listening) >= 5 else None
            )
        out[label] = weeks
    out["current_week"] = min(51, (ctx.today - dt.date(ctx.today.year, 1, 1)).days // 7)
    return out


def monthly(ctx: Ctx) -> list[dict]:
    first_by_month: dict[str, int] = {}
    for dates in ctx.presence.values():
        first_by_month[dates[0][:7]] = first_by_month.get(dates[0][:7], 0) + 1
    visits = {
        r[0]: r[1]
        for r in ctx.con.execute("SELECT substr(local_date, 1, 7), sum(events) FROM daily_species GROUP BY 1")
    }
    months: dict[str, dict] = {}
    for d in ctx.listening_days:
        m = months.setdefault(d[:7], {"month": d[:7], "listening_days": 0, "species": set()})
        m["listening_days"] += 1
    for sid, dates in ctx.presence.items():
        for d in dates:
            if d[:7] in months:
                months[d[:7]]["species"].add(sid)
    out = []
    for key in sorted(months, reverse=True)[:24]:
        m = months[key]
        out.append(
            {
                "month": key,
                "listening_days": m["listening_days"],
                "species": len(m["species"]),
                "detections_per_day": round(visits.get(key, 0) / m["listening_days"], 1)
                if m["listening_days"]
                else None,
                "new_species": first_by_month.get(key, 0),
            }
        )
    return out


def changes(ctx: Ctx) -> dict:
    """Birds heard on a clearly different share of days than in the same 30 days last year."""
    last = ctx.today - dt.timedelta(days=1)
    first = last - dt.timedelta(days=PERIOD - 1)
    days_now = [iso(first + dt.timedelta(days=i)) for i in range(PERIOD)]
    days_then = [iso(year_before(first + dt.timedelta(days=i))) for i in range(PERIOD)]
    listening_now = [d for d in days_now if ctx.effort.is_listening_day(d)]
    listening_then = [d for d in days_then if ctx.effort.is_listening_day(d)]
    if len(listening_now) < 15 or len(listening_then) < 15:
        start = ctx.first_date and year_after(ctx.first_date) + dt.timedelta(days=PERIOD)
        return {"available": False, "from": iso(start) if start else None, "up": [], "down": [], "steady": 0}
    seen = {
        sid: ([d in heard for d in sorted(listening_now)], [d in heard for d in sorted(listening_then)])
        for sid, heard in ((sid, set(dates)) for sid, dates in ctx.presence.items())
    }
    seen = {sid: runs for sid, runs in seen.items() if sum(runs[0]) + sum(runs[1]) >= 5}
    usual = carry_over([run for runs in seen.values() for run in runs])
    compared = []
    for sid, (now, then) in seen.items():
        # As many separate looks as those days are worth.
        same = max(usual, carry_over([now, then]))
        worth = (1 - same) / (1 + same)
        n_now, n_then = max(1, round(len(now) * worth)), max(1, round(len(then) * worth))
        p_now, p_then = sum(now) / len(now), sum(then) / len(then)
        p = fisher_exact(round(p_now * n_now), n_now, round(p_then * n_then), n_then)
        compared.append((sid, p_now, p_then, p))
    real = likely_real([p for *_, p in compared])
    up, down, steady = [], [], 0
    for sid, p_now, p_then, p in compared:
        row = {**ctx.species[sid], "now": round(p_now, 2), "then": round(p_then, 2), "p": round(p, 4)}
        if p <= real and abs(p_now - p_then) >= 0.15:
            (up if p_now > p_then else down).append(row)
        else:
            steady += 1
    up.sort(key=lambda r: r["then"] - r["now"])
    down.sort(key=lambda r: r["now"] - r["then"])
    return {
        "available": True,
        "period": [iso(first), iso(last)],
        "last_year": [days_then[0], days_then[-1]],
        "listening": [len(listening_now), len(listening_then)],
        "up": up,
        "down": down,
        "steady": steady,
    }


def unusual_days(ctx: Ctx) -> dict:
    """Days in the last 90 that stood out: half again as busy as the days around them, or half
    as busy or less.

    A day is set against the usual for its own time of year (the middle one of the listening days
    within two weeks either side), never against the whole history, so an ordinary day in the
    spring rush isn't "busy" and an ordinary winter day isn't "quiet". Only days the station
    listened through count, on either side of the comparison: an outage is not a quiet day. Today,
    still under way, is left out.
    """
    last = ctx.today - dt.timedelta(days=1)
    first = last - dt.timedelta(days=UNUSUAL_SPAN - 1)
    heard = {
        r[0]: (r[1], r[2])
        for r in ctx.con.execute(
            "SELECT local_date, count(*), sum(events) FROM daily_species WHERE local_date BETWEEN ? AND ? "
            "GROUP BY local_date",
            (iso(first - dt.timedelta(days=AROUND)), iso(last)),
        )
    }
    counted = {
        d: heard.get(d, (0, 0))
        for k in range(UNUSUAL_SPAN + AROUND)
        if ctx.effort.is_listening_day(d := iso(last - dt.timedelta(days=k)))
    }
    busy, quiet = [], []
    for k in range(UNUSUAL_SPAN):
        day = last - dt.timedelta(days=k)
        d = iso(day)
        if d not in counted:
            continue
        around = [
            counted[o][1]
            for j in range(-AROUND, AROUND + 1)
            if j and (o := iso(day + dt.timedelta(days=j))) in counted
        ]
        if len(around) < 7:
            continue
        usual = median(around)
        if usual < MIN_USUAL:
            continue
        species, detections = counted[d]
        row = {"date": d, "detections": detections, "species": species, "usual": round(usual)}
        if detections >= BUSY * usual:
            busy.append(row)
        elif detections <= QUIET * usual:
            quiet.append(row)
    return {
        "busy": busy[:6],
        "quiet": quiet[:6],
        "busy_days": len(busy),
        "quiet_days": len(quiet),
        "span": UNUSUAL_SPAN,
    }


def week_summary(ctx: Ctx) -> dict:
    daily = {}
    for k in range(1, 15):
        day = ctx.today - dt.timedelta(days=k)
        if ctx.effort.is_listening_day(iso(day)):
            daily[iso(day)] = 0
    for day, n in _species_per_day(
        ctx, ctx.today - dt.timedelta(days=14), ctx.today - dt.timedelta(days=1)
    ).items():
        if day in daily:
            daily[day] = n
    days = sorted(daily)
    this_week = [daily[d] for d in days if parse(d) >= ctx.today - dt.timedelta(days=7)]
    week_before = [daily[d] for d in days if parse(d) < ctx.today - dt.timedelta(days=7)]
    then = []
    for k in range(1, 8):
        prior = iso(year_before(ctx.today - dt.timedelta(days=k)))
        if ctx.effort.is_listening_day(prior):
            then.append(prior)
    counts = _species_per_day(ctx, parse(then[-1]), parse(then[0])) if then else {}
    return {
        "this_week": _mean(this_week),
        "week_before": _mean(week_before),
        "a_year_ago": _mean([counts.get(d, 0) for d in then]) if len(then) >= 4 else None,
        # Whether the two weeks differ by more than their own days do.
        "differs": means_differ(this_week, week_before) < WEEK_SURE,
        "days": [len(this_week), len(week_before)],
    }


def trends(ctx: Ctx) -> dict:
    result = {
        "species_per_day": species_per_day(ctx),
        "week": week_summary(ctx),
        "weekly": weekly_variety(ctx),
        "monthly": monthly(ctx),
        "changes": changes(ctx),
        "unusual": unusual_days(ctx),
    }
    result["findings"] = _findings(ctx, result)
    result["teaser"] = _teaser(result)
    return result


def _findings(ctx: Ctx, r: dict) -> list[dict]:
    out = []
    w = r["week"]
    now, prev, then = w["this_week"], w["week_before"], w["a_year_ago"]
    # (Two weeks, or two days, named by different models say as much about the models as the birds.)
    just_moved = ctx.moved_between(
        iso(ctx.today - dt.timedelta(days=AROUND + 1)), iso(ctx.today - dt.timedelta(days=1))
    )
    if not just_moved and now is not None and prev is not None and w["days"][0] >= 5 and w["days"][1] >= 5:
        change = (now - prev) / prev if prev else 0
        # (What it was: a busier or quieter week. Not why, which two weeks can't tell.)
        differs = abs(change) >= 0.12 and w["differs"]
        if differs:
            title = f"{'More' if change > 0 else 'Fewer'} kinds of birds than the week before"
        else:
            title = "About as many kinds of birds as the week before"
        body = f"The station heard an average of {_num(now)} species a day over the last week, {'up from' if now > prev else 'down from' if now < prev else 'the same as'} {_num(prev)} the week before."
        body += f" At this time last year it was {_num(then)}." if then is not None else ""
        if then is not None and ctx.moved_between(iso(year_before(ctx.today)), iso(ctx.today)):
            body += ctx.new_model("the new model may explain part of the difference from last year")
        out.append(
            finding(
                "trends.week",
                "trends",
                title,
                body,
                strength="early",
                how="The average number of species heard each day over the last 7 days, compared with the 7 "
                "days before. Today isn’t included because it isn’t over yet. A difference is only pointed "
                "out when it’s larger than the usual ups and downs from one day to the next.",
                score=0.6 if differs else 0.4,
                spark=[d["species"] for d in r["species_per_day"][-28:]],
                link="/insights/year",
            )
        )
    yesterday = iso(ctx.today - dt.timedelta(days=1))
    for kind in ("busy", "quiet"):
        for row in r["unusual"][kind][:1]:
            if just_moved or row["date"] != yesterday:
                continue
            times = row["detections"] / row["usual"] if row["usual"] else 0
            out.append(
                finding(
                    f"trends.{kind}.{row['date']}",
                    "trends",
                    "Yesterday was a busy day" if kind == "busy" else "Yesterday was a quiet day",
                    f"The station made {row['detections']} detections of {row['species']} kinds of birds on "
                    f"{long_date(row['date'])}. About {row['usual']} detections is usual for this time of year"
                    + (
                        f", so that’s {times:.1f} times as many."
                        if kind == "busy"
                        else ". The station was listening. Weather is the most common reason for a quiet day."
                    ),
                    strength="clear",
                    how="Each day is compared with a typical day from the two weeks before and the two weeks "
                    "after it. A busy day has at least 1.5 times as many detections as usual. A quiet "
                    "day has half as many or fewer.",
                    score=0.5,
                    link=f"/journal/{row['date']}",
                )
            )
    ch = r["changes"]
    models = ch["available"] and ctx.moved_between(ch["last_year"][0], ch["period"][1])
    for row in (ch["up"] + ch["down"])[:2]:
        up = row["now"] > row["then"]
        out.append(
            finding(
                f"trends.change.{row['sci_name']}",
                "trends",
                f"{row['common_name']} is {'heard more' if up else 'heard less'} than last year",
                f"It was heard on {round(row['now'] * 100)}% of days this past month, compared with "
                f"{round(row['then'] * 100)}% in the same weeks last year."
                + (ctx.new_model("the new model may explain this change") if models else ""),
                strength="early" if models else "clear",
                how="The percentage of days the bird was heard in the last 30 days, compared with the same "
                "30 days a year earlier. Only days the station was listening are included. A bird is listed "
                "only when chance is unlikely to explain the change. One year can still differ from "
                "another for many reasons, like the weather.",
                score=0.65,
                species={k: row[k] for k in ("species_id", "sci_name", "common_name")},
                link=f"/birds/{row['species_id']}",
            )
        )
    return out


def _num(v: float) -> str:
    """9.0 reads as 9, 9.4 as 9.4."""
    return f"{v:.1f}".removesuffix(".0")


def _teaser(r: dict) -> str:
    w = r["week"]
    if w["this_week"] is not None:
        return f"{_num(w['this_week'])} species a day this week"
    return "Trends appear after two weeks of listening"
