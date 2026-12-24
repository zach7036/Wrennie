"""The Insights front page: the few findings that matter this week, and a door into each topic."""

from __future__ import annotations

from collections.abc import Callable

from .context import Ctx
from .migration import migration
from .records import records
from .rhythm import rhythm
from .station import station
from .trends import trends
from .weather import weather

TOPICS: dict[str, tuple[str, str, Callable[[Ctx], dict]]] = {
    "migration": (
        "Migration and seasons",
        "Who's arriving and leaving, and when, against last year",
        migration,
    ),
    "rhythm": ("Daily rhythm", "When the yard sings, measured from sunrise", rhythm),
    "weather": ("Weather", "How rain, wind and warmth change the song", weather),
    "records": ("Records", "Your yard list, firsts, streaks and rarities", records),
    "trends": ("Trends and variety", "Busier or quieter, and who's up or down on last year", trends),
    "station": ("Station accuracy", "Listening time, gaps and how often IDs hold up", station),
}
MAX_HIGHLIGHTS = 4
MAX_PER_TOPIC = 1


def pick_highlights(findings: list[dict]) -> list[dict]:
    """The strongest findings, one per topic, with 'too early' ones left for the topic pages."""
    chosen, per_topic = [], {}
    for f in sorted(findings, key=lambda f: -f["score"]):
        if f["strength"] == "too_early" or per_topic.get(f["topic"], 0) >= MAX_PER_TOPIC:
            continue
        chosen.append(f)
        per_topic[f["topic"]] = per_topic.get(f["topic"], 0) + 1
        if len(chosen) == MAX_HIGHLIGHTS:
            break
    return chosen


def front(ctx: Ctx, results: dict[str, dict]) -> dict:
    findings = [f for r in results.values() for f in r.get("findings", [])]
    listening = ctx.listening_days
    return {
        "today": ctx.today.isoformat(),
        "first_listening_date": ctx.first_date.isoformat() if ctx.first_date else None,
        "effort": {
            "listening_days": len(listening),
            "hours": round(sum(ctx.effort.days.values())),
            "estimated_days": len(ctx.effort.estimated),
        },
        "highlights": pick_highlights(findings),
        "tiles": [
            {"key": key, "title": title, "description": description, "teaser": results[key].get("teaser", "")}
            for key, (title, description, _) in TOPICS.items()
        ],
    }
