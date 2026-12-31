"""Station accuracy: how well the station listened, and how often its identifications hold up.

Listening comes from the engine's own record of audio analysed each hour. Accuracy comes from
your answers in Review: the share of checked detections you confirmed, per bird and per level of
the model's confidence. A bird with enough answers also gets an estimate that allows for chance,
drawn toward the station's overall share by as much as the birds here differ from one another.
Review asks mostly about uncertain and unusual detections, so these shares describe those, and
run lower than they would for everyday birds.

Spot checks answer the other question, how often what the station counts is right: they are
counted detections picked at random, a few from each day (``spot``).

An answer counts once for each detection, as it stands now, and only when someone listened to
that very detection: one given to a whole visit at once is one check, not many. A "no" because
the sound wasn't a wild bird (a recording, a pet, the TV) says nothing about the model, and is
left out.
"""

from __future__ import annotations

import datetime as dt

from .. import fmt
from ..store import reviewing
from ..store.queries import LISTENED, STANDING
from .context import COUNTED, Ctx, finding, iso, long_date, plural
from .stats import beta_range, means_differ, pooled_strength, wilson

GAP_SECONDS = 1800  # an hour with less audio than this is part of a gap
ESTIMATE_MIN = 10  # answers before a bird gets its own estimate
SPOT_MIN = 20  # spot checks answered before they are given as a share
BAND_EDGES = (0.0, 0.5, 0.6, 0.7, 0.8, 0.9, 1.01)  # the model's confidence, for checking it against answers


def listening(ctx: Ctx, days: int = 30) -> dict:
    """Hours listened per day, the share of the last ``days`` days covered, and recent gaps."""
    rows = []
    total = possible = 0.0
    for k in range(days - 1, -1, -1):
        day = ctx.today - dt.timedelta(days=k)
        d = iso(day)
        hours = ctx.effort.hours(d)
        if ctx.first_date and day < ctx.first_date:
            continue
        total += hours
        possible += ctx.effort.elapsed_hours if day == ctx.today else 24.0
        rows.append({"date": d, "hours": round(hours, 1), "estimated": d in ctx.effort.estimated})
    gaps = []
    measured = sorted({day for (day, _h) in ctx.effort.by_hour if day not in ctx.effort.estimated})
    since = iso(ctx.today - dt.timedelta(days=90))
    open_gap = None
    for day in (iso(ctx.today - dt.timedelta(days=k)) for k in range(90, -1, -1)):
        if day < since or (measured and day < measured[0]) or day in ctx.effort.estimated:
            continue
        for hour in range(24):
            if day == iso(ctx.today) and hour >= ctx.now.hour:
                break
            quiet = ctx.effort.seconds(day, hour) < GAP_SECONDS
            if quiet and open_gap is None:
                open_gap = {"from": f"{day} {hour:02d}:00", "hours": 0}
            if quiet:
                open_gap["hours"] += 1
            elif open_gap is not None:
                open_gap["to"] = f"{day} {hour:02d}:00"
                gaps.append(open_gap)
                open_gap = None
    if open_gap is not None:
        open_gap["to"] = None
        gaps.append(open_gap)
    gaps = [g for g in gaps if g["hours"] >= 1]
    gaps.sort(key=lambda g: g["from"], reverse=True)
    estimated_recent = sum(r["estimated"] for r in rows)
    return {
        "days": rows,
        # Imported history has no listening record: a share built on estimates would only say "100%".
        "share": round(total / possible, 3) if possible and estimated_recent * 2 < len(rows) else None,
        "estimated_recent": estimated_recent,
        "hours": round(total),
        "gaps": gaps[:12],
        "estimated_days": len(ctx.effort.estimated),
        "measured_since": measured[0] if measured else None,
    }


