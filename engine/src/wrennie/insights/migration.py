"""Migration and seasons: who arrives and leaves, when, and how that compares with last year.

A bird's *stay* is a run of days it was heard, broken only by an absence too long to be chance:
at least 21 listening days, and longer for birds heard only now and then (long enough that
missing them by chance would happen less than 1 time in 20). Days the station was off never
count as absence, so an outage can't invent a departure or delay an arrival. An arrival date is
trusted only when the station listened on at least 80% of the 14 days before it.

Where the history came from an older app, another model names the birds since the move. A bird that
model has hardly named yet isn't said to have gone, and a return across the move says what may be
behind it.
"""

from __future__ import annotations

import datetime as dt
import math

from ..likely import LIKELY
from ..store.queries import CONFIRMED, of_100
from ..timeutil import birdnet_week
from .context import Ctx, finding, in_words, iso, long_date, parse, plural, year_after, year_before
from .stats import wilson

ABSENCE_DAYS = 21
RELIABLE_SHARE = 0.8
MATCH_WINDOW = 90  # days either side of the same date last year when pairing arrivals


def _chance_silence(p: float, days: int) -> float:
    """How likely a bird heard on share ``p`` of days goes unheard for ``days`` listening days."""
    return (1 - min(p, 0.999)) ** days


def absence_days(ctx: Ctx, species_id: int) -> int:
    """Listening days without a bird before it counts as gone (at least ABSENCE_DAYS)."""
    dates = ctx.presence.get(species_id, [])
    if not dates:
        return ABSENCE_DAYS
    idx = ctx.index.get(dates[0], 0)
    listened = ctx.listening_cumulative[-1] - (ctx.listening_cumulative[idx - 1] if idx else 0)
    p = len(dates) / max(1, listened)
    if p >= 0.999:
        return ABSENCE_DAYS
    return max(ABSENCE_DAYS, math.ceil(math.log(0.05) / math.log(1 - p)))


def stays(ctx: Ctx, species_id: int) -> list[dict]:
    """The bird's stays, oldest first, each marked as an arrival, a departure or ongoing."""
    gap = absence_days(ctx, species_id)
    runs: list[dict] = []
    for day in ctx.presence.get(species_id, []):
        if runs and ctx.listening_between(runs[-1]["end"], day) < gap:
            runs[-1]["end"] = day
            runs[-1]["days"] += 1
        else:
            runs.append({"start": day, "end": day, "days": 1})
    today = iso(ctx.today)
    for i, run in enumerate(runs):
        start = ctx.index.get(run["start"], 0)
        before = ctx.listening_cumulative[start - 1] if start > 0 else 0
        run["arrival"] = i > 0 or before >= gap
        first = parse(run["start"])
        listened, days = ctx.listening_share(first - dt.timedelta(days=14), first - dt.timedelta(days=1))
        run["reliable"] = days > 0 and listened / days >= RELIABLE_SHARE
        run["silent_days"] = ctx.listening_between(run["end"], today) if run["end"] != today else 0
        run["departed"] = i < len(runs) - 1 or run["silent_days"] >= gap
        span = ctx.listening_between(run["start"], run["end"]) + (2 if run["end"] != run["start"] else 1)
        run["rate"] = min(1.0, run["days"] / span)  # share of listening days heard during the stay
    return runs


def category(ctx: Ctx, species_id: int, runs: list[dict]) -> str:
    """regular, seasonal, irregular or occasional, from how the bird's stays are laid out."""
    heard = len(ctx.presence.get(species_id, []))
    if heard <= 3:
        return "occasional"
    breaks = sum(r["arrival"] for r in runs) + sum(r["departed"] for r in runs)
    if breaks and max(r["days"] for r in runs) >= 5:
        return "seasonal"
    idx = ctx.index.get(ctx.presence[species_id][0], 0)
    listened = ctx.listening_cumulative[-1] - (ctx.listening_cumulative[idx - 1] if idx else 0)
    return "regular" if listened and heard / listened >= 0.5 else "irregular"


