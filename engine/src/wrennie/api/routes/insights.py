"""Insights: the front page and topics (served from the snapshot), a bird's details, and Explore."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import PlainTextResponse

from ...insights import GROUPS, MEASURES, TOPICS, reports, to_csv, year
from ...insights import Query as ExploreQuery
from ...insights import bird as bird_insights
from ...insights import explore as run_explore
from ...insights import snapshots as snaps
from ..context import App, AppContext, Db

DATE = r"^\d{4}-\d{2}-\d{2}$"

router = APIRouter(prefix="/api/v2")


@router.get("/insights")
def insights(ctx: App, con: Db) -> dict:
    """The front page: the findings that matter now, and a summary of each topic."""
    return ctx.front(con)


@router.get("/movement")
def movement(ctx: App, con: Db) -> dict:
    """Comings and goings (arrivals in the last 30 days, birds leaving or gone) from Insights → Migration.

    The Birds page and each bird's page label birds from this, so every page agrees with Insights.
    """
    result = ctx.topic(con, "migration")
    return {"arrivals": result["arrivals"], "leaving": result["leaving"], "departed": result["departed"]}


@router.get("/insights/reports")
def insight_report(
    ctx: App,
    con: Db,
    period: Literal["week", "month", "year"] = "week",
    day: Annotated[str | None, Query(pattern=DATE)] = None,
) -> dict:
    """A week (Monday to Sunday), month or year at the station, set against the one before.
    ``day`` is any day in it; without one, the week, month or year that yesterday was in (so a
    Monday morning shows the week just finished)."""
    today = ctx.today()
    try:
        which = dt.date.fromisoformat(day) if day else today - dt.timedelta(days=1)
    except ValueError as exc:
        raise HTTPException(422, "Dates look like 2026-09-28") from exc
    first = reports.bounds(period, min(which, today))[0]
    return ctx.insights_cache.get(
        ("report", period, first),
        ctx.cache_version(con),
        ctx.clock(),
        lambda: reports.report(ctx.insight_ctx(con), period, first),
    )


@router.get("/insights/year")
def insight_year(
    ctx: App, con: Db, which: Annotated[int | None, Query(alias="year", ge=2000, le=2100)] = None
) -> dict:
    """A year at the station: its numbers, month by month, and the birds that stood out."""
    wanted = which or ctx.today().year
    result = ctx.insights_cache.get(
        ("year", wanted),
        ctx.cache_version(con),
        ctx.clock(),
        lambda: year.year(ctx.insight_ctx(con), wanted),
    )
    if result is None:
        # Nothing heard that year: say which years there are, so the page can offer them.
        return {"year": wanted, "empty": True, "years": year.years(ctx.insight_ctx(con))}
    return result


@router.get("/insights/{topic}")
def insight_topic(
    topic: Literal["migration", "rhythm", "weather", "records", "trends", "station"],
    ctx: App,
    con: Db,
    year: Annotated[int | None, Query(ge=2000, le=2100)] = None,
) -> dict:
    today = ctx.today()
    if topic == "migration" and year and year != today.year:  # another year's calendar: on request
        result = ctx.insights_cache.get(
            ("topic", topic, year),
            ctx.cache_version(con),
            ctx.clock(),
            lambda: snaps.topic(ctx.insight_ctx(con), topic, year=year),
        )
    else:
        result = ctx.topic(con, topic)
    title, description, _ = TOPICS[topic]
    return {"topic": topic, "title": title, "description": description, "today": today.isoformat(), **result}


@router.get("/species/{species_id}/insights")
def species_insights(species_id: int, ctx: App, con: Db) -> dict:
    result = ctx.insights_cache.get(
        ("bird", species_id),
        ctx.cache_version(con),
        ctx.clock(),
        lambda: bird_insights(ctx.insight_ctx(con), species_id),
    )
    if result is None:
        raise HTTPException(404, "No such bird")
    return result


def explore_query(
    ctx: AppContext, species: str, first: str | None, last: str | None, measure: str, by: str
) -> ExploreQuery:
    ids = tuple(int(x) for x in species.split(",") if x.strip().isdigit()) if species else ()
    today = ctx.today()
    try:
        to_day = dt.date.fromisoformat(last) if last else today
        from_day = dt.date.fromisoformat(first) if first else to_day - dt.timedelta(days=89)
    except ValueError as exc:
        raise HTTPException(422, "Dates look like 2026-09-28") from exc
    if measure not in MEASURES or by not in GROUPS:
        raise HTTPException(422, f"measure is one of {MEASURES}; by is one of {GROUPS}")
    return ExploreQuery(ids, from_day, to_day, measure, by)


@router.get("/explore")
def explore(
    ctx: App,
    con: Db,
    species: str = "",
    first: Annotated[str | None, Query(alias="from", pattern=DATE)] = None,
    last: Annotated[str | None, Query(alias="to", pattern=DATE)] = None,
    measure: str = "days",
    by: str = "week",
) -> dict:
    query = explore_query(ctx, species, first, last, measure, by)
    return ctx.insights_cache.get(
        ("explore", query),
        ctx.cache_version(con),
        ctx.clock(),
        lambda: run_explore(ctx.insight_ctx(con), query),
    )


@router.get("/explore.csv")
def explore_csv(
    ctx: App,
    con: Db,
    species: str = "",
    first: Annotated[str | None, Query(alias="from", pattern=DATE)] = None,
    last: Annotated[str | None, Query(alias="to", pattern=DATE)] = None,
    measure: str = "days",
    by: str = "week",
) -> PlainTextResponse:
    query = explore_query(ctx, species, first, last, measure, by)
    result = run_explore(ctx.insight_ctx(con), query)
    name = f"wrennie-{measure}-by-{by}-{result['from']}-to-{result['to']}.csv"
    return PlainTextResponse(
        to_csv(result),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