def reviews(ctx: Ctx) -> dict:
    by_species = []
    # An answer is about the bird the model named: a detection someone moved to another bird is a
    # "no" for the one it was first given to.
    for r in ctx.con.execute(
        "SELECT coalesce(e.original_species_id, e.species_id) AS species_id, sum(r.verdict = 'yes') AS yes, "
        "sum(r.verdict = 'no') AS no, sum(r.verdict = 'unsure') AS unsure "
        "FROM reviews r JOIN events e ON e.id = r.event_id "
        f"WHERE {STANDING} AND {LISTENED} AND r.reason IS NULL "
        "GROUP BY coalesce(e.original_species_id, e.species_id)"
    ):
        if r["species_id"] not in ctx.species:
            continue
        checked = r["yes"] + r["no"]
        lo, hi = wilson(r["yes"], checked) if checked else (None, None)
        by_species.append(
            {
                **ctx.species[r["species_id"]],
                "yes": r["yes"],
                "no": r["no"],
                "unsure": r["unsure"],
                "rate": round(r["yes"] / checked, 3) if checked else None,
                "low": round(lo, 3) if lo is not None else None,
                "high": round(hi, 3) if hi is not None else None,
            }
        )
    by_species.sort(key=lambda r: -(r["yes"] + r["no"]))
    total_yes = sum(r["yes"] for r in by_species)
    total_no = sum(r["no"] for r in by_species)
    weight = _estimate(by_species, total_yes, total_no)
    waiting = reviewing.count(ctx.con, ctx.today, ctx.now_ms, ctx.evidence)  # birds Review asks about
    return {
        "spot": spot(ctx),
        "checked": total_yes + total_no,
        "confirmed": total_yes,
        "rate": round(total_yes / (total_yes + total_no), 3) if total_yes + total_no else None,
        "waiting": waiting,
        "by_species": by_species,
        # With enough answers, the estimate decides (a few unlucky answers don't); otherwise the share.
        "often_wrong": [
            r
            for r in by_species
            if r["yes"] + r["no"] >= 5 and (r["estimate"] if r["estimate"] is not None else r["rate"]) < 0.7
        ],
        "by_confidence": _by_confidence(ctx),
        "estimate_min": ESTIMATE_MIN,
        "pooled_weight": round(weight, 1),  # answers' worth of the station-wide share in each estimate
    }


def _estimate(by_species: list[dict], total_yes: int, total_no: int) -> float:
    """Each bird with ``ESTIMATE_MIN`` answers or more: how often its detections are right, allowing
    for chance, with a 90% range.

    Beta-binomial partial pooling: the bird's answers plus ``weight`` answers at the station-wide
    share (and half an answer each way, so a perfect record still leaves room for doubt), where
    ``weight`` comes from how much the birds here differ (``stats.pooled_strength``).
    """
    checked = total_yes + total_no
    weight = pooled_strength([(r["yes"], r["yes"] + r["no"]) for r in by_species])
    for r in by_species:
        r["estimate"] = r["estimate_low"] = r["estimate_high"] = None
        if not checked or r["yes"] + r["no"] < ESTIMATE_MIN:
            continue
        share = total_yes / checked
        a = r["yes"] + weight * share + 0.5
        b = r["no"] + weight * (1 - share) + 0.5
        lo, hi = beta_range(a, b, 0.9)
        r["estimate"], r["estimate_low"], r["estimate_high"] = (
            round(a / (a + b), 3),
            round(lo, 3),
            round(hi, 3),
        )
    return weight


def _by_confidence(ctx: Ctx) -> list[dict]:
    """How often you agreed with the model at each level of its confidence: each checked detection
    once, by its current answer. One you said was a different bird is a disagreement (the model
    named the wrong bird), though it counts for the bird you named."""
    bands = [[0, 0] for _ in BAND_EDGES[:-1]]
    for sid, conf, status, moved in ctx.con.execute(
        "SELECT coalesce(e.original_species_id, e.species_id), e.max_conf, e.status, "
        "e.original_species_id IS NOT NULL FROM reviews r JOIN events e ON e.id = r.event_id "
        f"WHERE {STANDING} AND {LISTENED} AND r.reason IS NULL AND e.status IN ('verified', 'rejected')"
    ):
        if sid not in ctx.species:
            continue
        for i in range(len(bands)):
            if BAND_EDGES[i] <= conf < BAND_EDGES[i + 1]:
                bands[i][status == "rejected" or bool(moved)] += 1
                break
    out = []
    for i, (yes, no) in enumerate(bands):
        if yes + no == 0:
            continue
        lo, hi = wilson(yes, yes + no)
        out.append(
            {
                "from": BAND_EDGES[i],
                "to": min(1.0, BAND_EDGES[i + 1]),
                "yes": yes,
                "no": no,
                "rate": round(yes / (yes + no), 3),
                "low": round(lo, 3),
                "high": round(hi, 3),
            }
        )
    return out