def _last_years_arrival(runs: list[dict], day: str) -> dict | None:
    """The earlier stay whose start is closest to the same date a year before ``day``."""
    target = year_before(parse(day))
    best, gap = None, MATCH_WINDOW + 1
    for run in runs:
        d = abs((parse(run["start"]) - target).days)
        if d < gap:
            best, gap = run, d
    return best


AHEAD_WEEKS = 5  # BirdNET weeks looked ahead (four to a month)
QUIET_DAYS = 14  # a bird heard in this many days isn't one to listen for
RISING = 0.1  # how much likelier a bird gets before it is said to be on its way


def part_of_month(week: int) -> str:
    """A BirdNET week (1 to 48, four to a month) in words: "early October"."""
    month, part = divmod(week - 1, 4)
    return f"{('early', 'mid-', 'mid-', 'late')[part]} {dt.date(2001, month + 1, 1):%B}".replace("- ", "-")


def listen_next(ctx: Ctx) -> dict:
    """Birds to listen for: likely here now or in the next few weeks by BirdNET's location model
    (``wrennie.likely``), and not heard in the last ``QUIET_DAYS`` days. Each says when people near
    here usually start to report it (``begins``; None when that is already so), when they report it
    most (``peak``) and how often through the year (``year``: 48 weeks, 0 to 100). The ones on their
    way come first, the biggest change ahead of the rest."""
    week = birdnet_week(ctx.today)
    birds: dict[str, tuple[str, list[float]]] = {}
    for sci, common, w, chance in ctx.con.execute(
        "SELECT sci_name, common_name, week, probability FROM expected_species"
    ):
        birds.setdefault(sci, (common, [0.0] * 48))[1][w - 1] = chance
    if not birds:
        return {"available": False, "items": []}
    ids = {bird["sci_name"]: sid for sid, bird in ctx.species.items()}
    never = {
        r[0] for r in ctx.con.execute("SELECT species_id FROM species_verdicts WHERE verdict = 'not_here'")
    }
    since = iso(ctx.today - dt.timedelta(days=QUIET_DAYS))
    lately = {
        r[0]
        for r in ctx.con.execute(
            "SELECT DISTINCT species_id FROM events WHERE local_date >= ? AND status != 'rejected'", (since,)
        )
    }
    items = []
    for sci, (common, year) in birds.items():
        sid = ids.get(sci)
        if sid in never or sid in lately:
            continue
        ahead = [year[(week - 1 + k) % 48] for k in range(48)]
        soon = max(ahead[: AHEAD_WEEKS + 1])
        if soon < LIKELY:
            continue
        begins = next(k for k, chance in enumerate(ahead) if chance >= LIKELY)
        stay = next((k for k in range(begins, 48) if ahead[k] < LIKELY), 48)  # how long it goes on
        peak = max(range(begins, stay), key=lambda k: ahead[k])
        dates = ctx.presence.get(sid, []) if sid is not None else []
        items.append(
            {
                "species_id": sid,
                "sci_name": sci,
                "common_name": ctx.species[sid]["common_name"] if sid is not None else common,
                "last_heard": dates[-1] if dates else None,
                "begins": part_of_month((week - 1 + begins) % 48 + 1) if begins else None,
                "peak": part_of_month((week - 1 + peak) % 48 + 1)
                if peak and ahead[peak] > ahead[0] + RISING
                else None,
                "year": [of_100(chance) for chance in year],
                "_order": (soon - ahead[0] < RISING, ahead[0] - soon, -ahead[0], common),
            }
        )
    items.sort(key=lambda item: item.pop("_order"))
    return {"available": True, "items": items[:12]}