def spot(ctx: Ctx) -> dict:
    """How often what the station counts is right, from its spot checks: counted detections picked
    at random, a few from each day.

    A day with many detections has only as many picks as a quiet one, so each answered pick
    stands for its day's detections divided by that day's answered picks, and the share is the
    weighted one. Its range treats the answers as worth ``(sum w)^2 / sum w^2`` equal ones (Kish's
    effective sample size), which is fewer than were given when the days differ a lot. Picks left
    unanswered, answered "not sure", or that weren't a wild bird are left out.
    """
    samples = reviewing.spot_samples(ctx.con)
    by_day: dict[str, list[dict]] = {}
    for s in samples:
        if s["right"] is not None:
            by_day.setdefault(s["local_date"], []).append(s)
    total = squares = right = 0.0
    for rows in by_day.values():
        weight = rows[0]["day_total"] / len(rows)
        for s in rows:
            total += weight
            squares += weight * weight
            right += weight * s["right"]
    answered = sum(len(rows) for rows in by_day.values())
    out = {
        "picked": len(samples),
        "answered": answered,
        "right": sum(s["right"] for rows in by_day.values() for s in rows),
        "days": len(by_day),
        "waiting": reviewing.spot_count(ctx.con, ctx.today),
        "min": SPOT_MIN,
        "rate": None,
        "low": None,
        "high": None,
    }
    if answered >= SPOT_MIN and total > 0:
        worth = total * total / squares
        share = right / total
        low, high = wilson(share * worth, worth)
        out.update(rate=round(share, 3), low=round(low, 3), high=round(high, 3), worth=round(worth, 1))
    return out


def confidence(ctx: Ctx, days: int = 30) -> dict:
    since = iso(ctx.today - dt.timedelta(days=days))
    edges = [0.5, 0.6, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 1.01]
    bins = [0] * (len(edges) - 1)
    words = {"Almost certain": 0, "Very likely": 0, "Likely": 0, "Possible": 0}
    for (conf,) in ctx.con.execute(
        f"SELECT max_conf FROM events WHERE local_date >= ? AND status IN {COUNTED}", (since,)
    ):
        for i in range(len(bins)):
            if edges[i] <= conf < edges[i + 1]:
                bins[i] += 1
                break
        words[
            "Almost certain"
            if conf >= 0.9
            else "Very likely"
            if conf >= 0.75
            else "Likely"
            if conf >= 0.6
            else "Possible"
        ] += 1
    return {
        "bins": [
            {"from": edges[i], "to": min(1.0, edges[i + 1]), "events": bins[i]} for i in range(len(bins))
        ],
        "words": words,
        "days": days,
    }


def clarity(ctx: Ctx, weeks: int = 26) -> dict:
    """How clearly birds have come through, week by week: the best score each bird reached each
    day, averaged over the week. One bird on one day counts once, so a chatty bird doesn't set the
    line. A line that falls and stays down can mean a tired or wet microphone, a noisier yard, or
    only the season changing who sings; it is a prompt to listen, not a verdict."""
    monday = ctx.today - dt.timedelta(days=ctx.today.weekday())
    first = monday - dt.timedelta(days=7 * (weeks - 1))
    by_week: dict[str, list[float]] = {}
    for day, conf in ctx.con.execute(
        "SELECT local_date, max_conf FROM daily_species WHERE local_date >= ?", (iso(first),)
    ):
        d = dt.date.fromisoformat(day)
        by_week.setdefault(iso(d - dt.timedelta(days=d.weekday())), []).append(conf)
    out = []
    for w in range(weeks):
        start = iso(first + dt.timedelta(days=7 * w))
        scores = by_week.get(start, [])
        # A week with only a handful of birds says little: no point rather than a wild one.
        out.append(
            {
                "week": start,
                "score": round(sum(scores) / len(scores), 3) if len(scores) >= 15 else None,
                "bird_days": len(scores),
            }
        )
    # Another model scores the same call differently: only the weeks since it came say anything of the
    # microphone.
    since = ctx.moved_on or ""
    known = [w["score"] for w in out if w["score"] is not None and w["week"] >= since]
    recent, earlier = known[-4:], known[-16:-4]
    change = (
        round(sum(recent) / len(recent) - sum(earlier) / len(earlier), 3)
        if len(recent) == 4 and len(earlier) >= 6
        else None
    )
    return {
        "weeks": out,
        "change": change,
        # Whether the four weeks differ by more than one week usually does from the next.
        "differs": change is not None and means_differ(recent, earlier) < 0.01,
    }


def station(ctx: Ctx) -> dict:
    result = {
        "listening": listening(ctx),
        "reviews": reviews(ctx),
        "confidence": confidence(ctx),
        "clarity": clarity(ctx),
    }
    result["findings"] = _findings(ctx, result)
    result["teaser"] = _teaser(result)
    return result


def _hour(hhmm: str) -> str:
    """ "13:00" as a time of day, written out for each reader."""
    h, _, m = hhmm.partition(":")
    return fmt.at(int(h) * 60 + int(m or 0))


def _findings(ctx: Ctx, r: dict) -> list[dict]:
    out = []
    week_ago = iso(ctx.today - dt.timedelta(days=7))
    for gap in r["listening"]["gaps"]:
        if gap["from"][:10] < week_ago or gap["hours"] < 2:
            continue
        day, hour = gap["from"].split(" ")
        resumed = gap["to"][11:] if gap["to"] else None
        out.append(
            finding(
                f"station.gap.{gap['from']}",
                "station",
                f"The station missed {plural(gap['hours'], 'hour')}",
                f"No audio from {_hour(hour)} on {long_date(day)}"
                + (f" until {_hour(resumed)}" if resumed else ", and it hasn't resumed")
                + ". Insights skips that time, so it doesn't count as a quiet period.",
                strength="clear",
                how="The station keeps track of how much audio it analyzed each hour. An hour with less than 30 minutes counts as a gap.",
                score=0.75 if gap["to"] is None else 0.5,
                link="/insights/station",
            )
        )
        break
    drop = r["clarity"]["change"]
    if drop is not None and drop <= -0.03 and r["clarity"]["differs"]:
        out.append(
            finding(
                "station.clarity",
                "station",
                "Birds are coming through less clearly",
                f"Over the last four weeks, each bird's best score of the day has averaged "
                f"{abs(drop):.2f} lower than in the three months before. A wet microphone or a new noise "
                "nearby can cause this, so it's worth listening on the Live page. It can also happen "
                "when the season changes which birds are singing.",
                strength="early",
                how="Each bird's best confidence score of the day, averaged by week. The last four weeks are "
                "compared with the twelve weeks before them.",
                score=0.4,
                link="/insights/station#clarity",
            )
        )
    for row in r["reviews"]["often_wrong"][:1]:
        out.append(
            finding(
                f"station.often_wrong.{row['sci_name']}",
                "station",
                f"{row['common_name']} is often misidentified",
                f"You confirmed {row['yes']} of the {plural(row['yes'] + row['no'], 'detection')} you checked "
                f"({round(row['rate'] * 100)}%), so its other detections may be wrong too. Listen to a few of them to check.",
                strength="clear" if row["yes"] + row["no"] >= 10 else "early",
                how="The percentage of this bird's detections you said were right in Review.",
                score=0.45,
                species={k: row[k] for k in ("species_id", "sci_name", "common_name")},
                link=f"/birds/{row['species_id']}",
            )
        )
    return out


def _teaser(r: dict) -> str:
    share = r["listening"]["share"]
    rate = r["reviews"]["rate"]
    sure = r["reviews"]["spot"]["rate"]
    parts = []
    if share is not None:
        parts.append(f"Listening {round(share * 100)}% of the time")
    elif r["listening"]["estimated_recent"]:
        parts.append("Listening time estimated from imported history")
    if sure is not None:
        parts.append(f"about {round(sure * 100)}% of what it counts is right")
    elif rate is not None:
        parts.append(f"{round(rate * 100)}% of checks confirmed")
    return " · ".join(parts) or "No listening record yet"