def _calendar(ctx: Ctx, year: int, cats: dict[int, str]) -> dict:
    """Share of listening days each bird was heard, week by week, for one calendar year."""
    jan1 = dt.date(year, 1, 1)
    week_days: list[list[str]] = []
    for w in range(52):
        days = [jan1 + dt.timedelta(days=7 * w + k) for k in range(7 if w < 51 else 9)]
        week_days.append(
            [
                iso(d)
                for d in days
                if d.year == year and d <= ctx.today and ctx.effort.is_listening_day(iso(d))
            ]
        )
    rows = []
    for sid, dates in ctx.presence.items():
        heard = {d for d in dates if d.startswith(str(year))}
        if not heard:
            continue
        weeks = [round(sum(d in heard for d in w) / len(w), 2) if w else None for w in week_days]
        rows.append(
            {
                **ctx.species[sid],
                "category": cats[sid],
                "weeks": weeks,
                "first_week": next((i for i, v in enumerate(weeks) if v), 52),
            }
        )
    order = {"regular": 0, "seasonal": 1, "irregular": 2, "occasional": 3}
    rows.sort(key=lambda r: (order[r["category"]], r["first_week"], r["common_name"]))
    return {
        "year": year,
        "current_week": min(51, (ctx.today - jan1).days // 7) if ctx.today.year == year else None,
        "weeks_listening": [len(w) for w in week_days],
        "rows": rows,
    }


def migration(ctx: Ctx, *, year: int | None = None) -> dict:
    today = iso(ctx.today)
    a_year_ago = year_before(ctx.today)
    all_runs = {sid: stays(ctx, sid) for sid in ctx.presence}
    cats = {sid: category(ctx, sid, runs) for sid, runs in all_runs.items()}
    arrivals, leaving, departed, table = [], [], [], []
    for sid, runs in all_runs.items():
        bird = ctx.species[sid]
        for i, run in enumerate(runs):
            if not run["arrival"] or parse(run["start"]) < a_year_ago:
                continue
            previous = _last_years_arrival(runs[:i], run["start"])
            if (
                previous is not None
                and abs((year_after(parse(previous["start"])) - parse(run["start"])).days) > MATCH_WINDOW
            ):
                previous = None
            row = {
                **bird,
                "date": run["start"],
                "reliable": run["reliable"],
                "first_ever": i == 0,
                # heard faintly before its first counted day: "first confirmed" rather than "first ever"
                "faint_before": i == 0
                and ctx.con.execute(
                    "SELECT 1 FROM events WHERE species_id = ? AND local_date < ? AND status != 'rejected' LIMIT 1",
                    (sid, run["start"]),
                ).fetchone()
                is not None,
                "away_days": (parse(run["start"]) - parse(runs[i - 1]["end"])).days if i else None,
                "last_year": previous["start"] if previous else None,
                "last_year_reliable": bool(previous and previous["arrival"] and previous["reliable"]),
                "delta_days": (parse(run["start"]) - year_after(parse(previous["start"]))).days
                if previous
                else None,
            }
            table.append(row)
            if (ctx.today - parse(run["start"])).days <= 30:
                arrivals.append(row)
        last = runs[-1]
        quiet = last["days"] >= 5 and not ctx.hardly_named(sid)
        if not last["departed"]:
            for run in runs[:-1]:  # the stay that covered this date last year, if it ended soon after
                start, end = parse(run["start"]), parse(run["end"])
                if run["departed"] and start <= a_year_ago <= end and (end - a_year_ago).days <= 21:
                    leaving.append(
                        {**bird, "last_year_last_day": run["end"], "usual_last_day": iso(year_after(end))}
                    )
            if (
                quiet
                and last["silent_days"] >= 7
                and _chance_silence(last["rate"], last["silent_days"]) < 0.05
            ):
                departed.append(
                    {**bird, "last_heard": last["end"], "silent_days": last["silent_days"], "departed": False}
                )
        elif quiet and (ctx.today - parse(last["end"])).days <= 60:
            departed.append(
                {**bird, "last_heard": last["end"], "silent_days": last["silent_days"], "departed": True}
            )
    arrivals.sort(key=lambda r: r["date"], reverse=True)
    table.sort(key=lambda r: r["date"], reverse=True)
    departed.sort(key=lambda r: r["last_heard"], reverse=True)
    years = sorted({int(d[:4]) for dates in ctx.presence.values() for d in dates}, reverse=True)
    chosen = year if year in years else (years[0] if years else ctx.today.year)
    result = {
        "today": today,
        "arrivals": arrivals,
        "leaving": leaving,
        "departed": departed,
        "arrival_table": table,
        "calendar": _calendar(ctx, chosen, cats),
        "years": years,
        "next": listen_next(ctx),
    }
    result["findings"] = _findings(ctx, result)
    result["teaser"] = _teaser(ctx, result)
    return result


def _species(row: dict) -> dict:
    return {k: row[k] for k in ("species_id", "sci_name", "common_name")}


BACK_DAYS = 10  # a return is news for this long


def _back(ctx: Ctx, arrivals: list[dict]) -> dict:
    """Several birds back at once, told of together."""
    away = min(a["away_days"] or 0 for a in arrivals)
    names = [a["common_name"] for a in arrivals]
    listed = f"{', '.join(names[:3])} and others" if len(names) > 3 else in_words(names)
    return finding(
        "migration.back",
        "migration",
        f"{plural(len(arrivals), 'bird')} are back",
        f"{listed}, after {'a month or more' if away >= 28 else 'three weeks or more'} away.",
        strength="clear" if any(a["reliable"] for a in arrivals) else "early",
        how="The first day each bird was heard after at least 21 days without it. Days the station was off "
        "aren't counted.",
        score=0.86,
        birds=[_species(a) | {"date": a["date"]} for a in arrivals],
        link="/insights/seasons",
    )


def _findings(ctx: Ctx, r: dict) -> list[dict]:
    out = []
    back = [
        a for a in r["arrivals"] if not a["first_ever"] and (ctx.today - parse(a["date"])).days <= BACK_DAYS
    ]
    if len(back) > 1:
        out.append(_back(ctx, back))
    for a in back if len(back) == 1 else []:
        age = (ctx.today - parse(a["date"])).days
        when = "today" if age == 0 else "yesterday" if age == 1 else f"on {long_date(a['date'])}"
        # A return that rests on one day's naming, which nobody has listened to, is a maybe: BirdNET
        # names a bird that isn't there now and then, and one such day reads as a return.
        days, checked = ctx.con.execute(
            "SELECT (SELECT count(*) FROM daily_species WHERE species_id = ? AND local_date >= ?), "
            f"EXISTS (SELECT 1 FROM events WHERE species_id = ? AND local_date >= ? AND {CONFIRMED})",
            (a["species_id"], a["date"], a["species_id"], a["date"]),
        ).fetchone()
        sure = bool(checked) or days >= 2
        body = (f"First heard {when}" if sure else f"BirdNET named it {when}") + (
            f" after {plural(a['away_days'], 'day')} away" if a["away_days"] else ""
        )
        if a["delta_days"] is not None:
            d = a["delta_days"]
            shift = (
                f"{plural(abs(d), 'day')} {'earlier' if d < 0 else 'later'} than" if d else "the same day as"
            )
            body += f", {shift} last year ({long_date(a['last_year'])})."
        else:
            body += "."
        if not a["reliable"]:
            body += " The station was off for part of the two weeks before, so it may have arrived earlier."
        if not sure:
            body += " It has been heard on only one day so far, and nobody has checked the recording yet."
        # (Named again within weeks of the move, after a silence the older model kept.)
        gone_from = iso(parse(a["date"]) - dt.timedelta(days=a["away_days"] or 0))
        models = ctx.moved_between(gone_from, a["date"]) and ctx.moved_between(
            iso(parse(a["date"]) - dt.timedelta(days=ABSENCE_DAYS)), a["date"]
        )
        if models:
            body += ctx.new_model("it may have been here all along")
        clear = (
            not models and sure and a["reliable"] and a["delta_days"] is not None and a["last_year_reliable"]
        )
        out.append(
            finding(
                f"migration.arrival.{a['sci_name']}",
                "migration",
                f"{a['common_name']} is back" if sure else f"{a['common_name']} may be back",
                body,
                strength="clear" if clear else "early",
                how="The first day the bird was heard after at least 21 days without it, compared with its "
                "closest arrival a year earlier. Days the station was off aren't counted."
                + (
                    ""
                    if sure
                    else " One day isn't enough to be sure. It counts as a return once it's heard on a second day or you confirm it."
                ),
                score=0.9 - 0.03 * age,
                species=_species(a),
                link=f"/birds/{a['species_id']}",
            )
        )
    for b in r["leaving"]:
        out.append(
            finding(
                f"migration.leaving.{b['sci_name']}",
                "migration",
                f"{b['common_name']} may leave soon",
                f"Last year, it was heard for the last time on {long_date(b['last_year_last_day'])}.",
                strength="early",
                how="Based on when its stay ended last year. One year of history is only a rough guide.",
                score=0.5,
                species=_species(b),
                link=f"/birds/{b['species_id']}",
            )
        )
    for b in r["departed"][:2]:
        if (ctx.today - parse(b["last_heard"])).days > 21:
            continue
        verb = "has left for the season" if b["departed"] else "has gone quiet"
        out.append(
            finding(
                f"migration.departed.{b['sci_name']}",
                "migration",
                f"{b['common_name']} {verb}",
                f"It was last heard on {long_date(b['last_heard'])}. The station has listened for {plural(b['silent_days'], 'day')} since then without hearing it.",
                strength="clear" if b["departed"] else "early",
                how="Shown for a bird heard on at least 5 days that has now been silent for longer than "
                "chance would explain. After 21 days or more of silence, it counts as gone.",
                score=0.55,
                species=_species(b),
                link=f"/birds/{b['species_id']}",
            )
        )
    coming = [item for item in r["next"]["items"] if item["begins"]]
    if coming:
        first = coming[0]
        most = (
            f", and most often in {first['peak']}"
            if first["peak"] and first["peak"] != first["begins"]
            else ""
        )
        heard = (
            f"It was last heard here on {long_date(first['last_heard'])}."
            if first["last_heard"]
            else "It would be new for your list."
        )
        out.append(
            finding(
                "migration.next",
                "migration",
                f"Listen for {first['common_name']}",
                f"People near you usually start reporting it in {first['begins']}{most}. {heard}",
                strength="early",
                how="Based on BirdNET's location model, which estimates how often each bird is reported near a location in each week of the year.",
                score=0.3,
                species=_species(first) if first["species_id"] is not None else None,
                link="/insights/seasons",
            )
        )
    return out


def _teaser(ctx: Ctx, r: dict) -> str:
    fresh = [a for a in r["arrivals"] if (ctx.today - parse(a["date"])).days <= 14]
    if fresh:
        return f"{plural(len(fresh), 'arrival')} in the last two weeks"
    if r["leaving"]:
        return f"{r['leaving'][0]['common_name']} may leave soon"
    return "Needs more history"


def presence_share(
    ctx: Ctx, species_id: int, first: dt.date, last: dt.date
) -> tuple[int, int, tuple[float, float]]:
    """Days heard, listening days and a 95% range for the share of days heard, between two dates."""
    heard = set(ctx.presence.get(species_id, []))
    days = [iso(first + dt.timedelta(days=i)) for i in range((last - first).days + 1)]
    listening = [d for d in days if ctx.effort.is_listening_day(d)]
    k = sum(d in heard for d in listening)
    return k, len(listening), wilson(k, len(listening))
